"""Skills management endpoints: /api/skills/* (security-and-budget.md §8, api-contract.md §2, T-040)."""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

router = APIRouter(prefix="/api/skills", tags=["skills"])

MAX_ZIP_UPLOAD_BYTES = 5 * 1024 * 1024      # 5 MiB upload
MAX_EXTRACTED_TOTAL_BYTES = 10 * 1024 * 1024  # 10 MiB uncompressed
MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024     # 2 MiB per file
MAX_FILE_COUNT = 50

_STATE_LOCK = threading.Lock()
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _skills_root() -> Path:
    return _hermes_home() / "skills"


def _state_path() -> Path:
    return _hermes_home() / "state" / "skills_state.json"


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _load_state_locked() -> dict[str, dict[str, Any]]:
    p = _state_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state_locked(state: dict[str, dict[str, Any]]) -> None:
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)


def _set_skill_enabled(slug: str, enabled: bool) -> None:
    with _STATE_LOCK:
        state = _load_state_locked()
        state[slug] = {"enabled": bool(enabled)}
        _save_state_locked(state)


def _is_skill_enabled(slug: str, state: dict[str, dict[str, Any]]) -> bool:
    entry = state.get(slug)
    if isinstance(entry, dict) and "enabled" in entry:
        return bool(entry["enabled"])
    return False


@router.get("")
def list_skills():
    root = _skills_root()
    items: list[dict[str, Any]] = []
    if not root.exists():
        return {"skills": items}
    with _STATE_LOCK:
        state = _load_state_locked()
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.exists():
            continue
        items.append({
            "slug": entry.name,
            "enabled": _is_skill_enabled(entry.name, state),
        })
    return {"skills": items}


@router.post("/import", status_code=201)
async def import_skill(
    file: UploadFile = File(...),
    slug: Optional[str] = Form(default=None),
):
    raw = await file.read(MAX_ZIP_UPLOAD_BYTES + 1)
    if len(raw) > MAX_ZIP_UPLOAD_BYTES:
        return _err(400, "bad_request", f"Ukuran file zip melebihi batas {MAX_ZIP_UPLOAD_BYTES} bytes")

    raw_slug = (slug or Path(file.filename or "skill").stem).strip().lower()
    clean_slug = re.sub(r"[^a-z0-9_-]+", "-", raw_slug).strip("-")
    if not clean_slug or not _SLUG_RE.match(clean_slug):
        return _err(400, "bad_request", "Slug skill tidak valid")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return _err(400, "bad_request", "File bukan arsip .zip yang valid")

    with zf:
        infos = zf.infolist()
        file_infos = [i for i in infos if not i.is_dir()]
        if len(file_infos) > MAX_FILE_COUNT:
            return _err(400, "bad_request", f"Jumlah file melebihi batas {MAX_FILE_COUNT}")
        if not file_infos:
            return _err(400, "bad_request", "Arsip zip kosong")

        # Validate every member before extracting anything (anti zip-slip, symlink, size limits)
        total_uncompressed = 0
        normalized_members: list[tuple[zipfile.ZipInfo, str]] = []
        top_dirs: set[str] = set()

        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ":" in name.split("/")[0]:
                return _err(400, "bad_request", f"Path absolut ditolak: {info.filename}")
            parts = [p for p in name.split("/") if p]
            if any(p in ("..", ".") for p in parts):
                return _err(400, "bad_request", f"Path traversal (..) ditolak: {info.filename}")
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                return _err(400, "bad_request", f"Symlink di dalam zip ditolak: {info.filename}")
            if info.is_dir():
                continue
            if info.file_size > MAX_SINGLE_FILE_BYTES:
                return _err(400, "bad_request", f"Ukuran file {info.filename} melebihi batas {MAX_SINGLE_FILE_BYTES} bytes")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_EXTRACTED_TOTAL_BYTES:
                return _err(400, "bad_request", f"Total ukuran ekstrak melebihi batas {MAX_EXTRACTED_TOTAL_BYTES} bytes")
            if parts:
                top_dirs.add(parts[0])
            normalized_members.append((info, "/".join(parts)))

        # Strip common single top-level folder if SKILL.md is inside <folder>/SKILL.md
        rel_paths = [rel for _, rel in normalized_members]
        strip_prefix = ""
        if "SKILL.md" not in rel_paths and len(top_dirs) == 1:
            candidate_prefix = next(iter(top_dirs)) + "/"
            if f"{candidate_prefix}SKILL.md" in rel_paths:
                strip_prefix = candidate_prefix

        final_members: list[tuple[zipfile.ZipInfo, str]] = []
        for info, rel in normalized_members:
            final_rel = rel[len(strip_prefix):] if strip_prefix and rel.startswith(strip_prefix) else rel
            if not final_rel:
                continue
            final_members.append((info, final_rel))

        if not any(rel == "SKILL.md" for _, rel in final_members):
            return _err(400, "bad_request", "Wajib ada file SKILL.md di dalam arsip skill")

        skill_dir = (_skills_root() / clean_slug).resolve()
        skills_root_resolved = _skills_root().resolve()
        if not skill_dir.is_relative_to(skills_root_resolved):
            return _err(400, "bad_request", "Target folder skill tidak valid")

        skill_dir.mkdir(parents=True, exist_ok=True)
        for info, final_rel in final_members:
            dest = (skill_dir / final_rel).resolve()
            if not dest.is_relative_to(skill_dir):
                return _err(400, "bad_request", f"Path keluar folder skill ditolak: {final_rel}")
            data = zf.read(info.filename)
            if len(data) > MAX_SINGLE_FILE_BYTES:
                return _err(400, "bad_request", f"Ukuran aktual {final_rel} melebihi batas")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

    # Imported skills MUST default to OFF (security-and-budget.md §8)
    _set_skill_enabled(clean_slug, False)
    return {"slug": clean_slug, "enabled": False, "files": len(final_members)}


@router.post("/{slug}/toggle")
def toggle_skill(slug: str, payload: Optional[dict[str, Any]] = None):
    skill_dir = _skills_root() / slug
    if not (skill_dir / "SKILL.md").exists():
        return _err(404, "not_found", f"Skill {slug} tidak ditemukan")

    with _STATE_LOCK:
        state = _load_state_locked()
        cur = _is_skill_enabled(slug, state)
        new_val = bool(payload["enabled"]) if (payload and "enabled" in payload) else (not cur)
        state[slug] = {"enabled": new_val}
        _save_state_locked(state)
    return {"slug": slug, "enabled": new_val}


@router.get("/export-all")
def export_all_skills():
    root = _skills_root()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if root.exists():
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or entry.name.startswith(".") or not (entry / "SKILL.md").exists():
                    continue
                for f in sorted(entry.rglob("*")):
                    if f.is_file() and not f.is_symlink():
                        zf.write(f, f.relative_to(root).as_posix())
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=hermes-skills-all.zip"},
    )


@router.get("/{slug}/export")
def export_skill(slug: str):
    skill_dir = _skills_root() / slug
    if not (skill_dir / "SKILL.md").exists():
        return _err(404, "not_found", f"Skill {slug} tidak ditemukan")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(skill_dir.rglob("*")):
            if f.is_file() and not f.is_symlink():
                zf.write(f, f"{slug}/{f.relative_to(skill_dir).as_posix()}")
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={slug}.zip"},
    )


def _clean_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", (raw or "").lower()).strip("-_")
    return slug[:64] if slug else "imported-skill"


def _copy_skill_dir(src_dir: Path, slug: str) -> int:
    clean_slug = _clean_slug(slug)
    if not _SLUG_RE.match(clean_slug):
        clean_slug = "imported-skill"
    target_dir = _skills_root() / clean_slug
    target_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    total_bytes = 0
    for f in src_dir.rglob("*"):
        if not f.is_file() or f.is_symlink():
            continue
        rel = f.relative_to(src_dir)
        if any(part.startswith(".git") for part in rel.parts):
            continue
        size = f.stat().st_size
        if size > MAX_SINGLE_FILE_BYTES:
            continue
        total_bytes += size
        if total_bytes > MAX_EXTRACTED_TOTAL_BYTES or count >= MAX_FILE_COUNT:
            break
        dest = target_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
        count += 1
    if (target_dir / "SKILL.md").exists():
        _set_skill_enabled(clean_slug, False)
    return count


@router.post("/install", status_code=201)
def install_skill_from_source(payload: dict[str, Any]):
    raw_source = str((payload or {}).get("source") or "").strip()
    if not raw_source:
        return _err(400, "bad_request", "Link GitHub atau perintah npx wajib diisi")

    skill_filter: Optional[str] = None
    source = raw_source

    # Parse `npx skills add <repo> [--skill <name>]` or `/plugin ...`
    if source.startswith("npx ") or source.startswith("/plugin "):
        try:
            tokens = shlex.split(source)
        except ValueError:
            return _err(400, "bad_request", "Format perintah tidak valid")
        repo_token = ""
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("--skill", "-s") and i + 1 < len(tokens):
                skill_filter = tokens[i + 1].strip()
                i += 2
                continue
            if not tok.startswith("-") and tok not in ("npx", "skills", "add", "install", "/plugin"):
                repo_token = tok
            i += 1
        if not repo_token:
            return _err(400, "bad_request", "Tidak menemukan nama repo/link GitHub pada perintah")
        source = repo_token

    # Support shorthand `owner/repo`
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source):
        source = f"https://github.com/{source}.git"

    # Direct raw/blob SKILL.md URL
    if source.startswith("https://") and source.endswith("SKILL.md"):
        raw_url = source.replace("github.com/", "raw.githubusercontent.com/").replace("/blob/", "/")
        try:
            req = urllib.request.Request(raw_url, headers={"User-Agent": "Hermes-Bridge/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                md_bytes = resp.read(MAX_SINGLE_FILE_BYTES + 1)
        except Exception as exc:
            return _err(400, "bad_request", f"Gagal mengunduh SKILL.md: {exc}")
        if len(md_bytes) > MAX_SINGLE_FILE_BYTES:
            return _err(400, "bad_request", "Ukuran SKILL.md melebihi batas")
        parts = [pt for pt in urllib.parse.urlparse(raw_url).path.split("/") if pt]
        slug = _clean_slug(skill_filter or (parts[-2] if len(parts) >= 2 else "imported-skill"))
        target = _skills_root() / slug / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(md_bytes)
        _set_skill_enabled(slug, False)
        return {"installed": [{"slug": slug, "enabled": False, "files": 1}]}

    if not (source.startswith("https://github.com/") or source.startswith("http://github.com/")):
        return _err(400, "bad_request", "Gunakan link GitHub (https://github.com/owner/repo) atau perintah npx skills add owner/repo")

    # Handle /tree/<branch>/<subpath> URLs
    branch: Optional[str] = None
    subpath: Optional[str] = None
    m_tree = re.match(r"^https?://github\.com/([^/]+/[^/]+)/tree/([^/]+)(?:/(.*))?$", source)
    if m_tree:
        clone_url = f"https://github.com/{m_tree.group(1)}.git"
        branch = m_tree.group(2)
        subpath = m_tree.group(3) or None
    else:
        clone_url = source if source.endswith(".git") else source.rstrip("/") + ".git"

    installed: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="hermes_skill_") as tmp:
        cmd = ["git", "clone", "--depth", "1"]
        if branch:
            cmd.extend(["--branch", branch])
        cmd.extend([clone_url, tmp])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
        except Exception as exc:
            return _err(500, "clone_failed", f"Gagal clone repo: {exc}")
        if proc.returncode != 0:
            err_line = (proc.stderr or proc.stdout or "git clone failed").strip().splitlines()[-1]
            return _err(400, "clone_failed", f"Gagal clone repo: {err_line[:180]}")

        root_dir = Path(tmp) / subpath if subpath else Path(tmp)
        if not root_dir.exists():
            return _err(404, "not_found", "Folder skill tidak ditemukan di repo")

        skill_files = sorted(root_dir.rglob("SKILL.md"))
        if not skill_files:
            return _err(400, "bad_request", "Repo tidak memiliki file SKILL.md")

        repo_name = Path(urllib.parse.urlparse(clone_url).path).stem
        for sf in skill_files:
            sdir = sf.parent
            slug = _clean_slug(repo_name if sdir == Path(tmp) else sdir.name)
            if skill_filter and _clean_slug(skill_filter) != slug:
                continue
            n_files = _copy_skill_dir(sdir, slug)
            if n_files > 0:
                installed.append({"slug": slug, "enabled": False, "files": n_files})

    if not installed:
        return _err(404, "not_found", "Tidak ada skill yang cocok dengan filter tersebut")
    return {"installed": installed}


@router.delete("/{slug}")
def delete_skill(slug: str):
    if not _SLUG_RE.match(slug):
        return _err(400, "bad_request", "Nama skill tidak valid")
    root = _skills_root().resolve()
    skill_dir = (root / slug).resolve()
    if skill_dir.parent != root or not (skill_dir / "SKILL.md").exists():
        return _err(404, "not_found", f"Skill {slug} tidak ditemukan")
    shutil.rmtree(skill_dir)
    with _STATE_LOCK:
        state = _load_state_locked()
        if slug in state:
            del state[slug]
            _save_state_locked(state)
    return {"slug": slug, "deleted": True}

"""Vault memory endpoints: /api/memory and /api/memory/file (api-contract.md §3.4, D-04, T-039)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Form, Header, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from core.file_store import (
    ETagConflictError,
    MissingIfMatchError,
    _backup_existing_file,
    compute_etag,
    normalize_etag,
    read_file_with_etag,
    write_file_atomic,
)
from redaction import redact_text

router = APIRouter(prefix="/api/memory", tags=["memory"])
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_BINARY_EXTS = _IMAGE_EXTS | {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}
_ALLOWED_UPLOAD_EXTS = _BINARY_EXTS | {".md", ".txt", ".csv", ".json", ".yaml", ".yml"}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024

_IGNORED_NAMES = frozenset({".obsidian", ".stfolder", ".stignore", ".trash"})
_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z0-9_-]{2,40})")


_HERMES_IGNORED_DIRS = frozenset({
    "hermes-agent", "tools", "installs", "audio_cache", "image_cache",
    "pastes", "uploads", ".git", "__pycache__", ".curator_backups",
    ".hermes-clone-47hVF5", "desktop", "desktop-ssh", "node_modules",
})


def _hermes_root() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")).resolve()


def _vault_root() -> Path:
    return Path(os.environ.get("OBSIDIAN_VAULT_PATH") or (Path.home() / "obsidian-vault")).resolve()


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


class InvalidVaultPathError(Exception):
    pass


def _resolve_vault_path(rel_path: str) -> tuple[Path, str]:
    """Resolve *rel_path* strictly inside vault root. Rejects .., absolute paths, and symlinks escaping vault."""
    raw = (rel_path or "").strip()
    if not raw:
        raise InvalidVaultPathError("Parameter path wajib diisi")
    if raw.startswith("/") or raw.startswith("\\") or "\\" in raw:
        raise InvalidVaultPathError("Path harus relatif terhadap root vault")
    parts = Path(raw).parts
    if any(p in ("..", "") for p in parts):
        raise InvalidVaultPathError("Path traversal (..) tidak diizinkan")

    is_hermes = raw == ".hermes" or raw.startswith(".hermes/")
    if is_hermes:
        root = _hermes_root()
        sub = raw[len(".hermes"):].lstrip("/")
        if not sub:
            raise InvalidVaultPathError("Pilih file di dalam .hermes/")
        if any(seg in _HERMES_IGNORED_DIRS for seg in Path(sub).parts):
            raise InvalidVaultPathError("Direktori runtime tidak dapat dibuka di Memory")
        candidate = root / sub
    else:
        root = _vault_root()
        candidate = root / raw

    # Check symlink & resolved target even if parent is symlinked
    resolved = candidate.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise InvalidVaultPathError("Path atau symlink keluar dari root ditolak")
    if candidate.is_symlink():
        real_target = Path(os.path.realpath(candidate))
        if not real_target.is_relative_to(root):
            raise InvalidVaultPathError("Symlink keluar dari root ditolak")

    rel = resolved.relative_to(root).as_posix()
    norm_rel = f".hermes/{rel}" if is_hermes else rel
    return resolved, norm_rel


def _iter_vault_files(root: Path) -> list[Path]:
    files: list[Path] = []
    if not root.exists():
        return files
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_NAMES and not (Path(dirpath) / d).is_symlink())
        for fname in sorted(filenames):
            if fname in _IGNORED_NAMES:
                continue
            fpath = Path(dirpath) / fname
            if fpath.is_symlink():
                # Include only if symlink resolves inside root
                if not Path(os.path.realpath(fpath)).is_relative_to(root):
                    continue
            files.append(fpath)
    return files


def _build_tree(root: Path) -> list[dict[str, Any]]:
    def _walk(cur: Path) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if not cur.exists():
            return items
        for entry in sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.name in _IGNORED_NAMES:
                continue
            if entry.is_symlink() and not Path(os.path.realpath(entry)).is_relative_to(root):
                continue
            rel = entry.relative_to(root).as_posix()
            if entry.is_dir():
                items.append({
                    "name": entry.name,
                    "path": rel,
                    "type": "dir",
                    "children": _walk(entry),
                })
            else:
                st = entry.stat()
                items.append({
                    "name": entry.name,
                    "path": rel,
                    "type": "file",
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "is_sync_conflict": ".sync-conflict-" in entry.name,
                })
        return items

    def _walk_hermes(cur: Path, depth: int = 0) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if depth > 5 or not cur.exists():
            return items
        hroot = _hermes_root()
        for entry in sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            name = entry.name
            if name in _HERMES_IGNORED_DIRS or name.endswith((".lock", ".db", ".db-shm", ".db-wal", ".sock", ".pid")):
                continue
            if entry.is_symlink() and not Path(os.path.realpath(entry)).is_relative_to(hroot):
                continue
            rel = ".hermes/" + entry.relative_to(hroot).as_posix()
            if entry.is_dir():
                items.append({
                    "name": name,
                    "path": rel,
                    "type": "dir",
                    "children": _walk_hermes(entry, depth + 1),
                })
            else:
                try:
                    st = entry.stat()
                    if st.st_size > 2 * 1024 * 1024:
                        continue
                    items.append({
                        "name": name,
                        "path": rel,
                        "type": "file",
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                        "is_sync_conflict": False,
                    })
                except OSError:
                    continue
        return items

    tree = _walk(root)
    hroot = _hermes_root()
    if hroot.exists():
        tree.append({
            "name": ".hermes",
            "path": ".hermes",
            "type": "dir",
            "children": _walk_hermes(hroot, 0),
        })
    return tree


def _build_calendar(root: Path) -> list[dict[str, Any]]:
    daily_dir = root / "01-Daily"
    if not daily_dir.exists():
        return []
    days: list[dict[str, Any]] = []
    for f in sorted(daily_dir.iterdir()):
        if not f.is_file() or f.name in _IGNORED_NAMES:
            continue
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", f.stem)
        days.append({
            "date": m.group(1) if m else f.stem,
            "name": f.name,
            "path": f.relative_to(root).as_posix(),
            "is_sync_conflict": ".sync-conflict-" in f.name,
        })
    return days


def _build_graph(root: Path) -> dict[str, Any]:
    md_files = [f for f in _iter_vault_files(root) if f.suffix.lower() == ".md"]
    nodes: list[dict[str, Any]] = []
    stem_to_id: dict[str, str] = {}
    raw_links: list[tuple[str, str]] = []

    for f in md_files:
        rel = f.relative_to(root).as_posix()
        stem_to_id[f.stem.lower()] = rel
        text = f.read_text(encoding="utf-8", errors="replace")
        tags = sorted(set(_TAG_RE.findall(text)))
        nodes.append({"id": rel, "title": f.stem, "tags": tags})
        for target in _WIKILINK_RE.findall(text):
            raw_links.append((rel, target.strip().lower()))

    links: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for src, target_stem in raw_links:
        tgt = stem_to_id.get(target_stem)
        if tgt and tgt != src and (src, tgt) not in seen:
            seen.add((src, tgt))
            links.append({"source": src, "target": tgt})

    return {"nodes": nodes, "links": links}


@router.get("")
def get_memory(mode: str = Query(default="tree")):
    root = _vault_root()
    m = (mode or "tree").strip().lower()
    if m == "tree":
        return {"mode": "tree", "items": _build_tree(root)}
    if m == "calendar":
        return {"mode": "calendar", "days": _build_calendar(root)}
    if m == "graph":
        return _build_graph(root)
    return _err(400, "bad_request", f"Mode tidak dikenal: {mode}")


@router.get("/file")
def get_memory_file(response: Response, path: str = Query(...)):
    try:
        resolved, norm_rel = _resolve_vault_path(path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))
    if not resolved.exists() or not resolved.is_file():
        return _err(404, "not_found", f"Catatan {norm_rel} tidak ditemukan")
    ext = resolved.suffix.lower()
    if ext in _BINARY_EXTS:
        raw = resolved.read_bytes()
        import hashlib
        etag = f'"{hashlib.sha256(raw).hexdigest()}"'
        response.headers["ETag"] = etag
        return {
            "path": norm_rel,
            "content": "",
            "is_binary": True,
            "is_image": ext in _IMAGE_EXTS,
            "size": len(raw),
        }
    content, etag = read_file_with_etag(resolved)
    response.headers["ETag"] = etag
    return {"path": norm_rel, "content": content, "is_binary": False, "is_image": False}


@router.get("/raw")
def get_memory_raw(path: str = Query(...), inline: int = Query(default=0)):
    try:
        resolved, norm_rel = _resolve_vault_path(path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))
    if not resolved.exists() or not resolved.is_file():
        return _err(404, "not_found", f"File {norm_rel} tidak ditemukan")
    disp = "inline" if inline else "attachment"
    return FileResponse(resolved, filename=resolved.name, content_disposition_type=disp)


def _extract_docx_paragraphs(path: Path) -> list[str]:
    import zipfile
    import xml.etree.ElementTree as ET
    paras: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return paras
        root = ET.fromstring(zf.read("word/document.xml"))
        for p_el in root.iter():
            if p_el.tag.endswith("}p"):
                texts = [t.text for t in p_el.iter() if t.tag.endswith("}t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paras.append(line)
                if len(paras) >= 300:
                    break
    return paras


def _extract_pptx_paragraphs(path: Path) -> list[str]:
    import zipfile
    import xml.etree.ElementTree as ET
    paras: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        slides = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"(\d+)", s).group(1)),
        )
        for idx, sname in enumerate(slides[:40], 1):
            root = ET.fromstring(zf.read(sname))
            texts = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
            if texts:
                paras.append(f"[Slide {idx}] " + " · ".join(texts))
    return paras


def _extract_xlsx_sheets(path: Path) -> list[dict[str, Any]]:
    import zipfile
    import xml.etree.ElementTree as ET
    sheets: list[dict[str, Any]] = []
    with zipfile.ZipFile(path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot:
                texts = [t.text or "" for t in si.iter() if t.tag.endswith("}t")]
                shared.append("".join(texts))
        sheet_names: list[str] = []
        if "xl/workbook.xml" in zf.namelist():
            wroot = ET.fromstring(zf.read("xl/workbook.xml"))
            for sh in wroot.iter():
                if sh.tag.endswith("}sheet") and sh.attrib.get("name"):
                    sheet_names.append(sh.attrib["name"])
        sheet_files = sorted(
            [n for n in zf.namelist() if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda s: int(re.search(r"(\d+)", s).group(1)),
        )
        for idx, sf in enumerate(sheet_files[:5]):
            sroot = ET.fromstring(zf.read(sf))
            rows: list[list[str]] = []
            for row_el in sroot.iter():
                if not row_el.tag.endswith("}row"):
                    continue
                row_vals: list[str] = []
                for c_el in row_el:
                    if not c_el.tag.endswith("}c"):
                        continue
                    ctype = c_el.attrib.get("t", "")
                    val = ""
                    if ctype == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t"))
                    else:
                        v_el = next((ch for ch in c_el if ch.tag.endswith("}v")), None)
                        if v_el is not None and v_el.text is not None:
                            if ctype == "s":
                                try:
                                    val = shared[int(v_el.text)]
                                except Exception:
                                    val = v_el.text
                            else:
                                val = v_el.text
                    row_vals.append(val)
                if any(v.strip() for v in row_vals):
                    rows.append(row_vals[:30])
                if len(rows) >= 100:
                    break
            sname = sheet_names[idx] if idx < len(sheet_names) else f"Sheet{idx + 1}"
            sheets.append({"name": sname, "rows": rows})
    return sheets


@router.get("/preview")
def get_memory_preview(path: str = Query(...)):
    try:
        resolved, norm_rel = _resolve_vault_path(path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))
    if not resolved.exists() or not resolved.is_file():
        return _err(404, "not_found", f"File {norm_rel} tidak ditemukan")
    ext = resolved.suffix.lower()
    try:
        if ext == ".csv":
            import csv
            with resolved.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                rows = [r[:30] for _, r in zip(range(100), csv.reader(fh))]
            return {"path": norm_rel, "type": "table", "sheets": [{"name": "CSV", "rows": rows}]}
        if ext == ".docx":
            return {"path": norm_rel, "type": "document", "paragraphs": _extract_docx_paragraphs(resolved)}
        if ext == ".xlsx":
            return {"path": norm_rel, "type": "table", "sheets": _extract_xlsx_sheets(resolved)}
        if ext == ".pptx":
            return {"path": norm_rel, "type": "document", "paragraphs": _extract_pptx_paragraphs(resolved)}
    except Exception as exc:
        return {"path": norm_rel, "type": "error", "error": str(exc)[:200]}
    return {"path": norm_rel, "type": "unsupported"}


@router.post("/folder", status_code=201)
def create_memory_folder(payload: dict[str, Any]):
    raw_path = str(payload.get("path") or "").strip().strip("/")
    if not raw_path:
        return _err(400, "bad_request", "Nama folder wajib diisi")
    try:
        resolved, norm_rel = _resolve_vault_path(raw_path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))
    if resolved.exists() and not resolved.is_dir():
        return _err(409, "conflict", f"Path {norm_rel} sudah ada sebagai file")
    resolved.mkdir(parents=True, exist_ok=True)
    return {"path": norm_rel, "created": True}


@router.post("/upload", status_code=201)
async def upload_memory_file(
    file: UploadFile = File(...),
    folder: str = Form(default="00-Inbox"),
):
    orig_name = Path(file.filename or "dokumen").name
    ext = Path(orig_name).suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXTS:
        return _err(400, "bad_request", f"Tipe file {ext or '(tanpa ekstensi)'} belum didukung")

    raw = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(raw) > _MAX_UPLOAD_BYTES:
        return _err(400, "bad_request", "Ukuran file maksimal 10 MiB")

    clean_folder = folder.strip().strip("/") or "00-Inbox"
    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(orig_name).stem).strip("._") or "dokumen"
    rel_candidate = f"{clean_folder}/{safe_stem}{ext}"
    try:
        resolved, norm_rel = _resolve_vault_path(rel_candidate)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))

    resolved.parent.mkdir(parents=True, exist_ok=True)
    if ext not in _BINARY_EXTS:
        safe_text = redact_text(raw.decode("utf-8", errors="replace"))
        write_file_atomic(resolved, safe_text, if_match=None)
    else:
        tmp = resolved.with_name(f".{resolved.name}.tmp.{os.getpid()}")
        tmp.write_bytes(raw)
        tmp.replace(resolved)

    return {
        "path": norm_rel,
        "size": len(raw),
        "is_image": ext in _IMAGE_EXTS,
        "is_binary": ext in _BINARY_EXTS,
    }


@router.put("/file")
def put_memory_file(
    payload: dict[str, Any],
    response: Response,
    path: str = Query(...),
    if_match: Optional[str] = Header(default=None),
):
    try:
        resolved, norm_rel = _resolve_vault_path(path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))

    if "content" not in payload or not isinstance(payload["content"], str):
        return _err(400, "bad_request", "Field 'content' (string) wajib diisi")

    safe_content = redact_text(payload["content"])
    new_etag = write_file_atomic(resolved, safe_content, if_match=if_match)
    response.headers["ETag"] = new_etag
    return {"path": norm_rel, "saved": True}


@router.delete("/file")
def delete_memory_file(
    path: str = Query(...),
    if_match: Optional[str] = Header(default=None),
):
    try:
        resolved, norm_rel = _resolve_vault_path(path)
    except InvalidVaultPathError as exc:
        return _err(400, "bad_request", str(exc))
    if not resolved.exists() or not resolved.is_file():
        return _err(404, "not_found", f"Catatan {norm_rel} tidak ditemukan")
    if not if_match:
        raise MissingIfMatchError("Header If-Match wajib dikirim")

    _, current_etag = read_file_with_etag(resolved)
    if normalize_etag(if_match) != normalize_etag(current_etag):
        raise ETagConflictError("ETag tidak cocok")

    _backup_existing_file(resolved)
    resolved.unlink()
    return {"path": norm_rel, "deleted": True}

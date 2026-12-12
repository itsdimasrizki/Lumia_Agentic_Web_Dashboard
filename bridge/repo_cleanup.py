"""Auto-archive context & cleanup idle cloned repos (>N days) to Obsidian 02-Projects/."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

WIB = timezone(timedelta(hours=7))
SKIP_TREE_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build"}


def _repos_dir() -> Path:
    return Path(os.environ.get("HERMES_REPOS_DIR") or (Path.home() / "agent-workspace" / "repos")).expanduser()


def _vault_projects_dir() -> Path:
    vault = Path(os.environ.get("OBSIDIAN_VAULT_PATH") or (Path.home() / "obsidian-vault")).expanduser()
    return vault / "02-Projects"


def _git_out(repo: Path, *args: str) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def _latest_mtime(repo: Path) -> float:
    latest = repo.stat().st_mtime
    for item in repo.iterdir():
        if item.name in {"node_modules", ".venv", "__pycache__"}:
            continue
        try:
            st = item.stat()
            if st.st_mtime > latest:
                latest = st.st_mtime
        except OSError:
            continue
    return latest


def _detect_stack(repo: Path) -> list[str]:
    stack: list[str] = []
    markers = [
        ("package.json", "Node.js / JS"),
        ("tsconfig.json", "TypeScript"),
        ("next.config.ts", "Next.js"),
        ("next.config.js", "Next.js"),
        ("requirements.txt", "Python"),
        ("pyproject.toml", "Python"),
        ("Dockerfile", "Docker"),
        ("Cargo.toml", "Rust"),
        ("go.mod", "Go"),
        ("CMakeLists.txt", "C/C++"),
    ]
    for fname, label in markers:
        if (repo / fname).exists() and label not in stack:
            stack.append(label)
    if not stack:
        exts = {p.suffix.lower() for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts}
        if ".cpp" in exts or ".h" in exts:
            stack.append("C++")
        if ".py" in exts:
            stack.append("Python")
        if ".ts" in exts or ".tsx" in exts:
            stack.append("TypeScript")
    return stack


def _read_description(repo: Path) -> str:
    desc_parts: list[str] = []
    pkg = repo / "package.json"
    if pkg.is_file():
        try:
            d = json.loads(pkg.read_text(encoding="utf-8", errors="replace")).get("description")
            if d:
                desc_parts.append(str(d).strip())
        except Exception:
            pass
    for name in ("README.md", "readme.md", "README.txt"):
        rp = repo / name
        if rp.is_file():
            lines = [
                ln.strip()
                for ln in rp.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip() and not ln.strip().startswith("![")
            ]
            if lines:
                desc_parts.append("\n".join(lines[:18]))
            break
    return "\n\n".join(desc_parts).strip() or "(Tidak ada README/deskripsi)"


def _tree_preview(repo: Path) -> list[str]:
    out: list[str] = []
    for entry in sorted(repo.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if entry.name in SKIP_TREE_DIRS or entry.name.startswith("."):
            continue
        if entry.is_dir():
            out.append(f"- `{entry.name}/`")
            sub_count = 0
            for sub in sorted(entry.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if sub.name in SKIP_TREE_DIRS or sub.name.startswith("."):
                    continue
                out.append(f"  - `{sub.name}{'/' if sub.is_dir() else ''}`")
                sub_count += 1
                if sub_count >= 12:
                    break
        else:
            out.append(f"- `{entry.name}`")
        if len(out) >= 40:
            break
    return out


def archive_and_cleanup(days: int = 3, dry_run: bool = False) -> list[dict[str, str]]:
    repos_root = _repos_dir()
    if not repos_root.exists():
        return []

    cutoff = time.time() - (days * 86400)
    projects_dir = _vault_projects_dir()
    now_str = datetime.now(WIB).strftime("%Y-%m-%d %H:%M WIB")
    results: list[dict[str, str]] = []

    for entry in sorted(repos_root.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        mtime = _latest_mtime(entry)
        if mtime >= cutoff:
            continue

        remote = _git_out(entry, "remote", "get-url", "origin") or "-"
        branch = _git_out(entry, "rev-parse", "--abbrev-ref", "HEAD") or "-"
        commits = _git_out(entry, "log", "-n", "5", "--oneline") or "-"
        last_touched = datetime.fromtimestamp(mtime, tz=WIB).strftime("%Y-%m-%d %H:%M WIB")
        stack = _detect_stack(entry)
        desc = _read_description(entry)
        tree = _tree_preview(entry)

        note_path = projects_dir / f"{entry.name}.md"
        md = [
            f"# Repo Archive: {entry.name}",
            "",
            f"- **Remote:** {remote}",
            f"- **Branch:** `{branch}`",
            f"- **Stack:** {', '.join(stack) if stack else '-'}",
            f"- **Terakhir disentuh:** {last_touched}",
            f"- **Diarsipkan & dibersihkan:** {now_str}",
            "",
            "## Ringkasan & Konteks",
            desc,
            "",
            "## 5 Commit Terakhir",
            "```text",
            commits,
            "```",
            "",
            "## Struktur Utama",
            *(tree or ["- (kosong)"]),
            "",
        ]
        if not dry_run:
            projects_dir.mkdir(parents=True, exist_ok=True)
            section = "\n".join(md)
            if note_path.exists():
                existing = note_path.read_text(encoding="utf-8", errors="replace").rstrip()
                note_path.write_text(existing + "\n\n---\n\n" + section, encoding="utf-8")
            else:
                note_path.write_text(section, encoding="utf-8")
            shutil.rmtree(entry)

        results.append({"repo": entry.name, "note": str(note_path), "last_touched": last_touched})

    return results


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Archive context and cleanup idle cloned repos")
    parser.add_argument("--days", type=int, default=3, help="Idle days before cleanup (default: 3)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without deleting")
    args = parser.parse_args(argv)
    cleaned = archive_and_cleanup(days=args.days, dry_run=args.dry_run)
    print(json.dumps({"cleaned": cleaned, "dry_run": args.dry_run}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

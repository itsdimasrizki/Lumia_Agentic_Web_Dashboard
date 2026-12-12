"""Atomic file store with ETag / If-Match concurrency control and automatic backups (D-01, T-032)."""

from __future__ import annotations

import hashlib
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.Lock] = {}


class FileStoreError(Exception):
    status_code: int = 500
    error_code: str = "internal"


class MissingIfMatchError(FileStoreError):
    status_code = 400
    error_code = "bad_request"


class ETagConflictError(FileStoreError):
    status_code = 409
    error_code = "conflict"


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _PATH_LOCKS_GUARD:
        if key not in _PATH_LOCKS:
            _PATH_LOCKS[key] = threading.Lock()
        return _PATH_LOCKS[key]


def normalize_etag(etag: str) -> str:
    val = (etag or "").strip()
    if val.startswith("W/"):
        val = val[2:].strip()
    return val.strip("\"\x27")


def compute_etag(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return f"\"{hashlib.sha256(raw).hexdigest()}\""


def read_file_with_etag(path: Path) -> tuple[str, str]:
    """Read UTF-8 file content and return (content, etag)."""
    if not path.exists():
        raise FileNotFoundError(str(path))
    raw = path.read_bytes()
    return raw.decode("utf-8"), compute_etag(raw)


def _backup_existing_file(path: Path, backup_root: Optional[Path] = None) -> Path:
    hist_dir = backup_root or (_hermes_home() / "backups" / "history")
    hist_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(hist_dir, 0o700)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    short_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    bak_name = f"{path.name}.{ts}-{os.getpid()}-{short_hash}.bak"
    bak_path = hist_dir / bak_name
    shutil.copy2(path, bak_path)
    os.chmod(bak_path, 0o600)
    return bak_path


def write_file_atomic(
    path: Path,
    content: str,
    *,
    if_match: Optional[str] = None,
    backup_root: Optional[Path] = None,
    file_mode: Optional[int] = None,
    _write_hook=None,
) -> str:
    """Atomically write *content* to *path*, enforcing If-Match ETag and backing up old content."""
    lock = _lock_for(path)
    with lock:
        if path.exists():
            if if_match is None or not str(if_match).strip():
                raise MissingIfMatchError("Header If-Match wajib dikirim")
            current_raw = path.read_bytes()
            current_etag = compute_etag(current_raw)
            if normalize_etag(if_match) != "*" and normalize_etag(if_match) != normalize_etag(current_etag):
                raise ETagConflictError("ETag tidak cocok")
            _backup_existing_file(path, backup_root=backup_root)

        path.parent.mkdir(parents=True, exist_ok=True)
        existing_mode = (path.stat().st_mode & 0o777) if path.exists() else None
        target_mode = file_mode if file_mode is not None else existing_mode

        data = content.encode("utf-8")
        tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
        try:
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, target_mode or 0o600)
            try:
                if _write_hook is not None:
                    _write_hook(fd, data, tmp_path)
                else:
                    os.write(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            if target_mode is not None:
                os.chmod(tmp_path, target_mode)
            os.replace(tmp_path, path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        return compute_etag(data)

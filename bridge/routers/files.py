"""File editor endpoints: /api/files/soul and /api/files/config (api-contract.md §2, T-036)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Header, Response
from fastapi.responses import JSONResponse

from core import actions as core_actions
from core.file_store import (
    ETagConflictError,
    MissingIfMatchError,
    normalize_etag,
    read_file_with_etag,
    write_file_atomic,
)
from redaction import redact_text

router = APIRouter(prefix="/api/files", tags=["files"])

_MANUAL_BEGIN = "<!-- HERMES:MANUAL:BEGIN -->"
_MANUAL_END = "<!-- HERMES:MANUAL:END -->"
_ROSTER_BEGIN = "<!-- HERMES:ROSTER:BEGIN -->"
_ROSTER_END = "<!-- HERMES:ROSTER:END -->"


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _soul_path() -> Path:
    return _hermes_home() / "SOUL.md"


def _config_path() -> Path:
    return _hermes_home() / "config.yaml"


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _parse_soul_blocks(content: str) -> tuple[int, int, str, str]:
    """Validate all 4 SOUL.md markers and return (m_begin, m_end, manual_text, roster_text)."""
    for marker in (_MANUAL_BEGIN, _MANUAL_END, _ROSTER_BEGIN, _ROSTER_END):
        if content.count(marker) != 1:
            raise ETagConflictError(f"Marker {marker} di SOUL.md hilang atau duplikat")
    mb = content.index(_MANUAL_BEGIN)
    me = content.index(_MANUAL_END)
    rb = content.index(_ROSTER_BEGIN)
    re_ = content.index(_ROSTER_END)
    if not (mb < me < rb < re_):
        raise ETagConflictError("Urutan marker MANUAL/ROSTER di SOUL.md rusak")
    manual_text = content[mb + len(_MANUAL_BEGIN) : me].strip("\r\n")
    roster_text = content[rb + len(_ROSTER_BEGIN) : re_].strip("\r\n")
    return mb, me, manual_text, roster_text


def _execute_config_change(rec: dict[str, Any]) -> dict[str, Any]:
    payload = rec.get("payload") or {}
    new_etag = write_file_atomic(
        _config_path(),
        payload["content"],
        if_match=payload["if_match"],
        file_mode=0o600,
    )
    return {"etag": new_etag}


core_actions.register_executor("config_change", _execute_config_change)


@router.get("/soul")
def get_soul(response: Response):
    content, etag = read_file_with_etag(_soul_path())
    _, _, manual_text, roster_text = _parse_soul_blocks(content)
    response.headers["ETag"] = etag
    return {"manual": manual_text, "roster": roster_text, "roster_readonly": True}


@router.put("/soul")
def put_soul(
    payload: dict[str, Any],
    response: Response,
    if_match: Optional[str] = Header(default=None),
):
    if not if_match:
        raise MissingIfMatchError("Header If-Match wajib dikirim")
    if "manual" not in payload or not isinstance(payload["manual"], str):
        return _err(400, "bad_request", "Field 'manual' (string) wajib diisi")

    new_manual = payload["manual"].strip("\r\n")
    # Prevent marker injection that could overwrite/corrupt ROSTER block
    for marker in (_MANUAL_BEGIN, _MANUAL_END, _ROSTER_BEGIN, _ROSTER_END):
        if marker in new_manual:
            return _err(400, "bad_request", f"Blok MANUAL tidak boleh mengandung marker {marker}")

    content, current_etag = read_file_with_etag(_soul_path())
    if normalize_etag(if_match) != normalize_etag(current_etag):
        raise ETagConflictError("ETag tidak cocok")

    mb, me, _, roster_text = _parse_soul_blocks(content)
    prefix = content[: mb + len(_MANUAL_BEGIN)]
    suffix = content[me:]
    updated = f"{prefix}\n{new_manual}\n{suffix}"
    new_etag = write_file_atomic(_soul_path(), updated, if_match=if_match, file_mode=0o600)
    response.headers["ETag"] = new_etag
    return {"manual": new_manual, "roster": roster_text, "roster_readonly": True}


@router.get("/config")
def get_config(response: Response):
    content, etag = read_file_with_etag(_config_path())
    response.headers["ETag"] = etag
    return {"content": redact_text(content), "masked": True}


@router.put("/config")
def put_config(
    payload: dict[str, Any],
    if_match: Optional[str] = Header(default=None),
):
    if not if_match:
        raise MissingIfMatchError("Header If-Match wajib dikirim")
    if "content" not in payload or not isinstance(payload["content"], str):
        return _err(400, "bad_request", "Field 'content' (string) wajib diisi")

    _, current_etag = read_file_with_etag(_config_path())
    if normalize_etag(if_match) != normalize_etag(current_etag):
        raise ETagConflictError("ETag tidak cocok")

    return core_actions.enqueue_pending_action(
        action_class="config_change",
        summary="Ubah ~/.hermes/config.yaml dari web",
        origin_surface="web",
        payload={"content": payload["content"], "if_match": if_match},
    )

"""Agent CRUD, avatar upload, and SOUL.md ROSTER generator (backend.md §4.1 & §6, T-034)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Header, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from core.file_store import (
    ETagConflictError,
    MissingIfMatchError,
    compute_etag,
    read_file_with_etag,
    write_file_atomic,
)

router = APIRouter(prefix="/api/agents", tags=["agents"])

_MANUAL_BEGIN = "<!-- HERMES:MANUAL:BEGIN -->"
_MANUAL_END = "<!-- HERMES:MANUAL:END -->"
_ROSTER_BEGIN = "<!-- HERMES:ROSTER:BEGIN -->"
_ROSTER_END = "<!-- HERMES:ROSTER:END -->"

_ALLOWED_AVATAR_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2 MiB


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _teams_path() -> Path:
    return _hermes_home() / "ui-teams.json"


def _soul_path() -> Path:
    return _hermes_home() / "SOUL.md"


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def render_roster_block(agents: list[dict[str, Any]]) -> str:
    """Render deterministic markdown roster block from ui-teams.json agents."""
    lines = [
        "*(DIGENERATE otomatis oleh bridge dari `ui-teams.json` — jangan edit tangan)*",
        "",
        "| ID | Nama | Handle | Model | Thinking | DM | Keywords |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for a in agents:
        kws = ", ".join(a.get("routing_keywords") or []) or "-"
        lines.append(
            f"| `{a.get("id", "")}` | {a.get("name", "")} | {a.get("handle", "")} "
            f"| `{a.get("model", "default")}` | {bool(a.get("thinking_mode", False))} "
            f"| {bool(a.get("dm_allowed", True))} | {kws} |"
        )
    return "\n".join(lines)


def regenerate_soul_roster(agents: list[dict[str, Any]]) -> str:
    """Replace ONLY content between HERMES:ROSTER:BEGIN and END, keeping MANUAL untouched.

    Raises ETagConflictError (HTTP 409) if any required marker is missing, duplicated, or malformed.
    """
    soul_path = _soul_path()
    if not soul_path.exists():
        raise ETagConflictError("SOUL.md tidak ditemukan; marker ROSTER tidak valid")

    content, etag = read_file_with_etag(soul_path)

    for marker in (_MANUAL_BEGIN, _MANUAL_END, _ROSTER_BEGIN, _ROSTER_END):
        if content.count(marker) != 1:
            raise ETagConflictError(f"Marker {marker} di SOUL.md hilang atau duplikat")

    m_begin = content.index(_MANUAL_BEGIN)
    m_end = content.index(_MANUAL_END)
    r_begin = content.index(_ROSTER_BEGIN)
    r_end = content.index(_ROSTER_END)

    if not (m_begin < m_end < r_begin < r_end):
        raise ETagConflictError("Urutan marker MANUAL/ROSTER di SOUL.md rusak")

    roster_body = render_roster_block(agents)
    prefix = content[: r_begin + len(_ROSTER_BEGIN)]
    suffix = content[r_end:]
    new_content = f"{prefix}\n{roster_body}\n{suffix}"
    return write_file_atomic(soul_path, new_content, if_match=etag)


def _validate_agent_payload(agent: dict[str, Any]) -> Optional[str]:
    if not str(agent.get("name") or "").strip():
        return "Field 'name' wajib diisi"
    invoked = agent.get("invoked_by")
    if invoked is not None:
        if not isinstance(invoked, list) or not set(invoked).issubset({"user", "lead", "scheduler"}):
            return "Field 'invoked_by' harus subset dari user, lead, scheduler"
    mcps = agent.get("allowed_mcps")
    if mcps is not None:
        if not isinstance(mcps, list):
            return "Field 'allowed_mcps' harus berupa list"
        for m in mcps:
            if not isinstance(m, dict) or m.get("mode") not in ("ro", "rw"):
                return "Setiap item allowed_mcps wajib punya mode 'ro' atau 'rw'"
    return None


def _load_teams() -> tuple[dict[str, Any], str]:
    path = _teams_path()
    if not path.exists():
        data = {"schema_version": 2, "agents": []}
        return data, compute_etag(json.dumps(data))
    raw, etag = read_file_with_etag(path)
    return json.loads(raw), etag


@router.get("")
def list_agents(response: Response):
    data, etag = _load_teams()
    response.headers["ETag"] = etag
    return data


@router.post("", status_code=201)
def create_agent(payload: dict[str, Any], response: Response):
    err = _validate_agent_payload(payload)
    if err:
        return _err(400, "bad_request", err)

    data, etag = _load_teams()
    agents: list[dict[str, Any]] = data.setdefault("agents", [])

    if payload.get("is_lead"):
        return _err(400, "bad_request", "Hanya boleh ada satu agent dengan is_lead: true")

    slug = re.sub(r"[^a-z0-9]+", "-", str(payload["name"]).lower()).strip("-") or "agent"
    agent_id = str(payload.get("id") or f"agent-{slug}-{len(agents) + 1:02d}")
    if any(a.get("id") == agent_id for a in agents):
        return _err(409, "conflict", f"Agent ID {agent_id} sudah ada")

    new_agent = {
        "id": agent_id,
        "is_lead": False,
        "name": payload["name"],
        "handle": payload.get("handle") or f"@{slug.title().replace('-', '')}",
        "role": payload.get("role") or "Custom Agent",
        "avatar_url": payload.get("avatar_url") or "/uploads/avatars/default.png",
        "badge_color": payload.get("badge_color") or "#64748B",
        "desk_slot": payload.get("desk_slot") or {"x": 1, "y": 1},
        "model": payload.get("model") or "default",
        "thinking_mode": bool(payload.get("thinking_mode", False)),
        "persona_prompt": payload.get("persona_prompt") or "",
        "allowed_tools": payload.get("allowed_tools") or [],
        "allowed_mcps": payload.get("allowed_mcps") or [],
        "default_skills": payload.get("default_skills") or [],
        "routing_keywords": payload.get("routing_keywords") or [],
        "invoked_by": payload.get("invoked_by") or ["lead", "user"],
        "dm_allowed": bool(payload.get("dm_allowed", True)),
        "memory_folder": payload.get("memory_folder") or f"06-Agents/{slug}",
        "requires_confirmation": payload.get("requires_confirmation") or [],
    }
    updated_agents = [*agents, new_agent]
    # Validate & update SOUL.md ROSTER first (raises 409 if markers broken without mutating ui-teams.json)
    regenerate_soul_roster(updated_agents)

    data["agents"] = updated_agents
    new_etag = write_file_atomic(
        _teams_path(),
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        if_match=etag if _teams_path().exists() else None,
        file_mode=0o600,
    )
    response.headers["ETag"] = new_etag
    return new_agent


@router.put("/{agent_id}")
def update_agent(
    agent_id: str,
    payload: dict[str, Any],
    response: Response,
    if_match: Optional[str] = Header(default=None),
):
    if not if_match:
        raise MissingIfMatchError("Header If-Match wajib dikirim")

    data, current_etag = _load_teams()
    agents: list[dict[str, Any]] = data.get("agents", [])
    idx = next((i for i, a in enumerate(agents) if a.get("id") == agent_id), None)
    if idx is None:
        return _err(404, "not_found", f"Agent {agent_id} tidak ditemukan")

    existing = dict(agents[idx])
    merged = {**existing, **payload, "id": agent_id}
    if existing.get("is_lead") and not merged.get("is_lead"):
        return _err(400, "bad_request", "Status is_lead pada Lead tidak boleh dicabut")
    if not existing.get("is_lead") and merged.get("is_lead"):
        return _err(400, "bad_request", "Hanya boleh ada satu agent dengan is_lead: true")

    err = _validate_agent_payload(merged)
    if err:
        return _err(400, "bad_request", err)

    # Check If-Match before touching SOUL.md
    from core.file_store import normalize_etag
    if normalize_etag(if_match) != normalize_etag(current_etag):
        raise ETagConflictError("ETag tidak cocok")

    updated_agents = list(agents)
    updated_agents[idx] = merged
    regenerate_soul_roster(updated_agents)

    data["agents"] = updated_agents
    new_etag = write_file_atomic(
        _teams_path(),
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        if_match=if_match,
        file_mode=0o600,
    )
    response.headers["ETag"] = new_etag
    return merged


@router.delete("/{agent_id}")
def delete_agent(
    agent_id: str,
    response: Response,
    if_match: Optional[str] = Header(default=None),
):
    if not if_match:
        raise MissingIfMatchError("Header If-Match wajib dikirim")

    data, current_etag = _load_teams()
    agents: list[dict[str, Any]] = data.get("agents", [])
    target = next((a for a in agents if a.get("id") == agent_id), None)
    if target is None:
        return _err(404, "not_found", f"Agent {agent_id} tidak ditemukan")
    if target.get("is_lead"):
        return _err(403, "forbidden", "Lead tidak bisa dihapus")

    from core.file_store import normalize_etag
    if normalize_etag(if_match) != normalize_etag(current_etag):
        raise ETagConflictError("ETag tidak cocok")

    updated_agents = [a for a in agents if a.get("id") != agent_id]
    regenerate_soul_roster(updated_agents)

    data["agents"] = updated_agents
    new_etag = write_file_atomic(
        _teams_path(),
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        if_match=if_match,
        file_mode=0o600,
    )
    response.headers["ETag"] = new_etag
    return {"deleted": agent_id}


@router.post("/{agent_id}/avatar")
async def upload_avatar(agent_id: str, file: UploadFile = File(...)):
    data, etag = _load_teams()
    agents: list[dict[str, Any]] = data.get("agents", [])
    idx = next((i for i, a in enumerate(agents) if a.get("id") == agent_id), None)
    if idx is None:
        return _err(404, "not_found", f"Agent {agent_id} tidak ditemukan")

    ext = Path(file.filename or "avatar.png").suffix.lower()
    if ext not in _ALLOWED_AVATAR_EXTS:
        return _err(400, "bad_request", "Format avatar harus png, jpg, jpeg, atau webp")

    raw = await file.read(_MAX_AVATAR_BYTES + 1)
    if len(raw) > _MAX_AVATAR_BYTES:
        return _err(400, "bad_request", "Ukuran avatar maksimal 2 MiB")

    avatar_dir = _hermes_home() / "uploads" / "avatars"
    avatar_dir.mkdir(parents=True, exist_ok=True)
    avatar_file = avatar_dir / f"{agent_id}{ext}"
    tmp = avatar_file.with_name(f".{avatar_file.name}.tmp.{os.getpid()}")
    tmp.write_bytes(raw)
    tmp.replace(avatar_file)

    avatar_url = f"/uploads/avatars/{agent_id}{ext}"
    agents[idx]["avatar_url"] = avatar_url
    write_file_atomic(
        _teams_path(),
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        if_match=etag,
        file_mode=0o600,
    )
    return {"agent_id": agent_id, "avatar_url": avatar_url}


@router.get("/{agent_id}/avatar")
def get_avatar(agent_id: str):
    avatar_dir = _hermes_home() / "uploads" / "avatars"
    if avatar_dir.exists():
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidate = avatar_dir / f"{agent_id}{ext}"
            if candidate.is_file():
                return FileResponse(candidate)
    return _err(404, "not_found", "Avatar tidak ditemukan")

"""Pending action orchestration for Bridge endpoints (D-03, api-contract.md §1, T-033)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from fastapi.responses import JSONResponse

import confirmation_gate as cg

_EXECUTORS: dict[str, Callable[[dict[str, Any]], Any]] = {}


def register_executor(action_class: str, fn: Callable[[dict[str, Any]], Any]) -> None:
    _EXECUTORS[action_class.strip().lower()] = fn


def _fmt_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def format_pending_action(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "pending_confirmation",
        "action_id": rec["action_id"],
        "kind": rec["kelas"],
        "summary": rec["ringkasan_tanpa_secret"],
        "surface": rec["permukaan_asal"],
        "created_at": rec.get("dibuat_pada", ""),
        "expires_at": _fmt_iso(float(rec["expires_at"])),
        "items": (rec.get("payload") or {}).get("items") or [],
    }


def enqueue_pending_action(
    *,
    action_class: str,
    summary: str,
    origin_surface: str = "web",
    payload: Optional[dict[str, Any]] = None,
    ttl_seconds: int = cg.DEFAULT_TTL_SECONDS,
) -> JSONResponse:
    rec = cg.create_pending_action(
        action_class=action_class,
        summary=summary,
        origin_surface=origin_surface,
        payload=payload,
        ttl_seconds=ttl_seconds,
    )
    return JSONResponse(status_code=202, content=format_pending_action(rec))


def list_pending_actions() -> list[dict[str, Any]]:
    cg.sweep_expired_actions()
    with cg._STORE_LOCK:
        store = cg._load_store_locked()
        items = [format_pending_action(rec) for rec in store.values() if rec.get("status") == "pending"]
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return items


def confirm_action(
    action_id: str,
    *,
    surface: str = "web",
    actor: str = "owner",
    selected_ids: Optional[list[str]] = None,
    edited_contents: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    rec = cg.get_pending_action(action_id)
    if rec is None:
        raise KeyError(action_id)
    if selected_ids is not None or edited_contents is not None:
        payload = rec.setdefault("payload", {})
        if selected_ids is not None:
            payload["selected_ids"] = selected_ids
        if edited_contents is not None:
            payload["edited_contents"] = edited_contents
    executor = _EXECUTORS.get(str(rec.get("kelas", "")).lower())
    return cg.resolve_pending_action(action_id, "approve", surface=surface, actor=actor, executor=executor)


def reject_action(action_id: str, *, surface: str = "web", actor: str = "owner") -> dict[str, Any]:
    return cg.resolve_pending_action(action_id, "reject", surface=surface, actor=actor)

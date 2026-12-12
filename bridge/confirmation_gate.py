"""Confirmation Gate for sensitive actions (D-03, D-04, U-14, backend.md §9, T-019)."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

try:
    from utils.redaction import redact_text, write_redacted_file
except ImportError:
    from redaction import redact_text, write_redacted_file

CONFIRM_REQUIRED_CLASSES = frozenset({
    "github_push",
    "github_merge",
    "github_delete_branch",
    "config_change",
    "key_change",
    "service_restart",
    "service_stop",
    "service_start",
})

# Explicitly excluded from confirmation per D-04
NO_CONFIRM_CLASSES = frozenset({
    "sanity_publish",
    "vault_write",
    "vault_delete",
})

DEFAULT_TTL_SECONDS = 600  # 10 minutes (U-14)
_STORE_LOCK = threading.Lock()


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _store_path() -> Path:
    return _hermes_home() / "state" / "pending_actions.json"


def _audit_log_path(now: Optional[datetime] = None) -> Path:
    dt = now or datetime.now(timezone.utc).astimezone()
    return _hermes_home() / "logs" / "audit" / f"confirmation-{dt.strftime('%Y-%m-%d')}.log"


def _iso_now(now: Optional[datetime] = None) -> str:
    dt = now or datetime.now(timezone.utc).astimezone()
    return dt.isoformat(timespec="seconds")


def requires_confirmation(action_class: str) -> bool:
    """Return True iff *action_class* requires explicit owner confirmation (D-03 vs D-04)."""
    cls = (action_class or "").strip().lower()
    if cls in NO_CONFIRM_CLASSES:
        return False
    return cls in CONFIRM_REQUIRED_CLASSES


def _write_audit(event: str, record: dict[str, Any], *, actor: str = "", surface: str = "", detail: str = "") -> Path:
    entry = {
        "ts": _iso_now(),
        "event": event,
        "action_id": record.get("action_id"),
        "kelas": record.get("kelas"),
        "permukaan_asal": record.get("permukaan_asal"),
        "surface": surface or record.get("permukaan_asal"),
        "actor": actor,
        "status": record.get("status"),
        "ringkasan_tanpa_secret": record.get("ringkasan_tanpa_secret", ""),
        "detail": detail,
    }
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    return write_redacted_file(_audit_log_path(), line, append=True)


def _load_store_locked() -> dict[str, dict[str, Any]]:
    path = _store_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_store_locked(store: dict[str, dict[str, Any]]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def sweep_expired_actions(*, now_ts: Optional[float] = None) -> list[dict[str, Any]]:
    """Mark any past-TTL pending actions as expired and write audit log entries."""
    now = time.time() if now_ts is None else now_ts
    expired: list[dict[str, Any]] = []
    with _STORE_LOCK:
        store = _load_store_locked()
        changed = False
        for rec in store.values():
            if rec.get("status") == "pending" and now >= float(rec.get("expires_at", 0)):
                rec["status"] = "expired"
                rec["resolved_at"] = _iso_now()
                changed = True
                expired.append(dict(rec))
                _write_audit("expired", rec, detail="TTL elapsed")
        if changed:
            _save_store_locked(store)
    return expired


def create_pending_action(
    *,
    action_class: str,
    summary: str,
    origin_surface: str,
    payload: Optional[dict[str, Any]] = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now_ts: Optional[float] = None,
) -> dict[str, Any]:
    """Create and persist a pending action requiring confirmation."""
    cls = (action_class or "").strip().lower()
    if not requires_confirmation(cls):
        raise ValueError(f"Action class {cls!r} does not require confirmation")
    surface = (origin_surface or "").strip().lower()
    if surface not in ("telegram", "web"):
        raise ValueError(f"Invalid origin_surface {origin_surface!r}; expected 'telegram' or 'web'")

    now = time.time() if now_ts is None else now_ts
    action_id = uuid.uuid4().hex[:12]
    safe_summary = redact_text(summary or "")
    record = {
        "action_id": action_id,
        "kelas": cls,
        "ringkasan_tanpa_secret": safe_summary,
        "permukaan_asal": surface,
        "dibuat_pada": _iso_now(),
        "created_ts": now,
        "expires_at": now + max(1, int(ttl_seconds)),
        "status": "pending",
        "payload": payload or {},
    }
    with _STORE_LOCK:
        store = _load_store_locked()
        store[action_id] = record
        _save_store_locked(store)
        _write_audit("created", record, surface=surface)
    return dict(record)


def get_pending_action(action_id: str, *, now_ts: Optional[float] = None) -> Optional[dict[str, Any]]:
    sweep_expired_actions(now_ts=now_ts)
    with _STORE_LOCK:
        rec = _load_store_locked().get(action_id)
        return dict(rec) if rec else None


def resolve_pending_action(
    action_id: str,
    decision: str,
    *,
    surface: str,
    actor: str = "owner",
    executor: Optional[Callable[[dict[str, Any]], Any]] = None,
    now_ts: Optional[float] = None,
) -> dict[str, Any]:
    """Approve or reject a pending action, enforcing origin-surface match and TTL."""
    dec = (decision or "").strip().lower()
    if dec not in ("approve", "reject"):
        raise ValueError(f"Invalid decision {decision!r}")
    surf = (surface or "").strip().lower()
    now = time.time() if now_ts is None else now_ts

    with _STORE_LOCK:
        store = _load_store_locked()
        rec = store.get(action_id)
        if rec is None:
            raise KeyError(f"Pending action {action_id!r} not found")

        if rec.get("status") == "pending" and now >= float(rec.get("expires_at", 0)):
            rec["status"] = "expired"
            rec["resolved_at"] = _iso_now()
            _save_store_locked(store)
            _write_audit("expired", rec, actor=actor, surface=surf, detail="Expired before resolution")
            return {"status": "expired", "executed": False, "action": dict(rec)}

        if rec.get("status") != "pending":
            return {"status": rec["status"], "executed": False, "action": dict(rec)}

        if surf != rec.get("permukaan_asal"):
            _write_audit(
                "cross_surface_rejected",
                rec,
                actor=actor,
                surface=surf,
                detail=f"Origin surface mismatch: expected {rec.get('permukaan_asal')}, got {surf}",
            )
            raise PermissionError(
                f"Confirmation from surface {surf!r} rejected; origin surface is {rec.get('permukaan_asal')!r}"
            )

        if dec == "reject":
            rec["status"] = "rejected"
            rec["resolved_at"] = _iso_now()
            _save_store_locked(store)
            _write_audit("rejected", rec, actor=actor, surface=surf)
            return {"status": "rejected", "executed": False, "action": dict(rec)}

        rec["status"] = "approved"
        rec["resolved_at"] = _iso_now()
        _save_store_locked(store)
        _write_audit("approved", rec, actor=actor, surface=surf)

    exec_result = executor(dict(rec)) if executor is not None else None
    return {"status": "approved", "executed": True, "result": exec_result, "action": dict(rec)}


def build_telegram_inline_buttons(action_id: str) -> list[list[dict[str, str]]]:
    """Return inline button specs for Telegram confirmation messages."""
    return [[
        {"text": "✅ Setuju", "callback_data": f"cg:approve:{action_id}"},
        {"text": "❌ Tolak", "callback_data": f"cg:reject:{action_id}"},
    ]]

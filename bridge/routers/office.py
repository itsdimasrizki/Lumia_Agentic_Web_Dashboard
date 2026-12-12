"""Virtual Office SSE stream: GET /api/office/stream (api-contract.md §3.1, U-11, T-038)."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from redaction import redact_text

router = APIRouter(prefix="/api/office", tags=["office"])

WIB = timezone(timedelta(hours=7))


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _load_agent_ids() -> list[str]:
    p = _hermes_home() / "ui-teams.json"
    if not p.exists():
        return ["agent-lead-01"]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return [a["id"] for a in data.get("agents", []) if a.get("id")]
    except Exception:
        return ["agent-lead-01"]


def _active_agent_map() -> dict[str, str]:
    """Return {agent_id: bubble_text} for agents currently executing an LLM/tool call (U-11)."""
    active: dict[str, str] = {}
    state_file = _hermes_home() / "state" / "active_agents.json"
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    active[str(k)] = redact_text(str(v or ""))
        except Exception:
            pass
    db_path = _hermes_home() / "state.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path), timeout=1.0)
            rows = conn.execute(
                "SELECT id, last_activity_description FROM sessions WHERE ended_at IS NULL LIMIT 5"
            ).fetchall()
            conn.close()
            if rows and "agent-lead-01" not in active:
                active["agent-lead-01"] = redact_text(str(rows[0][1] or "Memproses..."))
        except Exception:
            pass
    return active


def _service_states() -> dict[str, str]:
    def _is_ok(unit: str, user: bool) -> str:
        cmd = ["systemctl"] + (["--user"] if user else []) + ["is-active", unit]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
            return "ok" if p.returncode == 0 and p.stdout.strip() == "active" else "down"
        except Exception:
            return "down"

    return {
        "hermes-gateway": _is_ok("hermes-gateway.service", True),
        "hermes-bridge": "ok",
        "9router": _is_ok("9router.service", True),
        "moodle-bot": _is_ok("moodle-bot.service", False),
        "syncthing": _is_ok("syncthing@wortellemez.service", False),
        "tailscaled": _is_ok("tailscaled.service", False),
    }


def _today_log_path() -> Path:
    day = datetime.now(WIB).strftime("%Y-%m-%d")
    return _hermes_home() / "logs" / "sessions" / f"{day}.log"


def _parse_log_line(raw: str) -> tuple[str, str]:
    raw = raw.strip()
    agent_id = "agent-lead-01"
    line_text = raw
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            agent_id = str(obj.get("agent_id") or agent_id)
            prompt = str(obj.get("prompt") or "")
            resp = str(obj.get("response") or "")
            line_text = f"[{obj.get('ts', '')}] {prompt} -> {resp}".strip()
    except Exception:
        pass
    return agent_id, redact_text(line_text)


async def _office_event_stream(once: bool = False) -> AsyncIterator[str]:
    agent_ids = _load_agent_ids()
    active_map = _active_agent_map()
    for aid in agent_ids:
        if aid in active_map:
            yield _sse("status", {"agent_id": aid, "state": "working", "bubble_text": active_map[aid]})
        else:
            yield _sse("status", {"agent_id": aid, "state": "resting"})

    for svc_name, svc_state in _service_states().items():
        yield _sse("service", {"name": svc_name, "state": svc_state})

    log_path = _today_log_path()
    offset = 0
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for raw in lines[-20:]:
            if raw.strip():
                aid, safe_line = _parse_log_line(raw)
                yield _sse("log", {"agent_id": aid, "line": safe_line})
        offset = log_path.stat().st_size

    if once:
        return

    prev_services = _service_states()
    prev_active = active_map
    while True:
        await asyncio.sleep(2.0)

        cur_active = _active_agent_map()
        if cur_active != prev_active:
            for aid in _load_agent_ids():
                was = aid in prev_active
                now_w = aid in cur_active
                if was != now_w or (now_w and cur_active[aid] != prev_active.get(aid)):
                    if now_w:
                        yield _sse("status", {"agent_id": aid, "state": "working", "bubble_text": cur_active[aid]})
                    else:
                        yield _sse("status", {"agent_id": aid, "state": "resting"})
            prev_active = cur_active

        cur_services = _service_states()
        for name, state in cur_services.items():
            if prev_services.get(name) != state:
                yield _sse("service", {"name": name, "state": state})
        prev_services = cur_services

        cur_log = _today_log_path()
        if cur_log != log_path:
            log_path = cur_log
            offset = 0
        if log_path.exists():
            size = log_path.stat().st_size
            if size < offset:
                offset = 0
            if size > offset:
                with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(offset)
                    chunk = fh.read()
                    offset = fh.tell()
                for raw in chunk.splitlines():
                    if raw.strip():
                        aid, safe_line = _parse_log_line(raw)
                        yield _sse("log", {"agent_id": aid, "line": safe_line})


@router.get("/stream")
async def office_stream(once: bool = Query(default=False)):
    return StreamingResponse(_office_event_stream(once=once), media_type="text/event-stream")

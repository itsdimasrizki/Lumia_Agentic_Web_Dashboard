"""Chat, sessions, and SSE streaming router (api-contract.md §3.2, T-003 O-01, T-037)."""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import httpx
import mimetypes
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse, StreamingResponse

from core import actions as core_actions
from gateway_approval import (
    remember_gateway_approval,
    resolve_gateway_approval as resolve_gateway_run_approval,
)
from redaction import redact_text

router = APIRouter(tags=["chat"])

_SESSIONS_LOCK = threading.Lock()
_GATEWAY_URL = os.environ.get("HERMES_GATEWAY_API_URL", "http://127.0.0.1:8642")

# Optional override for tests
_STREAM_BACKEND: Optional[Callable[..., AsyncIterator[dict[str, Any]]]] = None


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _sessions_path() -> Path:
    return _hermes_home() / "state" / "web_sessions.json"


def _teams_path() -> Path:
    return _hermes_home() / "ui-teams.json"


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _load_env_key(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    env_file = _hermes_home() / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip("\"\x27")
    return ""


def _load_agents() -> list[dict[str, Any]]:
    path = _teams_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("agents", []) if isinstance(data, dict) else []
    except Exception:
        return []


def _resolve_agent_model(agent: dict[str, Any]) -> str:
    """Resolve an agent's configured model, expanding 'default' and 'escalation' aliases."""
    raw = str(agent.get("model") or "").strip()
    if not raw or raw == "default":
        return _load_env_key("HERMES_MODEL_DEFAULT")
    if raw == "escalation":
        return _load_env_key("HERMES_MODEL_ESCALATION") or _load_env_key("HERMES_MODEL_DEFAULT")
    return raw


def _find_agent_by_handle(handle_or_id: str, agents: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    needle = handle_or_id.strip().lstrip("@").lower()
    if not needle:
        return None
    for a in agents:
        h = str(a.get("handle") or "").strip().lstrip("@").lower()
        aid = str(a.get("id") or "").strip().lower()
        name = str(a.get("name") or "").strip().lower()
        if needle in (h, aid, name):
            return a
    return None


def _build_lead_roster_prompt(agents: list[dict[str, Any]], base_persona: str) -> str:
    roster_lines = []
    for a in agents:
        if a.get("is_lead"):
            continue
        kws = ", ".join(a.get("routing_keywords") or []) or "-"
        roster_lines.append(f"- {a.get('handle')} ({a.get('role')}): keywords [{kws}]")
    roster_text = "\n".join(roster_lines)
    return (
        f"{base_persona}\n\n"
        "[ATURAN DELEGASI TIM]\n"
        "Daftar agent spesialis:\n"
        f"{roster_text}\n\n"
        "Jika permintaan user cocok dengan 1 domain spesialis di atas, balas HANYA 1 baris dengan format:\n"
        "DELEGATE: @Handle | <ringkasan instruksi singkat untuk agent tersebut>\n"
        "Jika sapaan, pertanyaan umum, atau tidak perlu spesialis, jawab langsung dengan ringkas. "
        "Jangan gunakan tool delegate_task internal."
    ).strip()


def _route_group_prompt(prompt: str, agents: list[dict[str, Any]]) -> tuple[str, str]:
    """Return (from_agent_id, to_agent_id) using explicit @mention or ui-teams.json routing_keywords."""
    lead = next((a for a in agents if a.get("is_lead")), None)
    lead_id = lead["id"] if lead else "agent-lead-01"

    # 1. Explicit @Handle mention in prompt
    for m in re.finditer(r"@([A-Za-z0-9_-]+)", prompt):
        mentioned = _find_agent_by_handle(m.group(1), agents)
        if mentioned and not mentioned.get("is_lead"):
            return lead_id, mentioned["id"]

    # 2. Layer-2 keyword scoring across non-lead agents invokable by user
    scored: list[tuple[int, dict[str, Any]]] = []
    for a in agents:
        if a.get("is_lead") or "user" not in (a.get("invoked_by") or []):
            continue
        hits = 0
        for kw in a.get("routing_keywords") or []:
            kw_clean = (kw or "").strip()
            if kw_clean and re.search(rf"(?<!\w){re.escape(kw_clean)}(?!\w)", prompt, re.IGNORECASE):
                hits += 1
        if hits > 0:
            scored.append((hits, a))

    if len(scored) == 1:
        return lead_id, scored[0][1]["id"]
    if len(scored) > 1:
        scored.sort(key=lambda item: item[0], reverse=True)
        if scored[0][0] > scored[1][0]:
            return lead_id, scored[0][1]["id"]
    # Tie or 0 keyword matches: let @Lead orchestrate/decide delegation
    return lead_id, lead_id


def _load_sessions_locked() -> dict[str, dict[str, Any]]:
    path = _sessions_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_sessions_locked(store: dict[str, dict[str, Any]]) -> None:
    path = _sessions_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _append_session_message(session_id: str, role: str, content: str, agent_id: str = "") -> None:
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        sess = store.setdefault(
            session_id,
            {"session_id": session_id, "title": "Chat", "kind": "group", "created_at": _iso_now(), "messages": []},
        )
        sess.setdefault("messages", []).append({
            "ts": _iso_now(),
            "role": role,
            "agent_id": agent_id,
            "content": redact_text(content),
        })
        _save_sessions_locked(store)


def _session_transcript(session_id: str, *, limit: int = 12, max_chars: int = 4000) -> str:
    """Compact transcript used to bootstrap a new shared gateway session.

    A web session now maps to one gateway session (no per-agent suffix), so all
    agents share the same history. Existing web sessions may predate that
    switch; when the gateway session is first created, seed it from the
    transcript already stored by the bridge.
    """
    with _SESSIONS_LOCK:
        messages = list(_load_sessions_locked().get(session_id, {}).get("messages", []))
    if messages and messages[-1].get("role") == "user":
        messages = messages[:-1]  # current turn, already in the gateway payload

    lines: list[str] = []
    for m in messages[-limit:]:
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        who = "User" if m.get("role") == "user" else f"@{m.get('agent_id') or 'agent'}"
        lines.append(f"{who}: {content[:500]}")
    if not lines:
        return ""
    transcript = "\n".join(lines)
    if len(transcript) > max_chars:
        transcript = transcript[-max_chars:]
    return (
        "[KONTEKS SESI WEB]\n"
        "Transkrip singkat percakapan sebelumnya di sesi yang sama. Gunakan untuk memahami rujukan user; "
        "jangan mengulanginya.\n"
        f"{transcript}\n[/KONTEKS SESI WEB]"
    )


def _update_session_run(session_id: str, patch: dict[str, Any]) -> None:
    """Persist the latest run state on the web session so the UI can poll it.

    The chat SSE is tied to one HTTP request; when it drops the frontend loses
    the local streaming indicator. The session record keeps the last status so
    the UI can still show running/completed/failed after a refresh.
    """
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        sess = store.setdefault(
            session_id,
            {"session_id": session_id, "title": "Chat", "kind": "group", "created_at": _iso_now(), "messages": []},
        )
        run = sess.setdefault("run", {})
        run.update(patch)
        run["updated_at"] = _iso_now()
        _save_sessions_locked(store)


def _track_run_event(session_id: str, ev_name: str, ev_data: dict[str, Any]) -> None:
    if ev_name == "status":
        text = str(ev_data.get("status") or "").strip()
        if text:
            _update_session_run(session_id, {"last_status": text})
    elif ev_name == "done":
        _update_session_run(
            session_id,
            {"status": "completed", "finished_at": _iso_now(), "last_status": "Selesai"},
        )
    elif ev_name == "error":
        _update_session_run(
            session_id,
            {
                "status": "failed",
                "finished_at": _iso_now(),
                "last_status": "Gagal",
                "error": str(ev_data.get("message") or "Gateway error")[:300],
            },
        )


def _parse_delegate_directive(text: str) -> Optional[tuple[str, str]]:
    """Return (handle, task) for a ``DELEGATE: @Handle | task`` line, else None."""
    for line in (text or "").splitlines():
        m = re.match(r"^\s*DELEGATE:\s*@?([A-Za-z0-9_-]+)\s*(?:\|\s*(.*))?$", line, re.IGNORECASE)
        if m:
            return m.group(1), (m.group(2) or "").strip()
    return None


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _gateway_stream(
    *,
    session_id: str,
    message: str,
    target_agent: dict[str, Any],
    mode: Optional[str],
    session_context: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """Stream response from hermes-gateway APIServerAdapter (127.0.0.1:8642) via HTTP+SSE."""
    api_key = _load_env_key("API_SERVER_KEY")
    if not api_key:
        yield {
            "event": "error",
            "data": {"code": "gateway_down", "message": "API_SERVER_KEY belum dikonfigurasi untuk gateway"},
        }
        yield {"event": "done", "data": {"usage": {"input_tokens": 0, "output_tokens": 0}}}
        return

    agent_id = str(target_agent.get("id") or "agent-lead-01")
    # One gateway session per web session: every agent sees the same thread.
    gw_session_id = session_id
    resolved_model = _resolve_agent_model(target_agent)
    persona = target_agent.get("persona_prompt")
    mem_folder = str(target_agent.get("memory_folder") or "").strip()
    if isinstance(persona, str) and persona.strip():
        system_msg = persona.strip()
        if mem_folder:
            system_msg += f"\n\n[MEMORI TIM] Folder konteks khusus kamu: ~/obsidian-vault/{mem_folder}/. Prioritaskan baca/tulis catatan di folder ini."
        if not target_agent.get("is_lead"):
            system_msg += "\n\n[BATAS EKSEKUSI] Jawab langsung dan efisien. Hindari spawning subagent berantai."
    else:
        system_msg = f"[MEMORI TIM] Folder konteks khusus kamu: ~/obsidian-vault/{mem_folder}/." if mem_folder else ""

    default_skills = [str(s).strip() for s in (target_agent.get("default_skills") or []) if str(s).strip()]
    if default_skills:
        skill_notes: list[str] = []
        skills_root = _hermes_home() / "skills"
        for slug in default_skills:
            if (skills_root / slug / "SKILL.md").exists():
                skill_notes.append(slug)
        if skill_notes:
            add_note = (
                f"\n\n[DEFAULT SKILLS] Selalu terapkan skill berikut secara default pada setiap respons/tugas: "
                f"{', '.join(skill_notes)}."
            )
            system_msg = (system_msg + add_note).strip()

    headers = {"Authorization": f"Bearer {api_key}", "Accept": "text/event-stream"}
    payload: dict[str, Any] = {"message": message, "mode": mode or "fast"}
    if resolved_model:
        payload["model"] = resolved_model
    if system_msg:
        payload["system_message"] = system_msg
    url = f"{_GATEWAY_URL}/api/sessions/{gw_session_id}/chat/stream"
    in_tok = 0
    out_tok = 0
    saw_delta = False
    current_event = ""

    yield {
        "event": "status",
        "data": {
            "agent_id": target_agent.get("id", "agent-lead-01"),
            "status": "Menghubungkan ke agen...",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            # One shared session per web session; 201 means new, 409 means it
            # already has history. Leave model/system prompt per-request so
            # different agents can share the same thread.
            create_resp = await client.post(
                f"{_GATEWAY_URL}/api/sessions",
                json={"id": gw_session_id},
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if create_resp.status_code == 201 and session_context:
                base = str(payload.get("system_message") or "")
                payload["system_message"] = (base + "\n\n" + session_context).strip()

            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    yield {"event": "error", "data": {"code": "gateway_down", "message": redact_text(body[:300])}}
                    yield {"event": "done", "data": {"usage": {"input_tokens": 0, "output_tokens": 0}}}
                    return

                async for line in resp.aiter_lines():
                    if not line:
                        current_event = ""
                        continue
                    if line.startswith("event:"):
                        current_event = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw_data = line[5:].strip()
                    if not raw_data or raw_data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(raw_data)
                    except Exception:
                        chunk = {"text": raw_data}

                    if current_event in {"error", "run.failed"} or isinstance(chunk.get("error"), dict):
                        err_obj = chunk.get("error") if isinstance(chunk.get("error"), dict) else chunk
                        err_msg = err_obj.get("message") or chunk.get("message") or str(chunk)
                        yield {"event": "error", "data": {"code": "gateway_down", "message": redact_text(str(err_msg)[:300])}}
                        continue

                    if chunk.get("pending_action"):
                        pa = chunk["pending_action"]
                        yield {"event": "pending_action", "data": pa}
                    if current_event == "approval.request":
                        run_id = str(chunk.get("run_id") or chunk.get("id") or "")
                        if run_id:
                            request_id = str(chunk.get("request_id") or "").strip()
                            remember_gateway_approval(run_id, request_id)
                            description = str(chunk.get("description") or "").strip()
                            command = str(chunk.get("command") or chunk.get("summary") or chunk.get("reason") or "").strip()
                            preview = str(chunk.get("preview") or "").strip()
                            summary = description or command or "Perlu persetujuan eksekusi"
                            detail_parts = [part for part in (description, command) if part]
                            if preview:
                                detail_parts.append(f"Preview:\n{preview}")
                            details = "\n\n".join(detail_parts)
                            payload = {
                                key: chunk.get(key)
                                for key in (
                                    "command", "description", "preview",
                                    "pattern_key", "pattern_keys", "choices", "request_id",
                                )
                                if chunk.get(key) is not None
                            }
                            yield {
                                "event": "pending_action",
                                "data": {
                                    "action_id": f"gw__{run_id}",
                                    "kind": "gateway_approval",
                                    "summary": redact_text(summary)[:300],
                                    "details": redact_text(details or summary)[:12000],
                                    "expires_at": "",
                                    "request_id": request_id,
                                    "payload": payload,
                                },
                            }
                            continue
                    tool_name = chunk.get("tool") or chunk.get("tool_name") or chunk.get("name") or ""
                    status_text = chunk.get("status") or chunk.get("phase") or chunk.get("message") or ""
                    if isinstance(status_text, dict):
                        status_text = ""
                    if not (chunk.get("text_delta") or chunk.get("delta") or chunk.get("text")):
                        if tool_name:
                            yield {
                                "event": "status",
                                "data": {
                                    "agent_id": target_agent.get("id", "agent-lead-01"),
                                    "status": f"Menjalankan {redact_text(str(tool_name))}...",
                                },
                            }
                        elif current_event and current_event not in {
                            "done", "message", "assistant.completed", "error", "run.failed",
                            "message.started", "run.started", "run.completed",
                        }:
                            label = redact_text(str(status_text or current_event))[:100]
                            yield {
                                "event": "status",
                                "data": {
                                    "agent_id": target_agent.get("id", "agent-lead-01"),
                                    "status": label,
                                },
                            }
                    delta = chunk.get("text_delta") or chunk.get("delta") or chunk.get("text") or ""
                    if not delta and current_event == "assistant.completed" and not saw_delta:
                        delta = chunk.get("content") or ""
                    if delta:
                        saw_delta = True
                        yield {
                            "event": "message",
                            "data": {
                                "agent_id": target_agent.get("id", "agent-lead-01"),
                                "avatar_url": target_agent.get("avatar_url", ""),
                                "text_delta": redact_text(str(delta)),
                            },
                        }
                    if isinstance(chunk.get("usage"), dict):
                        u = chunk["usage"]
                        in_tok = int(u.get("input_tokens") or u.get("prompt_tokens") or in_tok)
                        out_tok = int(u.get("output_tokens") or u.get("completion_tokens") or out_tok)
    except httpx.HTTPError as exc:
        yield {"event": "error", "data": {"code": "gateway_down", "message": redact_text(str(exc))}}

    yield {"event": "done", "data": {"usage": {"input_tokens": in_tok, "output_tokens": out_tok}}}


@router.get("/api/sessions")
def list_sessions():
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        items = [
            {k: v for k, v in s.items() if k != "messages"}
            for s in store.values()
        ]
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"sessions": items}


@router.post("/api/sessions", status_code=201)
def create_session(payload: Optional[dict[str, Any]] = None):
    body = payload or {}
    sid = f"ses_{uuid.uuid4().hex[:12]}"
    record = {
        "session_id": sid,
        "title": str(body.get("title") or "New Chat"),
        "kind": str(body.get("kind") or "group"),
        "agent_id": body.get("agent_id"),
        "created_at": _iso_now(),
        "messages": [],
    }
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        store[sid] = record
        _save_sessions_locked(store)
    return {k: v for k, v in record.items() if k != "messages"}


@router.get("/api/sessions/{session_id}")
def get_session(session_id: str):
    with _SESSIONS_LOCK:
        sess = _load_sessions_locked().get(session_id)
        if not sess:
            return _err(404, "not_found", f"Session {session_id} tidak ditemukan")
        return dict(sess)


@router.patch("/api/sessions/{session_id}")
def rename_session(session_id: str, payload: dict[str, Any]):
    title = str((payload or {}).get("title") or "").strip()
    if not title:
        return _err(400, "bad_request", "Field 'title' wajib diisi")
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        sess = store.get(session_id)
        if not sess:
            return _err(404, "not_found", f"Session {session_id} tidak ditemukan")
        sess["title"] = title[:80]
        _save_sessions_locked(store)
        return {k: v for k, v in sess.items() if k != "messages"}


@router.delete("/api/sessions/{session_id}")
def delete_session(session_id: str):
    with _SESSIONS_LOCK:
        store = _load_sessions_locked()
        if session_id not in store:
            return _err(404, "not_found", f"Session {session_id} tidak ditemukan")
        del store[session_id]
        _save_sessions_locked(store)
        return {"session_id": session_id, "deleted": True}


async def _stream_chat(
    *,
    session_id: str,
    message: str,
    target_agent: dict[str, Any],
    mode: Optional[str],
    delegation: Optional[tuple[str, str]] = None,
    agents: Optional[list[dict[str, Any]]] = None,
) -> AsyncIterator[str]:
    _append_session_message(session_id, "user", message)
    run_agent_id = str(target_agent.get("id") or "")
    run_agent_handle = str(target_agent.get("handle") or target_agent.get("name") or run_agent_id)
    _update_session_run(
        session_id,
        {
            "status": "running",
            "agent_id": run_agent_id,
            "agent_handle": run_agent_handle,
            "started_at": _iso_now(),
            "finished_at": None,
            "error": None,
            "last_status": "Menghubungkan ke agen...",
        },
    )
    session_context = _session_transcript(session_id)
    if delegation and delegation[0] != delegation[1]:
        yield _sse("delegation", {"from_agent_id": delegation[0], "to_agent_id": delegation[1]})

    streamer = _STREAM_BACKEND or _gateway_stream
    collected_text: list[str] = []

    # If Lead is evaluating an unrouted group prompt, allow Lead to emit `DELEGATE: @Handle | task`
    can_lead_delegate = (
        delegation is not None
        and delegation[0] == delegation[1]
        and bool(target_agent.get("is_lead"))
        and bool(agents)
    )
    effective_target = dict(target_agent)
    if can_lead_delegate and agents:
        effective_target["persona_prompt"] = _build_lead_roster_prompt(
            agents, str(target_agent.get("persona_prompt") or "")
        )

    lead_buf: list[str] = []
    decided_not_delegate = not can_lead_delegate
    delegated_spec: Optional[dict[str, Any]] = None
    delegated_task: str = message

    async for ev in streamer(session_id=session_id, message=message, target_agent=effective_target, mode=mode, session_context=session_context):
        ev_name = ev["event"]
        ev_data = ev["data"]
        if ev_name == "message":
            ev_data["text_delta"] = redact_text(str(ev_data.get("text_delta", "")))
            if not decided_not_delegate:
                lead_buf.append(ev_data["text_delta"])
                joined = "".join(lead_buf)
                stripped = joined.lstrip()
                # Wait until newline or enough chars to tell if it's a DELEGATE directive
                if "\n" in stripped or len(stripped) >= 80 or (len(stripped) >= 9 and not "DELEGATE:".startswith(stripped[:9].upper()) and not stripped.upper().startswith("DELEGATE:")):
                    m = re.match(r"^DELEGATE:\s*@?([A-Za-z0-9_-]+)\s*(?:\|\s*(.*))?$", stripped.splitlines()[0], re.IGNORECASE)
                    if m and agents:
                        spec = _find_agent_by_handle(m.group(1), agents)
                        if spec and not spec.get("is_lead"):
                            delegated_spec = spec
                            delegated_task = (m.group(2) or "").strip() or message
                            break
                    decided_not_delegate = True
                    flush_data = {**ev_data, "text_delta": joined}
                    collected_text.append(joined)
                    yield _sse("message", flush_data)
                continue
            collected_text.append(ev_data["text_delta"])
        elif ev_name == "done" and not decided_not_delegate:
            joined = "".join(lead_buf)
            stripped = joined.lstrip()
            m = re.match(r"^DELEGATE:\s*@?([A-Za-z0-9_-]+)\s*(?:\|\s*(.*))?$", stripped.splitlines()[0] if stripped else "", re.IGNORECASE)
            if m and agents:
                spec = _find_agent_by_handle(m.group(1), agents)
                if spec and not spec.get("is_lead"):
                    delegated_spec = spec
                    delegated_task = (m.group(2) or "").strip() or message
                    continue
            if joined:
                collected_text.append(joined)
                yield _sse(
                    "message",
                    {
                        "agent_id": target_agent.get("id", "agent-lead-01"),
                        "avatar_url": target_agent.get("avatar_url", ""),
                        "text_delta": joined,
                    },
                )
        elif ev_name == "pending_action":
            # Ensure pending action is registered in confirmation gate for web origin
            if not ev_data.get("action_id"):
                pa_resp = core_actions.enqueue_pending_action(
                    action_class=ev_data.get("kind", "config_change"),
                    summary=ev_data.get("summary", "Aksi butuh konfirmasi"),
                    origin_surface="web",
                    payload=ev_data.get("payload") or {},
                )
                pa_body = json.loads(pa_resp.body.decode("utf-8"))
                ev_data = {
                    "action_id": pa_body["action_id"],
                    "kind": pa_body["kind"],
                    "summary": pa_body["summary"],
                    "expires_at": pa_body["expires_at"],
                }
        _track_run_event(session_id, ev_name, ev_data)
        if delegated_spec is None:
            yield _sse(ev_name, ev_data)

    if delegated_spec is not None:
        _update_session_run(
            session_id,
            {
                "status": "running",
                "agent_id": delegated_spec.get("id", ""),
                "agent_handle": delegated_spec.get("handle") or delegated_spec.get("name") or delegated_spec.get("id", ""),
                "last_status": f"Delegasi ke {delegated_spec.get('handle') or delegated_spec.get('id')}...",
            },
        )
        yield _sse("delegation", {"from_agent_id": target_agent.get("id", "agent-lead-01"), "to_agent_id": delegated_spec["id"]})
        spec_text: list[str] = []

        async def _consume_specialist(prompt: str, sink: list[str]):
            async for ev in streamer(
                session_id=session_id,
                message=prompt,
                target_agent=delegated_spec,
                mode=mode,
                session_context=session_context,
            ):
                ev_name = ev["event"]
                ev_data = ev["data"]
                if ev_name == "message":
                    ev_data["text_delta"] = redact_text(str(ev_data.get("text_delta", "")))
                    sink.append(ev_data["text_delta"])
                    continue
                _track_run_event(session_id, ev_name, ev_data)
                yield ev_name, ev_data

        async for pe_name, pe_data in _consume_specialist(delegated_task, spec_text):
            yield _sse(pe_name, pe_data)

        spec_joined = "".join(spec_text)
        directive = _parse_delegate_directive(spec_joined)
        if directive:
            target_handle, task = directive
            # Specialists must not delegate (or self-delegate). Give one corrective
            # retry so the task continues instead of silently stopping.
            corrective = (
                f"Kamu adalah {delegated_spec.get('handle') or delegated_spec.get('id')}, bukan Lead. "
                "Jangan mendelegasikan tugas ini ke diri sendiri atau agent lain. Kerjakan langsung sekarang. "
                "Gunakan terminal dengan python3/zipfile untuk ekstrak zip; jangan pakai execute_code. "
                f"Tugas: {task or delegated_task}"
            )
            yield _sse("status", {"agent_id": delegated_spec.get("id"), "status": "Melanjutkan sendiri..."})
            _update_session_run(
                session_id,
                {
                    "status": "running",
                    "agent_id": delegated_spec.get("id", ""),
                    "agent_handle": delegated_spec.get("handle") or delegated_spec.get("id", ""),
                    "last_status": "Melanjutkan sendiri...",
                },
            )
            retry_text: list[str] = []
            async for pe_name, pe_data in _consume_specialist(corrective, retry_text):
                yield _sse(pe_name, pe_data)
            spec_joined = "".join(retry_text)

        if spec_joined:
            yield _sse(
                "message",
                {
                    "agent_id": delegated_spec.get("id", "agent-lead-01"),
                    "avatar_url": delegated_spec.get("avatar_url", ""),
                    "text_delta": spec_joined,
                },
            )
            _append_session_message(session_id, "assistant", spec_joined, agent_id=delegated_spec.get("id", ""))
    elif collected_text:
        initial_joined = "".join(collected_text)
        initial_directive = None if target_agent.get("is_lead") else _parse_delegate_directive(initial_joined)
        if initial_directive:
            _, task = initial_directive
            corrective = (
                f"Kamu adalah {target_agent.get('handle') or target_agent.get('id')}, bukan Lead. "
                "Jangan mendelegasikan tugas ini ke diri sendiri atau agent lain. Kerjakan langsung sekarang. "
                "Gunakan terminal dengan python3/zipfile untuk ekstrak zip; jangan pakai execute_code. "
                f"Tugas: {task or message}"
            )
            yield _sse("status", {"agent_id": target_agent.get("id"), "status": "Melanjutkan sendiri..."})
            _update_session_run(
                session_id,
                {
                    "status": "running",
                    "agent_id": target_agent.get("id", ""),
                    "agent_handle": target_agent.get("handle") or target_agent.get("id", ""),
                    "last_status": "Melanjutkan sendiri...",
                },
            )
            retry_text: list[str] = []
            async for ev in streamer(
                session_id=session_id,
                message=corrective,
                target_agent=target_agent,
                mode=mode,
                session_context=session_context,
            ):
                ev_name = ev["event"]
                ev_data = ev["data"]
                if ev_name == "message":
                    ev_data["text_delta"] = redact_text(str(ev_data.get("text_delta", "")))
                    retry_text.append(ev_data["text_delta"])
                    continue
                _track_run_event(session_id, ev_name, ev_data)
                yield _sse(ev_name, ev_data)
            if retry_text:
                retry_joined = "".join(retry_text)
                yield _sse(
                    "message",
                    {
                        "agent_id": target_agent.get("id", "agent-lead-01"),
                        "avatar_url": target_agent.get("avatar_url", ""),
                        "text_delta": retry_joined,
                    },
                )
                _append_session_message(session_id, "assistant", retry_joined, agent_id=target_agent.get("id", ""))
        else:
            _append_session_message(session_id, "assistant", initial_joined, agent_id=target_agent.get("id", ""))



_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_TEXT_EXCERPT_BYTES = 64 * 1024


def _chat_uploads_root() -> Path:
    return _hermes_home() / "uploads" / "chat"


def _attachment_text_excerpt(raw: bytes) -> str:
    """Return a redacted text excerpt for text-like files, else empty.

    Extension-agnostic so code files (.cpp, .py, .ts, ...) and unknown text
    types get an excerpt; binary files with NUL bytes do not.
    """
    if not raw or len(raw) > _MAX_TEXT_EXCERPT_BYTES or b"\x00" in raw[:8192]:
        return ""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    return redact_text(text)[:4000]


@router.post("/api/chat/attachments")
async def upload_chat_attachment(
    file: UploadFile = File(...),
    session_id: str = Form(default="shared"),
):
    orig_name = Path(file.filename or "dokumen").name
    raw_ext = Path(orig_name).suffix.lower()
    ext = raw_ext if re.fullmatch(r"\.[a-z0-9]{1,12}", raw_ext or "") else ""

    raw = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(raw) > _MAX_UPLOAD_BYTES:
        return _err(400, "bad_request", "Ukuran file maksimal 10 MiB")

    safe_sid = re.sub(r"[^a-zA-Z0-9_-]+", "", session_id) or "shared"
    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(orig_name).stem).strip("._") or "file"
    stored_name = f"{uuid.uuid4().hex[:8]}_{safe_stem}{ext}"

    dest_dir = _chat_uploads_root() / safe_sid
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = (dest_dir / stored_name).resolve()
    if not dest.is_relative_to(dest_dir.resolve()):
        return _err(400, "bad_request", "Path file tidak valid")
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    tmp.write_bytes(raw)
    tmp.replace(dest)

    mime_type = file.content_type or mimetypes.guess_type(orig_name)[0] or "application/octet-stream"
    text_excerpt = _attachment_text_excerpt(raw)

    return {
        "filename": orig_name,
        "stored_name": stored_name,
        "session_id": safe_sid,
        "mime_type": mime_type,
        "size": len(raw),
        "is_image": ext in _IMAGE_EXTS,
        "path": str(dest),
        "url": f"/api/chat/attachments/{safe_sid}/{stored_name}",
        "text_excerpt": text_excerpt,
    }


@router.get("/api/chat/attachments/{session_id}/{filename}")
def get_chat_attachment(session_id: str, filename: str):
    safe_sid = re.sub(r"[^a-zA-Z0-9_-]+", "", session_id)
    if not safe_sid:
        return _err(400, "bad_request", "Session ID tidak valid")
    base = (_chat_uploads_root() / safe_sid).resolve()
    target = (base / Path(filename).name).resolve()
    if not target.is_relative_to(base) or not target.exists() or not target.is_file():
        return _err(404, "not_found", "Lampiran tidak ditemukan")
    is_image = target.suffix.lower() in _IMAGE_EXTS
    return FileResponse(
        target,
        filename=target.name,
        content_disposition_type="inline" if is_image else "attachment",
    )


def _format_message_with_attachments(message: str, attachments: Any) -> str:
    if not isinstance(attachments, list) or not attachments:
        return message
    lines = [message, "", "[Lampiran File]"]
    for att in attachments[:10]:
        if not isinstance(att, dict):
            continue
        fname = str(att.get("filename") or "file")
        fpath = str(att.get("path") or "")
        mime = str(att.get("mime_type") or "")
        lines.append(f"- {fname} ({mime}) path: {fpath}")
        excerpt = str(att.get("text_excerpt") or "").strip()
        if excerpt:
            lines.append("  Isi ringkas:\n```\n" + excerpt[:1500] + "\n```")
    return "\n".join(lines)


@router.post("/api/chat/group")
async def chat_group(payload: dict[str, Any]):
    raw_message = str(payload.get("message") or "").strip()
    attachments = payload.get("attachments") or []
    if not raw_message and not attachments:
        return _err(400, "bad_request", "Field 'message' wajib diisi")
    message = _format_message_with_attachments(raw_message or "Tolong lihat lampiran ini.", attachments)
    session_id = str(payload.get("session_id") or f"ses_{uuid.uuid4().hex[:12]}")
    mode = payload.get("mode")

    agents = _load_agents()
    from_id, to_id = _route_group_prompt(message, agents)
    target = next((a for a in agents if a.get("id") == to_id), {"id": to_id, "avatar_url": ""})

    return StreamingResponse(
        _stream_chat(
            session_id=session_id,
            message=message,
            target_agent=target,
            mode=mode,
            delegation=(from_id, to_id),
            agents=agents,
        ),
        media_type="text/event-stream",
    )


@router.post("/api/chat/dm/{agent_id}")
async def chat_dm(agent_id: str, payload: dict[str, Any]):
    raw_message = str(payload.get("message") or "").strip()
    attachments = payload.get("attachments") or []
    if not raw_message and not attachments:
        return _err(400, "bad_request", "Field 'message' wajib diisi")
    message = _format_message_with_attachments(raw_message or "Tolong lihat lampiran ini.", attachments)
    session_id = str(payload.get("session_id") or f"ses_{uuid.uuid4().hex[:12]}")
    mode = payload.get("mode")

    agents = _load_agents()
    target = next((a for a in agents if a.get("id") == agent_id), None)
    if target is None:
        return _err(404, "not_found", f"Agent {agent_id} tidak ditemukan")

    if not target.get("dm_allowed", True) or "user" not in (target.get("invoked_by") or []):
        return _err(403, "forbidden", f"DM ke agent {agent_id} ditolak (invoked_by tidak memuat 'user')")

    return StreamingResponse(
        _stream_chat(session_id=session_id, message=message, target_agent=target, mode=mode),
        media_type="text/event-stream",
    )


@router.post("/api/chat/approval/{run_id}")
async def resolve_gateway_approval(run_id: str, payload: dict[str, Any]):
    decision = str((payload or {}).get("decision") or "").strip().lower()
    status, result = await resolve_gateway_run_approval(run_id, decision)
    if status >= 400:
        return JSONResponse(status_code=status, content=result)
    return result

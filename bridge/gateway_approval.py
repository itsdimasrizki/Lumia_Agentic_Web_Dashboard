"""Resolve a Hermes Gateway run approval (approval.request -> /v1/runs/{id}/approval)."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any, Optional

import httpx

from redaction import redact_text

# run_id -> {"request_id": ...}. The approval event knows the exact prompt;
# the action_id only carries the run id, so remember the prompt until resolve.
_REMEMBERED: dict[str, dict[str, Any]] = {}


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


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


def _error(status: int, code: str, message: str) -> tuple[int, dict[str, Any]]:
    return status, {"error": {"code": code, "message": redact_text(message)[:300]}}


def remember_gateway_approval(run_id: str, request_id: str = "") -> None:
    run_id = (run_id or "").strip()
    if run_id:
        _REMEMBERED[run_id] = {"request_id": (request_id or "").strip()}


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


async def _run_status(client: httpx.AsyncClient, gateway_url: str, api_key: str, run_id: str) -> Optional[dict[str, Any]]:
    url = f"{gateway_url}/v1/runs/{urllib.parse.quote(run_id, safe='')}"
    try:
        resp = await client.get(url, headers=_headers(api_key))
        if resp.status_code < 400:
            body = resp.json()
            return body if isinstance(body, dict) else None
    except Exception:
        pass
    return None


def _pick_approval_prompt(status: Optional[dict[str, Any]], request_id: str) -> Optional[dict[str, Any]]:
    prompts = (status or {}).get("pending_controls") or []
    approvals = [p for p in prompts if isinstance(p, dict) and p.get("kind") == "approval"]
    if request_id:
        for prompt in approvals:
            if prompt.get("prompt_id") == request_id:
                return prompt
    return approvals[0] if approvals else None


async def resolve_gateway_approval(run_id: str, decision: str) -> tuple[int, dict[str, Any]]:
    """Forward an approve/reject decision to the gateway.

    The gateway's authority mode requires exactly
    ``{request_id, execution_generation, choice}``; older mode accepts
    ``{choice}``. Fetch the run status for the generation/prompt id, then send
    the full body when available.
    """
    dec = (decision or "").strip().lower()
    if dec not in ("approve", "reject"):
        return _error(400, "bad_request", "Decision harus 'approve' atau 'reject'")
    run_id = (run_id or "").strip()
    if not run_id:
        return _error(400, "bad_request", "Run ID wajib diisi")

    api_key = _load_env_key("API_SERVER_KEY")
    if not api_key:
        return _error(503, "gateway_down", "API_SERVER_KEY belum dikonfigurasi")

    gateway_url = os.environ.get("HERMES_GATEWAY_API_URL", "http://127.0.0.1:8642").rstrip("/")
    choice = "once" if dec == "approve" else "deny"
    remembered = _REMEMBERED.get(run_id) or {}
    request_id = str(remembered.get("request_id") or "")

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            status = await _run_status(client, gateway_url, api_key, run_id)
            prompt = _pick_approval_prompt(status, request_id)
            prompt_id = request_id or str((prompt or {}).get("prompt_id") or "")
            generation = (prompt or {}).get("execution_generation")
            if not isinstance(generation, int):
                generation = (status or {}).get("execution_generation")
            if prompt_id and isinstance(generation, int):
                body: dict[str, Any] = {
                    "request_id": prompt_id,
                    "execution_generation": generation,
                    "choice": choice,
                }
            else:
                body = {"choice": choice}

            url = f"{gateway_url}/v1/runs/{urllib.parse.quote(run_id, safe='')}/approval"
            resp = await client.post(url, headers=_headers(api_key), json=body)
    except httpx.HTTPError as exc:
        return _error(502, "gateway_down", str(exc))

    if resp.status_code >= 400:
        try:
            payload = resp.json()
        except Exception:
            payload = {}
        err = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        code = str(err.get("code") or "gateway_error")
        message = str(err.get("message") or resp.text or f"HTTP {resp.status_code}")
        return _error(resp.status_code, code, message)

    _REMEMBERED.pop(run_id, None)
    return 200, {"ok": True, "run_id": run_id, "decision": dec}

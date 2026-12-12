"""Resolve a Hermes Gateway run approval (approval.request -> /v1/runs/{id}/approval)."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from redaction import redact_text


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


async def resolve_gateway_approval(run_id: str, decision: str) -> tuple[int, dict[str, Any]]:
    """Forward an approve/reject decision to the gateway.

    The gateway only accepts ``choice`` (once|session|always|deny); sending
    ``approved``/``decision`` makes it reject every confirmation as invalid.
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
    url = f"{gateway_url}/v1/runs/{urllib.parse.quote(run_id, safe='')}/approval"
    choice = "once" if dec == "approve" else "deny"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"choice": choice},
            )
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

    return 200, {"ok": True, "run_id": run_id, "decision": dec}

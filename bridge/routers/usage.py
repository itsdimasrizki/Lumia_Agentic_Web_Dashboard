"""Usage & .env management endpoints: /api/usage/* (api-contract.md §2 & §3.6, D-07, T-041)."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

import json
import sqlite3
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Header, Query, Response
from fastapi.responses import JSONResponse

from redaction import redact_text
from core import actions as core_actions
from core.file_store import (
    ETagConflictError,
    MissingIfMatchError,
    compute_etag,
    normalize_etag,
    read_file_with_etag,
    write_file_atomic,
)

router = APIRouter(prefix="/api/usage", tags=["usage"])

WIB = timezone(timedelta(hours=7))
_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _env_path() -> Path:
    return _hermes_home() / ".env"


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def mask_secret_value(val: str) -> str:
    """Never return full secret value — mask middle characters."""
    v = (val or "").strip()
    if not v:
        return ""
    if len(v) <= 8:
        return "****"
    return f"{v[:4]}...{v[-4:]}"


def _parse_env_lines(text: str) -> list[tuple[Optional[str], str]]:
    parsed: list[tuple[Optional[str], str]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in line:
            parsed.append((None, line))
        else:
            k, v = line.split("=", 1)
            parsed.append((k.strip(), v.strip().strip("\"\x27")))
    return parsed


def _execute_key_change(rec: dict[str, Any]) -> dict[str, Any]:
    payload = rec.get("payload") or {}
    updates: dict[str, str] = payload.get("updates") or {}
    if_match: str = payload["if_match"]
    path = _env_path()
    raw = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = _parse_env_lines(raw)
    remaining = dict(updates)
    out_lines: list[str] = []
    for k, v in lines:
        if k is None:
            out_lines.append(v)
        elif k in remaining:
            out_lines.append(f"{k}={remaining.pop(k)}")
        else:
            out_lines.append(f"{k}={v}")
    for k, v in remaining.items():
        out_lines.append(f"{k}={v}")
    new_etag = write_file_atomic(
        path,
        "\n".join(out_lines) + "\n",
        if_match=if_match if path.exists() else None,
        file_mode=0o600,
    )
    return {"updated_keys": sorted(updates.keys()), "etag": new_etag}


core_actions.register_executor("key_change", _execute_key_change)


def _entry_wib_date(entry: dict[str, Any], fallback_date: str) -> str:
    ts = str(entry.get("ts") or "").strip()
    if not ts:
        return fallback_date
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(WIB).strftime("%Y-%m-%d")
    except Exception:
        return fallback_date


@router.get("/summary")
def get_usage_summary(refresh: int = Query(default=0)):
    now_wib = datetime.now(WIB)
    today_wib = now_wib.strftime("%Y-%m-%d")
    yesterday_wib = (now_wib - timedelta(days=1)).strftime("%Y-%m-%d")
    usage_dir = _hermes_home() / "logs" / "usage"

    entries: list[dict[str, Any]] = []
    rl_snapshot: dict[str, Any] = {}

    for fname in (yesterday_wib, today_wib):
        fpath = usage_dir / f"{fname}.json"
        if not fpath.exists():
            continue
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        for ent in (doc.get("entries") or []):
            if isinstance(ent, dict) and _entry_wib_date(ent, fname) == today_wib:
                entries.append(ent)
        snap = doc.get("rate_limit_snapshot")
        if isinstance(snap, dict) and snap:
            rl_snapshot = snap

    if not entries:
        db_path = _hermes_home() / "state.db"
        if db_path.exists():
            today_start = now_wib.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                rows = conn.execute(
                    """
                    SELECT id, model, billing_provider, input_tokens, output_tokens,
                           cache_read_tokens, cache_write_tokens, estimated_cost_usd,
                           api_call_count, COALESCE(last_activity_at, started_at) as ts
                    FROM sessions
                    WHERE COALESCE(last_activity_at, started_at) >= ?
                      AND (COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) > 0
                    ORDER BY ts ASC
                    """,
                    (today_start,),
                ).fetchall()
                conn.close()
                for sid, mdl, prov, inp, outp, cr, cw, cost, calls, ts_val in rows:
                    sid_str = str(sid or "")
                    aid = sid_str.split("__", 1)[1] if "__" in sid_str else "agent-lead-01"
                    entries.append({
                        "ts": datetime.fromtimestamp(float(ts_val), tz=WIB).isoformat(),
                        "session_id": sid_str,
                        "agent_id": aid,
                        "model": mdl or "",
                        "provider": prov or "default",
                        "input_tokens": int(inp or 0),
                        "output_tokens": int(outp or 0),
                        "cache_read_tokens": int(cr or 0),
                        "cache_write_tokens": int(cw or 0),
                        "estimated_cost_usd": float(cost or 0.0),
                        "api_calls": int(calls or 0),
                    })
            except Exception:
                pass

    totals_by_agent: dict[str, dict[str, Any]] = {}
    total_calls = 0
    for ent in entries:
        aid = str(ent.get("agent_id") or "agent-lead-01")
        row = totals_by_agent.setdefault(
            aid,
            {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "estimated_cost_usd": 0.0,
                "api_calls": 0,
                "turns": 0,
            },
        )
        row["input_tokens"] += int(ent.get("input_tokens") or 0)
        row["output_tokens"] += int(ent.get("output_tokens") or 0)
        row["cache_read_tokens"] += int(ent.get("cache_read_tokens") or 0)
        row["cache_write_tokens"] += int(ent.get("cache_write_tokens") or 0)
        row["estimated_cost_usd"] = round(row["estimated_cost_usd"] + float(ent.get("estimated_cost_usd") or 0.0), 8)
        calls = int(ent.get("api_calls") or 0)
        row["api_calls"] += calls
        row["turns"] += 1
        total_calls += calls

    if not rl_snapshot:
        env = _read_env_dict()
        prov = env.get("HERMES_LLM_PROVIDER") or "default"
        mdl = env.get("HERMES_MODEL_DEFAULT") or "default"
        rl_snapshot = {
            "Provider Aktif": f"{prov} ({mdl})",
            "API Calls Hari Ini": f"{total_calls} calls · {len(entries)} turns",
            "Rate Limit Provider": "Tidak ada header x-ratelimit (tier-based)",
        }

    totals_by_provider: dict[str, dict[str, Any]] = {}
    for ent in entries:
        prov_name = str(ent.get("provider") or "default").strip() or "default"
        prow = totals_by_provider.setdefault(
            prov_name,
            {"input_tokens": 0, "output_tokens": 0, "api_calls": 0, "estimated_cost_usd": 0.0, "turns": 0},
        )
        prow["input_tokens"] += int(ent.get("input_tokens") or 0)
        prow["output_tokens"] += int(ent.get("output_tokens") or 0)
        prow["api_calls"] += int(ent.get("api_calls") or 0)
        prow["estimated_cost_usd"] = round(prow["estimated_cost_usd"] + float(ent.get("estimated_cost_usd") or 0.0), 8)
        prow["turns"] += 1

    return {
        "date": today_wib,
        "entries": entries,
        "totals_by_agent": totals_by_agent,
        "totals_by_provider": totals_by_provider,
        "rate_limit_snapshot": rl_snapshot,
        "budget_blocked": False,
    }


@router.get("/env")
def get_usage_env(response: Response):
    path = _env_path()
    if not path.exists():
        response.headers["ETag"] = compute_etag("")
        return {"keys": []}
    content, etag = read_file_with_etag(path)
    response.headers["ETag"] = etag
    keys = []
    for k, v in _parse_env_lines(content):
        if k is not None:
            keys.append({
                "key": k,
                "masked_value": mask_secret_value(v),
                "is_set": bool(v),
            })
    return {"keys": keys}


@router.put("/env")
def put_usage_env(
    payload: dict[str, Any],
    if_match: Optional[str] = Header(default=None),
):
    path = _env_path()
    if path.exists():
        if not if_match:
            raise MissingIfMatchError("Header If-Match wajib dikirim")
        _, current_etag = read_file_with_etag(path)
        if normalize_etag(if_match) != normalize_etag(current_etag):
            raise ETagConflictError("ETag tidak cocok")

    if not isinstance(payload, dict) or not payload:
        return _err(400, "bad_request", "Body harus berisi pasangan key: value")

    updates: dict[str, str] = {}
    for k, v in payload.items():
        ks = str(k).strip()
        if not _ENV_KEY_RE.match(ks):
            return _err(400, "bad_request", f"Nama key tidak valid: {ks}")
        updates[ks] = str(v)

    summary_keys = ", ".join(sorted(updates.keys()))
    return core_actions.enqueue_pending_action(
        action_class="key_change",
        summary=f"Ubah {summary_keys} di .env",
        origin_surface="web",
        payload={"updates": updates, "if_match": if_match or "*"},
    )

_MODELS_CACHE: dict[str, Any] = {"ts": 0.0, "key": "", "data": None}
_PROVIDER_MODEL_URLS = {
    "9router": "http://127.0.0.1:20128/v1/models",
    "deepseek": "https://api.deepseek.com/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "openai": "https://api.openai.com/v1/models",
    "groq": "https://api.groq.com/openai/v1/models",
    "together": "https://api.together.xyz/v1/models",
    "anthropic": "https://api.anthropic.com/v1/models",
}


def _read_env_dict() -> dict[str, str]:
    env_file = _hermes_home() / ".env"
    out: dict[str, str] = {}
    if not env_file.exists():
        return out
    for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip("\"'")
    return out


@router.get("/models")
def get_live_models(refresh: int = Query(default=0)):
    env = _read_env_dict()
    provider = (env.get("HERMES_LLM_PROVIDER") or "").strip()
    base_url = (env.get("OPENAI_BASE_URL") or "").strip().rstrip("/")
    _provider_key_map = {
        "deepseek": "DEEPSEEK_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "groq": "GROQ_API_KEY",
        "together": "TOGETHER_API_KEY",
        "openai": "OPENAI_API_KEY",
    }
    key_env = _provider_key_map.get(provider.lower(), "OPENAI_API_KEY")
    api_key = (env.get(key_env) or env.get("OPENAI_API_KEY") or "").strip()

    if base_url:
        models_url = f"{base_url}/models"
    else:
        models_url = _PROVIDER_MODEL_URLS.get(provider.lower(), "")

    cache_key = f"{provider.lower()}|{models_url}|{bool(api_key)}"
    now = time.time()
    if not refresh and _MODELS_CACHE["data"] is not None and _MODELS_CACHE["key"] == cache_key and (now - _MODELS_CACHE["ts"]) < 120:
        return _MODELS_CACHE["data"]

    models: list[str] = []
    err_msg: Optional[str] = None
    source = models_url or "none"

    if models_url:
        headers = {"Accept": "application/json", "User-Agent": "Hermes-Bridge/1.0"}
        if provider.lower() == "anthropic" and not base_url:
            if api_key:
                headers["x-api-key"] = api_key
            headers["anthropic-version"] = "2023-06-01"
        elif api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            req = urllib.request.Request(models_url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            data_list = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            seen = set()
            for item in data_list:
                mid = item.get("id") if isinstance(item, dict) else (str(item) if isinstance(item, str) else "")
                mid = str(mid or "").strip()
                if mid and mid not in seen:
                    seen.add(mid)
                    models.append(mid)
        except Exception as exc:
            err_msg = redact_text(str(exc))[:200]
    else:
        err_msg = "Provider/Base URL belum dikonfigurasi untuk mengambil daftar model live."

    result: dict[str, Any] = {
        "provider": provider or "custom",
        "source": source,
        "models": models,
    }
    if err_msg:
        result["error"] = err_msg

    if models:
        _MODELS_CACHE["ts"] = now
        _MODELS_CACHE["key"] = cache_key
        _MODELS_CACHE["data"] = result
    return result


_NINE_ROUTER_CACHE: dict[str, Any] = {"ts": 0.0, "key": "", "data": None}


@router.get("/9router")
def get_9router_status(refresh: int = Query(default=0)):
    base_url = os.environ.get("NINE_ROUTER_BASE_URL", "http://127.0.0.1:20128/v1").rstrip("/")
    models_url = f"{base_url}/models"
    now = time.time()
    if not refresh and _NINE_ROUTER_CACHE["data"] is not None and _NINE_ROUTER_CACHE["key"] == base_url and (now - _NINE_ROUTER_CACHE["ts"]) < 60:
        return _NINE_ROUTER_CACHE["data"]

    models: list[str] = []
    online = False
    err_msg: Optional[str] = None
    try:
        req = urllib.request.Request(models_url, headers={"Accept": "application/json", "User-Agent": "Hermes-Bridge/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        online = True
        data_list = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        seen: set[str] = set()
        for item in data_list:
            mid = item.get("id") if isinstance(item, dict) else (str(item) if isinstance(item, str) else "")
            mid = str(mid or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)
    except Exception as exc:
        err_msg = redact_text(str(exc))[:200]
    out: dict[str, Any] = {"online": online, "base_url": base_url, "models": models}
    if err_msg:
        out["error"] = err_msg
    if online:
        _NINE_ROUTER_CACHE["ts"] = now
        _NINE_ROUTER_CACHE["key"] = base_url
        _NINE_ROUTER_CACHE["data"] = out
    return out


@router.get("/history")
def get_usage_history(days: int = Query(default=30, ge=1, le=365)):
    now_wib = datetime.now(WIB)
    end_date = now_wib.strftime("%Y-%m-%d")
    start_dt = (now_wib - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_date = start_dt.strftime("%Y-%m-%d")

    usage_dir = _hermes_home() / "logs" / "usage"
    entries: list[dict[str, Any]] = []
    dates_with_json: set[str] = set()

    if usage_dir.exists():
        # Include 1 extra day earlier in filename scan to account for UTC->WIB date shift
        scan_start = (start_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        for fpath in sorted(usage_dir.glob("*.json")):
            fname = fpath.stem
            if fname < scan_start or fname > end_date:
                continue
            try:
                doc = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            for ent in (doc.get("entries") or []):
                if not isinstance(ent, dict):
                    continue
                d_wib = _entry_wib_date(ent, fname)
                if start_date <= d_wib <= end_date:
                    entries.append(ent)
                    dates_with_json.add(d_wib)

    # Supplement from state.db for dates without JSON usage logs
    db_path = _hermes_home() / "state.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            rows = conn.execute(
                """
                SELECT id, model, billing_provider, input_tokens, output_tokens,
                       estimated_cost_usd, api_call_count, COALESCE(last_activity_at, started_at) as ts
                FROM sessions
                WHERE COALESCE(last_activity_at, started_at) >= ?
                  AND (COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) > 0
                ORDER BY ts ASC
                """,
                (start_dt.timestamp(),),
            ).fetchall()
            conn.close()
            for sid, mdl, prov, inp, outp, cost, calls, ts_val in rows:
                d_wib = datetime.fromtimestamp(float(ts_val), tz=WIB).strftime("%Y-%m-%d")
                if d_wib in dates_with_json or not (start_date <= d_wib <= end_date):
                    continue
                sid_str = str(sid or "")
                aid = sid_str.split("__", 1)[1] if "__" in sid_str else "agent-lead-01"
                entries.append({
                    "agent_id": aid,
                    "model": mdl or "unknown",
                    "provider": prov or "default",
                    "input_tokens": int(inp or 0),
                    "output_tokens": int(outp or 0),
                    "estimated_cost_usd": float(cost or 0.0),
                    "api_calls": int(calls or 0),
                })
        except Exception:
            pass

    by_provider_map: dict[str, dict[str, Any]] = {}
    by_model_map: dict[str, dict[str, Any]] = {}
    total_cost = 0.0
    total_tokens = 0
    total_calls = 0

    for ent in entries:
        prov = str(ent.get("provider") or "default").strip() or "default"
        mdl = str(ent.get("model") or "unknown").strip() or "unknown"
        tok = int(ent.get("input_tokens") or 0) + int(ent.get("output_tokens") or 0)
        cost = float(ent.get("estimated_cost_usd") or 0.0)
        calls = int(ent.get("api_calls") or 0)

        total_cost += cost
        total_tokens += tok
        total_calls += calls

        pr = by_provider_map.setdefault(prov, {"provider": prov, "cost_usd": 0.0, "tokens": 0, "calls": 0, "turns": 0})
        pr["cost_usd"] = round(pr["cost_usd"] + cost, 8)
        pr["tokens"] += tok
        pr["calls"] += calls
        pr["turns"] += 1

        mk = f"{prov}::{mdl}"
        mr = by_model_map.setdefault(mk, {"model": mdl, "provider": prov, "cost_usd": 0.0, "tokens": 0, "calls": 0, "turns": 0})
        mr["cost_usd"] = round(mr["cost_usd"] + cost, 8)
        mr["tokens"] += tok
        mr["calls"] += calls
        mr["turns"] += 1

    by_provider = sorted(by_provider_map.values(), key=lambda x: (x["cost_usd"], x["tokens"]), reverse=True)
    by_model = sorted(by_model_map.values(), key=lambda x: (x["cost_usd"], x["tokens"]), reverse=True)

    return {
        "days": days,
        "start_date": start_date,
        "end_date": end_date,
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "total_calls": total_calls,
        "total_turns": len(entries),
        "by_provider": by_provider,
        "by_model": by_model,
    }

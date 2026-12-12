"""Scheduler & Automasi Harian runner (backend.md §14, T-022).

Reads cron jobs from ~/.hermes/config.yaml under `scheduler:`.
Runs due jobs once as agent `agent-automasi-01` (Automasi Harian).
On failure: logs ONE redacted error entry and sends ONE Telegram notice, with NO retries.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # type: ignore

try:
    from utils.redaction import redact_text, write_redacted_file
except ImportError:
    from redaction import redact_text, write_redacted_file

DEFAULT_TZ = "Asia/Jakarta"


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _load_env_map(env_path: Optional[Path] = None) -> dict[str, str]:
    target = env_path or (_hermes_home() / ".env")
    out: dict[str, str] = {}
    if not target.exists():
        return out
    for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip("\"\x27")
    return out


def _cron_field_matches(expr: str, value: int) -> bool:
    for part in expr.split(","):
        part = part.strip()
        if part == "*":
            return True
        if part.startswith("*/"):
            step = int(part[2:])
            if step > 0 and value % step == 0:
                return True
        elif "-" in part:
            lo, hi = part.split("-", 1)
            if int(lo) <= value <= int(hi):
                return True
        else:
            if int(part) == value:
                return True
    return False


def cron_matches(cron_expr: str, dt: datetime) -> bool:
    """Return True if 5-field cron expression matches *dt* (minute hour dom month dow)."""
    fields = (cron_expr or "").split()
    if len(fields) != 5:
        return False
    minute, hour, dom, month, dow = fields
    # Python weekday(): Mon=0..Sun=6 -> cron dow: Sun=0..Sat=6 (also allow 7 for Sun)
    cron_dow = (dt.weekday() + 1) % 7
    dow_ok = _cron_field_matches(dow, cron_dow) or (cron_dow == 0 and _cron_field_matches(dow, 7))
    return (
        _cron_field_matches(minute, dt.minute)
        and _cron_field_matches(hour, dt.hour)
        and _cron_field_matches(dom, dt.day)
        and _cron_field_matches(month, dt.month)
        and dow_ok
    )


def send_telegram_once(message: str, *, env_map: Optional[dict[str, str]] = None) -> bool:
    """Send one best-effort Telegram alert without retrying."""
    env = env_map if env_map is not None else _load_env_map()
    token = env.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = env.get("TELEGRAM_HOME_CHANNEL") or env.get("TELEGRAM_ALLOWED_USERS", "").split(",")[0].strip()
    if not token or not chat_id:
        return False
    safe_msg = redact_text(message)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": safe_msg[:4000]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _parse_scheduler_fallback(text: str) -> dict[str, dict[str, Any]]:
    """Minimal stdlib YAML parser for the top-level `scheduler:` block."""
    jobs: dict[str, dict[str, Any]] = {}
    in_sched = False
    cur_job: Optional[str] = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent == 0:
            in_sched = raw.strip() == "scheduler:"
            cur_job = None
            continue
        if not in_sched:
            continue
        stripped = raw.strip()
        if indent == 2 and stripped.endswith(":"):
            cur_job = stripped[:-1].strip()
            jobs[cur_job] = {}
        elif indent >= 4 and cur_job and ":" in stripped:
            k, v = stripped.split(":", 1)
            jobs[cur_job][k.strip()] = v.strip().strip("\"\x27")
    return jobs


def load_scheduler_jobs(config_path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    target = config_path or (_hermes_home() / "config.yaml")
    if not target.exists():
        return {}
    raw_text = target.read_text(encoding="utf-8")
    if yaml is not None:
        data = yaml.safe_load(raw_text) or {}
        sched = data.get("scheduler") or {}
        return sched if isinstance(sched, dict) else {}
    return _parse_scheduler_fallback(raw_text)


def run_job(
    job_name: str,
    job_cfg: dict[str, Any],
    *,
    hermes_home: Optional[Path] = None,
    runner: Optional[Callable[[list[str]], subprocess.CompletedProcess]] = None,
    notifier: Optional[Callable[[str], bool]] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Execute a single cron job once as agent-automasi-01. Never retries on failure."""
    hh = hermes_home or _hermes_home()
    dt = now or datetime.now(ZoneInfo(str(job_cfg.get("timezone") or DEFAULT_TZ)))
    agent_id = str(job_cfg.get("agent") or "agent-automasi-01")
    cmd_raw = str(job_cfg.get("command") or "").strip()
    log_path = hh / "logs" / "scheduler" / f"{dt.strftime('%Y-%m-%d')}.log"
    state_path = hh / "state" / "scheduler_state.json"

    exec_fn = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=300))
    notify_fn = notifier or send_telegram_once

    status = "ok"
    error_detail = ""
    try:
        if not cmd_raw:
            raise ValueError(f"Empty command for scheduler job '{job_name}'")
        args = shlex.split(cmd_raw)
        proc = exec_fn(args)
        if proc.returncode != 0:
            stderr_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"exit_code={proc.returncode}: {stderr_tail}")
    except Exception as exc:
        status = "failed"
        error_detail = redact_text(str(exc))

    entry = {
        "ts": dt.isoformat(timespec="seconds"),
        "job": job_name,
        "agent_id": agent_id,
        "status": status,
        "error": error_detail,
    }
    write_redacted_file(log_path, json.dumps(entry, ensure_ascii=False) + "\n", append=True)

    if status == "failed":
        notify_fn(f"[Automasi Harian] Job `{job_name}` gagal: {error_detail}")

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    state[job_name] = entry
    tmp = state_path.with_name(f".{state_path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(state_path)
    return entry


def run_due_jobs(
    *,
    config_path: Optional[Path] = None,
    hermes_home: Optional[Path] = None,
    only_job: Optional[str] = None,
    now: Optional[datetime] = None,
    runner: Optional[Callable[[list[str]], subprocess.CompletedProcess]] = None,
    notifier: Optional[Callable[[str], bool]] = None,
) -> list[dict[str, Any]]:
    jobs = load_scheduler_jobs(config_path)
    results: list[dict[str, Any]] = []
    for name, cfg in jobs.items():
        if not isinstance(cfg, dict):
            continue
        if only_job and name != only_job:
            continue
        tz = ZoneInfo(str(cfg.get("timezone") or DEFAULT_TZ))
        dt = now.astimezone(tz) if now else datetime.now(tz)
        if only_job or cron_matches(str(cfg.get("cron") or ""), dt):
            results.append(run_job(name, cfg, hermes_home=hermes_home, runner=runner, notifier=notifier, now=dt))
    return results


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Hermes Scheduler Runner")
    parser.add_argument("--job", help="Run a specific job name immediately")
    args = parser.parse_args(argv)
    res = run_due_jobs(only_job=args.job)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

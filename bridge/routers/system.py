"""System health & service control endpoints: /api/system/* (security-and-budget.md §7, T-035)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from core import actions as core_actions

router = APIRouter(prefix="/api/system", tags=["system"])

_SYSTEM_UNITS = {
    "moodle-bot": "moodle-bot.service",
    "syncthing": "syncthing@wortellemez.service",
    "tailscaled": "tailscaled.service",
}
_USER_UNITS = {
    "hermes-gateway": "hermes-gateway.service",
    "hermes-bridge": "hermes-bridge.service",
    "9router": "9router.service",
}
ALLOWED_SERVICES = frozenset({*_SYSTEM_UNITS.keys(), *_USER_UNITS.keys()})


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))



def _send_telegram_notice(text: str) -> None:
    """Best-effort Telegram notification to owner when services are stopped/restarted."""
    try:
        import urllib.request, json as _json
        env_file = _hermes_home() / ".env"
        if not env_file.exists():
            return
        env = {}
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                env[k.strip()] = v.strip().strip("\"'")
        token = env.get("TELEGRAM_BOT_TOKEN", "")
        chat_id = env.get("TELEGRAM_HOME_CHANNEL") or (env.get("TELEGRAM_ALLOWED_USERS", "").split(",")[0].strip())
        if not token or not chat_id:
            return
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=_json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass

def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _read_meminfo_mb() -> dict[str, dict[str, int]]:
    info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            info[key] = int(rest.strip().split()[0]) // 1024
    except Exception:
        return {"ram": {"used_mb": 0, "total_mb": 0}, "swap": {"used_mb": 0, "total_mb": 0}}
    mem_total = info.get("MemTotal", 0)
    mem_avail = info.get("MemAvailable", info.get("MemFree", 0))
    swap_total = info.get("SwapTotal", 0)
    swap_free = info.get("SwapFree", 0)
    return {
        "ram": {"used_mb": max(0, mem_total - mem_avail), "total_mb": mem_total},
        "swap": {"used_mb": max(0, swap_total - swap_free), "total_mb": swap_total},
    }


def _read_disk_gb() -> dict[str, float]:
    try:
        usage = shutil.disk_usage("/")
        gb = 1024 ** 3
        return {"used_gb": round(usage.used / gb, 2), "total_gb": round(usage.total / gb, 2)}
    except Exception:
        return {"used_gb": 0.0, "total_gb": 0.0}


def _unit_active(unit: str, *, user: bool = False) -> str:
    cmd = ["systemctl"] + (["--user"] if user else []) + ["is-active", unit]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
        return "ok" if proc.returncode == 0 and proc.stdout.strip() == "active" else "down"
    except Exception:
        return "down"


def _restart_one(service: str) -> str:
    if service in _SYSTEM_UNITS:
        unit = _SYSTEM_UNITS[service]
        subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "restart", unit], check=True, timeout=20)
        return f"restarted {unit}"
    if service in _USER_UNITS:
        unit = _USER_UNITS[service]
        if service == "hermes-bridge":
            # Delay self-restart so HTTP response is sent before bridge stops
            subprocess.Popen(
                ["bash", "-c", "sleep 1 && systemctl --user restart hermes-bridge.service"],
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"scheduled {unit}"
        subprocess.run(["/usr/bin/systemctl", "--user", "restart", unit], check=True, timeout=20)
        return f"restarted {unit}"
    raise ValueError(f"Service tidak diizinkan: {service}")


def _start_one(service: str) -> str:
    if service in _SYSTEM_UNITS:
        unit = _SYSTEM_UNITS[service]
        subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "start", unit], check=True, timeout=20)
        return f"started {unit}"
    if service in _USER_UNITS:
        unit = _USER_UNITS[service]
        subprocess.run(["/usr/bin/systemctl", "--user", "start", unit], check=True, timeout=20)
        return f"started {unit}"
    raise ValueError(f"Service tidak diizinkan: {service}")


def _stop_one(service: str) -> str:
    if service in _SYSTEM_UNITS:
        unit = _SYSTEM_UNITS[service]
        subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "stop", unit], check=True, timeout=20)
        return f"stopped {unit}"
    if service in _USER_UNITS:
        unit = _USER_UNITS[service]
        if service == "hermes-bridge":
            subprocess.Popen(
                ["bash", "-c", "sleep 1 && systemctl --user stop hermes-bridge.service"],
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"scheduled stop {unit}"
        subprocess.run(["/usr/bin/systemctl", "--user", "stop", unit], check=True, timeout=20)
        return f"stopped {unit}"
    raise ValueError(f"Service tidak diizinkan: {service}")


def _execute_service_restart(rec: dict[str, Any]) -> dict[str, Any]:
    payload = rec.get("payload") or {}
    if payload.get("all"):
        order = ["9router", "hermes-gateway", "moodle-bot", "syncthing", "tailscaled", "hermes-bridge"]
        results = [_restart_one(s) for s in order]
        _send_telegram_notice("[Hermes Health] Restart semua service dijalankan.")
        return {"order": order, "results": results}
    svc = str(payload.get("service") or "")
    res = _restart_one(svc)
    _send_telegram_notice(f"[Hermes Health] Service {svc} di-restart ({res}).")
    return {"result": res}


def _execute_service_stop(rec: dict[str, Any]) -> dict[str, Any]:
    payload = rec.get("payload") or {}
    if payload.get("all"):
        order = ["hermes-gateway", "9router", "moodle-bot"]
        results = []
        for s in order:
            try:
                results.append(_stop_one(s))
            except Exception as exc:
                results.append(f"skip {s}: {exc}")
        _send_telegram_notice("[Hermes Health] Sistem AI dimatikan (hermes-gateway, 9router, moodle-bot).")
        return {"order": order, "results": results}
    svc = str(payload.get("service") or "")
    res = _stop_one(svc)
    _send_telegram_notice(f"[Hermes Health] Service {svc} dimatikan ({res}).")
    return {"result": res}


core_actions.register_executor("service_restart", _execute_service_restart)
def _execute_service_start(rec: dict[str, Any]) -> dict[str, Any]:
    payload = rec.get("payload") or {}
    svc = str(payload.get("service") or "")
    res = _start_one(svc)
    _send_telegram_notice(f"[Hermes Health] Service {svc} dinyalakan ({res}).")
    return {"result": res}


core_actions.register_executor("service_start", _execute_service_start)
core_actions.register_executor("service_stop", _execute_service_stop)


@router.get("/health")
def system_health() -> dict[str, Any]:
    mem = _read_meminfo_mb()
    disk = _read_disk_gb()
    gw_status = _unit_active("hermes-gateway.service", user=True)
    services = {
        "hermes-gateway": gw_status,
        "hermes-bridge": "ok",
        "9router": _unit_active("9router.service", user=True),
        "moodle-bot": _unit_active("moodle-bot.service", user=False),
        "syncthing": _unit_active("syncthing@wortellemez.service", user=False),
        "tailscaled": _unit_active("tailscaled.service", user=False),
    }
    gateway_link = "ok" if gw_status == "ok" else "down"
    return {
        "ram": mem["ram"],
        "swap": mem["swap"],
        "disk": disk,
        "services": services,
        "gateway_link": gateway_link,
        "read_only": gateway_link != "ok",
    }


@router.post("/restart/{service}")
def restart_service(service: str):
    if service not in ALLOWED_SERVICES:
        return _err(403, "forbidden", f"Service {service!r} tidak ada di whitelist")
    return core_actions.enqueue_pending_action(
        action_class="service_restart",
        summary=f"Restart service {service}",
        origin_surface="web",
        payload={"all": False, "service": service},
    )


@router.post("/restart-all")
def restart_all():
    return core_actions.enqueue_pending_action(
        action_class="service_restart",
        summary="Restart semua service (hermes-bridge paling akhir)",
        origin_surface="web",
        payload={"all": True},
    )


@router.post("/stop/{service}")
def stop_service(service: str):
    if service not in ALLOWED_SERVICES:
        return _err(403, "forbidden", f"Service {service!r} tidak ada di whitelist")
    return core_actions.enqueue_pending_action(
        action_class="service_stop",
        summary=f"Matikan service {service}",
        origin_surface="web",
        payload={"all": False, "service": service},
    )


@router.post("/shutdown")
def shutdown_system():
    return core_actions.enqueue_pending_action(
        action_class="service_stop",
        summary="Matikan sistem AI (hermes-gateway, 9router, moodle-bot)",
        origin_surface="web",
        payload={"all": True},
    )


@router.post("/clear-cache")
def clear_cache():
    cache_dir = _hermes_home() / "cache"
    removed = 0
    if cache_dir.exists():
        for entry in cache_dir.iterdir():
            if entry.name == "session_state.json":
                continue
            if entry.is_file():
                entry.unlink()
                removed += 1
    return {"cleared_files": removed}


@router.post("/reload-config")
def reload_config():
    # Send SIGUSR1 to hermes-gateway to trigger graceful config/env reload
    pid_proc = subprocess.run(
        ["systemctl", "--user", "show", "hermes-gateway.service", "-p", "MainPID", "--value"],
        capture_output=True,
        text=True,
        timeout=3,
    )
    pid = (pid_proc.stdout or "").strip()
    if pid and pid.isdigit() and int(pid) > 0:
        subprocess.run(["kill", "-USR1", pid], check=False, timeout=3)
    return {"reloaded": True, "gateway_pid": pid}


@router.post("/start/{service}")
def start_service(service: str):
    if service not in ALLOWED_SERVICES:
        return _err(403, "forbidden", f"Service {service!r} tidak ada di whitelist")
    return core_actions.enqueue_pending_action(
        action_class="service_start",
        summary=f"Nyalakan service {service}",
        origin_surface="web",
        payload={"service": service},
    )


def _tail_lines(path: Path, limit: int) -> list[str]:
    if not path.exists() or not path.is_file():
        return []
    try:
        # Read at most last ~128 KiB to avoid loading multi-MB logs into 90M RAM
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > 131072:
                fh.seek(-131072, 2)
            raw = fh.read().decode("utf-8", errors="replace")
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        return lines[-limit:]
    except Exception:
        return []


@router.get("/logs")
def get_system_logs(category: str = "all", limit: int = 120):
    cat = (category or "all").strip().lower()
    lim = max(10, min(300, int(limit or 120)))
    hh = _hermes_home()
    logs_dir = hh / "logs"
    entries: list[dict[str, str]] = []
    per_src = max(25, lim // 3) if cat == "all" else lim

    def add_lines_newest_first(source: str, lines: list[str]) -> None:
        for ln in reversed(lines[-per_src:]):
            entries.append({"source": source, "line": ln})

    if cat in ("all", "vps"):
        try:
            proc = subprocess.run(
                [
                    "journalctl", "--user",
                    "-u", "hermes-bridge", "-u", "hermes-gateway", "-u", "9router",
                    "-n", str(min(per_src, 80)), "--no-pager", "-o", "short-iso",
                ],
                capture_output=True, text=True, timeout=4,
            )
            if proc.returncode == 0 and proc.stdout:
                add_lines_newest_first("vps", [l for l in proc.stdout.splitlines() if l.strip()])
        except Exception:
            pass

    if cat in ("all", "agents"):
        sess_dir = logs_dir / "sessions"
        if sess_dir.exists():
            sess_files = sorted(
                (f for f in sess_dir.glob("*.log") if f.is_file()),
                key=lambda f: f.stat().st_mtime,
            )
            if sess_files:
                add_lines_newest_first("agents", _tail_lines(sess_files[-1], min(per_src, 60)))
        add_lines_newest_first("agents", _tail_lines(logs_dir / "agent.log", min(per_src, 60)))

    if cat in ("all", "error"):
        add_lines_newest_first("error", _tail_lines(logs_dir / "errors.log", per_src))

    if cat in ("all", "audit"):
        audit_dir = logs_dir / "audit"
        if audit_dir.exists():
            audit_files = sorted(
                (f for f in audit_dir.glob("*") if f.is_file()),
                key=lambda f: f.stat().st_mtime,
            )
            for af in reversed(audit_files[-2:]):
                add_lines_newest_first("audit", _tail_lines(af, min(per_src, 60)))

    return {"category": cat, "entries": entries[:lim]}

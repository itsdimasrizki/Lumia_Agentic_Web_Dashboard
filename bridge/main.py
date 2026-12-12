"""Hermes Bridge FastAPI server (127.0.0.1:8787, MemoryMax=90M, api-contract.md)."""

from __future__ import annotations

import hmac
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.file_store import FileStoreError
from routers.actions import router as actions_router
from routers.agents import router as agents_router
from routers.files import router as files_router
from routers.chat import router as chat_router
from routers.office import router as office_router
from routers.memory import router as memory_router
from routers.skills import router as skills_router
from routers.usage import router as usage_router
from routers.mcp import router as mcp_router
from routers.system import router as system_router

_PUBLIC_PATHS = frozenset({"/api/mcp/oauth/callback"})


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _get_bridge_secret() -> str:
    env_val = os.environ.get("BRIDGE_SECRET", "").strip()
    if env_val:
        return env_val
    env_file = _hermes_home() / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line.startswith("BRIDGE_SECRET="):
                return line.split("=", 1)[1].strip().strip("\"\x27")
    return ""


def _read_meminfo_mb() -> dict[str, dict[str, int]]:
    info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            val_kb = int(rest.strip().split()[0])
            info[key] = val_kb // 1024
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
        return {
            "used_gb": round(usage.used / gb, 2),
            "total_gb": round(usage.total / gb, 2),
        }
    except Exception:
        return {"used_gb": 0.0, "total_gb": 0.0}


def _unit_active(unit: str, *, user: bool = False) -> str:
    cmd = ["systemctl"] + (["--user"] if user else []) + ["is-active", unit]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
        return "ok" if proc.returncode == 0 and proc.stdout.strip() == "active" else "down"
    except Exception: 
        return "down"


app = FastAPI(title="Hermes Bridge", version="0.1.0")


@app.exception_handler(FileStoreError)
async def handle_file_store_error(_request: Request, exc: FileStoreError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.error_code, "message": str(exc)}},
    )


@app.middleware("http")
async def verify_bridge_secret(request: Request, call_next):
    if request.url.path in _PUBLIC_PATHS:
        return await call_next(request)
    expected = _get_bridge_secret()
    provided = request.headers.get("X-Bridge-Secret", "")
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "unauthorized", "message": "X-Bridge-Secret tidak valid atau tidak ada"}},
        )
    return await call_next(request)


app.include_router(actions_router)
app.include_router(agents_router)
app.include_router(files_router)
app.include_router(chat_router)
app.include_router(office_router)
app.include_router(memory_router)
app.include_router(skills_router)
app.include_router(usage_router)
app.include_router(mcp_router)
app.include_router(system_router)

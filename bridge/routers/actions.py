"""Confirmation gate, Drive export & GitHub push endpoints: /api/actions/*."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from core import actions as core_actions
from gateway_approval import resolve_gateway_approval
from redaction import redact_text

router = APIRouter(prefix="/api/actions", tags=["actions"])


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _get_google_access_token() -> str:
    tok_path = _hermes_home() / "google_token.json"
    if not tok_path.exists():
        raise RuntimeError("google_token.json belum ditemukan di ~/.hermes/")
    data = json.loads(tok_path.read_text(encoding="utf-8"))
    token = str(data.get("token") or "").strip()
    refresh_token = str(data.get("refresh_token") or "").strip()
    client_id = str(data.get("client_id") or "").strip()
    client_secret = str(data.get("client_secret") or "").strip()
    token_uri = str(data.get("token_uri") or "https://oauth2.googleapis.com/token").strip()
    if refresh_token and client_id and client_secret:
        form = urllib.parse.urlencode({
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }).encode()
        try:
            req = urllib.request.Request(token_uri, data=form, method="POST")
            with urllib.request.urlopen(req, timeout=15) as r:
                refreshed = json.loads(r.read().decode())
                if refreshed.get("access_token"):
                    token = refreshed["access_token"]
                    data["token"] = token
                    tok_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass
    if not token:
        raise RuntimeError("Token Google Workspace tidak tersedia")
    return token


@router.get("/pending")
def get_pending_actions():
    return {"actions": core_actions.list_pending_actions()}


@router.post("/{action_id}/confirm")
async def post_confirm_action(action_id: str, request: Request, payload: Optional[dict[str, Any]] = Body(default=None)):
    surface = (request.headers.get("X-Action-Surface") or "web").strip().lower()
    body = payload or {}
    if action_id.startswith("gw__"):
        status, result = await resolve_gateway_approval(action_id[4:], "approve")
        if status >= 400:
            return JSONResponse(status_code=status, content=result)
        return {"status": "approved", "action_id": action_id, "executed": True, "result": result}
    try:
        res = core_actions.confirm_action(
            action_id,
            surface=surface,
            selected_ids=body.get("selected_ids"),
            edited_contents=body.get("edited_contents"),
        )
    except KeyError:
        return _err(404, "not_found", f"Pending action {action_id} tidak ditemukan")
    except PermissionError as exc:
        return _err(403, "forbidden", str(exc))
    if res["status"] == "expired":
        return _err(409, "conflict", "Pending action sudah kedaluwarsa")
    if not res.get("executed") and res["status"] != "approved":
        return _err(409, "conflict", f"Pending action berstatus {res['status']}")
    return {"status": "approved", "action_id": action_id, "executed": True, "result": res.get("result")}


@router.post("/{action_id}/reject")
async def post_reject_action(action_id: str, request: Request):
    surface = (request.headers.get("X-Action-Surface") or "web").strip().lower()
    if action_id.startswith("gw__"):
        status, result = await resolve_gateway_approval(action_id[4:], "reject")
        if status >= 400:
            return JSONResponse(status_code=status, content=result)
        return {"status": "rejected", "action_id": action_id, "executed": False, "result": result}
    try:
        res = core_actions.reject_action(action_id, surface=surface)
    except KeyError:
        return _err(404, "not_found", f"Pending action {action_id} tidak ditemukan")
    except PermissionError as exc:
        return _err(403, "forbidden", str(exc))
    if res["status"] == "expired":
        return _err(409, "conflict", "Pending action sudah kedaluwarsa")
    return {"status": res["status"], "action_id": action_id, "executed": False}


@router.post("/export-drive")
def export_to_google_drive(payload: dict[str, Any]):
    title = str((payload or {}).get("title") or "Hermes Export").strip()
    content = str((payload or {}).get("content") or "")
    kind = str((payload or {}).get("kind") or "doc").strip().lower()
    if not content:
        return _err(400, "bad_request", "Konten export tidak boleh kosong")

    try:
        token = _get_google_access_token()
    except Exception as exc:
        return _err(400, "google_auth_error", redact_text(str(exc)))

    if kind == "sheet":
        target_mime = "application/vnd.google-apps.spreadsheet"
        src_mime = "text/csv; charset=utf-8"
    else:
        target_mime = "application/vnd.google-apps.document"
        src_mime = "text/plain; charset=utf-8"

    boundary = f"hermes_{uuid.uuid4().hex}"
    meta = json.dumps({"name": title, "mimeType": target_mime})
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{meta}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: {src_mime}\r\n\r\n"
        f"{content}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            created = json.loads(resp.read().decode("utf-8"))
        return {
            "id": created.get("id"),
            "name": created.get("name"),
            "web_view_link": created.get("webViewLink"),
        }
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        return _err(502, "drive_upload_failed", redact_text(detail))
    except Exception as exc:
        return _err(502, "drive_upload_failed", redact_text(str(exc)))


@router.post("/push-github")
def push_files_to_github(payload: dict[str, Any]):
    repo_path_raw = str((payload or {}).get("repo_path") or "").strip()
    files = (payload or {}).get("files") or []
    commit_msg = str((payload or {}).get("commit_message") or "chore: apply reviewed changes from Hermes").strip()
    if not repo_path_raw or not isinstance(files, list) or not files:
        return _err(400, "bad_request", "Field repo_path dan files wajib diisi")

    repo_root = Path(repo_path_raw).expanduser().resolve()
    if not (repo_root / ".git").exists():
        return _err(400, "bad_request", f"Bukan direktori git yang valid: {repo_root}")

    written: list[str] = []
    for f in files:
        rel = str((f or {}).get("path") or "").strip().lstrip("/")
        if not rel or ".." in Path(rel).parts:
            continue
        dest = (repo_root / rel).resolve()
        if not dest.is_relative_to(repo_root):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(str((f or {}).get("content") or ""), encoding="utf-8")
        written.append(rel)

    if not written:
        return _err(400, "bad_request", "Tidak ada file valid untuk di-commit")

    try:
        subprocess.run(["git", "-C", str(repo_root), "add", *written], check=True, capture_output=True, text=True, timeout=20)
        st = subprocess.run(["git", "-C", str(repo_root), "status", "--porcelain"], check=True, capture_output=True, text=True, timeout=15)
        if not st.stdout.strip():
            return {"pushed": False, "message": "Tidak ada perubahan baru untuk di-commit", "files": written}
        subprocess.run(["git", "-C", str(repo_root), "commit", "-m", commit_msg], check=True, capture_output=True, text=True, timeout=20)
        subprocess.run(["git", "-C", str(repo_root), "push"], check=True, capture_output=True, text=True, timeout=45)
        return {"pushed": True, "files": written, "commit_message": commit_msg}
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or exc.stdout or str(exc)).strip()[:240]
        return _err(500, "git_push_failed", redact_text(err))

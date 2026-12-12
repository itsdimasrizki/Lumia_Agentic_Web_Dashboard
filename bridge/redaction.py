"""Canonical redaction module for Hermes (D-06, U-09).

Applied at write time for:
  - logs/ (session logs & Python logging)
  - MEMORY.md / USER.md
  - ~/obsidian-vault/ (notes & distiller output)
  - SSE streams & error messages

Rules:
  1. Literal values from .env -> [REDACTED:<KEY_NAME>]
  2. Common token/key patterns (sk-..., ghp_..., Bearer ..., JWT) -> [REDACTED:token]
  3. OAuth URL parameters (code=..., state=...) -> [REDACTED:oauth]
  4. Private repo file content is NEVER written; only path, size, and sha256 hash.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Iterable, Mapping, Optional

# Ignore non-secret config values that happen to live in .env (paths, booleans, short ints)
_NON_SECRET_ENV_KEYS = frozenset({
    "OBSIDIAN_VAULT_PATH",
    "WORKSPACE_MCP_CREDENTIALS_DIR",
    "USER_GOOGLE_EMAIL",
    "TELEGRAM_ALLOWED_USERS",
    "TELEGRAM_HOME_CHANNEL",
    "HERMES_LLM_PROVIDER",
    "HERMES_MODEL_DEFAULT",
    "HERMES_MODEL_ESCALATION",
    "OPENAI_BASE_URL",
})

# Common token/secret patterns
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\b")
_BEARER_RE = re.compile(r"(?i)\b(Bearer)\s+([A-Za-z0-9._~+/=-]{8,})")
_GITHUB_TOKEN_RE = re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{12,}\b|\bgithub_pat_[A-Za-z0-9_]{16,}\b")
_SK_TOKEN_RE = re.compile(r"\bsk-(?:proj-|live-|test-|ant-)?[A-Za-z0-9_-]{12,}\b")
_OAUTH_PARAM_RE = re.compile(r"([?&;#])(code|state)=([^&\s#\"']+)", re.IGNORECASE)


def load_env_secrets(env_path: Optional[Path] = None) -> dict[str, str]:
    """Load non-trivial secret values from .env as {KEY: VALUE}."""
    target = env_path or (Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")) / ".env")
    secrets: dict[str, str] = {}
    if not target.exists():
        return secrets
    try:
        for raw_line in target.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip("\"\x27")
            if not key or key in _NON_SECRET_ENV_KEYS:
                continue
            if len(val) < 6:
                continue
            secrets[key] = val
    except OSError:
        return {}
    return secrets


def summarize_private_repo_file(path: str, content: str | bytes) -> str:
    """Return safe metadata-only summary for a private repo file (never raw content)."""
    raw = content.encode("utf-8", errors="replace") if isinstance(content, str) else content
    digest = hashlib.sha256(raw).hexdigest()[:16]
    return f"[REDACTED:private-repo path={path} size={len(raw)} sha256={digest}]"


def redact_text(
    text: str,
    *,
    env_secrets: Optional[Mapping[str, str]] = None,
    private_repo_blobs: Optional[Iterable[tuple[str, str]]] = None,
) -> str:
    """Redact secrets, tokens, OAuth params, and private repo contents from *text*."""
    if not text:
        return text

    result = text

    # 1. Replace private repo file contents first (before partial token matches alter them)
    if private_repo_blobs:
        for repo_path, repo_content in private_repo_blobs:
            if repo_content and repo_content in result:
                result = result.replace(repo_content, summarize_private_repo_file(repo_path, repo_content))

    # 2. Replace literal .env secret values (longest-first to avoid partial shadowing)
    secrets_map = env_secrets if env_secrets is not None else load_env_secrets()
    for key, val in sorted(secrets_map.items(), key=lambda kv: len(kv[1]), reverse=True):
        if val and val in result:
            result = result.replace(val, f"[REDACTED:{key}]")

    # 3. Redact OAuth query/fragment params (code=... & state=...)
    result = _OAUTH_PARAM_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}=[REDACTED:oauth]", result)

    # 4. Redact JWT, Bearer, GitHub PAT, sk-... tokens
    result = _JWT_RE.sub("[REDACTED:token]", result)
    result = _BEARER_RE.sub(lambda m: f"{m.group(1)} [REDACTED:token]", result)
    result = _GITHUB_TOKEN_RE.sub("[REDACTED:token]", result)
    result = _SK_TOKEN_RE.sub("[REDACTED:token]", result)

    return result


def write_redacted_file(
    path: Path,
    content: str,
    *,
    append: bool = False,
    env_secrets: Optional[Mapping[str, str]] = None,
    private_repo_blobs: Optional[Iterable[tuple[str, str]]] = None,
) -> Path:
    """Write or append *content* to *path* after passing through redact_text()."""
    safe = redact_text(content, env_secrets=env_secrets, private_repo_blobs=private_repo_blobs)
    path.parent.mkdir(parents=True, exist_ok=True)
    if append:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(safe)
    else:
        tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
        tmp.write_text(safe, encoding="utf-8")
        tmp.replace(path)
    return path


class RedactingLogFilter(logging.Filter):
    """Logging filter that redacts formatted messages and args before emission."""

    def __init__(self, env_secrets: Optional[Mapping[str, str]] = None):
        super().__init__()
        self._env_secrets = env_secrets

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_text(rendered, env_secrets=self._env_secrets)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True

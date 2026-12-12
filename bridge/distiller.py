"""Nightly session distiller (backend.md §13, D-06, T-021).

Reads ~/.hermes/logs/sessions/<YYYY-MM-DD>.log (redacted JSONL),
writes a daily summary to ~/obsidian-vault/01-Daily/<YYYY-MM-DD>.md
with relevant [[wikilinks]] and mandatory output redaction.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

try:
    from utils.redaction import redact_text, write_redacted_file
except ImportError:
    from redaction import redact_text, write_redacted_file

WIB = timezone(timedelta(hours=7))


def _hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def _vault_root() -> Path:
    return Path(os.environ.get("OBSIDIAN_VAULT_PATH") or (Path.home() / "obsidian-vault"))


def _discover_vault_notes(vault_root: Path) -> list[str]:
    """Return note stems from 00-Inbox, 02-Projects, 03-Knowledge for wikilink matching."""
    stems: list[str] = []
    for sub in ("00-Inbox", "02-Projects", "03-Knowledge"):
        folder = vault_root / sub
        if not folder.exists():
            continue
        for md in folder.rglob("*.md"):
            if md.stem and len(md.stem) >= 3:
                stems.append(md.stem)
    return sorted(set(stems), key=len, reverse=True)


def _apply_wikilinks(text: str, note_stems: list[str]) -> str:
    if not text or not note_stems:
        return text
    out = text
    for stem in note_stems:
        # Avoid double-wrapping already-linked [[stem]]
        pattern = re.compile(rf"(?<!\[\[)(?<!\w){re.escape(stem)}(?!\w)(?!\]\])", re.IGNORECASE)
        out = pattern.sub(f"[[{stem}]]", out, count=1)
    return out


def _snippet(text: str, limit: int = 160) -> str:
    one_line = " ".join((text or "").split())
    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 3] + "..."


def distill_day(
    *,
    date_str: Optional[str] = None,
    hermes_home: Optional[Path] = None,
    vault_root: Optional[Path] = None,
    skip_empty: bool = False,
) -> Optional[Path]:
    """Distill logs/sessions/<date>.log into <vault_root>/01-Daily/<date>.md."""
    hh = hermes_home or _hermes_home()
    vr = vault_root or _vault_root()
    target_date = date_str or datetime.now(WIB).strftime("%Y-%m-%d")

    session_log = hh / "logs" / "sessions" / f"{target_date}.log"
    daily_path = vr / "01-Daily" / f"{target_date}.md"

    records: list[dict[str, Any]] = []
    if session_log.exists():
        for raw in session_log.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                records.append({"agent_id": "unknown", "prompt": line, "response": "", "status": "raw"})

    if not records:
        if skip_empty:
            return None
        body = (
            f"# Catatan Harian — {target_date}\n\n"
            f"Tidak ada aktivitas pada {target_date}.\n"
        )
        return write_redacted_file(daily_path, body)

    note_stems = _discover_vault_notes(vr)
    by_agent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_agent[str(rec.get("agent_id") or "agent-lead-01")].append(rec)

    lines = [
        f"# Catatan Harian — {target_date}",
        "",
        f"Ringkasan aktivitas otomatis ({len(records)} interaksi dari {len(by_agent)} agent).",
        "",
    ]

    for agent_id, items in sorted(by_agent.items()):
        lines.append(f"## {agent_id} ({len(items)} interaksi)")
        for it in items:
            ts = str(it.get("ts") or "")
            prompt_safe = _apply_wikilinks(_snippet(redact_text(str(it.get("prompt") or ""))), note_stems)
            resp_safe = _apply_wikilinks(_snippet(redact_text(str(it.get("response") or ""))), note_stems)
            status = str(it.get("status") or "ok")
            lines.append(f"- `{ts}` [{status}] **Prompt:** {prompt_safe}")
            if resp_safe:
                lines.append(f"  - **Ringkasan:** {resp_safe}")
        lines.append("")

    content = "\n".join(lines).rstrip() + "\n"
    return write_redacted_file(daily_path, content)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Hermes Nightly Distiller")
    parser.add_argument("--date", help="Target date YYYY-MM-DD (default: today WIB)")
    parser.add_argument("--skip-empty", action="store_true", help="Skip writing daily note when there is no activity")
    args = parser.parse_args(argv)
    out = distill_day(date_str=args.date, skip_empty=args.skip_empty)
    print(f"Distilled to {out}" if out else "No activity; skipped daily note")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

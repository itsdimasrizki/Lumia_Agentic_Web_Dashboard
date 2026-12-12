"""Skip `hermes capture-summary` when today has zero activity in state.db or session logs."""
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

WIB = timezone(timedelta(hours=7))
now_wib = datetime.now(WIB)
today_str = now_wib.strftime("%Y-%m-%d")
today_start = now_wib.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

hermes_home = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))
vault = Path(os.environ.get("OBSIDIAN_VAULT_PATH") or (Path.home() / "obsidian-vault"))

has_activity = False
log_file = hermes_home / "logs" / "sessions" / f"{today_str}.log"
if log_file.exists() and log_file.stat().st_size > 0:
    has_activity = True

db_path = hermes_home / "state.db"
if not has_activity and db_path.exists():
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cnt = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE COALESCE(last_activity_at, started_at) >= ? AND (COALESCE(input_tokens,0) + COALESCE(output_tokens,0)) > 0",
            (today_start,),
        ).fetchone()[0]
        conn.close()
        if cnt > 0:
            has_activity = True
    except Exception:
        pass

if not has_activity:
    print(f"No activity on {today_str}; skipping capture-summary")
    raise SystemExit(0)

out_path = vault / "01-Daily" / f"{today_str}.md"
subprocess.run(["/usr/bin/hermes", "capture-summary", "--output", str(out_path)], check=False)

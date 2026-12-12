import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERMES_AGENT_DIR = Path("/home/wortellemez/.hermes/hermes-agent")
sys.path.insert(0, str(HERMES_AGENT_DIR))

from gateway.session_usage_ledger import record_turn_artifacts  # noqa: E402


class SessionUsageLedgerTests(unittest.TestCase):
    def test_single_turn_writes_redacted_session_line_and_usage_entry(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            hh = Path(tmpdir) / ".hermes"
            hh.mkdir()
            (hh / ".env").write_text("OPENAI_API_KEY=secret-abc-123456\n", encoding="utf-8")
            old_hh = os.environ.get("HERMES_HOME")
            os.environ["HERMES_HOME"] = str(hh)
            try:
                now = datetime(2026, 12, 3, 16, 15, 0, tzinfo=timezone.utc)
                log_path, usage_path = record_turn_artifacts(
                    hook_ctx={
                        "session_id": "sess-1",
                        "platform": "telegram",
                        "message": "tolong cek repo pakai key secret-abc-123456",
                        "routed_agent_id": "agent-dev-01",
                        "route_mode": "direct",
                    },
                    agent_result={
                        "session_id": "sess-1",
                        "model": "gpt-test",
                        "provider": "openai",
                        "input_tokens": 120,
                        "output_tokens": 45,
                        "estimated_cost_usd": 0.0012,
                        "api_calls": 1,
                    },
                    response="ok done sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
                    now=now,
                )
                lines = log_path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 1)
                rec = json.loads(lines[0])
                self.assertEqual(rec["agent_id"], "agent-dev-01")
                self.assertNotIn("secret-abc-123456", lines[0])
                self.assertIn("[REDACTED:OPENAI_API_KEY]", lines[0])
                self.assertIn("[REDACTED:token]", lines[0])

                ledger = json.loads(usage_path.read_text(encoding="utf-8"))
                self.assertEqual(len(ledger["entries"]), 1)
                self.assertEqual(ledger["entries"][0]["agent_id"], "agent-dev-01")
                self.assertEqual(ledger["totals_by_agent"]["agent-dev-01"]["input_tokens"], 120)
                self.assertEqual(ledger["totals_by_agent"]["agent-dev-01"]["output_tokens"], 45)
            finally:
                if old_hh is None:
                    os.environ.pop("HERMES_HOME", None)
                else:
                    os.environ["HERMES_HOME"] = old_hh

    def test_delegated_turn_writes_entry_per_involved_agent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            hh = Path(tmpdir) / ".hermes"
            hh.mkdir()
            db_path = hh / "state.db"
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """CREATE TABLE sessions (
                    id TEXT PRIMARY KEY, parent_session_id TEXT, model TEXT, billing_provider TEXT,
                    input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
                    cache_write_tokens INTEGER, estimated_cost_usd REAL, api_call_count INTEGER
                )"""
            )
            conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("sess-lead", None, "gpt-lead", "openai", 80, 20, 0, 0, 0.0005, 1))
            conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("sess-child", "sess-lead", "gpt-worker", "openai", 300, 110, 0, 0, 0.0020, 2))
            conn.commit()
            conn.close()

            old_hh = os.environ.get("HERMES_HOME")
            os.environ["HERMES_HOME"] = str(hh)
            try:
                now = datetime(2026, 12, 3, 16, 16, 0, tzinfo=timezone.utc)
                log_path, usage_path = record_turn_artifacts(
                    hook_ctx={
                        "session_id": "sess-lead",
                        "platform": "web",
                        "message": "cek repo github",
                        "routed_agent_id": "agent-dev-01",
                        "route_mode": "direct",
                    },
                    agent_result={"session_id": "sess-lead", "model": "gpt-lead", "provider": "openai"},
                    response="beres",
                    now=now,
                )
                self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 1)
                ledger = json.loads(usage_path.read_text(encoding="utf-8"))
                self.assertEqual(len(ledger["entries"]), 2)
                agents = {e["agent_id"] for e in ledger["entries"]}
                self.assertEqual(agents, {"agent-lead-01", "agent-dev-01"})
                self.assertEqual(ledger["totals_by_agent"]["agent-lead-01"]["input_tokens"], 80)
                self.assertEqual(ledger["totals_by_agent"]["agent-dev-01"]["input_tokens"], 300)
            finally:
                if old_hh is None:
                    os.environ.pop("HERMES_HOME", None)
                else:
                    os.environ["HERMES_HOME"] = old_hh


if __name__ == "__main__":
    unittest.main(verbosity=2)

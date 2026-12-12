import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import scheduler_runner as sr  # noqa: E402


class SchedulerRunnerTests(unittest.TestCase):
    def test_cron_matches_and_runs_due_job_once(self):
        wib = ZoneInfo("Asia/Jakarta")
        dt_due = datetime(2026, 12, 3, 23, 0, tzinfo=wib)
        dt_not_due = datetime(2026, 12, 3, 22, 59, tzinfo=wib)
        self.assertTrue(sr.cron_matches("0 23 * * *", dt_due))
        self.assertFalse(sr.cron_matches("0 23 * * *", dt_not_due))

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            hh = tmp / ".hermes"
            hh.mkdir()
            cfg = hh / "config.yaml"
            cfg.write_text(
                "scheduler:\n"
                "  distiller:\n"
                "    cron: \"0 23 * * *\"\n"
                "    timezone: \"Asia/Jakarta\"\n"
                "    agent: \"agent-automasi-01\"\n"
                "    command: \"echo ok\"\n",
                encoding="utf-8",
            )
            calls = []
            notifs = []
            res = sr.run_due_jobs(
                config_path=cfg,
                hermes_home=hh,
                now=dt_due,
                runner=lambda args: calls.append(args) or subprocess.CompletedProcess(args, 0, stdout="ok", stderr=""),
                notifier=lambda msg: notifs.append(msg) or True,
            )
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["status"], "ok")
            self.assertEqual(res[0]["agent_id"], "agent-automasi-01")
            self.assertEqual(len(calls), 1)
            self.assertEqual(notifs, [])

    def test_failed_job_logs_once_notifies_once_no_retry(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            hh = tmp / ".hermes"
            hh.mkdir()
            calls = []
            notifs = []

            def failing_runner(args):
                calls.append(args)
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="boom with sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz")

            res = sr.run_job(
                "broken_job",
                {"command": "false", "agent": "agent-automasi-01", "timezone": "Asia/Jakarta"},
                hermes_home=hh,
                runner=failing_runner,
                notifier=lambda msg: notifs.append(msg) or True,
                now=datetime(2026, 12, 3, 23, 0, tzinfo=ZoneInfo("Asia/Jakarta")),
            )
            self.assertEqual(res["status"], "failed")
            # Executed exactly once (no retry)
            self.assertEqual(len(calls), 1)
            # Notified Telegram exactly once, redacted
            self.assertEqual(len(notifs), 1)
            self.assertIn("[REDACTED:token]", notifs[0])
            self.assertNotIn("sk-proj-", notifs[0])
            # Logged exactly once to logs/scheduler/<date>.log
            log_file = hh / "logs" / "scheduler" / "2026-12-03.log"
            lines = log_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            rec = json.loads(lines[0])
            self.assertEqual(rec["status"], "failed")
            self.assertNotIn("sk-proj-", lines[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)

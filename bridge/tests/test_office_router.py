import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402


class OfficeRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        (self.hh / "logs" / "sessions").mkdir(parents=True)
        (self.hh / "state").mkdir(parents=True)
        (self.hh / "ui-teams.json").write_text(
            json.dumps({
                "schema_version": 2,
                "agents": [
                    {"id": "agent-lead-01", "is_lead": True, "name": "Lead"},
                    {"id": "agent-dev-01", "is_lead": False, "name": "Dev"},
                ],
            }),
            encoding="utf-8",
        )
        (self.hh / "state" / "active_agents.json").write_text(
            json.dumps({"agent-dev-01": "Mengecek repo"}),
            encoding="utf-8",
        )
        today = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
        (self.hh / "logs" / "sessions" / f"{today}.log").write_text(
            json.dumps({
                "ts": "2026-12-03T18:00:00+07:00",
                "agent_id": "agent-dev-01",
                "prompt": "cek repo pakai token sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
                "response": "beres",
            }) + "\n",
            encoding="utf-8",
        )
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-office"
        self.headers = {"X-Bridge-Secret": "test-secret-office"}
        self.client = TestClient(main.app)

    def tearDown(self):
        if self._old_hh is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._old_hh
        if self._old_secret is None:
            os.environ.pop("BRIDGE_SECRET", None)
        else:
            os.environ["BRIDGE_SECRET"] = self._old_secret
        self.tmp.cleanup()

    def test_office_stream_emits_status_service_and_redacted_log(self):
        r = self.client.get("/api/office/stream?once=true", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/event-stream", r.headers["content-type"])
        body = r.text
        self.assertIn("event: status", body)
        self.assertIn("\"state\": \"working\"", body)
        self.assertIn("\"state\": \"resting\"", body)
        self.assertIn("event: service", body)
        self.assertIn("\"name\": \"hermes-bridge\"", body)
        self.assertIn("event: log", body)
        self.assertIn("[REDACTED:token]", body)
        self.assertNotIn("sk-proj-", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)

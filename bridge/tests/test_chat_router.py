import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402
from routers import chat as chat_router  # noqa: E402

SAMPLE_TEAMS = {
    "schema_version": 2,
    "agents": [
        {
            "id": "agent-lead-01",
            "is_lead": True,
            "name": "Lead",
            "avatar_url": "/uploads/avatars/lead.png",
            "routing_keywords": [],
            "invoked_by": ["user"],
            "dm_allowed": True,
        },
        {
            "id": "agent-dev-01",
            "is_lead": False,
            "name": "Dev dan Project",
            "avatar_url": "/uploads/avatars/dev.png",
            "routing_keywords": ["repo", "github", "push"],
            "invoked_by": ["lead", "user"],
            "dm_allowed": True,
        },
        {
            "id": "agent-automasi-01",
            "is_lead": False,
            "name": "Automasi Harian",
            "avatar_url": "/uploads/avatars/automasi.png",
            "routing_keywords": [],
            "invoked_by": ["scheduler"],
            "dm_allowed": False,
        },
        {
            "id": "agent-escalation-01",
            "is_lead": False,
            "name": "Escalation dan Umum",
            "avatar_url": "/uploads/avatars/escalation.png",
            "routing_keywords": [],
            "invoked_by": ["lead"],
            "dm_allowed": False,
        },
    ],
}


class ChatRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        (self.hh / "ui-teams.json").write_text(json.dumps(SAMPLE_TEAMS), encoding="utf-8")
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        self._old_backend = chat_router._STREAM_BACKEND
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-chat"
        self.headers = {"X-Bridge-Secret": "test-secret-chat"}
        self.client = TestClient(main.app)

    def tearDown(self):
        chat_router._STREAM_BACKEND = self._old_backend
        if self._old_hh is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._old_hh
        if self._old_secret is None:
            os.environ.pop("BRIDGE_SECRET", None)
        else:
            os.environ["BRIDGE_SECRET"] = self._old_secret
        self.tmp.cleanup()

    def test_group_and_dm_streaming_with_pending_action(self):
        async def fake_stream(*, session_id, message, target_agent, mode):
            yield {
                "event": "message",
                "data": {
                    "agent_id": target_agent["id"],
                    "avatar_url": target_agent.get("avatar_url", ""),
                    "text_delta": "Siap push repo sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
                },
            }
            yield {
                "event": "pending_action",
                "data": {"kind": "github_push", "summary": "Push branch main"},
            }
            yield {"event": "done", "data": {"usage": {"input_tokens": 50, "output_tokens": 25}}}

        chat_router._STREAM_BACKEND = fake_stream

        # Create session
        r_ses = self.client.post("/api/sessions", headers=self.headers, json={"title": "Test Group"})
        self.assertEqual(r_ses.status_code, 201)
        sid = r_ses.json()["session_id"]

        # Group chat stream
        r_grp = self.client.post(
            "/api/chat/group",
            headers=self.headers,
            json={"session_id": sid, "message": "tolong push repo github"},
        )
        self.assertEqual(r_grp.status_code, 200)
        self.assertIn("text/event-stream", r_grp.headers["content-type"])
        sse_text = r_grp.text
        self.assertIn("event: delegation", sse_text)
        self.assertIn("\"to_agent_id\": \"agent-dev-01\"", sse_text)
        self.assertIn("event: message", sse_text)
        self.assertIn("[REDACTED:token]", sse_text)
        self.assertNotIn("sk-proj-", sse_text)
        self.assertIn("event: pending_action", sse_text)
        self.assertIn("\"kind\": \"github_push\"", sse_text)
        self.assertIn("event: done", sse_text)

        # DM to allowed agent
        r_dm = self.client.post(
            "/api/chat/dm/agent-dev-01",
            headers=self.headers,
            json={"session_id": sid, "message": "cek status"},
        )
        self.assertEqual(r_dm.status_code, 200)
        self.assertIn("event: message", r_dm.text)
        self.assertIn("event: done", r_dm.text)

        # Session history recorded
        r_hist = self.client.get(f"/api/sessions/{sid}", headers=self.headers)
        self.assertEqual(r_hist.status_code, 200)
        self.assertGreaterEqual(len(r_hist.json()["messages"]), 2)

    def test_dm_to_non_user_invoked_agent_rejected_403(self):
        for forbidden_id in ("agent-automasi-01", "agent-escalation-01"):
            r = self.client.post(
                f"/api/chat/dm/{forbidden_id}",
                headers=self.headers,
                json={"message": "halo"},
            )
            self.assertEqual(r.status_code, 403, f"DM to {forbidden_id} must return 403")
            self.assertEqual(r.json()["error"]["code"], "forbidden")


if __name__ == "__main__":
    unittest.main(verbosity=2)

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
            "id": "agent-akademik-01",
            "is_lead": False,
            "handle": "Kampus",
            "name": "Kampus",
            "avatar_url": "/uploads/avatars/kampus.png",
            "routing_keywords": ["grading", "aslab"],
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
        async def fake_stream(*, session_id, message, target_agent, mode, session_context=""):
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

    def test_session_transcript_contains_previous_turns(self):
        sid = "ses_ctx"
        chat_router._append_session_message(sid, "user", "jawaban B")
        chat_router._append_session_message(sid, "assistant", "Pertanyaan A?", agent_id="agent-lead-01")

        transcript = chat_router._session_transcript(sid)
        self.assertIn("Pertanyaan A?", transcript)
        self.assertIn("jawaban B", transcript)
        self.assertIn("@agent-lead-01", transcript)

    def test_group_turn_passes_cross_agent_context(self):
        captured = {}

        async def fake_stream(*, session_id, message, target_agent, mode, session_context=""):
            captured["context"] = session_context
            yield {"event": "done", "data": {"usage": {"input_tokens": 0, "output_tokens": 0}}}

        chat_router._STREAM_BACKEND = fake_stream
        r_ses = self.client.post("/api/sessions", headers=self.headers, json={"title": "Ctx"})
        sid = r_ses.json()["session_id"]
        chat_router._append_session_message(sid, "assistant", "Konteks sebelumnya", agent_id="agent-lead-01")

        r = self.client.post(
            "/api/chat/group",
            headers=self.headers,
            json={"session_id": sid, "message": "tolong cek repo github"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("Konteks sebelumnya", captured["context"])

    def test_gateway_approval_details_pass_through(self):
        async def fake_stream(*, session_id, message, target_agent, mode, session_context=""):
            yield {
                "event": "pending_action",
                "data": {
                    "action_id": "gw__run_abc",
                    "kind": "gateway_approval",
                    "summary": "Write to protected agent-instruction file(s): SOUL.md",
                    "details": "Write to protected agent-instruction file(s): SOUL.md\n\n<write to SOUL.md>",
                    "expires_at": "",
                },
            }
            yield {"event": "done", "data": {"usage": {"input_tokens": 0, "output_tokens": 0}}}

        chat_router._STREAM_BACKEND = fake_stream
        r = self.client.post(
            "/api/chat/group",
            headers=self.headers,
            json={"message": "halo"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("gw__run_abc", r.text)
        self.assertIn("<write to SOUL.md>", r.text)

    def test_specialist_self_delegation_retries_once(self):
        calls = []

        async def fake_stream(*, session_id, message, target_agent, mode, session_context=""):
            calls.append((target_agent["id"], message))
            if target_agent["id"] == "agent-lead-01":
                yield {"event": "message", "data": {"agent_id": target_agent["id"], "text_delta": "DELEGATE: @Kampus | grading"}}
            elif "Jangan mendelegasikan" not in message:
                yield {"event": "message", "data": {"agent_id": target_agent["id"], "text_delta": "DELEGATE: @Kampus | grading"}}
            else:
                yield {"event": "message", "data": {"agent_id": target_agent["id"], "text_delta": "grading selesai"}}
            yield {"event": "done", "data": {"usage": {"input_tokens": 1, "output_tokens": 1}}}

        chat_router._STREAM_BACKEND = fake_stream
        r_ses = self.client.post("/api/sessions", headers=self.headers, json={"title": "Delegation retry"})
        sid = r_ses.json()["session_id"]

        r = self.client.post(
            "/api/chat/group",
            headers=self.headers,
            json={"session_id": sid, "message": "lanjutkan task ini"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("event: delegation", r.text)
        self.assertIn("Melanjutkan sendiri", r.text)
        self.assertIn("grading selesai", r.text)
        self.assertIn(("agent-akademik-01", "grading"), calls)
        self.assertTrue(
            any(aid == "agent-akademik-01" and "Jangan mendelegasikan" in msg for aid, msg in calls)
        )

        status = self.client.get(f"/api/sessions/{sid}", headers=self.headers)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["run"]["status"], "completed")

    def test_initial_specialist_self_delegation_retries(self):
        calls = []

        async def fake_stream(*, session_id, message, target_agent, mode, session_context=""):
            calls.append((target_agent["id"], message))
            if "Jangan mendelegasikan" not in message:
                yield {"event": "message", "data": {"agent_id": target_agent["id"], "text_delta": "DELEGATE: @Kampus | grading"}}
            else:
                yield {"event": "message", "data": {"agent_id": target_agent["id"], "text_delta": "grading selesai"}}
            yield {"event": "done", "data": {"usage": {"input_tokens": 1, "output_tokens": 1}}}

        chat_router._STREAM_BACKEND = fake_stream
        r_ses = self.client.post("/api/sessions", headers=self.headers, json={"title": "Initial retry"})
        sid = r_ses.json()["session_id"]

        r = self.client.post(
            "/api/chat/group",
            headers=self.headers,
            json={"session_id": sid, "message": "grading praktikum"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("Melanjutkan sendiri", r.text)
        self.assertIn("grading selesai", r.text)
        self.assertTrue(
            any(aid == "agent-akademik-01" and "Jangan mendelegasikan" in msg for aid, msg in calls)
        )

    def test_upload_any_extension_with_text_excerpt_and_download(self):
        sid = "ses_upload"
        cpp = self.client.post(
            "/api/chat/attachments",
            headers=self.headers,
            data={"session_id": sid},
            files={"file": ("main.cpp", b"#include <iostream>\nint main() {}\n", "text/x-c++src")},
        )
        self.assertEqual(cpp.status_code, 200)
        cpp_body = cpp.json()
        self.assertFalse(cpp_body["is_image"])
        self.assertIn("iostream", cpp_body["text_excerpt"])
        self.assertTrue(Path(cpp_body["path"]).exists())

        zip_resp = self.client.post(
            "/api/chat/attachments",
            headers=self.headers,
            data={"session_id": sid},
            files={"file": ("archive.zip", b"PK\x03\x04\x00\x00payload", "application/zip")},
        )
        self.assertEqual(zip_resp.status_code, 200)
        zip_body = zip_resp.json()
        self.assertFalse(zip_body["is_image"])
        self.assertEqual(zip_body["text_excerpt"], "")

        download = self.client.get(zip_body["url"], headers=self.headers)
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment", download.headers.get("content-disposition", ""))
        self.assertEqual(download.content, b"PK\x03\x04\x00\x00payload")

    def test_upload_strips_path_from_filename(self):
        r = self.client.post(
            "/api/chat/attachments",
            headers=self.headers,
            data={"session_id": "ses_upload"},
            files={"file": ("../../evil.cpp", b"int x;\n", "text/plain")},
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["filename"], "evil.cpp")
        self.assertTrue(body["path"].startswith(str(self.hh / "uploads" / "chat")))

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

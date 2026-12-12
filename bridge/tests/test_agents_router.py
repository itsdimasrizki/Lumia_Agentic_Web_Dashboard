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

SAMPLE_SOUL = """# SOUL

<!-- HERMES:MANUAL:BEGIN -->
Kepribadian inti Hermes yang tidak boleh disentuh.
<!-- HERMES:MANUAL:END -->

<!-- HERMES:ROSTER:BEGIN -->
placeholder
<!-- HERMES:ROSTER:END -->
"""

SAMPLE_TEAMS = {
    "schema_version": 2,
    "agents": [
        {
            "id": "agent-lead-01",
            "is_lead": True,
            "name": "Lead",
            "handle": "@Lead",
            "role": "Orkestrator",
            "model": "default",
            "thinking_mode": True,
            "routing_keywords": [],
            "invoked_by": ["user"],
            "dm_allowed": True,
        }
    ],
}


class AgentsRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        (self.hh / "SOUL.md").write_text(SAMPLE_SOUL, encoding="utf-8")
        (self.hh / "ui-teams.json").write_text(json.dumps(SAMPLE_TEAMS, indent=2), encoding="utf-8")
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-agents"
        self.headers = {"X-Bridge-Secret": "test-secret-agents"}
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

    def test_create_update_avatar_delete_updates_roster_and_preserves_manual(self):
        # Create agent
        r_create = self.client.post(
            "/api/agents",
            headers=self.headers,
            json={
                "name": "Research Bot",
                "role": "Riset",
                "routing_keywords": ["riset", "paper"],
                "allowed_mcps": [{"name": "fetch", "mode": "ro"}],
            },
        )
        self.assertEqual(r_create.status_code, 201)
        aid = r_create.json()["id"]
        etag = r_create.headers["ETag"]

        # Verify ui-teams.json & SOUL.md ROSTER updated, MANUAL untouched
        teams = json.loads((self.hh / "ui-teams.json").read_text(encoding="utf-8"))
        self.assertEqual(len(teams["agents"]), 2)
        soul = (self.hh / "SOUL.md").read_text(encoding="utf-8")
        self.assertIn("Kepribadian inti Hermes yang tidak boleh disentuh.", soul)
        self.assertIn("Research Bot", soul)
        self.assertIn("riset, paper", soul)

        # Update with valid If-Match
        r_upd = self.client.put(
            f"/api/agents/{aid}",
            headers={**self.headers, "If-Match": etag},
            json={"role": "Riset Mendalam"},
        )
        self.assertEqual(r_upd.status_code, 200)
        new_etag = r_upd.headers["ETag"]

        # Upload avatar
        r_av = self.client.post(
            f"/api/agents/{aid}/avatar",
            headers=self.headers,
            files={"file": ("pp.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        )
        self.assertEqual(r_av.status_code, 200)
        self.assertEqual(r_av.json()["avatar_url"], f"/uploads/avatars/{aid}.png")
        self.assertTrue((self.hh / "uploads" / "avatars" / f"{aid}.png").exists())

        # Lead cannot be deleted
        r_lead = self.client.get("/api/agents", headers=self.headers)
        latest_etag = r_lead.headers["ETag"]
        r_del_lead = self.client.delete(
            "/api/agents/agent-lead-01",
            headers={**self.headers, "If-Match": latest_etag},
        )
        self.assertEqual(r_del_lead.status_code, 403)

        # Delete custom agent
        r_del = self.client.delete(
            f"/api/agents/{aid}",
            headers={**self.headers, "If-Match": latest_etag},
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertNotIn("Research Bot", (self.hh / "SOUL.md").read_text(encoding="utf-8"))

    def test_corrupt_soul_marker_returns_409_and_does_not_mutate(self):
        broken_soul = "# SOUL\n<!-- HERMES:MANUAL:BEGIN -->\nhi\n<!-- HERMES:MANUAL:END -->\n"
        (self.hh / "SOUL.md").write_text(broken_soul, encoding="utf-8")

        r = self.client.post(
            "/api/agents",
            headers=self.headers,
            json={"name": "Broken Test"},
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "conflict")
        # Neither SOUL.md nor ui-teams.json should be altered
        self.assertEqual((self.hh / "SOUL.md").read_text(encoding="utf-8"), broken_soul)
        teams = json.loads((self.hh / "ui-teams.json").read_text(encoding="utf-8"))
        self.assertEqual(len(teams["agents"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

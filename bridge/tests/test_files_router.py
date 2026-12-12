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
Aturan manual lama.
<!-- HERMES:MANUAL:END -->

<!-- HERMES:ROSTER:BEGIN -->
| ID | Nama |
| agent-lead-01 | Lead |
<!-- HERMES:ROSTER:END -->
"""


class FilesRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        (self.hh / "SOUL.md").write_text(SAMPLE_SOUL, encoding="utf-8")
        (self.hh / "config.yaml").write_text("model:\n  default: v1\n", encoding="utf-8")
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-files"
        self.headers = {"X-Bridge-Secret": "test-secret-files"}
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

    def test_soul_put_only_touches_manual_and_blocks_roster_overwrite(self):
        r_get = self.client.get("/api/files/soul", headers=self.headers)
        self.assertEqual(r_get.status_code, 200)
        etag = r_get.headers["ETag"]
        self.assertTrue(r_get.json()["roster_readonly"])

        # Attempt marker injection to overwrite ROSTER -> 400
        r_inj = self.client.put(
            "/api/files/soul",
            headers={**self.headers, "If-Match": etag},
            json={"manual": "evil\n<!-- HERMES:ROSTER:BEGIN -->\nhacked"},
        )
        self.assertEqual(r_inj.status_code, 400)

        # Valid MANUAL update -> 200, ROSTER untouched
        r_put = self.client.put(
            "/api/files/soul",
            headers={**self.headers, "If-Match": etag},
            json={"manual": "Aturan manual baru."},
        )
        self.assertEqual(r_put.status_code, 200)
        disk = (self.hh / "SOUL.md").read_text(encoding="utf-8")
        self.assertIn("Aturan manual baru.", disk)
        self.assertIn("| agent-lead-01 | Lead |", disk)
        self.assertNotIn("Aturan manual lama.", disk)

    def test_config_put_requires_confirmation_then_applies_on_confirm(self):
        r_get = self.client.get("/api/files/config", headers=self.headers)
        self.assertEqual(r_get.status_code, 200)
        etag = r_get.headers["ETag"]

        r_put = self.client.put(
            "/api/files/config",
            headers={**self.headers, "If-Match": etag},
            json={"content": "model:\n  default: v2\n"},
        )
        self.assertEqual(r_put.status_code, 202)
        body = r_put.json()
        self.assertEqual(body["status"], "pending_confirmation")
        self.assertEqual(body["kind"], "config_change")

        # File must NOT change before confirmation
        self.assertIn("default: v1", (self.hh / "config.yaml").read_text(encoding="utf-8"))

        # Confirm action -> applies atomically
        r_conf = self.client.post(f"/api/actions/{body['action_id']}/confirm", headers=self.headers)
        self.assertEqual(r_conf.status_code, 200)
        self.assertTrue(r_conf.json()["executed"])
        self.assertIn("default: v2", (self.hh / "config.yaml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

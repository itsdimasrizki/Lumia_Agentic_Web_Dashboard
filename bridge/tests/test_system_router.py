import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402
from routers import system as system_router  # noqa: E402


class SystemRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        (self.hh / "cache").mkdir(parents=True)
        (self.hh / "cache" / "session_state.json").write_text("{}", encoding="utf-8")
        (self.hh / "cache" / "temp.bin").write_text("tmp", encoding="utf-8")
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-sys"
        self.headers = {"X-Bridge-Secret": "test-secret-sys"}
        self.client = TestClient(main.app)

    def tearDown(self):
        for k, v in (("HERMES_HOME", self._old_hh), ("BRIDGE_SECRET", self._old_secret)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_restart_whitelist_and_confirmation_and_bridge_last(self):
        # Non-whitelisted service rejected 403
        r_bad = self.client.post("/api/system/restart/ssh", headers=self.headers)
        self.assertEqual(r_bad.status_code, 403)

        # Whitelisted service returns 202 pending_confirmation
        r_one = self.client.post("/api/system/restart/tailscaled", headers=self.headers)
        self.assertEqual(r_one.status_code, 202)
        self.assertEqual(r_one.json()["kind"], "service_restart")

        # restart-all returns 202 and executes hermes-bridge LAST
        r_all = self.client.post("/api/system/restart-all", headers=self.headers)
        self.assertEqual(r_all.status_code, 202)
        aid = r_all.json()["action_id"]

        called_order = []
        with patch.object(system_router, "_restart_one", side_effect=lambda s: called_order.append(s) or f"ok:{s}"):
            r_conf = self.client.post(f"/api/actions/{aid}/confirm", headers=self.headers)
            self.assertEqual(r_conf.status_code, 200)
            self.assertEqual(called_order[-1], "hermes-bridge")
            self.assertEqual(set(called_order), system_router.ALLOWED_SERVICES)

    def test_clear_cache_preserves_session_state(self):
        r = self.client.post("/api/system/clear-cache", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["cleared_files"], 1)
        self.assertTrue((self.hh / "cache" / "session_state.json").exists())
        self.assertFalse((self.hh / "cache" / "temp.bin").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

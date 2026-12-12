import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402
from core import actions as core_actions  # noqa: E402


class ActionsRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-xyz"
        self.headers = {"X-Bridge-Secret": "test-secret-xyz"}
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

    def test_enqueue_returns_202_and_confirm_reject_work(self):
        executed = []
        core_actions.register_executor("config_change", lambda rec: executed.append(rec["action_id"]) or "applied")

        resp = core_actions.enqueue_pending_action(
            action_class="config_change",
            summary="Update model alias",
            origin_surface="web",
        )
        self.assertEqual(resp.status_code, 202)
        import json
        body = json.loads(resp.body.decode("utf-8"))
        self.assertEqual(body["status"], "pending_confirmation")
        aid = body["action_id"]

        # Listed in GET /api/actions/pending
        r_list = self.client.get("/api/actions/pending", headers=self.headers)
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual([a["action_id"] for a in r_list.json()["actions"]], [aid])

        # Confirm from web -> 200 & executed
        r_ok = self.client.post(f"/api/actions/{aid}/confirm", headers=self.headers)
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["executed"])
        self.assertEqual(executed, [aid])

        # Reject flow
        resp2 = core_actions.enqueue_pending_action(
            action_class="service_restart",
            summary="Restart gateway",
            origin_surface="web",
        )
        aid2 = json.loads(resp2.body.decode("utf-8"))["action_id"]
        r_rej = self.client.post(f"/api/actions/{aid2}/reject", headers=self.headers)
        self.assertEqual(r_rej.status_code, 200)
        self.assertEqual(r_rej.json()["status"], "rejected")
        self.assertFalse(r_rej.json()["executed"])

    def test_gw_run_confirm_and_reject_forward_to_gateway(self):
        with patch(
            "routers.actions.resolve_gateway_approval",
            new=AsyncMock(return_value=(200, {"ok": True, "run_id": "run_abc", "decision": "approve"})),
        ) as resolve:
            r = self.client.post("/api/actions/gw__run_abc/confirm", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["executed"])
        resolve.assert_awaited_once_with("run_abc", "approve")

        with patch(
            "routers.actions.resolve_gateway_approval",
            new=AsyncMock(return_value=(200, {"ok": True, "run_id": "run_abc", "decision": "reject"})),
        ) as resolve:
            r = self.client.post("/api/actions/gw__run_abc/reject", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["executed"])
        resolve.assert_awaited_once_with("run_abc", "reject")

    def test_gw_run_gateway_error_is_preserved(self):
        error_body = {"error": {"code": "approval_not_pending", "message": "Run has no pending approval"}}
        with patch(
            "routers.actions.resolve_gateway_approval",
            new=AsyncMock(return_value=(409, error_body)),
        ):
            r = self.client.post("/api/actions/gw__run_dead/confirm", headers=self.headers)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "approval_not_pending")

    def test_cross_surface_confirm_rejected_403(self):
        import json
        resp = core_actions.enqueue_pending_action(
            action_class="github_push",
            summary="Push main",
            origin_surface="telegram",
        )
        self.assertEqual(resp.status_code, 202)
        aid = json.loads(resp.body.decode("utf-8"))["action_id"]

        # Confirm from web (default surface) must be rejected with 403
        r_forbidden = self.client.post(f"/api/actions/{aid}/confirm", headers=self.headers)
        self.assertEqual(r_forbidden.status_code, 403)
        self.assertEqual(r_forbidden.json()["error"]["code"], "forbidden")


if __name__ == "__main__":
    unittest.main(verbosity=2)

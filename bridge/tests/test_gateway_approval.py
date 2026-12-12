import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import gateway_approval  # noqa: E402


def _async_client(resp: MagicMock, status_resp: MagicMock | None = None) -> tuple[MagicMock, AsyncMock]:
    client = AsyncMock()
    client.post.return_value = resp
    if status_resp is None:
        status_resp = MagicMock()
        status_resp.status_code = 404
    client.get.return_value = status_resp
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, client


class GatewayApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_key = os.environ.get("API_SERVER_KEY")
        os.environ["HERMES_HOME"] = self.tmp.name
        os.environ["API_SERVER_KEY"] = "test-key"

    def tearDown(self):
        for key, old in (("HERMES_HOME", self._old_hh), ("API_SERVER_KEY", self._old_key)):
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        self.tmp.cleanup()

    async def test_approve_sends_gateway_choice_once(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {}
        cm, client = _async_client(resp)

        with patch("gateway_approval.httpx.AsyncClient", return_value=cm):
            status, body = await gateway_approval.resolve_gateway_approval("run_1", "approve")

        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        client.post.assert_awaited_once()
        self.assertEqual(client.post.await_args.kwargs["json"], {"choice": "once"})

    async def test_reject_sends_gateway_choice_deny(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {}
        cm, client = _async_client(resp)

        with patch("gateway_approval.httpx.AsyncClient", return_value=cm):
            status, _ = await gateway_approval.resolve_gateway_approval("run_2", "reject")

        self.assertEqual(status, 200)
        self.assertEqual(client.post.await_args.kwargs["json"], {"choice": "deny"})

    async def test_authority_mode_sends_request_id_and_generation(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"run_id": "run_4", "resolved": 1}
        status_resp = MagicMock()
        status_resp.status_code = 200
        status_resp.json.return_value = {
            "execution_generation": 7,
            "pending_controls": [
                {"kind": "approval", "prompt_id": "req_1", "execution_generation": 7},
            ],
        }
        cm, client = _async_client(resp, status_resp)
        gateway_approval.remember_gateway_approval("run_4", "req_1")

        with patch("gateway_approval.httpx.AsyncClient", return_value=cm):
            status, _ = await gateway_approval.resolve_gateway_approval("run_4", "reject")

        self.assertEqual(status, 200)
        self.assertEqual(
            client.post.await_args.kwargs["json"],
            {"request_id": "req_1", "execution_generation": 7, "choice": "deny"},
        )

    async def test_gateway_error_code_is_preserved(self):
        resp = MagicMock()
        resp.status_code = 409
        resp.text = '{"error":{"code":"approval_not_pending","message":"none"}}'
        resp.json.return_value = {
            "error": {"code": "approval_not_pending", "message": "Run has no pending approval"}
        }
        cm, _ = _async_client(resp)

        with patch("gateway_approval.httpx.AsyncClient", return_value=cm):
            status, body = await gateway_approval.resolve_gateway_approval("run_3", "approve")

        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "approval_not_pending")


if __name__ == "__main__":
    unittest.main(verbosity=2)

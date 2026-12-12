import logging
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402
from routers import mcp as mcp_router  # noqa: E402


class UsageAndMcpRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        (self.hh / ".env").write_text(
            "OPENAI_API_KEY=sk-super-secret-value-123456\n", encoding="utf-8"
        )
        (self.hh / "config.yaml").write_text(
            "mcp_servers:\n  fetch:\n    command: uvx\n    args: [mcp-server-fetch]\n    lazy: true\n",
            encoding="utf-8",
        )
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        self._old_ex = mcp_router._EXCHANGE_TOKEN_FN
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-um"
        self.headers = {"X-Bridge-Secret": "test-secret-um"}
        self.client = TestClient(main.app)

    def tearDown(self):
        mcp_router._EXCHANGE_TOKEN_FN = self._old_ex
        with mcp_router._OAUTH_LOCK:
            mcp_router._OAUTH_STATES.clear()
        for k, v in (("HERMES_HOME", self._old_hh), ("BRIDGE_SECRET", self._old_secret)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_usage_env_masks_and_put_requires_confirmation(self):
        r_get = self.client.get("/api/usage/env", headers=self.headers)
        self.assertEqual(r_get.status_code, 200)
        self.assertNotIn("sk-super-secret-value-123456", r_get.text)
        keys = {item["key"]: item for item in r_get.json()["keys"]}
        self.assertEqual(keys["OPENAI_API_KEY"]["masked_value"], "sk-s...3456")
        etag = r_get.headers["ETag"]

        r_put = self.client.put(
            "/api/usage/env",
            headers={**self.headers, "If-Match": etag},
            json={"OPENAI_API_KEY": "sk-new-rotated-secret-999999"},
        )
        self.assertEqual(r_put.status_code, 202)
        body = r_put.json()
        self.assertEqual(body["kind"], "key_change")
        self.assertNotIn("sk-new-rotated-secret-999999", body["summary"])

        # Not applied before confirm
        self.assertIn("sk-super-secret-value-123456", (self.hh / ".env").read_text(encoding="utf-8"))

        r_conf = self.client.post(f"/api/actions/{body['action_id']}/confirm", headers=self.headers)
        self.assertEqual(r_conf.status_code, 200)
        self.assertIn("sk-new-rotated-secret-999999", (self.hh / ".env").read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE((self.hh / ".env").stat().st_mode), 0o600)

    def test_oauth_state_single_use_ttl_and_manual_url_not_logged(self):
        exchanged = []
        mcp_router._EXCHANGE_TOKEN_FN = lambda name, code, rec: exchanged.append((name, code)) or {}

        # Capture all logs
        captured_logs = []

        class ListHandler(logging.Handler):
            def emit(self, record):
                captured_logs.append(self.format(record))

        lh = ListHandler()
        logging.getLogger().addHandler(lh)
        try:
            r_re = self.client.post("/api/mcp/google-workspace/reauth", headers=self.headers)
            self.assertEqual(r_re.status_code, 200)
            state1 = r_re.json()["state"]

            # Public GET callback (no X-Bridge-Secret) works once
            r_cb1 = self.client.get(f"/api/mcp/oauth/callback?code=secret_code_1&state={state1}")
            self.assertEqual(r_cb1.status_code, 200)
            self.assertEqual(exchanged, [("google-workspace", "secret_code_1")])

            # Second use of same state must fail (single-use)
            r_cb2 = self.client.get(f"/api/mcp/oauth/callback?code=secret_code_1&state={state1}")
            self.assertEqual(r_cb2.status_code, 400)

            # Expired TTL state must fail
            expired_rec = mcp_router.create_oauth_state("google-workspace", ttl_seconds=1, now_ts=time.time() - 10)
            r_exp = self.client.get(f"/api/mcp/oauth/callback?code=c2&state={expired_rec['state']}")
            self.assertEqual(r_exp.status_code, 400)

            # Manual localhost URL paste via POST
            r_re2 = self.client.post("/api/mcp/google-workspace/reauth", headers=self.headers)
            state2 = r_re2.json()["state"]
            manual_url = f"http://localhost:8000/oauth2callback?code=manual_secret_code_999&state={state2}"
            r_post = self.client.post("/api/mcp/oauth/callback", headers=self.headers, json={"url": manual_url})
            self.assertEqual(r_post.status_code, 200)

            joined_logs = "\n".join(captured_logs)
            self.assertNotIn("manual_secret_code_999", joined_logs)
            self.assertNotIn(state2, joined_logs)
        finally:
            logging.getLogger().removeHandler(lh)


if __name__ == "__main__":
    unittest.main(verbosity=2)

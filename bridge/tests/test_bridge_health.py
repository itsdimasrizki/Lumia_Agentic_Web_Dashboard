import os
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402


class BridgeHealthTests(unittest.TestCase):
    def setUp(self):
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["BRIDGE_SECRET"] = "test-bridge-secret-123456"
        self.client = TestClient(main.app)

    def tearDown(self):
        if self._old_secret is None:
            os.environ.pop("BRIDGE_SECRET", None)
        else:
            os.environ["BRIDGE_SECRET"] = self._old_secret

    def test_missing_or_invalid_secret_rejected(self):
        r1 = self.client.get("/api/system/health")
        self.assertEqual(r1.status_code, 401)
        self.assertEqual(r1.json()["error"]["code"], "unauthorized")

        r2 = self.client.get("/api/system/health", headers={"X-Bridge-Secret": "wrong"})
        self.assertEqual(r2.status_code, 401)

    def test_valid_secret_returns_real_metrics(self):
        r = self.client.get("/api/system/health", headers={"X-Bridge-Secret": "test-bridge-secret-123456"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["ram"]["total_mb"], 0)
        self.assertGreater(body["disk"]["total_gb"], 0)
        self.assertIn("hermes-gateway", body["services"])
        self.assertIn("tailscaled", body["services"])
        self.assertIn("gateway_link", body)
        self.assertIsInstance(body["read_only"], bool)


if __name__ == "__main__":
    unittest.main(verbosity=2)

import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402


class MemoryRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.hh = self.root / ".hermes"
        self.vault = self.root / "obsidian-vault"
        self.outside = self.root / "outside_secret.txt"
        self.outside.write_text("TOP SECRET", encoding="utf-8")

        self.hh.mkdir()
        (self.vault / "01-Daily").mkdir(parents=True)
        (self.vault / "02-Projects").mkdir(parents=True)

        (self.vault / "01-Daily" / "2026-12-03.md").write_text(
            "Kerjain [[hermes]] #proyek\n", encoding="utf-8"
        )
        (self.vault / "02-Projects" / "hermes.md").write_text(
            "# Hermes #proyek\n", encoding="utf-8"
        )
        (self.vault / "02-Projects" / "hermes.sync-conflict-20261203-120000-ABCDEF.md").write_text(
            "conflict copy\n", encoding="utf-8"
        )
        # Symlink escaping vault
        (self.vault / "escape_link.md").symlink_to(self.outside)

        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_vault = os.environ.get("OBSIDIAN_VAULT_PATH")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["OBSIDIAN_VAULT_PATH"] = str(self.vault)
        os.environ["BRIDGE_SECRET"] = "test-secret-mem"
        self.headers = {"X-Bridge-Secret": "test-secret-mem"}
        self.client = TestClient(main.app)

    def tearDown(self):
        for k, v in (("HERMES_HOME", self._old_hh), ("OBSIDIAN_VAULT_PATH", self._old_vault), ("BRIDGE_SECRET", self._old_secret)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_traversal_and_symlink_escape_rejected(self):
        for bad in ("../outside_secret.txt", "/etc/passwd", "escape_link.md"):
            r = self.client.get(f"/api/memory/file?path={bad}", headers=self.headers)
            self.assertEqual(r.status_code, 400, f"Path {bad!r} must be rejected")

    def test_tree_calendar_graph_and_syncthing_conflict_visible(self):
        r_tree = self.client.get("/api/memory?mode=tree", headers=self.headers)
        self.assertEqual(r_tree.status_code, 200)
        tree_str = r_tree.text
        self.assertIn("sync-conflict-20261203", tree_str)
        self.assertIn("\"is_sync_conflict\":true", tree_str)
        self.assertNotIn("escape_link.md", tree_str)

        r_cal = self.client.get("/api/memory?mode=calendar", headers=self.headers)
        self.assertEqual(r_cal.status_code, 200)
        self.assertEqual(r_cal.json()["days"][0]["date"], "2026-12-03")

        r_graph = self.client.get("/api/memory?mode=graph", headers=self.headers)
        self.assertEqual(r_graph.status_code, 200)
        g = r_graph.json()
        self.assertGreaterEqual(len(g["nodes"]), 2)
        self.assertIn({"source": "01-Daily/2026-12-03.md", "target": "02-Projects/hermes.md"}, g["links"])

    def test_get_put_delete_etag_conflict_and_no_confirm(self):
        r_get = self.client.get("/api/memory/file?path=02-Projects/hermes.md", headers=self.headers)
        self.assertEqual(r_get.status_code, 200)
        etag1 = r_get.headers["ETag"]

        # Valid PUT (no confirmation per D-04)
        r_put1 = self.client.put(
            "/api/memory/file?path=02-Projects/hermes.md",
            headers={**self.headers, "If-Match": etag1},
            json={"content": "Updated note with sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz\n"},
        )
        self.assertEqual(r_put1.status_code, 200)
        etag2 = r_put1.headers["ETag"]
        self.assertNotIn("sk-proj-", (self.vault / "02-Projects" / "hermes.md").read_text(encoding="utf-8"))

        # Stale ETag -> 409 conflict
        r_put_stale = self.client.put(
            "/api/memory/file?path=02-Projects/hermes.md",
            headers={**self.headers, "If-Match": etag1},
            json={"content": "Should fail\n"},
        )
        self.assertEqual(r_put_stale.status_code, 409)

        # Delete with valid ETag -> 200 (no confirmation per D-04)
        r_del = self.client.delete(
            "/api/memory/file?path=02-Projects/hermes.md",
            headers={**self.headers, "If-Match": etag2},
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertFalse((self.vault / "02-Projects" / "hermes.md").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

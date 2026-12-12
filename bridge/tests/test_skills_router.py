import io
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import main  # noqa: E402
from routers import skills as skills_router  # noqa: E402


def make_zip(entries: list[tuple[str, bytes, bool]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data, is_symlink in entries:
            zi = zipfile.ZipInfo(name)
            if is_symlink:
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, data)
    return buf.getvalue()


class SkillsRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        (self.hh / "skills").mkdir(parents=True)
        self._old_hh = os.environ.get("HERMES_HOME")
        self._old_secret = os.environ.get("BRIDGE_SECRET")
        os.environ["HERMES_HOME"] = str(self.hh)
        os.environ["BRIDGE_SECRET"] = "test-secret-skills"
        self.headers = {"X-Bridge-Secret": "test-secret-skills"}
        self.client = TestClient(main.app)

    def tearDown(self):
        for k, v in (("HERMES_HOME", self._old_hh), ("BRIDGE_SECRET", self._old_secret)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_zip_slip_and_symlink_and_size_limit_rejected(self):
        slip_zip = make_zip([
            ("SKILL.md", b"# test", False),
            ("../../escaped.txt", b"pwned", False),
        ])
        r1 = self.client.post(
            "/api/skills/import",
            headers=self.headers,
            files={"file": ("evil.zip", slip_zip, "application/zip")},
        )
        self.assertEqual(r1.status_code, 400)
        self.assertFalse((Path(self.tmp.name) / "escaped.txt").exists())

        sym_zip = make_zip([
            ("SKILL.md", b"# test", False),
            ("badlink", b"/etc/passwd", True),
        ])
        r2 = self.client.post(
            "/api/skills/import",
            headers=self.headers,
            files={"file": ("sym.zip", sym_zip, "application/zip")},
        )
        self.assertEqual(r2.status_code, 400)

        big_zip = make_zip([
            ("SKILL.md", b"# test", False),
            ("huge.bin", b"x" * (skills_router.MAX_SINGLE_FILE_BYTES + 10), False),
        ])
        r3 = self.client.post(
            "/api/skills/import",
            headers=self.headers,
            files={"file": ("big.zip", big_zip, "application/zip")},
        )
        self.assertEqual(r3.status_code, 400)

    def test_import_defaults_off_toggle_and_export(self):
        ok_zip = make_zip([
            ("my-skill/SKILL.md", b"# My Skill\n", False),
            ("my-skill/notes.txt", b"helper", False),
        ])
        r_imp = self.client.post(
            "/api/skills/import",
            headers=self.headers,
            files={"file": ("my-skill.zip", ok_zip, "application/zip")},
        )
        self.assertEqual(r_imp.status_code, 201)
        self.assertEqual(r_imp.json()["slug"], "my-skill")
        self.assertFalse(r_imp.json()["enabled"])

        r_list = self.client.get("/api/skills", headers=self.headers)
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(r_list.json()["skills"], [{"slug": "my-skill", "enabled": False}])

        # Toggle ON
        r_on = self.client.post("/api/skills/my-skill/toggle", headers=self.headers)
        self.assertEqual(r_on.status_code, 200)
        self.assertTrue(r_on.json()["enabled"])

        # Export single & export-all
        r_exp = self.client.get("/api/skills/my-skill/export", headers=self.headers)
        self.assertEqual(r_exp.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_exp.content)) as zf:
            self.assertIn("my-skill/SKILL.md", zf.namelist())

        r_all = self.client.get("/api/skills/export-all", headers=self.headers)
        self.assertEqual(r_all.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_all.content)) as zf:
            self.assertIn("my-skill/SKILL.md", zf.namelist())


if __name__ == "__main__":
    unittest.main(verbosity=2)

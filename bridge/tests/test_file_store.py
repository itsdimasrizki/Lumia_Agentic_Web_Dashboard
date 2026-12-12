import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, Header, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

from core.file_store import (  # noqa: E402
    ETagConflictError,
    FileStoreError,
    MissingIfMatchError,
    read_file_with_etag,
    write_file_atomic,
)


class FileStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.hh = self.root / ".hermes"
        self.hh.mkdir()
        self._old_hh = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(self.hh)

    def tearDown(self):
        if self._old_hh is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._old_hh
        self.tmp.cleanup()

    def test_two_writers_second_gets_409_and_backup_created(self):
        target = self.hh / "SOUL.md"
        etag_v1 = write_file_atomic(target, "initial content\n")

        # Build minimal FastAPI app to verify HTTP 409 response contract
        app = FastAPI()

        @app.exception_handler(FileStoreError)
        async def _fs_err(_req, exc: FileStoreError):
            return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.error_code, "message": str(exc)}})

        @app.put("/file")
        def put_file(body: dict, response: Response, if_match: str | None = Header(default=None)):
            new_etag = write_file_atomic(target, body["content"], if_match=if_match)
            response.headers["ETag"] = new_etag
            return {"ok": True, "etag": new_etag}

        client = TestClient(app)

        # Missing If-Match -> 400
        r0 = client.put("/file", json={"content": "no header\n"})
        self.assertEqual(r0.status_code, 400)

        # Writer 1 with etag_v1 -> 200
        r1 = client.put("/file", json={"content": "writer 1\n"}, headers={"If-Match": etag_v1})
        self.assertEqual(r1.status_code, 200)
        etag_v2 = r1.headers["ETag"]
        self.assertNotEqual(etag_v2, etag_v1)

        # Writer 2 with stale etag_v1 -> 409 conflict
        r2 = client.put("/file", json={"content": "writer 2\n"}, headers={"If-Match": etag_v1})
        self.assertEqual(r2.status_code, 409)
        self.assertEqual(r2.json()["error"]["code"], "conflict")

        # Verify disk still has writer 1 content
        content, current_etag = read_file_with_etag(target)
        self.assertEqual(content, "writer 1\n")
        self.assertEqual(current_etag, etag_v2)

        # Verify backup exists in backups/history/ with mode 700
        hist_dir = self.hh / "backups" / "history"
        self.assertEqual(stat.S_IMODE(hist_dir.stat().st_mode), 0o700)
        backups = list(hist_dir.glob("SOUL.md.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "initial content\n")

    def test_mid_write_crash_preserves_old_file_uncorrupted(self):
        target = self.hh / "config.yaml"
        etag_v1 = write_file_atomic(target, "model:\n  default: safe-v1\n", file_mode=0o600)

        def crash_mid_write(fd, data, _tmp_path):
            # Write partial bytes then crash before os.replace
            os.write(fd, data[:10])
            raise RuntimeError("simulated power loss mid-write")

        with self.assertRaises(RuntimeError):
            write_file_atomic(
                target,
                "model:\n  default: broken-v2\n",
                if_match=etag_v1,
                _write_hook=crash_mid_write,
            )

        # Old file must be 100% intact and no temp file left behind
        content, current_etag = read_file_with_etag(target)
        self.assertEqual(content, "model:\n  default: safe-v1\n")
        self.assertEqual(current_etag, etag_v1)
        leftover_tmps = list(self.hh.glob(".config.yaml.tmp.*"))
        self.assertEqual(leftover_tmps, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

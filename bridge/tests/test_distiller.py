import json
import sys
import tempfile
import unittest
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import distiller  # noqa: E402


class DistillerTests(unittest.TestCase):
    def test_empty_sessions_writes_tidak_ada_aktivitas(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            hh = tmp / ".hermes"
            vr = tmp / "obsidian-vault"
            (hh / "logs" / "sessions").mkdir(parents=True)
            (vr / "01-Daily").mkdir(parents=True)

            out = distiller.distill_day(date_str="2026-12-03", hermes_home=hh, vault_root=vr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("Tidak ada aktivitas", text)

    def test_sessions_distilled_with_wikilink_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            hh = tmp / ".hermes"
            vr = tmp / "obsidian-vault"
            (hh / "logs" / "sessions").mkdir(parents=True)
            (vr / "01-Daily").mkdir(parents=True)
            (vr / "02-Projects").mkdir(parents=True)
            (vr / "02-Projects" / "hermes-migration.md").write_text("# Hermes\n", encoding="utf-8")

            log_file = hh / "logs" / "sessions" / "2026-12-03.log"
            log_file.write_text(
                json.dumps({
                    "ts": "2026-12-03T16:15:00+07:00",
                    "agent_id": "agent-dev-01",
                    "status": "ok",
                    "prompt": "Update project hermes-migration dengan token sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
                    "response": "Selesai update hermes-migration",
                }) + "\n",
                encoding="utf-8",
            )

            out = distiller.distill_day(date_str="2026-12-03", hermes_home=hh, vault_root=vr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("[[hermes-migration]]", text)
            self.assertIn("[REDACTED:token]", text)
            self.assertNotIn("sk-proj-", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

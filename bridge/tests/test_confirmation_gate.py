import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

import confirmation_gate as cg  # noqa: E402


class ConfirmationGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        self._old_hh = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(self.hh)

    def tearDown(self):
        if self._old_hh is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._old_hh
        self.tmp.cleanup()

    def test_required_vs_exempt_classes(self):
        for cls in (
            "github_push",
            "github_merge",
            "github_delete_branch",
            "config_change",
            "key_change",
            "service_restart",
        ):
            self.assertTrue(cg.requires_confirmation(cls), f"{cls} must require confirmation")

        for cls in ("sanity_publish", "vault_write", "vault_delete"):
            self.assertFalse(cg.requires_confirmation(cls), f"{cls} must NOT require confirmation (D-04)")
            with self.assertRaises(ValueError):
                cg.create_pending_action(action_class=cls, summary="test", origin_surface="web")

    def test_approve_reject_and_audit_log(self):
        executed = []
        act = cg.create_pending_action(
            action_class="github_push",
            summary="git push origin main with sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
            origin_surface="telegram",
            now_ts=1000.0,
        )
        self.assertNotIn("sk-proj-", act["ringkasan_tanpa_secret"])
        self.assertIn("[REDACTED:token]", act["ringkasan_tanpa_secret"])

        buttons = cg.build_telegram_inline_buttons(act["action_id"])
        self.assertEqual(buttons[0][0]["callback_data"], f"cg:approve:{act['action_id']}")
        self.assertEqual(buttons[0][1]["callback_data"], f"cg:reject:{act['action_id']}")

        res = cg.resolve_pending_action(
            act["action_id"],
            "approve",
            surface="telegram",
            executor=lambda r: executed.append(r["action_id"]) or "pushed",
            now_ts=1050.0,
        )
        self.assertEqual(res["status"], "approved")
        self.assertTrue(res["executed"])
        self.assertEqual(executed, [act["action_id"]])

        act2 = cg.create_pending_action(
            action_class="service_restart",
            summary="restart hermes-gateway",
            origin_surface="web",
            now_ts=1000.0,
        )
        res2 = cg.resolve_pending_action(act2["action_id"], "reject", surface="web", now_ts=1010.0)
        self.assertEqual(res2["status"], "rejected")
        self.assertFalse(res2["executed"])

        audit_files = list((self.hh / "logs" / "audit").glob("confirmation-*.log"))
        self.assertEqual(len(audit_files), 1)
        events = [json.loads(line)["event"] for line in audit_files[0].read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events, ["created", "approved", "created", "rejected"])

    def test_expired_action_auto_cancels(self):
        act = cg.create_pending_action(
            action_class="config_change",
            summary="update model alias",
            origin_surface="web",
            ttl_seconds=600,
            now_ts=1000.0,
        )
        res = cg.resolve_pending_action(
            act["action_id"],
            "approve",
            surface="web",
            executor=lambda r: "should_not_run",
            now_ts=1601.0,
        )
        self.assertEqual(res["status"], "expired")
        self.assertFalse(res["executed"])

    def test_cross_surface_confirmation_rejected(self):
        act = cg.create_pending_action(
            action_class="key_change",
            summary="rotate OPENAI_API_KEY",
            origin_surface="web",
            now_ts=1000.0,
        )
        with self.assertRaises(PermissionError):
            cg.resolve_pending_action(act["action_id"], "approve", surface="telegram", now_ts=1010.0)

        # Original surface still works while pending
        res = cg.resolve_pending_action(act["action_id"], "approve", surface="web", now_ts=1020.0)
        self.assertEqual(res["status"], "approved")


if __name__ == "__main__":
    unittest.main(verbosity=2)

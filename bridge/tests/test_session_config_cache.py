import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

HERMES_AGENT_DIR = Path("/home/wortellemez/.hermes/hermes-agent")
sys.path.insert(0, str(HERMES_AGENT_DIR))

from gateway import session_config_cache as scc  # noqa: E402
from gateway.slash_commands import GatewaySlashCommandsMixin  # noqa: E402


class SessionConfigCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hh = Path(self.tmp.name) / ".hermes"
        self.hh.mkdir()
        self._old_hh = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(self.hh)
        scc.clear_process_config_cache()

    def tearDown(self):
        scc.clear_process_config_cache()
        if self._old_hh is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = old_hh if (old_hh := self._old_hh) else None
        self.tmp.cleanup()

    def test_edit_ignored_until_reload_and_session_state_written(self):
        cfg_path = self.hh / "config.yaml"
        env_path = self.hh / ".env"
        cfg_path.write_text("model:\n  default: \"model-v1\"\n", encoding="utf-8")
        env_path.write_text("FOO=bar1\n", encoding="utf-8")

        c1 = scc.get_cached_gateway_config(cfg_path)
        self.assertEqual(c1["model"]["default"], "model-v1")

        state_file = self.hh / "cache" / "session_state.json"
        self.assertTrue(state_file.exists())
        st1 = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(st1["reload_count"], 0)
        hash1 = st1["config_hash"]
        self.assertTrue(len(hash1) == 64)

        # Edit config.yaml on disk — cached value must NOT change yet
        cfg_path.write_text("model:\n  default: \"model-v2\"\n", encoding="utf-8")
        c2 = scc.get_cached_gateway_config(cfg_path)
        self.assertEqual(c2["model"]["default"], "model-v1")

        # Now reload via /reload-config handler
        class DummyRunner(GatewaySlashCommandsMixin):
            pass

        reply = asyncio.run(DummyRunner()._handle_reload_config_command(MagicMock()))
        self.assertIn("tanpa restart service", reply)

        c3 = scc.get_cached_gateway_config(cfg_path)
        self.assertEqual(c3["model"]["default"], "model-v2")
        st2 = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(st2["reload_count"], 1)
        self.assertNotEqual(st2["config_hash"], hash1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

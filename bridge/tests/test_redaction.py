import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1]
HERMES_AGENT_DIR = Path("/home/wortellemez/.hermes/hermes-agent")
sys.path.insert(0, str(BRIDGE_DIR))
sys.path.insert(0, str(HERMES_AGENT_DIR))

import redaction  # noqa: E402


FAKE_ENV = {
    "OPENAI_API_KEY": "my-super-secret-env-value-987654",
    "TELEGRAM_BOT_TOKEN": "123456789:FakeTelegramBotTokenXYZ123",
}
FAKE_SK = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456"
FAKE_GHP = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
FAKE_BEARER = "Bearer tok_abcdef1234567890"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
FAKE_OAUTH_URL = "https://example.com/api/mcp/oauth/callback?code=oauth_secret_code_123&state=csrf_state_456&scope=read"
FAKE_PRIVATE_REPO_PATH = "src/secret_algo.py"
FAKE_PRIVATE_REPO_CONTENT = "def proprietary_formula(x):\n    return x * 42 + 1337\n"

RAW_SECRETS = [
    FAKE_ENV["OPENAI_API_KEY"],
    FAKE_ENV["TELEGRAM_BOT_TOKEN"],
    FAKE_SK,
    FAKE_GHP,
    "tok_abcdef1234567890",
    FAKE_JWT,
    "oauth_secret_code_123",
    "csrf_state_456",
    "proprietary_formula",
]


def build_dirty_payload() -> str:
    return (
        f"env1={FAKE_ENV['OPENAI_API_KEY']}\n"
        f"env2={FAKE_ENV['TELEGRAM_BOT_TOKEN']}\n"
        f"sk={FAKE_SK}\n"
        f"ghp={FAKE_GHP}\n"
        f"auth={FAKE_BEARER}\n"
        f"jwt={FAKE_JWT}\n"
        f"oauth={FAKE_OAUTH_URL}\n"
        f"repo:\n{FAKE_PRIVATE_REPO_CONTENT}\n"
    )


class RedactionTests(unittest.TestCase):
    def assert_no_raw_secrets(self, text: str) -> None:
        for secret in RAW_SECRETS:
            self.assertNotIn(secret, text, f"Secret leaked: {secret}")

    def test_redact_text_all_patterns(self):
        out = redaction.redact_text(
            build_dirty_payload(),
            env_secrets=FAKE_ENV,
            private_repo_blobs=[(FAKE_PRIVATE_REPO_PATH, FAKE_PRIVATE_REPO_CONTENT)],
        )
        self.assert_no_raw_secrets(out)
        self.assertIn("[REDACTED:OPENAI_API_KEY]", out)
        self.assertIn("[REDACTED:TELEGRAM_BOT_TOKEN]", out)
        self.assertIn("[REDACTED:token]", out)
        self.assertIn("code=[REDACTED:oauth]", out)
        self.assertIn("state=[REDACTED:oauth]", out)
        self.assertIn(f"[REDACTED:private-repo path={FAKE_PRIVATE_REPO_PATH} size={len(FAKE_PRIVATE_REPO_CONTENT)} sha256=", out)

    def test_write_paths_log_memory_vault_on_disk(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            env_file = tmp / ".env"
            env_file.write_text(
                "\n".join(f"{k}={v}" for k, v in FAKE_ENV.items()) + "\n",
                encoding="utf-8",
            )
            loaded = redaction.load_env_secrets(env_file)
            self.assertEqual(loaded, FAKE_ENV)

            payload = build_dirty_payload()
            blobs = [(FAKE_PRIVATE_REPO_PATH, FAKE_PRIVATE_REPO_CONTENT)]

            # 1. Log path (file write + logging Filter)
            log_file = tmp / "logs" / "2026-12-03.log"
            redaction.write_redacted_file(log_file, payload, append=True, env_secrets=loaded, private_repo_blobs=blobs)
            logger_log = tmp / "logs" / "runtime.log"
            logger_log.parent.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(logger_log, encoding="utf-8")
            fh.addFilter(redaction.RedactingLogFilter(env_secrets=loaded))
            test_logger = logging.getLogger("test.redaction")
            test_logger.setLevel(logging.INFO)
            test_logger.addHandler(fh)
            test_logger.info("Leak test: %s %s %s", FAKE_ENV["OPENAI_API_KEY"], FAKE_SK, FAKE_OAUTH_URL)
            fh.close()
            test_logger.removeHandler(fh)

            # 2. MEMORY.md path
            mem_file = tmp / "MEMORY.md"
            redaction.write_redacted_file(mem_file, payload, env_secrets=loaded, private_repo_blobs=blobs)

            # 3. Vault path
            vault_file = tmp / "obsidian-vault" / "01-Daily" / "2026-12-03.md"
            redaction.write_redacted_file(vault_file, payload, env_secrets=loaded, private_repo_blobs=blobs)

            for written in (log_file, logger_log, mem_file, vault_file):
                content = written.read_text(encoding="utf-8")
                self.assert_no_raw_secrets(content)
                self.assertIn("[REDACTED:", content)

    def test_hermes_agent_memory_store_redacts_on_disk(self):
        SITE = next(Path("/home/wortellemez/.hermes/cache").rglob("ruamel")).parent
        if str(SITE) not in sys.path:
            sys.path.insert(0, str(SITE))
        from tools.memory_tool_store import MemoryStore

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            hermes_home = tmp / ".hermes"
            hermes_home.mkdir()
            (hermes_home / ".env").write_text(
                f"OPENAI_API_KEY={FAKE_ENV['OPENAI_API_KEY']}\n", encoding="utf-8"
            )
            old_hh = os.environ.get("HERMES_HOME")
            os.environ["HERMES_HOME"] = str(hermes_home)
            try:
                mem_path = hermes_home / "memories" / "MEMORY.md"
                mem_path.parent.mkdir(parents=True, exist_ok=True)
                MemoryStore._write_file(mem_path, [f"secret={FAKE_ENV['OPENAI_API_KEY']} token={FAKE_SK} url={FAKE_OAUTH_URL}"])
                disk = mem_path.read_text(encoding="utf-8")
                self.assertNotIn(FAKE_ENV["OPENAI_API_KEY"], disk)
                self.assertNotIn(FAKE_SK, disk)
                self.assertNotIn("oauth_secret_code_123", disk)
                self.assertIn("[REDACTED:OPENAI_API_KEY]", disk)
                self.assertIn("[REDACTED:token]", disk)
                self.assertIn("[REDACTED:oauth]", disk)
            finally:
                if old_hh is None:
                    os.environ.pop("HERMES_HOME", None)
                else:
                    os.environ["HERMES_HOME"] = old_hh


if __name__ == "__main__":
    unittest.main(verbosity=2)

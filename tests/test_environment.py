from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gabriel_codex.environment import (
    inspect_codex_runtime,
    resolve_codex_model,
    without_openai_api_environment,
)


class RuntimeRunner:
    def __init__(self, login_message: str = "Logged in using ChatGPT") -> None:
        self.login_message = login_message
        self.calls: list[list[str]] = []
        self.environments: list[dict[str, str]] = []

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        self.environments.append(dict(kwargs["env"]))
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, stdout="codex-cli 0.144.1\n", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=self.login_message + "\n", stderr="")


class EnvironmentTests(unittest.TestCase):
    def test_model_is_read_from_codex_config_and_can_be_overridden(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.toml"
            config_path.write_text('model = "gpt-5.6-luna"\n', encoding="utf-8")

            configured = resolve_codex_model(None, config_path=config_path)
            explicit = resolve_codex_model("gpt-5.6-sol", config_path=config_path)

        self.assertEqual(configured.value, "gpt-5.6-luna")
        self.assertEqual(configured.source, "codex_config")
        self.assertEqual(explicit.value, "gpt-5.6-sol")
        self.assertEqual(explicit.source, "command_line")

    def test_runtime_requires_chatgpt_login_and_strips_api_credentials(self) -> None:
        runner = RuntimeRunner()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "forbidden"}):
            runtime = inspect_codex_runtime("codex", command_runner=runner)

        self.assertEqual(runtime.version, "codex-cli 0.144.1")
        self.assertEqual(runtime.auth_mode, "ChatGPT")
        self.assertEqual(runner.calls, [["codex", "--version"], ["codex", "login", "status"]])
        self.assertTrue(all("OPENAI_API_KEY" not in env for env in runner.environments))

    def test_runtime_rejects_api_key_login(self) -> None:
        runner = RuntimeRunner("Logged in using an API key")
        with self.assertRaisesRegex(RuntimeError, "ChatGPT"):
            inspect_codex_runtime("codex", command_runner=runner)

    def test_api_environment_is_blocked_during_pipeline_and_restored_afterwards(self) -> None:
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "restore-me",
                "OPENAI_BASE_URL": "https://api.example.invalid/v1",
            },
        ):
            with without_openai_api_environment():
                self.assertNotIn("OPENAI_API_KEY", os.environ)
                self.assertNotIn("OPENAI_BASE_URL", os.environ)
            self.assertEqual(os.environ["OPENAI_API_KEY"], "restore-me")
            self.assertEqual(
                os.environ["OPENAI_BASE_URL"], "https://api.example.invalid/v1"
            )


if __name__ == "__main__":
    unittest.main()

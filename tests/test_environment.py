from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gabriel_codex.environment import (
    MACOS_DESKTOP_CODEX_BIN,
    inspect_codex_runtime,
    inspect_gabriel_installation,
    resolve_codex_bin,
    resolve_codex_model,
    sanitized_environment,
)


class RuntimeRunner:
    def __init__(self, login_message: str = "Logged in using ChatGPT", returncode: int = 0) -> None:
        self.login_message = login_message
        self.returncode = returncode
        self.calls: list[list[str]] = []
        self.environments: list[dict[str, str]] = []

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        self.environments.append(dict(kwargs["env"]))
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, stdout="codex-cli 0.171.0\n", stderr="")
        return subprocess.CompletedProcess(
            command, self.returncode, stdout=self.login_message + "\n", stderr=""
        )


class EnvironmentTests(unittest.TestCase):
    def test_resolve_codex_bin_precedence(self) -> None:
        with patch.dict(os.environ, {"CODEX_APP_RUNTIME_CLI_PATH": "/env/codex"}, clear=False):
            self.assertEqual(resolve_codex_bin("/explicit/codex"), "/explicit/codex")
            self.assertEqual(resolve_codex_bin(None), "/env/codex")

        with patch.dict(os.environ, {"CODEX_APP_RUNTIME_CLI_PATH": ""}, clear=False):
            with patch("gabriel_codex.environment.shutil.which", return_value="/usr/bin/codex"):
                self.assertEqual(resolve_codex_bin(None), "codex")
            with (
                patch("gabriel_codex.environment.shutil.which", return_value=None),
                patch("gabriel_codex.environment.sys.platform", "darwin"),
                patch("gabriel_codex.environment.os.access", return_value=True),
            ):
                self.assertEqual(resolve_codex_bin(None), str(MACOS_DESKTOP_CODEX_BIN))

    def test_model_is_read_from_codex_home_and_can_be_overridden(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            config_path = codex_home / "config.toml"
            config_path.write_text('model = "gpt-6.2-astra"\n', encoding="utf-8")

            with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}, clear=False):
                configured = resolve_codex_model(None)
                explicit = resolve_codex_model("gpt-5.6-sol")

        self.assertEqual(configured.value, "gpt-6.2-astra")
        self.assertEqual(configured.source, "codex_config")
        self.assertEqual(explicit.value, "gpt-5.6-sol")
        self.assertEqual(explicit.source, "explicit")

    def test_sanitized_environment_strips_openai_api_variables(self) -> None:
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-secret",
                "OPENAI_BASE_URL": "https://api.example.invalid/v1",
                "OPENAI_ORG_ID": "org-1",
                "KEEP_ME": "yes",
            },
        ):
            env = sanitized_environment()
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("OPENAI_BASE_URL", env)
        self.assertNotIn("OPENAI_ORG_ID", env)
        self.assertEqual(env["KEEP_ME"], "yes")

    def test_runtime_accepts_flexible_login_text_and_strips_api_credentials(self) -> None:
        runner = RuntimeRunner("Authenticated via ChatGPT (Pro)")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "forbidden"}):
            runtime = inspect_codex_runtime("codex", command_runner=runner)

        self.assertEqual(runtime.version, "codex-cli 0.171.0")
        self.assertEqual(runtime.auth_status, "Authenticated via ChatGPT (Pro)")
        self.assertEqual(runtime.codex_bin, "codex")
        self.assertEqual(runner.calls, [["codex", "--version"], ["codex", "login", "status"]])
        self.assertTrue(all("OPENAI_API_KEY" not in env for env in runner.environments))

    def test_runtime_rejects_api_key_or_logged_out_or_missing_binary(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "ChatGPT"):
            inspect_codex_runtime("codex", command_runner=RuntimeRunner("Logged in using an API key"))

        with self.assertRaisesRegex(RuntimeError, "ChatGPT"):
            inspect_codex_runtime("codex", command_runner=RuntimeRunner("Not logged in", returncode=1))

        def missing_runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError("no such file")

        with self.assertRaisesRegex(RuntimeError, "not found"):
            inspect_codex_runtime("/missing/codex", command_runner=missing_runner)

    def test_inspect_gabriel_installation_succeeds_without_commit_lock(self) -> None:
        info = inspect_gabriel_installation()
        self.assertTrue(info.version)
        self.assertTrue(info.module_path.endswith("__init__.py"))


if __name__ == "__main__":
    unittest.main()

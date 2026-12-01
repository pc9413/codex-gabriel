"""Resolve and verify the Codex runtime used by the GABRIEL adapter."""

from __future__ import annotations

import os
import subprocess
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


_API_ENVIRONMENT_VARIABLES = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_ORG_ID",
    "OPENAI_ORGANIZATION",
    "OPENAI_PROJECT_ID",
    "OPENAI_PROJECT",
)


@dataclass(frozen=True)
class ResolvedModel:
    value: str
    source: str


@dataclass(frozen=True)
class CodexRuntime:
    version: str
    auth_mode: str


def sanitized_environment() -> dict[str, str]:
    """Return the current environment without OpenAI API credentials."""

    environment = dict(os.environ)
    for variable in _API_ENVIRONMENT_VARIABLES:
        environment.pop(variable, None)
    return environment


@contextmanager
def without_openai_api_environment():
    """Temporarily make direct OpenAI API authentication unavailable."""

    saved = {
        variable: os.environ.pop(variable)
        for variable in _API_ENVIRONMENT_VARIABLES
        if variable in os.environ
    }
    try:
        yield
    finally:
        os.environ.update(saved)


def resolve_codex_model(
    explicit_model: Optional[str], *, config_path: Optional[Path] = None
) -> ResolvedModel:
    """Resolve a model explicitly, or from the Codex user configuration."""

    if explicit_model and explicit_model.strip():
        return ResolvedModel(explicit_model.strip(), "command_line")

    path = config_path or (Path.home() / ".codex" / "config.toml")
    if not path.exists():
        raise RuntimeError(
            "No Codex model was supplied and the Codex config file does not exist. "
            "Choose a model in Codex or pass --model explicitly."
        )
    with path.open("rb") as handle:
        config = tomllib.load(handle)
    model = config.get("model")
    if not isinstance(model, str) or not model.strip():
        raise RuntimeError(
            f"Codex config {path} has no top-level model. Pass --model explicitly."
        )
    return ResolvedModel(model.strip(), "codex_config")


def inspect_codex_runtime(
    codex_bin: str = "codex",
    *,
    command_runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> CodexRuntime:
    """Require a working Codex CLI authenticated through ChatGPT, not an API key."""

    common = {
        "text": True,
        "capture_output": True,
        "timeout": 30,
        "cwd": tempfile.gettempdir(),
        "env": sanitized_environment(),
    }
    version_result = command_runner([codex_bin, "--version"], **common)
    if version_result.returncode != 0:
        raise RuntimeError(
            f"Codex CLI version check failed: {(version_result.stderr or '').strip()}"
        )
    version = (version_result.stdout or version_result.stderr or "").strip()
    if not version:
        raise RuntimeError("Codex CLI did not report a version.")

    login_result = command_runner([codex_bin, "login", "status"], **common)
    login_text = "\n".join(
        part for part in (login_result.stdout, login_result.stderr) if part
    ).strip()
    if login_result.returncode != 0 or "Logged in using ChatGPT" not in login_text:
        raise RuntimeError(
            "Codex must be logged in using ChatGPT. API-key authentication is not allowed "
            f"for this runner. Reported status: {login_text or 'unknown'}"
        )
    return CodexRuntime(version=version, auth_mode="ChatGPT")

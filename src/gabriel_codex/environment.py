"""Resolve and inspect the Codex and GABRIEL runtimes."""

from __future__ import annotations

import importlib.metadata
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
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

MACOS_DESKTOP_CODEX_BIN = Path(
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
)


@dataclass(frozen=True)
class ResolvedModel:
    value: str
    source: str


@dataclass(frozen=True)
class CodexRuntime:
    version: str
    auth_status: str
    codex_bin: str


@dataclass(frozen=True)
class GabrielInstallation:
    version: str
    module_path: str


def sanitized_environment() -> dict[str, str]:
    """Return the current environment without OpenAI API credentials."""

    environment = dict(os.environ)
    for variable in _API_ENVIRONMENT_VARIABLES:
        environment.pop(variable, None)
    return environment


def resolve_codex_bin(codex_bin: Optional[str] = None) -> str:
    """Resolve the Codex CLI executable from args, desktop env, PATH, or macOS app."""

    if codex_bin and codex_bin.strip():
        return codex_bin.strip()

    runtime_cli = os.environ.get("CODEX_APP_RUNTIME_CLI_PATH", "").strip()
    if runtime_cli:
        return runtime_cli

    if shutil.which("codex"):
        return "codex"

    if sys.platform == "darwin" and os.access(MACOS_DESKTOP_CODEX_BIN, os.X_OK):
        return str(MACOS_DESKTOP_CODEX_BIN)

    return "codex"


def codex_config_path(config_path: Optional[Path] = None) -> Path:
    """Return the Codex config.toml path, honoring CODEX_HOME if set."""

    if config_path is not None:
        return config_path
    codex_home = os.environ.get("CODEX_HOME", "").strip()
    if codex_home:
        return Path(codex_home).expanduser() / "config.toml"
    return Path.home() / ".codex" / "config.toml"


def resolve_codex_model(
    explicit_model: Optional[str] = None, *, config_path: Optional[Path] = None
) -> ResolvedModel:
    """Resolve a model explicitly, or from the Codex user configuration."""

    if explicit_model and explicit_model.strip():
        return ResolvedModel(explicit_model.strip(), "explicit")

    path = codex_config_path(config_path)
    if not path.exists():
        raise RuntimeError(
            "No Codex model was supplied and the Codex config file does not exist "
            f"({path}). Choose a model in Codex or pass --model explicitly."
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
    codex_bin: Optional[str] = None,
    *,
    command_runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> CodexRuntime:
    """Verify the Codex CLI binary works and is authenticated with ChatGPT."""

    resolved_bin = resolve_codex_bin(codex_bin)
    common = {
        "text": True,
        "capture_output": True,
        "timeout": 30,
        "cwd": tempfile.gettempdir(),
        "env": sanitized_environment(),
    }

    try:
        version_result = command_runner([resolved_bin, "--version"], **common)
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"Codex CLI executable not found: {resolved_bin}. "
            "Install Codex CLI or pass --codex-bin explicitly."
        ) from exc

    if version_result.returncode != 0:
        raise RuntimeError(
            f"Codex CLI version check failed: {(version_result.stderr or '').strip()}"
        )
    version = (version_result.stdout or version_result.stderr or "").strip()
    if not version:
        raise RuntimeError("Codex CLI did not report a version.")

    login_result = command_runner([resolved_bin, "login", "status"], **common)
    login_text = "\n".join(
        part for part in (login_result.stdout, login_result.stderr) if part
    ).strip()
    lowered = login_text.lower()
    if (
        login_result.returncode != 0
        or not login_text
        or "not logged in" in lowered
        or "api key" in lowered
    ):
        raise RuntimeError(
            "Codex must be logged in with a ChatGPT account (API-key login is not "
            f"supported). Reported status: {login_text or 'unknown'}"
        )
    return CodexRuntime(
        version=version,
        auth_status=login_text.splitlines()[0].strip(),
        codex_bin=resolved_bin,
    )


def inspect_gabriel_installation() -> GabrielInstallation:
    """Return the installed GABRIEL package version and location."""

    import gabriel

    version = getattr(gabriel, "__version__", None)
    if not isinstance(version, str) or not version.strip():
        try:
            version = importlib.metadata.version("openai-gabriel")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
    return GabrielInstallation(
        version=version.strip(),
        module_path=str(Path(gabriel.__file__).resolve()),
    )

"""Version verification and deterministic run identities."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .environment import CodexRuntime, ResolvedModel


EXPECTED_GABRIEL_VERSION = "1.1.9"
EXPECTED_GABRIEL_COMMIT = "56b42e084d0599fcb7c7739b668d0f9f89877b0b"
ADAPTER_VERSION = "1.0.0"


@dataclass(frozen=True)
class GabrielInstallation:
    distribution_version: str
    source_version: str
    commit_id: str | None
    module_path: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _adapter_source_sha256() -> str:
    package_dir = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(package_dir.glob("*.py"), key=lambda item: item.name):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def inspect_gabriel_installation() -> GabrielInstallation:
    """Inspect both package metadata and the source's pinned Git provenance."""

    import gabriel
    from gabriel._version import __version__ as source_version

    distribution = importlib.metadata.distribution("openai-gabriel")
    commit_id: str | None = None
    direct_url_text = distribution.read_text("direct_url.json")
    if direct_url_text:
        try:
            direct_url = json.loads(direct_url_text)
            candidate = direct_url.get("vcs_info", {}).get("commit_id")
            if isinstance(candidate, str):
                commit_id = candidate
        except (json.JSONDecodeError, AttributeError):
            commit_id = None
    installation = GabrielInstallation(
        distribution_version=distribution.version,
        source_version=source_version,
        commit_id=commit_id,
        module_path=str(Path(gabriel.__file__).resolve()),
    )
    validate_gabriel_installation(installation)
    return installation


def validate_gabriel_installation(installation: GabrielInstallation) -> None:
    problems: list[str] = []
    if installation.distribution_version != EXPECTED_GABRIEL_VERSION:
        problems.append(
            f"distribution version is {installation.distribution_version}, expected {EXPECTED_GABRIEL_VERSION}"
        )
    if installation.source_version != EXPECTED_GABRIEL_VERSION:
        problems.append(
            f"source version is {installation.source_version}, expected {EXPECTED_GABRIEL_VERSION}"
        )
    if installation.commit_id != EXPECTED_GABRIEL_COMMIT:
        problems.append(
            f"source commit is {installation.commit_id or 'unreported'}, expected {EXPECTED_GABRIEL_COMMIT}"
        )
    if problems:
        raise RuntimeError(
            "This runner requires the isolated official GABRIEL 1.1.9 dependency: "
            + "; ".join(problems)
        )


def build_run_identity(
    *,
    input_path: Path,
    config_path: Path,
    model: ResolvedModel,
    codex_runtime: CodexRuntime,
    gabriel_installation: GabrielInstallation,
    tasks: list[str],
    row_limit: int,
    chunk_size: int,
    text_column: str,
    id_column: str,
    keep_columns: list[str],
) -> dict[str, Any]:
    """Build a manifest identity and cache namespace from all semantic inputs."""

    fingerprint_inputs = {
        "adapter_version": ADAPTER_VERSION,
        "adapter_source_sha256": _adapter_source_sha256(),
        "inference_channel": "codex_exec_chatgpt",
        "gabriel_version": gabriel_installation.distribution_version,
        "gabriel_commit": gabriel_installation.commit_id,
        "codex_version": codex_runtime.version,
        "model": model.value,
        "input_sha256": sha256_file(input_path),
        "config_sha256": sha256_file(config_path),
        "tasks": list(tasks),
        "row_limit": row_limit,
        "chunk_size": chunk_size,
        "text_column": text_column,
        "id_column": id_column,
        "keep_columns": list(keep_columns),
    }
    run_fingerprint = _fingerprint(fingerprint_inputs)
    return {
        "run_fingerprint": run_fingerprint,
        "adapter_version": ADAPTER_VERSION,
        "input": {
            "path": str(input_path.resolve()),
            "sha256": fingerprint_inputs["input_sha256"],
        },
        "task_config": {
            "path": str(config_path.resolve()),
            "sha256": fingerprint_inputs["config_sha256"],
        },
        "tasks": list(tasks),
        "row_limit": row_limit,
        "chunk_size": chunk_size,
        "columns": {
            "text": text_column,
            "identifier": id_column,
            "preserved": list(keep_columns),
        },
        "model": {
            "requested": model.value,
            "source": model.source,
            "passed_explicitly_to_codex": True,
            "runtime_reported": None,
            "runtime_reporting_note": (
                f"{codex_runtime.version} JSON events do not expose a server-resolved model; "
                "the resolved model is therefore passed explicitly on every command."
            ),
        },
        "codex": asdict(codex_runtime),
        "execution": {
            "inference_channel": "codex exec",
            "codex_auth_mode": codex_runtime.auth_mode,
            "direct_openai_api": "blocked",
            "api_environment_removed": True,
        },
        "gabriel": asdict(gabriel_installation),
        "python": {
            "version": platform.python_version(),
            "executable": str(Path(sys.executable).resolve()),
        },
        "fingerprint_inputs": fingerprint_inputs,
    }

"""Durable run status and result provenance."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, TextIO

from .provenance import sha256_file


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def _run_directory(output_root: Path, fingerprint: str) -> Path:
    if len(fingerprint) < 16:
        raise ValueError("Run fingerprint must contain at least 16 characters.")
    return output_root / f"run_{fingerprint[:16]}"


def _lock_file(handle: TextIO) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write("0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BlockingIOError from exc
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_file(handle: TextIO) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def acquire_run_lock(output_root: Path, fingerprint: str) -> Iterator[None]:
    """Prevent two processes from writing the same fingerprinted run."""

    run_dir = _run_directory(output_root, fingerprint)
    run_dir.mkdir(parents=True, exist_ok=True)
    lock_path = run_dir / ".run.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        try:
            _lock_file(handle)
        except BlockingIOError as exc:
            raise RuntimeError(
                f"An identical run is already running: {run_dir.resolve()}"
            ) from exc
        try:
            yield
        finally:
            _unlock_file(handle)


@dataclass(frozen=True)
class RunManifest:
    run_dir: Path
    path: Path

    @classmethod
    def start(cls, output_root: Path, identity: dict[str, Any]) -> "RunManifest":
        fingerprint = identity.get("run_fingerprint")
        if not isinstance(fingerprint, str) or len(fingerprint) < 16:
            raise ValueError("Run identity must contain a valid run_fingerprint.")
        run_dir = _run_directory(output_root, fingerprint)
        run_dir.mkdir(parents=True, exist_ok=True)
        manifest = cls(run_dir=run_dir, path=run_dir / "run_manifest.json")
        started_at = _utc_now()
        if manifest.path.exists():
            document = manifest._read()
            document.update(identity)
            document["last_attempt"] = {
                "status": "running",
                "started_at": started_at,
            }
            if "result" not in document:
                document.update({"status": "running", "started_at": started_at})
                document.pop("completed_at", None)
                document.pop("error", None)
        else:
            document = {
                **identity,
                "status": "running",
                "started_at": started_at,
                "last_attempt": {
                    "status": "running",
                    "started_at": started_at,
                },
            }
        _write_json(manifest.path, document)
        return manifest

    def _read(self) -> dict[str, Any]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def complete(
        self, *, result_path: Path, row_count: int, columns: list[str]
    ) -> None:
        document = self._read()
        completed_at = _utc_now()
        try:
            displayed_path = str(result_path.resolve().relative_to(self.run_dir.resolve()))
        except ValueError:
            displayed_path = str(result_path.resolve())
        document.update(
            {
                "status": "completed",
                "completed_at": completed_at,
                "result": {
                    "path": displayed_path,
                    "sha256": sha256_file(result_path),
                    "row_count": row_count,
                    "columns": list(columns),
                },
                "last_attempt": {
                    "started_at": document.get("last_attempt", {}).get(
                        "started_at", document.get("started_at")
                    ),
                    "status": "completed",
                    "completed_at": completed_at,
                },
            }
        )
        document.pop("error", None)
        document.pop("invalidated_result", None)
        _write_json(self.path, document)

    def fail(self, error: BaseException) -> None:
        document = self._read()
        completed_at = _utc_now()
        error_record = {
            "type": type(error).__name__,
            "message": str(error),
        }
        document["last_attempt"] = {
            "started_at": document.get("last_attempt", {}).get(
                "started_at", document.get("started_at")
            ),
            "status": "failed",
            "completed_at": completed_at,
            "error": error_record,
        }
        result_record = document.get("result")
        result_is_unchanged = False
        if isinstance(result_record, dict):
            result_path_value = result_record.get("path")
            expected_sha256 = result_record.get("sha256")
            if isinstance(result_path_value, str) and isinstance(expected_sha256, str):
                result_path = Path(result_path_value)
                if not result_path.is_absolute():
                    result_path = self.run_dir / result_path
                try:
                    result_is_unchanged = (
                        result_path.is_file()
                        and sha256_file(result_path) == expected_sha256
                    )
                except OSError:
                    result_is_unchanged = False
        if not result_is_unchanged:
            if isinstance(result_record, dict):
                document["invalidated_result"] = {
                    **result_record,
                    "reason": "result file no longer matches the recorded SHA-256",
                }
            document.pop("result", None)
            document.update(
                {
                    "status": "failed",
                    "completed_at": completed_at,
                    "error": error_record,
                }
            )
        _write_json(self.path, document)

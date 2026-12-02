"""Run locking and lightweight run manifest persistence."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, TextIO


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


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
def acquire_run_lock(output_dir: Path) -> Iterator[None]:
    """Prevent two processes from writing to the same output directory concurrently."""

    output_dir.mkdir(parents=True, exist_ok=True)
    lock_path = output_dir / ".run.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        try:
            _lock_file(handle)
        except BlockingIOError as exc:
            raise RuntimeError(
                f"Another run is already using output directory: {output_dir.resolve()}"
            ) from exc
        try:
            yield
        finally:
            _unlock_file(handle)


@dataclass(frozen=True)
class RunManifest:
    output_dir: Path
    path: Path

    @classmethod
    def start(
        cls,
        output_dir: Path,
        run_info: dict[str, Any],
        *,
        resume: bool = True,
    ) -> "RunManifest":
        output_dir.mkdir(parents=True, exist_ok=True)
        manifest = cls(output_dir=output_dir, path=output_dir / "run_manifest.json")

        if resume and manifest.path.exists():
            try:
                previous = manifest._read()
            except (OSError, json.JSONDecodeError):
                previous = {}
            prev_sha = (previous.get("task_config") or {}).get("sha256")
            new_sha = (run_info.get("task_config") or {}).get("sha256")
            if prev_sha and new_sha and prev_sha != new_sha:
                raise RuntimeError(
                    "Output directory already contains a run with a different task config. "
                    "Pass --no-resume to overwrite or choose a new --output directory."
                )

        document = {
            **run_info,
            "status": "running",
            "started_at": _utc_now(),
        }
        _write_json(manifest.path, document)
        return manifest

    def _read(self) -> dict[str, Any]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def complete(
        self, *, result_path: Path, row_count: int, columns: list[str]
    ) -> None:
        document = self._read()
        try:
            displayed_path = str(
                result_path.resolve().relative_to(self.output_dir.resolve())
            )
        except ValueError:
            displayed_path = str(result_path.resolve())
        document.update(
            {
                "status": "completed",
                "completed_at": _utc_now(),
                "result": {
                    "path": displayed_path,
                    "row_count": row_count,
                    "columns": list(columns),
                },
            }
        )
        document.pop("error", None)
        _write_json(self.path, document)

    def fail(self, error: BaseException) -> None:
        document = self._read()
        document.update(
            {
                "status": "failed",
                "completed_at": _utc_now(),
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                },
            }
        )
        _write_json(self.path, document)

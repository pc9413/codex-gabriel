"""Command-line interface for Codex GABRIEL."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Sequence

from . import __version__
from .dispatcher import CodexDispatcher
from .environment import (
    inspect_codex_runtime,
    inspect_gabriel_installation,
    resolve_codex_model,
)
from .manifest import RunManifest, acquire_run_lock, sha256_file
from .pipeline import PipelineSettings, run_pipeline


def _comma_list(value: str) -> tuple[str, ...]:
    values = tuple(item.strip() for item in value.split(",") if item.strip())
    if not values:
        raise argparse.ArgumentTypeError("Expected at least one comma-separated value.")
    return values


def _optional_comma_list(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gabriel-codex",
        description="Run official OpenAI GABRIEL through Codex authenticated with ChatGPT.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor", help="verify Codex CLI, ChatGPT login, model resolution, and GABRIEL"
    )
    doctor.add_argument("--model", help="explicit Codex model; otherwise use Codex config")
    doctor.add_argument(
        "--codex-bin",
        default=None,
        help="path to Codex CLI binary (auto-detected if omitted)",
    )

    run = subparsers.add_parser("run", help="run rate/classify/extract on a CSV")
    run.add_argument("--input", required=True, type=Path)
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--text-column", default="full_text")
    run.add_argument("--id-column", default="review_id")
    run.add_argument(
        "--keep-columns",
        type=_optional_comma_list,
        default=(),
        help="comma-separated extra columns from input CSV to preserve in results.csv",
    )
    run.add_argument(
        "--tasks", type=_comma_list, default=("rate", "classify", "extract")
    )
    run.add_argument("--row-limit", type=int, default=0, help="0 means all rows")
    run.add_argument("--model", help="explicit Codex model; otherwise use Codex config")
    run.add_argument(
        "--codex-bin",
        default=None,
        help="path to Codex CLI binary (auto-detected if omitted)",
    )
    run.add_argument(
        "--reasoning-effort",
        default=None,
        help="optional Codex reasoning effort override (e.g. low, medium, high)",
    )
    run.add_argument("--chunk-size", type=int, default=10)
    run.add_argument("--workers", type=int, default=5)
    run.add_argument("--timeout-seconds", type=int, default=480)
    run.add_argument("--max-retries", type=int, default=2)
    run.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="reuse completed Codex checkpoints in the output directory",
    )
    return parser


def _inspect(model_arg: str | None, codex_bin: str | None):
    model = resolve_codex_model(model_arg)
    codex_runtime = inspect_codex_runtime(codex_bin)
    gabriel_installation = inspect_gabriel_installation()
    return model, codex_runtime, gabriel_installation


def _doctor(args: argparse.Namespace) -> int:
    model, codex_runtime, gabriel_installation = _inspect(args.model, args.codex_bin)
    print(
        json.dumps(
            {
                "status": "ok",
                "model": asdict(model),
                "codex": asdict(codex_runtime),
                "gabriel": asdict(gabriel_installation),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _run(args: argparse.Namespace) -> int:
    if not args.input.exists():
        raise FileNotFoundError(args.input)
    if not args.config.exists():
        raise FileNotFoundError(args.config)

    model, codex_runtime, gabriel_installation = _inspect(args.model, args.codex_bin)
    config_sha256 = sha256_file(args.config)
    input_sha256 = sha256_file(args.input)
    run_info = {
        "adapter_version": __version__,
        "input": {"path": str(args.input.resolve()), "sha256": input_sha256},
        "task_config": {"path": str(args.config.resolve()), "sha256": config_sha256},
        "tasks": list(args.tasks),
        "row_limit": args.row_limit,
        "chunk_size": args.chunk_size,
        "columns": {
            "text": args.text_column,
            "identifier": args.id_column,
            "preserved": list(args.keep_columns),
        },
        "model": {
            "requested": model.value,
            "source": model.source,
            "reasoning_effort": args.reasoning_effort,
        },
        "codex": asdict(codex_runtime),
        "gabriel": asdict(gabriel_installation),
        "python": {"version": platform.python_version()},
    }

    with acquire_run_lock(args.output):
        manifest = RunManifest.start(args.output, run_info, resume=args.resume)
        try:
            dispatcher = CodexDispatcher(
                model=model.value,
                codex_bin=codex_runtime.codex_bin,
                reasoning_effort=args.reasoning_effort,
                cache_namespace=config_sha256[:16],
                chunk_size=args.chunk_size,
                workers=args.workers,
                timeout_seconds=args.timeout_seconds,
                max_retries=args.max_retries,
                resume=args.resume,
            )
            settings = PipelineSettings(
                input_path=args.input,
                output_dir=args.output,
                config_path=args.config,
                text_column=args.text_column,
                id_column=args.id_column,
                keep_columns=tuple(args.keep_columns),
                tasks=tuple(args.tasks),
                row_limit=args.row_limit,
                model=model.value,
                resume=args.resume,
            )
            result = asyncio.run(run_pipeline(settings, dispatcher))
            manifest.complete(
                result_path=result.results_path,
                row_count=result.row_count,
                columns=list(result.columns),
            )
        except BaseException as exc:
            manifest.fail(exc)
            raise

        print(
            json.dumps(
                {
                    "status": "completed",
                    "output_dir": str(args.output.resolve()),
                    "results": str(result.results_path.resolve()),
                    "manifest": str(manifest.path.resolve()),
                    "rows": result.row_count,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            return _doctor(args)
        if args.command == "run":
            return _run(args)
        parser.error(f"Unknown command: {args.command}")
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - user-facing CLI boundary
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 2

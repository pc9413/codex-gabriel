"""Command-line interface for the isolated GABRIEL 1.1.9 Codex runner."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Sequence

from .dispatcher import CodexDispatcher
from .environment import (
    inspect_codex_runtime,
    resolve_codex_model,
    without_openai_api_environment,
)
from .manifest import RunManifest, acquire_run_lock
from .pipeline import PipelineSettings, run_pipeline
from .provenance import build_run_identity, inspect_gabriel_installation


def _comma_list(value: str) -> tuple[str, ...]:
    values = tuple(item.strip() for item in value.split(",") if item.strip())
    if not values:
        raise argparse.ArgumentTypeError("Expected at least one comma-separated value.")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gabriel-codex",
        description=(
            "Run official GABRIEL 1.1.9 through Codex authenticated with ChatGPT; "
            "direct OpenAI API authentication is blocked."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor", help="verify GABRIEL pin, Codex model, and ChatGPT login"
    )
    doctor.add_argument("--model", help="explicit Codex model; otherwise use Codex config")
    doctor.add_argument("--codex-bin", default="codex")

    run = subparsers.add_parser("run", help="run rate/classify/extract on a CSV")
    run.add_argument("--input", required=True, type=Path)
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--text-column", default="full_text")
    run.add_argument("--id-column", default="review_id")
    run.add_argument("--keep-columns", type=_comma_list, default=("rating",))
    run.add_argument(
        "--tasks", type=_comma_list, default=("rate", "classify", "extract")
    )
    run.add_argument("--row-limit", type=int, default=0, help="0 means all rows")
    run.add_argument("--model", help="explicit Codex model; otherwise use Codex config")
    run.add_argument("--codex-bin", default="codex")
    run.add_argument("--chunk-size", type=int, default=10)
    run.add_argument("--workers", type=int, default=5)
    run.add_argument("--timeout-seconds", type=int, default=480)
    run.add_argument("--max-retries", type=int, default=2)
    run.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="reuse only fingerprint-matched GABRIEL and Codex checkpoints",
    )
    return parser


def _inspect(model_arg: str | None, codex_bin: str):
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
                "direct_openai_api": "blocked",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _run(args: argparse.Namespace) -> int:
    model, codex_runtime, gabriel_installation = _inspect(args.model, args.codex_bin)
    identity = build_run_identity(
        input_path=args.input,
        config_path=args.config,
        model=model,
        codex_runtime=codex_runtime,
        gabriel_installation=gabriel_installation,
        tasks=list(args.tasks),
        row_limit=args.row_limit,
        chunk_size=args.chunk_size,
        text_column=args.text_column,
        id_column=args.id_column,
        keep_columns=list(args.keep_columns),
    )
    with acquire_run_lock(args.output, identity["run_fingerprint"]):
        manifest = RunManifest.start(args.output, identity)
        try:
            dispatcher = CodexDispatcher(
                model=model.value,
                codex_version=codex_runtime.version,
                cache_namespace=identity["run_fingerprint"],
                codex_bin=args.codex_bin,
                chunk_size=args.chunk_size,
                workers=args.workers,
                timeout_seconds=args.timeout_seconds,
                max_retries=args.max_retries,
                resume=args.resume,
            )
            settings = PipelineSettings(
                input_path=args.input,
                output_dir=manifest.run_dir,
                config_path=args.config,
                text_column=args.text_column,
                id_column=args.id_column,
                keep_columns=tuple(args.keep_columns),
                tasks=tuple(args.tasks),
                row_limit=args.row_limit,
                model=model.value,
                resume=args.resume,
            )
            with without_openai_api_environment():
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
                    "run_dir": str(manifest.run_dir.resolve()),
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

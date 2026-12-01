from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from gabriel_codex.dispatcher import CodexDispatcher, _run_cancellable_command


class RecordingCodexRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.environments: list[dict[str, str]] = []

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        self.environments.append(dict(kwargs["env"]))

        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "identifier": "review-1_batch0",
                            "response": {"score": 91},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        events = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "thread-test"}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {
                            "input_tokens": 100,
                            "cached_input_tokens": 80,
                            "output_tokens": 10,
                        },
                    }
                ),
            ]
        )
        return subprocess.CompletedProcess(command, 0, stdout=events, stderr="")


class FailOnceCodexRunner(RecordingCodexRunner):
    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if not self.calls:
            self.calls.append(list(command))
            self.environments.append(dict(kwargs["env"]))
            return subprocess.CompletedProcess(
                command, 1, stdout="", stderr="temporary failure"
            )
        return super().__call__(command, **kwargs)


class CodexDispatcherTests(unittest.IsolatedAsyncioTestCase):
    def test_rejects_invalid_retry_and_timeout_settings(self) -> None:
        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli test",
                timeout_seconds=0,
            )
        with self.assertRaisesRegex(ValueError, "max_retries"):
            CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli test",
                max_retries=-1,
            )

    async def test_dispatches_through_explicit_codex_model_without_api_environment(self) -> None:
        runner = RecordingCodexRunner()
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "must-not-reach-codex",
                "OPENAI_BASE_URL": "https://api.example.invalid/v1",
                "OPENAI_ORG_ID": "org-secret",
                "OPENAI_PROJECT_ID": "project-secret",
            },
        ):
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=runner,
            )

            first = await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            second = await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(runner.calls), 1, "an exact rerun must use the validated cache")
        command = runner.calls[0]
        self.assertEqual(command[command.index("--model") + 1], "gpt-5.6-luna")
        self.assertIn("--ignore-user-config", command)
        self.assertIn("--ignore-rules", command)
        self.assertIn("--json", command)
        self.assertIn("--output-schema", command)
        self.assertTrue(
            Path(command[command.index("--output-schema") + 1]).is_absolute()
        )
        self.assertTrue(
            Path(command[command.index("--output-last-message") + 1]).is_absolute()
        )
        for variable in (
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "OPENAI_ORG_ID",
            "OPENAI_PROJECT_ID",
        ):
            self.assertNotIn(variable, runner.environments[0])

        self.assertEqual(first.loc[0, "Identifier"], "review-1_batch0")
        self.assertEqual(first.loc[0, "Model"], "gpt-5.6-luna")
        self.assertEqual(json.loads(first.loc[0, "Response"][0]), {"score": 91})
        self.assertEqual(second.to_dict("records"), first.to_dict("records"))

    async def test_changing_model_invalidates_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "responses.csv"
            first_runner = RecordingCodexRunner()
            first_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=first_runner,
            )
            await first_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

            second_runner = RecordingCodexRunner()
            second_dispatcher = CodexDispatcher(
                model="gpt-5.6-terra",
                codex_version="codex-cli 0.144.1",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=second_runner,
            )
            await second_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(first_runner.calls), 1)
        self.assertEqual(len(second_runner.calls), 1)

    async def test_relative_save_path_is_made_absolute_for_tmp_working_directory(self) -> None:
        runner = RecordingCodexRunner()
        previous_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as temp_dir:
            os.chdir(temp_dir)
            try:
                dispatcher = CodexDispatcher(
                    model="gpt-5.6-luna",
                    codex_version="codex-cli 0.144.1",
                    chunk_size=1,
                    workers=1,
                    resume=False,
                    command_runner=runner,
                )
                await dispatcher(
                    ["Return one JSON object."],
                    ["review-1_batch0"],
                    save_path="relative/responses.csv",
                    json_mode=True,
                )
            finally:
                os.chdir(previous_directory)

        command = runner.calls[0]
        self.assertTrue(
            Path(command[command.index("--output-schema") + 1]).is_absolute()
        )
        self.assertTrue(
            Path(command[command.index("--output-last-message") + 1]).is_absolute()
        )

    async def test_run_fingerprint_allows_resume_across_official_prompt_shuffle(self) -> None:
        runner = RecordingCodexRunner()
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="semantic-run-fingerprint",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=runner,
            )
            await dispatcher(
                ["Attributes ordered: sound, comfort, value."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            await dispatcher(
                ["Attributes ordered: value, sound, comfort."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            metadata_path = next((save_path.parent / "responses_codex_raw").glob("*.meta.json"))
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(metadata["cache_namespace"], "semantic-run-fingerprint")
        self.assertFalse(metadata["resume_prompt_hash_match"])
        self.assertEqual(metadata["cache_hits"], 1)

    async def test_corrupt_resume_checkpoint_is_recomputed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            first_runner = RecordingCodexRunner()
            first_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=first_runner,
            )
            await first_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            raw_dir = save_path.parent / "responses_codex_raw"
            checkpoint = next(
                path
                for path in raw_dir.glob("chunk_*.json")
                if not path.name.endswith((".schema.json", ".meta.json"))
            )
            checkpoint.write_text("not valid JSON", encoding="utf-8")

            recovery_runner = RecordingCodexRunner()
            recovery_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=recovery_runner,
            )
            recovered = await recovery_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(recovery_runner.calls), 1)
        self.assertEqual(json.loads(recovered.loc[0, "Response"][0]), {"score": 91})

    async def test_checkpoint_metadata_must_match_before_resume(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            first_runner = RecordingCodexRunner()
            dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=first_runner,
            )
            await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            metadata_path = next(
                (save_path.parent / "responses_codex_raw").glob("*.meta.json")
            )
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["model"] = "tampered-model"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

            recovery_runner = RecordingCodexRunner()
            recovered_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=recovery_runner,
            )
            await recovered_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["cache_hits"] = "not-an-integer"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            type_recovery_runner = RecordingCodexRunner()
            type_recovery_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=type_recovery_runner,
            )
            await type_recovery_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(recovery_runner.calls), 1)
        self.assertEqual(len(type_recovery_runner.calls), 1)

    async def test_checkpoint_output_hash_must_match_before_resume(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=RecordingCodexRunner(),
            )
            await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )
            raw_dir = save_path.parent / "responses_codex_raw"
            checkpoint = next(
                path
                for path in raw_dir.glob("chunk_*.json")
                if not path.name.endswith((".schema.json", ".meta.json"))
            )
            checkpoint.write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "identifier": "review-1_batch0",
                                "response": {"score": 12},
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            recovery_runner = RecordingCodexRunner()
            recovery_dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                cache_namespace="same-semantic-run",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=recovery_runner,
            )
            recovered = await recovery_dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(recovery_runner.calls), 1)
        self.assertEqual(json.loads(recovered.loc[0, "Response"][0]), {"score": 91})

    async def test_transient_codex_failure_is_retried_with_a_bound(self) -> None:
        runner = FailOnceCodexRunner()
        delays: list[float] = []
        with tempfile.TemporaryDirectory() as temp_dir:
            dispatcher = CodexDispatcher(
                model="gpt-5.6-luna",
                codex_version="codex-cli 0.144.1",
                chunk_size=1,
                workers=1,
                max_retries=1,
                resume=False,
                command_runner=runner,
                sleep=delays.append,
            )
            result = await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(Path(temp_dir) / "responses.csv"),
                json_mode=True,
            )

        self.assertEqual(len(runner.calls), 2)
        self.assertEqual(delays, [5])
        self.assertEqual(json.loads(result.loc[0, "Response"][0]), {"score": 91})

    async def test_explicit_empty_identifiers_do_not_fall_back_to_row_numbers(self) -> None:
        dispatcher = CodexDispatcher(
            model="gpt-5.6-luna",
            codex_version="codex-cli 0.144.1",
            command_runner=RecordingCodexRunner(),
        )
        with self.assertRaisesRegex(ValueError, "same length"):
            await dispatcher(["one prompt"], [], json_mode=True)

    def test_default_process_runner_honors_cancellation(self) -> None:
        cancelled = threading.Event()
        timer = threading.Timer(0.2, cancelled.set)
        started = time.monotonic()
        timer.start()
        try:
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                _run_cancellable_command(
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                    input="",
                    timeout=30,
                    cwd=tempfile.gettempdir(),
                    env=dict(os.environ),
                    cancel_event=cancelled,
                )
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - started, 3)


if __name__ == "__main__":
    unittest.main()

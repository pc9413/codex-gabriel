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

import gabriel
import pandas as pd

from gabriel_codex.dispatcher import CodexDispatcher, _run_cancellable_command


def _extract_items_from_stdin(prompt: str) -> list[dict[str, str]]:
    marker = "\nItems:\n"
    idx = prompt.index(marker)
    return json.loads(prompt[idx + len(marker) :])


class DynamicCodexRunner:
    """Fake codex exec runner that echoes valid JSON responses for each prompt item."""

    def __init__(self, payload_fn=None) -> None:
        self.calls: list[list[str]] = []
        self.environments: list[dict[str, str]] = []
        self.inputs: list[str] = []
        self.payload_fn = payload_fn or (lambda item: {"score": 91})

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        self.environments.append(dict(kwargs["env"]))
        self.inputs.append(str(kwargs["input"]))
        items = _extract_items_from_stdin(str(kwargs["input"]))
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "identifier": item["identifier"],
                            "response": self.payload_fn(item),
                        }
                        for item in items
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
                        "usage": {"input_tokens": 100, "output_tokens": 10},
                    }
                ),
            ]
        )
        return subprocess.CompletedProcess(command, 0, stdout=events, stderr="")


class FailOnceCodexRunner(DynamicCodexRunner):
    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if not self.calls:
            self.calls.append(list(command))
            self.environments.append(dict(kwargs["env"]))
            return subprocess.CompletedProcess(
                command, 1, stdout="", stderr="temporary failure"
            )
        return super().__call__(command, **kwargs)


class FatalCodexRunner:
    def __init__(self, stderr: str = "", event_error: str = "") -> None:
        self.calls: list[list[str]] = []
        self.stderr = stderr
        self.event_error = event_error

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        stdout = (
            json.dumps({"type": "error", "message": self.event_error}) + "\n"
            if self.event_error
            else ""
        )
        return subprocess.CompletedProcess(command, 1, stdout=stdout, stderr=self.stderr)


class CodexDispatcherTests(unittest.IsolatedAsyncioTestCase):
    def test_zero_arg_init_reads_codex_config_and_validates_args(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.toml"
            config_path.write_text('model = "gpt-6.2-astra"\n', encoding="utf-8")
            with patch.dict(os.environ, {"CODEX_HOME": temp_dir}, clear=False):
                dispatcher = CodexDispatcher()
        self.assertEqual(dispatcher.model, "gpt-6.2-astra")

        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            CodexDispatcher(model="gpt-6.2-astra", timeout_seconds=0)
        with self.assertRaisesRegex(ValueError, "max_retries"):
            CodexDispatcher(model="gpt-6.2-astra", max_retries=-1)
        with self.assertRaisesRegex(ValueError, "reasoning_effort"):
            CodexDispatcher(model="gpt-6.2-astra", reasoning_effort="   ")

    async def test_dispatches_with_disabled_shell_tool_and_reasoning_effort(self) -> None:
        runner = DynamicCodexRunner()
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "must-not-reach-codex",
                "OPENAI_BASE_URL": "https://api.example.invalid/v1",
            },
        ):
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            dispatcher = CodexDispatcher(
                model="gpt-6.2-astra",
                codex_bin="codex",
                reasoning_effort="low",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=runner,
            )
            result = await dispatcher(
                ["Return one JSON object."],
                ["review-1_batch0"],
                save_path=str(save_path),
                json_mode=True,
                model="gpt-5.6-luna",  # GABRIEL default kwarg must NOT override self.model
            )

        command = runner.calls[0]
        self.assertEqual(command[command.index("--model") + 1], "gpt-6.2-astra")
        self.assertIn("--disable", command)
        disabled = [command[i + 1] for i, tok in enumerate(command) if tok == "--disable"]
        self.assertIn("shell_tool", disabled)
        self.assertIn("plugins", disabled)
        self.assertIn("apps", disabled)
        self.assertIn('model_reasoning_effort="low"', command)
        self.assertNotIn("OPENAI_API_KEY", runner.environments[0])
        self.assertNotIn("OPENAI_BASE_URL", runner.environments[0])
        self.assertEqual(result.loc[0, "Model"], "gpt-6.2-astra")
        self.assertEqual(json.loads(result.loc[0, "Response"][0]), {"score": 91})

    async def test_per_identifier_resume_across_shuffled_prompts_and_chunk_size_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            runner1 = DynamicCodexRunner()
            d1 = CodexDispatcher(
                model="gpt-6.2-astra",
                chunk_size=1,
                workers=1,
                resume=True,
                command_runner=runner1,
            )
            await d1(
                ["Attributes: a, b."],
                ["id-1"],
                save_path=str(save_path),
                json_mode=True,
            )

            # Shuffled prompt & larger chunk_size & extra item -> only id-2 should run!
            runner2 = DynamicCodexRunner()
            d2 = CodexDispatcher(
                model="gpt-6.2-astra",
                chunk_size=5,
                workers=1,
                resume=True,
                command_runner=runner2,
            )
            second = await d2(
                ["Attributes: b, a.", "Attributes: b, a."],
                ["id-1", "id-2"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(runner1.calls), 1)
        self.assertEqual(len(runner2.calls), 1)
        sent_items = _extract_items_from_stdin(runner2.inputs[0])
        self.assertEqual([item["identifier"] for item in sent_items], ["id-2"])
        self.assertEqual(second["Identifier"].tolist(), ["id-1", "id-2"])
        self.assertEqual(len(second), 2)

    async def test_model_or_reasoning_change_or_reset_files_invalidates_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "responses.csv"
            r1 = DynamicCodexRunner()
            d1 = CodexDispatcher(
                model="gpt-6.2-astra",
                reasoning_effort="low",
                chunk_size=1,
                workers=1,
                command_runner=r1,
            )
            await d1(["p1"], ["id-1"], save_path=str(save_path), json_mode=True)

            # Different reasoning_effort -> rerun
            r2 = DynamicCodexRunner()
            d2 = CodexDispatcher(
                model="gpt-6.2-astra",
                reasoning_effort="medium",
                chunk_size=1,
                workers=1,
                command_runner=r2,
            )
            await d2(["p1"], ["id-1"], save_path=str(save_path), json_mode=True)

            # Different model -> rerun
            r3 = DynamicCodexRunner()
            d3 = CodexDispatcher(
                model="gpt-5.6-luna",
                reasoning_effort="medium",
                chunk_size=1,
                workers=1,
                command_runner=r3,
            )
            await d3(["p1"], ["id-1"], save_path=str(save_path), json_mode=True)

            # Same model & effort, but reset_files=True -> rerun
            r4 = DynamicCodexRunner()
            d4 = CodexDispatcher(
                model="gpt-5.6-luna",
                reasoning_effort="medium",
                chunk_size=1,
                workers=1,
                command_runner=r4,
            )
            await d4(
                ["p1"],
                ["id-1"],
                save_path=str(save_path),
                json_mode=True,
                reset_files=True,
            )

        self.assertEqual(len(r1.calls), 1)
        self.assertEqual(len(r2.calls), 1)
        self.assertEqual(len(r3.calls), 1)
        self.assertEqual(len(r4.calls), 1)

    async def test_corrupt_checkpoint_line_is_skipped_and_recomputed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "rate" / "responses.csv"
            checkpoint = save_path.parent / "responses_codex_raw" / "checkpoint.jsonl"
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
            checkpoint.write_text(
                "{corrupt json line\n"
                + json.dumps({"identifier": "id-1", "response": "not-json", "model": "gpt-6.2-astra", "json_mode": True, "reasoning_effort": None, "cache_namespace": None})
                + "\n",
                encoding="utf-8",
            )
            runner = DynamicCodexRunner()
            dispatcher = CodexDispatcher(
                model="gpt-6.2-astra",
                chunk_size=1,
                workers=1,
                command_runner=runner,
            )
            recovered = await dispatcher(
                ["Return JSON."],
                ["id-1"],
                save_path=str(save_path),
                json_mode=True,
            )

        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(json.loads(recovered.loc[0, "Response"][0]), {"score": 91})

    async def test_empty_prompts_returns_valid_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = Path(temp_dir) / "empty.csv"
            dispatcher = CodexDispatcher(
                model="gpt-6.2-astra",
                command_runner=DynamicCodexRunner(),
            )
            result = await dispatcher([], [], save_path=str(save_path), json_mode=True)
            self.assertTrue(save_path.exists())
        self.assertEqual(len(result), 0)
        self.assertIn("Identifier", result.columns)
        self.assertIn("Response", result.columns)

    async def test_rejects_unsupported_modalities_and_tools_but_allows_web_search_false(self) -> None:
        runner = DynamicCodexRunner()
        dispatcher = CodexDispatcher(model="gpt-6.2-astra", command_runner=runner)
        with tempfile.TemporaryDirectory() as temp_dir:
            save_path = str(Path(temp_dir) / "r.csv")
            ok = await dispatcher(
                ["hi"], ["1"], save_path=save_path, web_search=False, tools=[]
            )
            self.assertEqual(len(ok), 1)
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, n=2)
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, web_search=True)
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, prompt_images={"1": ["x"]})
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, prompt_audio={"1": [{}]})
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, prompt_pdfs={"1": [{}]})
            with self.assertRaises(NotImplementedError):
                await dispatcher(["hi"], ["1"], save_path=save_path, tools=[{"type": "x"}])

    async def test_transient_failure_retries_while_fatal_error_fails_fast(self) -> None:
        delays: list[float] = []
        with tempfile.TemporaryDirectory() as temp_dir:
            retry_runner = FailOnceCodexRunner()
            d1 = CodexDispatcher(
                model="gpt-6.2-astra",
                chunk_size=1,
                workers=1,
                max_retries=1,
                resume=False,
                command_runner=retry_runner,
                sleep=delays.append,
            )
            result = await d1(
                ["Return JSON."],
                ["id-1"],
                save_path=str(Path(temp_dir) / "retry.csv"),
                json_mode=True,
            )
            self.assertEqual(len(retry_runner.calls), 2)
            self.assertEqual(delays, [5])
            self.assertEqual(json.loads(result.loc[0, "Response"][0]), {"score": 91})

            fatal_runner = FatalCodexRunner(event_error="model_not_in_accessible_catalog")
            d2 = CodexDispatcher(
                model="gpt-6.2-astra",
                chunk_size=1,
                workers=1,
                max_retries=3,
                resume=False,
                command_runner=fatal_runner,
                sleep=delays.append,
            )
            with self.assertRaisesRegex(RuntimeError, "model_not_in_accessible_catalog"):
                await d2(
                    ["Return JSON."],
                    ["id-1"],
                    save_path=str(Path(temp_dir) / "fatal.csv"),
                    json_mode=True,
                )
            self.assertEqual(len(fatal_runner.calls), 1)

    async def test_integrates_directly_with_official_gabriel_rate_and_whatever(self) -> None:
        def payload_fn(item: dict[str, str]):
            if "clarity" in item["gabriel_prompt"]:
                return {"clarity": 88}
            return "Hello from Codex"

        runner = DynamicCodexRunner(payload_fn=payload_fn)
        with tempfile.TemporaryDirectory() as temp_dir:
            dispatcher = CodexDispatcher(
                model="gpt-6.2-astra",
                reasoning_effort="low",
                chunk_size=2,
                workers=1,
                command_runner=runner,
            )
            df = pd.DataFrame([{"id": "1", "text": "Crystal clear sound."}])
            rated = await gabriel.rate(
                df,
                "text",
                attributes={"clarity": "Sound clarity from 0 to 100."},
                save_dir=str(Path(temp_dir) / "rate"),
                get_all_responses_fn=dispatcher,
            )
            whatever_df = await gabriel.whatever(
                prompts=["Say hello."],
                save_dir=str(Path(temp_dir) / "whatever"),
                get_all_responses_fn=dispatcher,
            )

        self.assertEqual(rated.loc[0, "clarity"], 88)
        self.assertIn("Hello from Codex", str(whatever_df.loc[0, "Response"]))
        self.assertTrue(all(call[call.index("--model") + 1] == "gpt-6.2-astra" for call in runner.calls))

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

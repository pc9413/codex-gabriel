from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Optional
from unittest.mock import patch

import pandas as pd

from gabriel_codex.pipeline import PipelineSettings, _write_csv_atomic, run_pipeline


class DeterministicDispatcher:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(
        self,
        prompts: list[str],
        identifiers: Optional[list[str]] = None,
        *,
        save_path: str,
        json_mode: bool,
        model: str,
        **_: Any,
    ) -> pd.DataFrame:
        self.calls.append(
            {
                "prompts": prompts,
                "identifiers": identifiers,
                "save_path": save_path,
                "json_mode": json_mode,
                "model": model,
            }
        )
        rows = []
        for identifier, prompt in zip(identifiers or [], prompts):
            if "sentiment_score" in prompt:
                response = {"sentiment_score": 80}
            elif "is_positive" in prompt:
                response = {"is_positive": True}
            elif "mentioned_topic" in prompt:
                response = {"review": {"mentioned_topic": "hearing"}}
            else:  # pragma: no cover - makes an unexpected prompt obvious
                raise AssertionError(f"Unknown prompt: {prompt[:200]}")
            rows.append(
                {
                    "Identifier": identifier,
                    "Response": [json.dumps(response)],
                    "Successful": True,
                    "Error Log": None,
                    "Model": model,
                }
            )
        result = pd.DataFrame(rows)
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(save_path, index=False)
        return result


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    def test_atomic_csv_write_preserves_previous_result_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            result_path = Path(temp_dir) / "results.csv"
            result_path.write_text("old-result\n", encoding="utf-8")
            frame = pd.DataFrame([{"review_id": "r1"}])
            with patch.object(frame, "to_csv", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    _write_csv_atomic(frame, result_path)

            self.assertEqual(result_path.read_text(encoding="utf-8"), "old-result\n")
            self.assertFalse(result_path.with_suffix(".csv.tmp").exists())

    async def test_official_rate_classify_extract_pipeline_preserves_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            config_path = root / "task.json"
            output_dir = root / "run"
            pd.DataFrame(
                [
                    {"review_id": "r1", "rating": 5, "full_text": "Excellent hearing aid."},
                    {"review_id": "r2", "rating": 2, "full_text": "Hard to use."},
                ]
            ).to_csv(input_path, index=False)
            config_path.write_text(
                json.dumps(
                    {
                        "rate": {
                            "attributes": {"sentiment_score": "Overall sentiment from 0 to 100."},
                            "rating_scale": "Use an integer from 0 to 100.",
                        },
                        "classify": {
                            "labels": {"is_positive": "The review is clearly positive."}
                        },
                        "extract": {
                            "fields": {"mentioned_topic": "Return a short topic or not_mentioned."},
                            "additional_instructions": "Return one review object.",
                        },
                    }
                ),
                encoding="utf-8",
            )
            dispatcher = DeterministicDispatcher()
            settings = PipelineSettings(
                input_path=input_path,
                output_dir=output_dir,
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=("rating",),
                tasks=("rate", "classify", "extract"),
                row_limit=0,
                model="gpt-5.6-luna",
                resume=False,
            )

            result = await run_pipeline(settings, dispatcher)

            saved = pd.read_csv(result.results_path)

        self.assertEqual(saved["review_id"].tolist(), ["r1", "r2"])
        self.assertEqual(saved["sentiment_score"].tolist(), [80, 80])
        self.assertEqual(saved["is_positive"].tolist(), [True, True])
        self.assertEqual(saved["mentioned_topic"].tolist(), ["hearing", "hearing"])
        self.assertEqual(len(dispatcher.calls), 3)
        self.assertTrue(all(call["model"] == "gpt-5.6-luna" for call in dispatcher.calls))

    async def test_same_spec_renders_identical_prompts_when_resuming(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            config_path = root / "task.json"
            output_dir = root / "run"
            pd.DataFrame(
                [{"review_id": "r1", "full_text": "A sufficiently detailed review for testing."}]
            ).to_csv(input_path, index=False)
            config_path.write_text(
                json.dumps(
                    {
                        "rate": {
                            "attributes": {"sentiment_score": "Overall sentiment from 0 to 100."},
                            "rating_scale": "Use an integer from 0 to 100.",
                        }
                    }
                ),
                encoding="utf-8",
            )
            dispatcher = DeterministicDispatcher()
            initial = PipelineSettings(
                input_path=input_path,
                output_dir=output_dir,
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=(),
                tasks=("rate",),
                row_limit=0,
                model="gpt-5.6-luna",
                resume=False,
            )
            resumed = PipelineSettings(**{**initial.__dict__, "resume": True})

            await run_pipeline(initial, dispatcher)
            await run_pipeline(resumed, dispatcher)

        self.assertEqual(dispatcher.calls[0]["prompts"], dispatcher.calls[1]["prompts"])

if __name__ == "__main__":
    unittest.main()

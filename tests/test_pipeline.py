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
    def __init__(self, *, all_unknown_extract: bool = False, negative_rate: Optional[int] = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.all_unknown_extract = all_unknown_extract
        self.negative_rate = negative_rate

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
                score = self.negative_rate if self.negative_rate is not None else 80
                response = {"sentiment_score": score}
            elif "is_positive" in prompt:
                response = {"is_positive": True}
            elif "mentioned_topic" in prompt:
                val = "unknown" if self.all_unknown_extract else "hearing"
                response = {"review": {"mentioned_topic": val}}
            else:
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

    async def test_preserves_leading_zero_ids_skips_blank_texts_and_handles_whitespace_dupes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            config_path = root / "task.json"
            output_dir = root / "out"
            input_path.write_text(
                "review_id,full_text\n"
                "00123,Great sound\n"
                "00124,Great   sound\n"
                "00125,\n"
                "00126,   \n",
                encoding="utf-8",
            )
            config_path.write_text(
                json.dumps(
                    {
                        "rate": {"attributes": {"sentiment_score": "Sentiment 0-100."}},
                        "classify": {"labels": {"is_positive": "Review is positive."}},
                        "extract": {"fields": {"mentioned_topic": "Topic or unknown."}},
                    }
                ),
                encoding="utf-8",
            )
            dispatcher = DeterministicDispatcher(all_unknown_extract=True)
            settings = PipelineSettings(
                input_path=input_path,
                output_dir=output_dir,
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=(),
                tasks=("rate", "classify", "extract"),
                row_limit=0,
                model="gpt-6.2-astra",
                resume=False,
            )

            result = await run_pipeline(settings, dispatcher)
            saved = pd.read_csv(result.results_path, dtype={"review_id": str})

        self.assertEqual(saved["review_id"].tolist(), ["00123", "00124", "00125", "00126"])
        # Blank rows must NOT be sent to dispatcher: rate(2), classify(1 unique collapsed), extract(2)
        self.assertEqual([len(c["prompts"]) for c in dispatcher.calls], [2, 1, 2])
        self.assertEqual(saved.loc[0, "is_positive"], True)
        self.assertEqual(saved.loc[1, "is_positive"], True)
        self.assertTrue(pd.isna(saved.loc[2, "sentiment_score"]))
        self.assertTrue(pd.isna(saved.loc[3, "is_positive"]))
        # Extract all-unknown -> all NA in row, must succeed!
        self.assertTrue(saved["mentioned_topic"].isna().all())

    async def test_all_blank_texts_skips_dispatcher_and_writes_na_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            config_path = root / "task.json"
            output_dir = root / "out"
            input_path.write_text("review_id,full_text\n001,\n002,   \n", encoding="utf-8")
            config_path.write_text(
                json.dumps({"rate": {"attributes": {"sentiment_score": "Score"}}}),
                encoding="utf-8",
            )
            dispatcher = DeterministicDispatcher()
            settings = PipelineSettings(
                input_path=input_path,
                output_dir=output_dir,
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=(),
                tasks=("rate",),
                row_limit=0,
                model="gpt-6.2-astra",
            )
            result = await run_pipeline(settings, dispatcher)
            saved = pd.read_csv(result.results_path, dtype={"review_id": str})

        self.assertEqual(len(dispatcher.calls), 0)
        self.assertEqual(saved["review_id"].tolist(), ["001", "002"])
        self.assertIn("sentiment_score", saved.columns)
        self.assertTrue(saved["sentiment_score"].isna().all())

    async def test_negative_scores_preserved_unless_missing_values_configured(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            config_path = root / "task.json"
            pd.DataFrame([{"review_id": "r1", "full_text": "Neutral"}]).to_csv(input_path, index=False)

            config_path.write_text(
                json.dumps({"rate": {"attributes": {"sentiment_score": "Score -5 to +5"}}}),
                encoding="utf-8",
            )
            s1 = PipelineSettings(
                input_path=input_path,
                output_dir=root / "out1",
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=(),
                tasks=("rate",),
                row_limit=0,
                model="gpt-6.2-astra",
            )
            res1 = await run_pipeline(s1, DeterministicDispatcher(negative_rate=-3))
            df1 = pd.read_csv(res1.results_path)
            self.assertEqual(df1.loc[0, "sentiment_score"], -3)

            config_path.write_text(
                json.dumps(
                    {
                        "rate": {
                            "attributes": {"sentiment_score": "Score 0-100 or -1"},
                            "missing_values": [-1],
                        }
                    }
                ),
                encoding="utf-8",
            )
            s2 = PipelineSettings(
                input_path=input_path,
                output_dir=root / "out2",
                config_path=config_path,
                text_column="full_text",
                id_column="review_id",
                keep_columns=(),
                tasks=("rate",),
                row_limit=0,
                model="gpt-6.2-astra",
            )
            res2 = await run_pipeline(s2, DeterministicDispatcher(negative_rate=-1))
            df2 = pd.read_csv(res2.results_path)
            self.assertTrue(pd.isna(df2.loc[0, "sentiment_score"]))

    def test_truly_missing_id_in_task_output_raises(self) -> None:
        from gabriel_codex.pipeline import _merge_columns

        with self.assertRaisesRegex(RuntimeError, "missing identifier"):
            _merge_columns(
                pd.DataFrame([{"review_id": "r1"}, {"review_id": "r2"}]),
                pd.DataFrame([{"review_id": "r1", "sentiment_score": 80}]),
                id_column="review_id",
                columns=["sentiment_score"],
                expected_ids={"r1", "r2"},
                task_name="rate",
            )


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from gabriel_codex.manifest import RunManifest, acquire_run_lock


class ManifestTests(unittest.TestCase):
    def test_manifest_writes_directly_to_output_dir_and_records_completion(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "my_run"
            run_info = {
                "task_config": {"path": "/tmp/task.json", "sha256": "abc123"},
                "model": {"requested": "gpt-6.2-astra"},
            }
            manifest = RunManifest.start(output_dir, run_info)
            running = json.loads(manifest.path.read_text(encoding="utf-8"))
            result_path = output_dir / "results.csv"
            result_path.write_text("review_id,score\nr1,90\n", encoding="utf-8")

            manifest.complete(
                result_path=result_path, row_count=1, columns=["review_id", "score"]
            )
            completed = json.loads(manifest.path.read_text(encoding="utf-8"))

        self.assertEqual(manifest.output_dir, output_dir)
        self.assertEqual(manifest.path, output_dir / "run_manifest.json")
        self.assertEqual(running["status"], "running")
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["path"], "results.csv")
        self.assertEqual(completed["result"]["row_count"], 1)

    def test_manifest_records_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = RunManifest.start(Path(temp_dir), {"task_config": {"sha256": "a"}})
            manifest.fail(ValueError("bad input"))
            failed = json.loads(manifest.path.read_text(encoding="utf-8"))

        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"]["type"], "ValueError")
        self.assertEqual(failed["error"]["message"], "bad input")

    def test_resume_blocks_different_config_unless_resume_false(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            RunManifest.start(output_dir, {"task_config": {"sha256": "cfg-1"}})

            with self.assertRaisesRegex(RuntimeError, "different task config"):
                RunManifest.start(
                    output_dir, {"task_config": {"sha256": "cfg-2"}}, resume=True
                )

            overwritten = RunManifest.start(
                output_dir, {"task_config": {"sha256": "cfg-2"}}, resume=False
            )
            doc = json.loads(overwritten.path.read_text(encoding="utf-8"))

        self.assertEqual(doc["task_config"]["sha256"], "cfg-2")

    def test_same_output_dir_cannot_be_locked_concurrently(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with acquire_run_lock(output_dir):
                with self.assertRaisesRegex(RuntimeError, "already using"):
                    with acquire_run_lock(output_dir):
                        self.fail("the second lock must not be acquired")


if __name__ == "__main__":
    unittest.main()

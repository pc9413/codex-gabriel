from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from gabriel_codex.manifest import RunManifest, acquire_run_lock


class ManifestTests(unittest.TestCase):
    def test_manifest_records_running_and_completed_result_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            identity = {
                "run_fingerprint": "a" * 64,
                "model": {"requested": "gpt-5.6-luna"},
            }
            manifest = RunManifest.start(root, identity)
            running = json.loads(manifest.path.read_text(encoding="utf-8"))
            result_path = manifest.run_dir / "results.csv"
            result_path.write_text("review_id,score\nr1,90\n", encoding="utf-8")

            manifest.complete(result_path=result_path, row_count=1, columns=["review_id", "score"])
            completed = json.loads(manifest.path.read_text(encoding="utf-8"))

        self.assertEqual(manifest.run_dir.name, "run_aaaaaaaaaaaaaaaa")
        self.assertEqual(running["status"], "running")
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["path"], "results.csv")
        self.assertEqual(completed["result"]["row_count"], 1)
        self.assertEqual(
            completed["result"]["sha256"],
            "2be0ecb6a571f85a9932292186922dc65bbba1170ff8b248f2ea6bdc10985469",
        )

    def test_manifest_records_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = RunManifest.start(
                Path(temp_dir), {"run_fingerprint": "b" * 64}
            )
            manifest.fail(ValueError("bad input"))
            failed = json.loads(manifest.path.read_text(encoding="utf-8"))

        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"]["type"], "ValueError")
        self.assertEqual(failed["error"]["message"], "bad input")

    def test_failed_resume_preserves_previous_completed_result(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            identity = {"run_fingerprint": "c" * 64}
            first = RunManifest.start(root, identity)
            result_path = first.run_dir / "results.csv"
            result_path.write_text("review_id,score\nr1,90\n", encoding="utf-8")
            first.complete(
                result_path=result_path,
                row_count=1,
                columns=["review_id", "score"],
            )

            resumed = RunManifest.start(root, identity)
            resumed.fail(RuntimeError("temporary Codex outage"))
            document = json.loads(resumed.path.read_text(encoding="utf-8"))

        self.assertEqual(document["status"], "completed")
        self.assertEqual(document["result"]["row_count"], 1)
        self.assertEqual(document["last_attempt"]["status"], "failed")
        self.assertEqual(
            document["last_attempt"]["error"]["message"], "temporary Codex outage"
        )

    def test_failed_resume_does_not_claim_a_changed_result_is_completed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            identity = {"run_fingerprint": "d" * 64}
            first = RunManifest.start(root, identity)
            result_path = first.run_dir / "results.csv"
            result_path.write_text("review_id,score\nr1,90\n", encoding="utf-8")
            first.complete(
                result_path=result_path,
                row_count=1,
                columns=["review_id", "score"],
            )
            result_path.write_text("truncated", encoding="utf-8")

            resumed = RunManifest.start(root, identity)
            resumed.fail(OSError("disk full"))
            document = json.loads(resumed.path.read_text(encoding="utf-8"))

        self.assertEqual(document["status"], "failed")
        self.assertNotIn("result", document)
        self.assertEqual(document["error"]["message"], "disk full")

    def test_same_run_fingerprint_cannot_be_written_concurrently(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            fingerprint = "e" * 64
            with acquire_run_lock(root, fingerprint):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    with acquire_run_lock(root, fingerprint):
                        self.fail("the second lock must not be acquired")


if __name__ == "__main__":
    unittest.main()

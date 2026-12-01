from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from gabriel_codex.environment import CodexRuntime, ResolvedModel
from gabriel_codex.provenance import (
    EXPECTED_GABRIEL_COMMIT,
    EXPECTED_GABRIEL_VERSION,
    GabrielInstallation,
    build_run_identity,
    sha256_file,
    validate_gabriel_installation,
)


class ProvenanceTests(unittest.TestCase):
    def test_file_hash_uses_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "value.txt"
            path.write_text("abc", encoding="utf-8")
            digest = sha256_file(path)

        self.assertEqual(
            digest,
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )

    def test_run_fingerprint_changes_with_model_but_is_otherwise_stable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "input.csv"
            config_path = Path(temp_dir) / "task.json"
            input_path.write_text("review_id,full_text\n1,hello\n", encoding="utf-8")
            config_path.write_text('{"rate": {}}\n', encoding="utf-8")
            installation = GabrielInstallation(
                distribution_version=EXPECTED_GABRIEL_VERSION,
                source_version=EXPECTED_GABRIEL_VERSION,
                commit_id=EXPECTED_GABRIEL_COMMIT,
                module_path="/isolated/gabriel/__init__.py",
            )
            runtime = CodexRuntime("codex-cli 0.144.1", "ChatGPT")

            luna = build_run_identity(
                input_path=input_path,
                config_path=config_path,
                model=ResolvedModel("gpt-5.6-luna", "codex_config"),
                codex_runtime=runtime,
                gabriel_installation=installation,
                tasks=["rate", "classify"],
                row_limit=100,
                chunk_size=10,
                text_column="full_text",
                id_column="review_id",
                keep_columns=["rating"],
            )
            luna_again = build_run_identity(
                input_path=input_path,
                config_path=config_path,
                model=ResolvedModel("gpt-5.6-luna", "codex_config"),
                codex_runtime=runtime,
                gabriel_installation=installation,
                tasks=["rate", "classify"],
                row_limit=100,
                chunk_size=10,
                text_column="full_text",
                id_column="review_id",
                keep_columns=["rating"],
            )
            terra = build_run_identity(
                input_path=input_path,
                config_path=config_path,
                model=ResolvedModel("gpt-5.6-terra", "command_line"),
                codex_runtime=runtime,
                gabriel_installation=installation,
                tasks=["rate", "classify"],
                row_limit=100,
                chunk_size=10,
                text_column="full_text",
                id_column="review_id",
                keep_columns=["rating"],
            )

        self.assertEqual(luna["run_fingerprint"], luna_again["run_fingerprint"])
        self.assertNotEqual(luna["run_fingerprint"], terra["run_fingerprint"])
        self.assertEqual(luna["model"]["runtime_reported"], None)
        self.assertTrue(luna["model"]["passed_explicitly_to_codex"])
        self.assertIn(
            runtime.version, luna["model"]["runtime_reporting_note"]
        )
        self.assertEqual(luna["execution"]["inference_channel"], "codex exec")
        self.assertEqual(luna["execution"]["codex_auth_mode"], "ChatGPT")
        self.assertEqual(luna["execution"]["direct_openai_api"], "blocked")
        self.assertTrue(luna["execution"]["api_environment_removed"])

    def test_wrong_gabriel_version_or_commit_is_rejected(self) -> None:
        wrong_version = GabrielInstallation(
            distribution_version="1.1.8",
            source_version="1.1.8",
            commit_id="559be86498ad61f7ea822fdb0ea80cfde1bd88c6",
            module_path="/legacy/gabriel/__init__.py",
        )
        with self.assertRaisesRegex(RuntimeError, "1.1.9"):
            validate_gabriel_installation(wrong_version)


if __name__ == "__main__":
    unittest.main()

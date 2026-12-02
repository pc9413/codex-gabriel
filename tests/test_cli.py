from __future__ import annotations

import os
import subprocess
import sys
import unittest

from gabriel_codex.cli import build_parser


class CliTests(unittest.TestCase):
    def test_module_help_exposes_doctor_and_run_commands(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "gabriel_codex", "--help"],
            text=True,
            capture_output=True,
            env=dict(os.environ),
            timeout=30,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("doctor", completed.stdout)
        self.assertIn("run", completed.stdout)
        self.assertIn("ChatGPT", completed.stdout)

    def test_run_parser_defaults_and_optional_keep_columns(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args(
            ["run", "--input", "in.csv", "--output", "out", "--config", "cfg.json"]
        )
        self.assertEqual(default_args.keep_columns, ())
        self.assertIsNone(default_args.codex_bin)
        self.assertIsNone(default_args.reasoning_effort)

        empty_keep = parser.parse_args(
            [
                "run",
                "--input",
                "in.csv",
                "--output",
                "out",
                "--config",
                "cfg.json",
                "--keep-columns",
                "",
                "--reasoning-effort",
                "low",
            ]
        )
        self.assertEqual(empty_keep.keep_columns, ())
        self.assertEqual(empty_keep.reasoning_effort, "low")

        multi_keep = parser.parse_args(
            [
                "run",
                "--input",
                "in.csv",
                "--output",
                "out",
                "--config",
                "cfg.json",
                "--keep-columns",
                "rating, brand",
            ]
        )
        self.assertEqual(multi_keep.keep_columns, ("rating", "brand"))


if __name__ == "__main__":
    unittest.main()

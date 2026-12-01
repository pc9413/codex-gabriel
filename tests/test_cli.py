from __future__ import annotations

import os
import subprocess
import sys
import unittest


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


if __name__ == "__main__":
    unittest.main()

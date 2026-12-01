from __future__ import annotations

import ast
import unittest
from pathlib import Path


class NoDirectOpenAIApiTests(unittest.TestCase):
    def test_adapter_has_no_openai_sdk_import_or_api_hostname(self) -> None:
        package_dir = Path(__file__).resolve().parents[1] / "src" / "gabriel_codex"
        violations: list[str] = []
        for path in sorted(package_dir.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    if any(alias.name == "openai" or alias.name.startswith("openai.") for alias in node.names):
                        violations.append(f"{path.name}: import openai")
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module == "openai" or module.startswith("openai."):
                        violations.append(f"{path.name}: from openai import ...")
            if "api.openai.com" in source.lower():
                violations.append(f"{path.name}: direct API hostname")

        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()

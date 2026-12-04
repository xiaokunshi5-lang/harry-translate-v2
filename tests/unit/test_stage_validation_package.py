from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VALIDATION_DIR = ROOT / "scripts" / "windows" / "stage-validation"
BUILDER = ROOT / "scripts" / "release" / "build_windows_stage_validation.py"


class StageValidationPackageTests(unittest.TestCase):
    def test_validation_sources_exist_and_have_valid_cases(self) -> None:
        required = [
            VALIDATION_DIR / "validate-stage.cmd",
            VALIDATION_DIR / "validate-stage.ps1",
            VALIDATION_DIR / "WINDOWS_VALIDATION.md",
            VALIDATION_DIR / "validation-cases.json",
        ]
        for path in required:
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file())
        cases = json.loads(required[-1].read_text(encoding="utf-8"))
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [f"S1-WIN-{index:02d}" for index in range(1, 10)])

    def test_windows_validators_are_crlf_and_bom_free(self) -> None:
        for filename in ("validate-stage.cmd", "validate-stage.ps1"):
            payload = (VALIDATION_DIR / filename).read_bytes()
            with self.subTest(path=filename):
                self.assertFalse(payload.startswith(b"\xef\xbb\xbf"))
                self.assertIn(b"\r\n", payload)
                self.assertIsNone(re.search(rb"(?<!\r)\n", payload))

    def test_validation_builder_check_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(BUILDER), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("STAGE VALIDATION CHECK PASS", result.stdout)

    def test_validation_scripts_avoid_retired_process_probe(self) -> None:
        needle = "w" + "mic"
        for path in (
            ROOT / "scripts" / "rollback.ps1",
            ROOT / "scripts" / "rollback.bat",
            VALIDATION_DIR / "validate-stage.ps1",
            VALIDATION_DIR / "validate-stage.cmd",
        ):
            text = path.read_text(encoding="utf-8").casefold()
            with self.subTest(path=path.name):
                self.assertNotIn(needle, text)

    def test_windows_validator_requires_x64_and_tracked_protected_changes(self) -> None:
        text = (VALIDATION_DIR / "validate-stage.ps1").read_text(encoding="utf-8")
        for token in (
            "Get-HostArchitecture",
            'Assert-Condition ($Architecture -eq "AMD64")',
            ".agents\\tracked.txt",
            "scripts\\tracked.txt",
            "glossary_bank\\tracked.json",
            "unlisted package file",
        ):
            with self.subTest(token=token):
                self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()

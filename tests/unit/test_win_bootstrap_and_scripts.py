from __future__ import annotations

import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
WINDOWS_SCRIPTS = (
    SCRIPTS / "rollback.ps1",
    SCRIPTS / "rollback.bat",
)


def assert_crlf_without_bom(case: unittest.TestCase, path: Path) -> None:
    payload = path.read_bytes()
    case.assertTrue(payload, f"{path.name} must not be empty")
    case.assertFalse(payload.startswith(b"\xef\xbb\xbf"), f"{path.name} must not contain a BOM")
    case.assertIn(b"\r\n", payload, f"{path.name} must use CRLF")
    case.assertIsNone(re.search(rb"(?<!\r)\n", payload), f"{path.name} contains a lone LF")


class WindowsBootstrapAndScriptTests(unittest.TestCase):
    def test_gitattributes_declares_dual_platform_line_endings(self) -> None:
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        for rule in (
            "* text=auto eol=lf",
            "*.bat text eol=crlf",
            "*.cmd text eol=crlf",
            "*.ps1 text eol=crlf",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, attributes)

    def test_windows_rollback_scripts_are_crlf_and_bom_free(self) -> None:
        for path in WINDOWS_SCRIPTS:
            with self.subTest(path=path.name):
                assert_crlf_without_bom(self, path)

    def test_windows_rollback_scripts_have_no_retired_process_probe(self) -> None:
        for path in WINDOWS_SCRIPTS:
            text = path.read_text(encoding="utf-8").casefold()
            with self.subTest(path=path.name):
                self.assertNotIn("wmic", text)
                self.assertNotIn("git stash create", text)

    def test_powershell_rollback_contract_is_lossless_and_explicit(self) -> None:
        text = (SCRIPTS / "rollback.ps1").read_text(encoding="utf-8")
        for token in (
            "rescue/head_",
            "rescue/wip_",
            "--dry-run",
            "--list",
            "$ProtectedAssets",
            "$RuntimeFiles",
            "Get-CimInstance",
            "robocopy",
            "git reset --hard",
            "git clean",
        ):
            with self.subTest(token=token):
                self.assertIn(token, text)
        for protected in (
            ".venv-v2",
            "node_modules",
            "src-tauri/target",
            "glossary_bank",
            "config/user_settings.json",
            "config/glossary.json",
            ".agents",
            ".env",
        ):
            with self.subTest(protected=protected):
                self.assertIn(protected, text)

    def test_batch_entrypoint_sets_utf8_and_propagates_exit_code(self) -> None:
        text = (SCRIPTS / "rollback.bat").read_text(encoding="utf-8")
        for token in (
            "chcp 65001",
            "PYTHONUTF8=1",
            "powershell",
            "rollback.ps1",
            "%ERRORLEVEL%",
            "exit /b",
        ):
            with self.subTest(token=token):
                self.assertIn(token, text)

    def test_powershell_can_parse_script_when_available(self) -> None:
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if powershell is None:
            self.assertTrue((SCRIPTS / "rollback.ps1").is_file())
            return
        command = (
            "$null = [ScriptBlock]::Create("
            "(Get-Content -LiteralPath $args[0] -Raw)); exit 0"
        )
        result = subprocess.run(
            [powershell, "-NoProfile", "-Command", command, str(SCRIPTS / "rollback.ps1")],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_windows_entrypoints_require_explicit_target(self) -> None:
        if os.name != "nt":
            self.assertTrue((SCRIPTS / "rollback.bat").is_file())
            return
        result = subprocess.run(
            ["cmd", "/c", str(SCRIPTS / "rollback.bat")],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Usage", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

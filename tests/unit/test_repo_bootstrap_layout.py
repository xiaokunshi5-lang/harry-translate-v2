from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class RepositoryBootstrapLayoutTests(unittest.TestCase):
    def test_required_directories_exist(self) -> None:
        required = [
            "app/audio",
            "app/bypass",
            "app/engines",
            "app/glossary",
            "config",
            "docs/workflows",
            "frontend",
            "glossary_bank",
            "legacy/v1",
            "scripts",
            "src-tauri",
            "tests/unit",
        ]
        for relative in required:
            with self.subTest(path=relative):
                self.assertTrue((ROOT / relative).is_dir())

    def test_workflow_assets_and_entrypoints_exist(self) -> None:
        required = [
            "启动同传系统.command",
            "start.sh",
            "requirements.txt",
            "scripts/init_project_contract.sh",
            "scripts/capture_baseline.sh",
            "scripts/watchdog_gate.sh",
            "scripts/fix_attempt.sh",
            "scripts/rollback.sh",
            "docs/workflows/计划工作流.md",
            "docs/workflows/项目契约模板.md",
            "docs/MAC_EXECUTION_PLAN.md",
        ]
        for relative in required:
            with self.subTest(path=relative):
                self.assertTrue((ROOT / relative).is_file())

        for relative in [
            "启动同传系统.command",
            "start.sh",
            "scripts/rollback.sh",
        ]:
            with self.subTest(executable=relative):
                self.assertTrue(os.access(ROOT / relative, os.X_OK))

    def test_ignore_and_line_ending_contract_supports_mac_and_windows(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")

        for pattern in [
            ".env",
            ".venv/",
            ".venv-*/",
            ".DS_Store",
            "node_modules/",
            "src-tauri/target/",
            ".tmp/",
            "exports/*",
            "config/user_settings.json",
        ]:
            with self.subTest(ignore=pattern):
                self.assertIn(pattern, ignore)

        self.assertIn("*.command text eol=lf", attributes)
        self.assertIn("*.py text eol=lf", attributes)
        self.assertIn("*.bat text eol=crlf", attributes)
        self.assertIn("*.ps1 text eol=crlf", attributes)

    def test_shell_scripts_parse(self) -> None:
        scripts = sorted((ROOT / "scripts").glob("*.sh"))
        scripts.extend([ROOT / "start.sh", ROOT / "启动同传系统.command"])
        result = subprocess.run(
            ["bash", "-n", *map(str, scripts)],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dual_platform_entrypoints_and_line_endings_exist(self) -> None:
        windows_scripts = [
            "启动同传.bat",
            "启动桌面悬浮窗.bat",
            "切换API_Key.bat",
            "scripts/bootstrap_windows.ps1",
            "scripts/rollback.ps1",
            "scripts/rollback.bat",
            "scripts/windows/package-windows.ps1",
            "scripts/windows/package-windows-portable.ps1",
        ]
        for relative in windows_scripts:
            path = ROOT / relative
            with self.subTest(path=relative):
                self.assertTrue(path.is_file(), relative)
                raw = path.read_bytes().decode("utf-8")
                self.assertIn("\r\n", raw)
                self.assertEqual(raw.replace("\r\n", "").count("\n"), 0)
                self.assertNotIn("wmic", raw.casefold())


if __name__ == "__main__":
    unittest.main()

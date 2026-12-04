from __future__ import annotations

import os
import shutil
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

    def test_ignore_and_line_ending_contract_supports_both_platforms(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")

        for pattern in [
            ".env",
            ".venv/",
            ".venv-*/",
            ".DS_Store",
            "[Tt]humbs.db",
            "[Dd]esktop.ini",
            "node_modules/",
            "src-tauri/target/",
            ".tmp/",
            "exports/*",
            "config/user_settings.json",
            "coverage/",
            "*.dmp",
            "*.stackdump",
            "npm-debug.log*",
        ]:
            with self.subTest(ignore=pattern):
                self.assertIn(pattern, ignore)

        self.assertIn("*.command text eol=lf", attributes)
        self.assertIn("*.ps1 text eol=lf", attributes)
        self.assertIn("*.bat text eol=crlf", attributes)
        self.assertIn("*.py text eol=lf", attributes)

    def test_shell_scripts_parse(self) -> None:
        bash = shutil.which("bash")
        if os.name == "nt" and bash and "WindowsApps" in Path(bash).parts:
            candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
            bash = str(candidate) if candidate.is_file() else None
        if bash is None:
            self.skipTest("a POSIX Bash runtime is not available")
        scripts = sorted((ROOT / "scripts").glob("*.sh"))
        scripts.extend([ROOT / "start.sh", ROOT / "启动同传系统.command"])
        result = subprocess.run(
            [bash, "-n", *map(str, scripts)],
            cwd=ROOT,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_windows_package_job_reports_missing_scripts_before_building(self) -> None:
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("Verify Windows packaging scripts", workflow)
        self.assertIn("package-windows.ps1", workflow)
        self.assertIn("package-windows-portable.ps1", workflow)
        self.assertIn("Windows packaging is not implemented yet", workflow)


if __name__ == "__main__":
    unittest.main()

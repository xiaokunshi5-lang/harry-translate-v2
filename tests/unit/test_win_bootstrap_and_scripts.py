from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import build_sidecar  # noqa: E402
import watchdog_gate  # noqa: E402


class WindowsScriptsAndPackagingTests(unittest.TestCase):
    def test_windows_launchers_and_scripts_are_crlf_utf8_and_wmic_free(self) -> None:
        scripts = (
            "启动同传.bat",
            "启动桌面悬浮窗.bat",
            "切换API_Key.bat",
            "scripts/bootstrap_windows.ps1",
            "scripts/rollback.ps1",
            "scripts/rollback.bat",
            "scripts/windows/package-windows.ps1",
            "scripts/windows/package-windows-portable.ps1",
        )
        for relative in scripts:
            raw_bytes = (ROOT / relative).read_bytes()
            if relative.endswith(".bat"):
                self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"), relative)
            text = raw_bytes.decode("utf-8-sig")
            self.assertIn("\r\n", text, relative)
            self.assertEqual(text.replace("\r\n", "").count("\n"), 0, relative)
            self.assertNotIn("wmic", text.casefold(), relative)
            self.assertIn("PYTHONUTF8", text, relative)

    def test_switch_api_key_bat_targets_legacy_switch_key(self) -> None:
        text = (ROOT / "切换API_Key.bat").read_text(encoding="utf-8")
        self.assertIn(r"legacy\v1\switch_key.py", text)

    def test_bootstrap_windows_uses_modern_cim_and_bom_free_migration(self) -> None:
        text = (ROOT / "scripts" / "bootstrap_windows.ps1").read_text(encoding="utf-8")
        self.assertIn("Get-CimInstance Win32_Process", text)
        self.assertIn(".env.txt", text)
        self.assertIn(".venv-v2", text)
        self.assertIn("requirements.lock", text)
        self.assertIn("sounddevice", text)

    def test_rollback_ps1_matches_protected_asset_whitelist(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        for needle in (
            "--list",
            "--dry-run",
            "rescue/head_",
            "rescue/wip_",
            "config/user_settings.json",
            "config/glossary.json",
            "glossary_bank",
            "exports",
            ".agents",
            "Get-CimInstance Win32_Process",
            "Stop-Process",
            "harry-sidecar",
        ):
            self.assertIn(needle, ps1)

    def test_rollback_ps1_dry_run_precedes_every_write(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        non_git_start = ps1.index("if (-not $InGitRepo)")
        non_git_dry_run = ps1.index('if ($OptionFlag -eq "--dry-run")', non_git_start)
        non_git_first_write = ps1.index("New-Item -ItemType Directory", non_git_start)
        self.assertLess(non_git_dry_run, non_git_first_write)

        git_start = ps1.index("$RepoRootOutput =")
        git_dry_run = ps1.index('if ($OptionFlag -eq "--dry-run")', git_start)
        git_first_write = ps1.index("$TmpParent =", git_start)
        dry_run_block = ps1[git_dry_run:git_first_write]
        self.assertLess(git_dry_run, git_first_write)
        self.assertNotIn("New-Item", dry_run_block)
        self.assertNotIn("Copy-Item", dry_run_block)
        self.assertNotIn("WriteAllText", dry_run_block)
        self.assertIn("git --no-optional-locks status", dry_run_block)

    def test_rollback_ps1_uses_checked_mirror_robocopy_and_keeps_assets(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        self.assertIn('$arguments += "/MIR"', ps1)
        self.assertIn("$robocopyExitCode -ge 8", ps1)
        self.assertIn("Invoke-RobocopyChecked `", ps1)
        self.assertIn("-Mirror", ps1)
        exclude_dirs = ps1[
            ps1.index("$RobocopyExcludeDirs = @(") : ps1.index("$RobocopyExcludeFiles = @(")
        ]
        self.assertIn('"scripts"', exclude_dirs)
        for protected in (
            ".env.*",
            "*.key",
            "config\\user_settings.json",
            "config\\glossary.json",
            "exports",
            "logs",
            "glossary_bank",
            ".agents",
        ):
            self.assertIn(protected, ps1)

    def test_rollback_ps1_checks_wip_add_and_commit_before_reset(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        add_index = ps1.index("add -A")
        add_assert_index = ps1.index('Description "暂存 WIP 救援改动"', add_index)
        commit_index = ps1.index("git commit -q -m", add_index)
        commit_assert_index = ps1.index('Description "提交 WIP 救援分支"', commit_index)
        reset_index = ps1.index("git reset --hard", commit_assert_index)
        self.assertLess(add_index, add_assert_index)
        self.assertLess(add_assert_index, commit_index)
        self.assertLess(commit_index, commit_assert_index)
        self.assertLess(commit_assert_index, reset_index)
        self.assertIn("git add 未封存任何可提交改动", ps1)

    def test_rollback_ps1_stops_only_project_processes_before_git_mutations(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("Test-PathWithinRoot", ps1)
        self.assertIn("Test-CommandLineWithinRoot", ps1)
        self.assertIn("Test-AppMainCommandLine", ps1)
        self.assertIn("Test-HarryRuntimeProcess", ps1)
        self.assertIn("[string]$process.ExecutablePath", ps1)
        self.assertIn("[string]$process.CommandLine", ps1)
        self.assertIn('"python*"', ps1)
        self.assertNotIn('"node*"', ps1)
        self.assertIn(r"$interpreter = '(?i)^\s*", ps1)
        self.assertIn(r"-m\s+app\.main(?:\s|$)", ps1)
        self.assertIn(r"app\\main\.py", ps1)
        process_start = ps1.index("function Get-HarryResidualProcesses")
        process_end = ps1.index("function Stop-HarryResidualProcesses", process_start)
        process_block = ps1[process_start:process_end]
        self.assertIn("Test-HarryRuntimeProcess", process_block)
        self.assertNotIn('"node*"', process_block)
        stop_index = ps1.index("Stop-HarryResidualProcesses -ProjectRoot $RepoRoot")
        checkout_index = ps1.index("git checkout -q -b $RescueWipBranch")
        reset_index = ps1.index("git reset --hard")
        self.assertLess(stop_index, checkout_index)
        self.assertLess(stop_index, reset_index)
        self.assertGreaterEqual(
            ps1.count("Stop-HarryResidualProcesses -ProjectRoot $RepoRoot"),
            2,
        )

    def test_rollback_ps1_preserves_runtime_backup_on_failure(self) -> None:
        ps1 = (ROOT / "scripts" / "rollback.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("$RollbackSucceeded = $false", ps1)
        self.assertIn("$RollbackSucceeded = $true", ps1)
        finally_start = ps1.index("} finally {")
        finally_end = ps1.index('\nif ($FailureMessage)', finally_start)
        finally_block = ps1[finally_start:finally_end]
        self.assertIn("if ($RollbackSucceeded)", finally_block)
        self.assertIn("Remove-Item -Path $TmpBackup", finally_block)
        self.assertIn("回滚失败，运行时备份已保留", finally_block)
        self.assertLess(
            finally_block.index("if ($RollbackSucceeded)"),
            finally_block.index("Remove-Item -Path $TmpBackup"),
        )

    def test_build_sidecar_supports_windows_target_check_and_dry_run(self) -> None:
        errors = build_sidecar.check_static(build_sidecar.WIN_TARGET_TRIPLE)
        self.assertEqual(errors, [])
        cmd = build_sidecar.pyinstaller_command(
            build_sidecar.default_output_for_target(build_sidecar.WIN_TARGET_TRIPLE),
            target=build_sidecar.WIN_TARGET_TRIPLE,
        )
        joined = " ".join(cmd)
        self.assertIn(";glossary_bank", joined)
        self.assertIn(";config", joined)
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "build_sidecar.py"),
                "--target",
                build_sidecar.WIN_TARGET_TRIPLE,
                "--dry-run",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(";glossary_bank", res.stdout)

    def test_verify_package_smoke_supports_windows_static_check(self) -> None:
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "verify_package_smoke.py"),
                "--target",
                "x86_64-pc-windows-msvc",
                "--check",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PACKAGE-CHECK PASS", res.stdout)

    def test_watchdog_gate_py_self_test_and_windows_command_adaptation(self) -> None:
        self.assertEqual(watchdog_gate.run_self_test(), 0)
        with mock.patch.object(watchdog_gate.sys, "platform", "win32"):
            with mock.patch.object(
                watchdog_gate,
                "resolve_python_bin",
                return_value=r"C:\repo\.venv-v2\Scripts\python.exe",
            ):
                adapted = watchdog_gate.adapt_command_for_platform(
                    ".venv-v2/bin/python -m pytest -q tests/unit/",
                    ROOT,
                )
        self.assertIn(r"C:\repo\.venv-v2\Scripts\python.exe", adapted)
        self.assertNotIn(".venv-v2/bin/python", adapted)

    def test_watchdog_gate_compares_baseline_command_sha256(self) -> None:
        with tempfile.TemporaryDirectory(prefix="watchdog-digest-") as temp:
            baseline = Path(temp)
            command = "python -m pytest -q tests/unit/"
            (baseline / "test.cmd").write_text(
                f"{watchdog_gate.sha256_text(command)}\n",
                encoding="ascii",
            )
            self.assertTrue(
                watchdog_gate.command_checksum_matches(
                    baseline,
                    "test",
                    command,
                )
            )
            self.assertFalse(
                watchdog_gate.command_checksum_matches(
                    baseline,
                    "test",
                    command + " tests/core_regression/",
                )
            )
            (baseline / "test.cmd").write_text(command + "\n", encoding="ascii")
            self.assertFalse(
                watchdog_gate.command_checksum_matches(
                    baseline,
                    "test",
                    command,
                )
            )


if __name__ == "__main__":
    unittest.main()

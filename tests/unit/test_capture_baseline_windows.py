from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import capture_baseline, watchdog_gate


pytestmark = [
    pytest.mark.skipif(os.name != "nt", reason="Windows baseline capture"),
    pytest.mark.skipif(shutil.which("git") is None, reason="Git is required"),
]


def _git(repository: Path, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ("git", *arguments),
        cwd=repository,
        text=True,
        capture_output=True,
        check=check,
    )


def _python_command(code: str) -> str:
    return subprocess.list2cmdline((sys.executable, "-c", code))


def _init_repository(tmp_path: Path) -> Path:
    repository = tmp_path / "capture-fixture"
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main")
    _git(repository, "config", "user.name", "Baseline Test")
    _git(repository, "config", "user.email", "baseline@example.invalid")
    agents = repository / ".agents"
    agents.mkdir()
    (agents / ".gitignore").write_text(
        "*\n!.gitignore\n!PROJECT_CONTRACT.md\n", encoding="utf-8"
    )
    (agents / "PROJECT_CONTRACT.md").write_text(
        "---\ncontract_status: CONFIRMED\n---\n\n# Fixture contract\n", encoding="utf-8"
    )
    _git(repository, "add", "-A")
    _git(repository, "commit", "-q", "-m", "fixture")
    return repository


def _set_windows_settings(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    values = {
        "CONTRACT_PATH": ".agents/PROJECT_CONTRACT.md",
        "TEST_DIR": "tests",
        "TEST_CMD": _python_command("print('test ok')"),
        "CORE_REGRESSION_CMD": _python_command("print('core ok')"),
        "SMOKE_CMD": _python_command("print('smoke ok')"),
        "LINT_CMD": _python_command("print('lint ok')"),
        "BENCH_CMD": _python_command("print('1.25')"),
        "FAILURE_SIGNATURE_CMD": "",
        "BENCH_THRESHOLD": "3",
        "BENCH_HIGHER_IS_BETTER": "0",
        "PERF_CRITICAL": "1",
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def _settings(repository: Path) -> dict[str, str]:
    return watchdog_gate.load_workflow_config(repository / ".agents" / "workflow.config")


def test_capture_then_watchdog_runs_all_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repository = _init_repository(tmp_path)
    (repository / "repro.py").write_text("print('reproduction ok')\n", encoding="utf-8")
    _git(repository, "add", "repro.py")
    _git(repository, "commit", "-qm", "add explicit reproduction")
    _set_windows_settings(monkeypatch, BASE_TAG="", ALLOW_UNVERIFIED="0")

    baseline = capture_baseline.capture_baseline("HEAD", root=repository)

    assert baseline == repository / ".agents" / "baseline"
    manifest_bytes = (baseline / "manifest.env").read_bytes()
    assert b"BASELINE_PLATFORM=Windows\n" in manifest_bytes
    assert b'BASELINE_CAPTURE_IMPL="scripts/capture_baseline.py"' in manifest_bytes
    manifest = watchdog_gate.read_manifest(baseline / "manifest.env")
    assert manifest["BASELINE_PLATFORM"] == "Windows"
    assert manifest["BASELINE_SHA"] == _git(repository, "rev-parse", "HEAD").stdout.strip()
    assert manifest["BASELINE_TEST_STATUS"] == "0"
    assert manifest["BASELINE_BENCH_STATUS"] == "0"
    assert (baseline / "bench.value").read_text(encoding="utf-8") == "1.25\n"
    assert (baseline / "test.signatures").read_text(encoding="utf-8") == ""
    assert (baseline / "evidence.sha256").read_text(encoding="utf-8").strip() == (
        watchdog_gate.evidence_digest(baseline)
    )

    monkeypatch.setattr(watchdog_gate, "ROOT", repository)
    state = watchdog_gate.build_gate_state(_settings(repository))
    assert state.baseline_manifest["BASELINE_PLATFORM"] == "Windows"
    assert state.baseline_manifest["BASELINE_SHA"] == manifest["BASELINE_SHA"]
    assert watchdog_gate.main(["repro.py"]) == 0
    output = capsys.readouterr().out
    for gate in ("Gate 0", "Gate 1", "Gate 2", "Gate 3", "Gate 4a", "Gate 4b", "Gate 4c", "Gate 5"):
        assert f"[{gate} PASS]" in output
    assert "WATCHDOG PASS" in output


def test_failed_capture_preserves_previous_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _init_repository(tmp_path)
    _set_windows_settings(monkeypatch)
    baseline = capture_baseline.capture_baseline("HEAD", root=repository)
    before = {
        path.name: path.read_bytes()
        for path in baseline.iterdir()
        if path.is_file()
    }

    monkeypatch.setenv(
        "CORE_REGRESSION_CMD",
        _python_command("print('core failed'); raise SystemExit(9)"),
    )
    with pytest.raises(capture_baseline.CaptureFailure, match="core=9"):
        capture_baseline.capture_baseline("HEAD", root=repository)

    after = {
        path.name: path.read_bytes()
        for path in baseline.iterdir()
        if path.is_file()
    }
    assert after == before
    assert not list((repository / ".agents").glob("baseline.staging.*"))
    assert not list((repository / ".agents").glob("baseline.previous.*"))


def test_capture_normalises_stdout_and_stderr_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _init_repository(tmp_path)
    test_command = _python_command(
        "import sys; print('FAILED stdout_case'); "
        "print('FAILED stderr_case', file=sys.stderr); raise SystemExit(7)"
    )
    _set_windows_settings(monkeypatch, TEST_CMD=test_command)

    baseline = capture_baseline.capture_baseline(
        "HEAD", allow_known_test_failures=True, root=repository
    )

    signatures = (baseline / "test.signatures").read_text(encoding="utf-8").splitlines()
    assert signatures == ["FAILED stderr_case", "FAILED stdout_case"]
    manifest = watchdog_gate.read_manifest(baseline / "manifest.env")
    assert manifest["BASELINE_TEST_STATUS"] == "7"

    monkeypatch.setattr(watchdog_gate, "ROOT", repository)
    state = watchdog_gate.build_gate_state(_settings(repository))

    def same_streams(command: str, **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            command,
            7,
            "FAILED stdout_case\n",
            "FAILED stderr_case\n",
        )

    monkeypatch.setattr(watchdog_gate, "run_shell", same_streams)
    watchdog_gate.run_gate_three(state)


def test_capture_requires_stable_ref_to_equal_clean_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _init_repository(tmp_path)
    _set_windows_settings(monkeypatch)
    _git(repository, "tag", "stable-fixture")
    (repository / "new-file.txt").write_text("new commit\n", encoding="utf-8")
    _git(repository, "add", "new-file.txt")
    _git(repository, "commit", "-q", "-m", "move head")

    with pytest.raises(capture_baseline.CaptureFailure, match="does not equal"):
        capture_baseline.capture_baseline("stable-fixture", root=repository)

    (repository / "new-file.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(capture_baseline.CaptureFailure, match="uncommitted"):
        capture_baseline.capture_baseline("HEAD", root=repository)

def test_capture_uses_failure_signature_command_like_gate_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _init_repository(tmp_path)
    test_command = _python_command(
        "import sys; print('preflight'); "
        "print('engine event', file=sys.stderr); raise SystemExit(7)"
    )
    extractor = _python_command(
        "import sys; data = sys.stdin.read(); "
        "print('matched event') if 'engine event' in data else sys.exit(2)"
    )
    _set_windows_settings(
        monkeypatch,
        TEST_CMD=test_command,
        FAILURE_SIGNATURE_CMD=extractor,
    )

    baseline = capture_baseline.capture_baseline(
        "HEAD", allow_known_test_failures=True, root=repository
    )
    assert (baseline / "test.signatures").read_text(encoding="utf-8").splitlines() == [
        "matched event"
    ]
    assert watchdog_gate.read_manifest(baseline / "manifest.env")["BASELINE_TEST_STATUS"] == "7"
    before = {
        path.name: path.read_bytes()
        for path in baseline.iterdir()
        if path.is_file()
    }

    monkeypatch.setenv("FAILURE_SIGNATURE_CMD", _python_command("raise SystemExit(5)"))
    with pytest.raises(capture_baseline.CaptureFailure, match="status 5"):
        capture_baseline.capture_baseline(
            "HEAD", allow_known_test_failures=True, root=repository
        )
    after = {
        path.name: path.read_bytes()
        for path in baseline.iterdir()
        if path.is_file()
    }
    assert after == before

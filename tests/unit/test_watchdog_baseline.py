from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from scripts import watchdog_gate


def make_baseline(tmp_path, monkeypatch, payload, platform_name="Windows"):
    monkeypatch.setattr(watchdog_gate, "ROOT", tmp_path)
    contract = tmp_path / "contract.md"
    contract.write_text('---\ncontract_status: CONFIRMED\n---\n', encoding="utf-8")
    baseline = tmp_path / ".agents" / "baseline"
    baseline.mkdir(parents=True)
    settings = watchdog_gate.load_workflow_config(tmp_path / "unused.config")
    settings.update(
        CONTRACT_PATH="contract.md", TEST_DIR="empty-tests", TEST_CMD="example-test",
        LINT_CMD="example-lint", CORE_REGRESSION_CMD="", SMOKE_CMD="", BENCH_CMD="",
        FAILURE_SIGNATURE_CMD="", BENCH_THRESHOLD="3", BENCH_HIGHER_IS_BETTER="0",
        PERF_CRITICAL="1", BASE_TAG="",
    )
    (baseline / "manifest.env").write_text(
        f"BASELINE_CONTRACT_SHA256={watchdog_gate.sha256_file(contract)}\n"
        f"BASELINE_PLATFORM={platform_name}\n"
        f"BASELINE_SHA={'1' * 40}\n"
        "BASELINE_BENCH_THRESHOLD=3\nBASELINE_HIGHER_IS_BETTER=0\n"
        "BASELINE_PERF_CRITICAL=1\nBASELINE_TEST_STATUS=7\n"
        "BASELINE_CORE_STATUS=0\nBASELINE_SMOKE_STATUS=0\nBASELINE_LINT_STATUS=0\n",
        encoding="utf-8",
    )
    (baseline / "test.signatures").write_bytes(payload)
    for label, command in {"test": "example-test", "lint": "example-lint", "core": "",
                           "smoke": "", "bench": "", "signature": ""}.items():
        (baseline / f"{label}.cmd").write_text(watchdog_gate.sha256_text(command), encoding="utf-8")
    (baseline / "evidence.sha256").write_text(watchdog_gate.evidence_digest(baseline), encoding="utf-8")
    return settings


def test_watchdog_accepts_bash_baseline_signatures(tmp_path, monkeypatch):
    settings = make_baseline(tmp_path, monkeypatch, b"FAILED known_case\n")
    state = watchdog_gate.build_gate_state(settings)
    assert state.base_tag == "1" * 40
    monkeypatch.setattr(
        watchdog_gate, "run_shell",
        lambda command: subprocess.CompletedProcess(command, 7, "preflight", "FAILED known_case\n"),
    )
    watchdog_gate.run_gate_three(state)


def test_windows_skip_diagnostic_does_not_hide_real_failures():
    output = (
        "SKIPPED [1] tests/unit/test_secure_io.py:235: symlink creation error: temp path\n"
        "FAILED tests/unit/test_secure_io.py::test_private_acl\n"
    )
    assert watchdog_gate.normalized_failure_signatures(output) == {
        "SIGNATURE:FAILED tests/unit/test_secure_io.py::test_private_acl",
    }


def test_watchdog_rejects_invalid_signature_encoding(tmp_path, monkeypatch):
    settings = make_baseline(tmp_path, monkeypatch, b"FAILED case_\xff\n")
    with pytest.raises(watchdog_gate.GateFailure, match="readable UTF-8") as failure:
        watchdog_gate.build_gate_state(settings)
    assert failure.value.code == 106


def test_watchdog_runs_the_baseline_signature_command(monkeypatch):
    calls = []

    def run_extractor(command, *, input_text):
        calls.append((command, input_text))
        return subprocess.CompletedProcess(command, 0, "matched event\n", "")

    monkeypatch.setattr(watchdog_gate, "run_shell", run_extractor)
    result = subprocess.CompletedProcess("run-tests", 7, "preflight", "engine event\n")
    assert watchdog_gate.extract_failure_signatures(result, "extract-event") == {"SIGNATURE:matched event"}
    assert calls == [("extract-event", "preflight\nengine event\n")]


def test_windows_watchdog_rejects_a_baseline_from_another_platform(tmp_path, monkeypatch):
    settings = make_baseline(tmp_path, monkeypatch, b"FAILED known_case\n", platform_name="Darwin")
    monkeypatch.setattr(watchdog_gate, "os", SimpleNamespace(name="nt", environ=os.environ))
    with pytest.raises(watchdog_gate.GateFailure, match="captured on Windows") as failure:
        watchdog_gate.build_gate_state(settings)
    assert failure.value.code == 106

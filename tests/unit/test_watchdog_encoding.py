from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import watchdog_gate


def _shell_command(arguments: list[str]) -> str:
    return subprocess.list2cmdline(arguments) if os.name == "nt" else shlex.join(arguments)


def _gate_state(test_command: str, baseline_signatures: set[str]) -> watchdog_gate.GateState:
    return watchdog_gate.GateState(
        contract_path=Path(".agents/PROJECT_CONTRACT.md"),
        baseline_dir=Path(".agents/baseline"),
        test_dir=Path("tests"),
        test_command=test_command,
        lint_command="",
        core_command="",
        smoke_command="",
        bench_command="",
        failure_signature_command="",
        bench_threshold=3.0,
        bench_higher_is_better=0,
        perf_critical=0,
        base_tag="",
        allow_test_edit=True,
        allow_unverified=False,
        python_bin=sys.executable,
        baseline_manifest={},
        baseline_signatures=baseline_signatures,
        unverified=[],
    )


def test_watchdog_captures_unicode_and_legacy_bytes_without_losing_failure(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    command = [
        sys.executable,
        "-c",
        "import sys; print('FAILED case_' + chr(0x113e) + '   '); "
        r"sys.stderr.buffer.write(b'legacy_\xff\n'); sys.exit(7)",
    ]
    shell_command = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)

    failure = "FAILED case_" + chr(0x113e)

    for response in (watchdog_gate.run_argv(command), watchdog_gate.run_shell(shell_command)):
        assert response.returncode == 7
        assert response.stdout == f"{failure}   \n"
        assert response.stderr == "legacy_\\xff\n"
        assert watchdog_gate.normalized_failure_signatures(response.stdout) == {
            f"SIGNATURE:{failure}"
        }


def test_watchdog_capture_paths_round_trip_non_ascii_stdin(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    payload = "输入_" + chr(0x113e)
    command = [
        sys.executable,
        "-c",
        "import sys; data = sys.stdin.buffer.read(); "
        "sys.stdout.buffer.write(data); sys.stdout.flush()",
    ]
    shell_command = _shell_command(command)

    for response in (
        watchdog_gate.run_argv(command, input_text=payload),
        watchdog_gate.run_shell(shell_command, input_text=payload),
    ):
        assert response.returncode == 0
        assert response.stdout == payload


def _write_phase3_child(tmp_path: Path) -> Path:
    script = tmp_path / "phase3_child.py"
    script.write_text(
        "import sys\n"
        "sys.stdout.write('preflight')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write(sys.argv[1] + chr(10))\n"
        "sys.stderr.flush()\n"
        "raise SystemExit(int(sys.argv[2]))\n",
        encoding="utf-8",
    )
    return script


@pytest.mark.parametrize(
    ("stderr_line", "status", "baseline_signatures", "expected_code"),
    [
        ("FAILED test_gate", 7, {"SIGNATURE:FAILED test_gate"}, 0),
        ("FAILED new_gate", 7, set(), 102),
        ("FAILED", 0, set(), 102),
    ],
)
def test_gate_three_classifies_each_stream_when_stdout_has_no_trailing_newline(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    stderr_line: str,
    status: int,
    baseline_signatures: set[str],
    expected_code: int,
) -> None:
    script = _write_phase3_child(tmp_path)
    command = [sys.executable, str(script), stderr_line, str(status)]
    state = _gate_state(_shell_command(command), baseline_signatures)

    if expected_code:
        with pytest.raises(watchdog_gate.GateFailure) as failure:
            watchdog_gate.run_gate_three(state)
        assert failure.value.code == expected_code
        assert f"SIGNATURE:{stderr_line}" in capsys.readouterr().err
    else:
        watchdog_gate.run_gate_three(state)
        assert "[Gate 3 PARTIAL]" in capsys.readouterr().out

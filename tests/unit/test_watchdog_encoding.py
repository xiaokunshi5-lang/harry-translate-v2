from __future__ import annotations

import os
import shlex
import subprocess
import sys

from scripts import watchdog_gate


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

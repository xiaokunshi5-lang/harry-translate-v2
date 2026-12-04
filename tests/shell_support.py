from __future__ import annotations

import os
import subprocess
from pathlib import Path


def bash_executable() -> str:
    if os.name != "nt":
        return "bash"

    # Windows can put the unrelated WindowsApps bash.exe ahead of Git Bash.
    git_exec = Path(subprocess.check_output(["git", "--exec-path"], text=True).strip())
    bash = git_exec.parents[2] / "bin" / "bash.exe"
    if not bash.is_file():
        raise FileNotFoundError("Git for Windows with Git Bash is required")
    return str(bash)

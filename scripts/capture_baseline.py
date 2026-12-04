#!/usr/bin/env python3
"""Capture a trusted Windows baseline for ``scripts/watchdog_gate.py``.

The Bash capture script remains the macOS implementation.  This Windows
counterpart deliberately uses the watchdog's own shell, encoding, platform
command adaptation, digest, and signature-normalisation helpers so the evidence
it writes is interpreted exactly the way ``Gate 0`` and ``Gate 3`` read it.

Usage:
    python scripts/capture_baseline.py <stable-git-ref> [--allow-known-test-failures]

The stable ref must resolve to the clean, checked-out ``HEAD``.  A failed
capture never replaces the previous ``.agents/baseline`` directory.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import sys
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import watchdog_gate  # noqa: E402


PLATFORM = "Windows"
TEXT_ENCODING = "utf-8"
BASELINE_DIRNAME = "baseline"
BENCH_NUMBER = re.compile(r"^[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")


class CaptureFailure(RuntimeError):
    """A capture precondition or evidence-producing command failed."""


@dataclass(frozen=True, slots=True)
class CaptureContext:
    root: Path
    settings: dict[str, str]
    contract_path: Path
    contract_git_path: str
    baseline_sha: str
    stable_ref: str
    contract_sha256: str


@contextlib.contextmanager
def _watchdog_root(root: Path) -> Iterator[None]:
    """Make watchdog helpers operate on the repository being captured."""

    previous = watchdog_gate.ROOT
    watchdog_gate.ROOT = root
    try:
        yield
    finally:
        watchdog_gate.ROOT = previous


def _resolved_root(root: str | os.PathLike[str] | None) -> Path:
    return Path(root or watchdog_gate.ROOT).resolve()


def _git(*arguments: str, allow_failure: bool = False):
    try:
        result = watchdog_gate.run_argv(("git", *arguments))
    except FileNotFoundError as error:
        raise CaptureFailure("Git executable is unavailable") from error
    if not allow_failure and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        suffix = f": {detail}" if detail else ""
        raise CaptureFailure(f"git command failed: git {' '.join(arguments)}{suffix}")
    return result


def _validate_settings(settings: dict[str, str]) -> None:
    threshold = settings["BENCH_THRESHOLD"]
    if not re.fullmatch(r"\d+(?:\.\d+)?", threshold) or not 0 <= float(threshold) <= 100:
        raise CaptureFailure(
            f"BENCH_THRESHOLD must be a non-negative number between 0 and 100, got {threshold!r}"
        )
    for key in ("BENCH_HIGHER_IS_BETTER", "PERF_CRITICAL"):
        if settings[key] not in {"0", "1"}:
            raise CaptureFailure(f"{key} must be 0 or 1, got {settings[key]!r}")


def _contract_location(root: Path, settings: dict[str, str]) -> tuple[Path, str]:
    configured = Path(settings["CONTRACT_PATH"])
    contract_path = configured if configured.is_absolute() else root / configured
    try:
        git_path = contract_path.resolve().relative_to(root).as_posix()
    except ValueError:
        git_path = configured.as_posix()
    return contract_path, git_path


def _preflight(root: Path, stable_ref: str) -> CaptureContext:
    settings = watchdog_gate.load_workflow_config(root / ".agents" / "workflow.config")
    _validate_settings(settings)

    inside = _git("rev-parse", "--is-inside-work-tree", allow_failure=True)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise CaptureFailure("current directory is not a Git worktree")

    resolved_ref = _git("rev-parse", "--verify", f"{stable_ref}^{{commit}}", allow_failure=True)
    if resolved_ref.returncode != 0:
        raise CaptureFailure(f"stable Git ref does not exist: {stable_ref}")

    contract_path, contract_git_path = _contract_location(root, settings)
    if not contract_path.is_file():
        raise CaptureFailure(f"missing project contract: {settings['CONTRACT_PATH']}")
    try:
        contract_text = contract_path.read_text(encoding=TEXT_ENCODING)
    except (OSError, UnicodeDecodeError) as error:
        raise CaptureFailure("project contract must be readable UTF-8") from error
    contract_status = watchdog_gate.read_front_matter(contract_path, "contract_status")
    if contract_status != "CONFIRMED":
        raise CaptureFailure(f"project contract is not CONFIRMED: {contract_status or 'missing'}")
    if "{{" in contract_text:
        raise CaptureFailure("project contract still contains {{...}} placeholders")

    tracked = _git("ls-files", "--error-unmatch", contract_git_path, allow_failure=True)
    if tracked.returncode != 0:
        raise CaptureFailure("project contract must be tracked by Git")

    dirty = _git("status", "--porcelain", "--untracked-files=no")
    if dirty.stdout.strip():
        raise CaptureFailure("tracked files have uncommitted changes; capture from a clean HEAD")

    untracked = _git(
        "ls-files",
        "--others",
        "--exclude-standard",
        "--",
        ".",
        ":(exclude).agents",
    )
    if untracked.stdout.strip():
        files = "\n".join(f"    {line}" for line in untracked.stdout.splitlines())
        raise CaptureFailure(f"untracked business files would contaminate the baseline:\n{files}")

    baseline_sha = _git("rev-parse", "HEAD").stdout.strip()
    stable_sha = resolved_ref.stdout.strip()
    if baseline_sha != stable_sha:
        raise CaptureFailure(
            f"HEAD ({baseline_sha}) does not equal stable ref {stable_ref} ({stable_sha})"
        )

    contract_diff = _git(
        "diff", "--quiet", baseline_sha, "--", contract_git_path, allow_failure=True
    )
    if contract_diff.returncode != 0:
        raise CaptureFailure("project contract has uncommitted changes")

    return CaptureContext(
        root=root,
        settings=settings,
        contract_path=contract_path,
        contract_git_path=contract_git_path,
        baseline_sha=baseline_sha,
        stable_ref=stable_ref,
        contract_sha256=watchdog_gate.sha256_file(contract_path),
    )


def _run_command(command: str, *, input_text: str | None = None):
    return watchdog_gate.run_shell(
        watchdog_gate.adapt_command_for_platform(command),
        input_text=input_text,
    )


def _emit(result) -> None:
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    sys.stdout.flush()
    sys.stderr.flush()


def _capture_test(
    context: CaptureContext,
    command: str,
    allow_known_test_failures: bool,
) -> tuple[int, list[str]]:
    if not command:
        print("[capture] TEST_CMD is not configured; the watchdog will list full tests as unverified.")
        return 127, ["UNCONFIGURED_TEST_COMMAND"]

    result = _run_command(command)
    _emit(result)
    status = result.returncode
    try:
        signatures = sorted(
            signature.removeprefix("SIGNATURE:")
            for signature in watchdog_gate.extract_failure_signatures(
                result, context.settings["FAILURE_SIGNATURE_CMD"],
            )
        )
    except watchdog_gate.GateFailure as error:
        raise CaptureFailure(str(error)) from error

    if status not in {0, 127}:
        if not allow_known_test_failures or not signatures:
            if "BASELINE_FAILURE_UNCONFIRMED" not in signatures:
                signatures.append("BASELINE_FAILURE_UNCONFIRMED")
                signatures.sort()
            raise CaptureFailure(
                "baseline tests failed without confirmed failure signatures; fix the baseline "
                "or pass --allow-known-test-failures with a working FAILURE_SIGNATURE_CMD"
            )
        print(f"[capture] recorded {len(signatures)} known baseline failure signature(s).")
    return status, signatures


def _capture_optional(command: str) -> int:
    if not command:
        return 127
    result = _run_command(command)
    _emit(result)
    return result.returncode


def _last_numeric_text(output: str) -> str | None:
    non_empty = [line.strip() for line in output.splitlines() if line.strip()]
    if not non_empty:
        return None
    candidate = non_empty[-1]
    return candidate if BENCH_NUMBER.fullmatch(candidate) else None


def _capture_bench(command: str) -> tuple[int, str | None]:
    if not command:
        return 127, None
    result = _run_command(command)
    _emit(result)
    if result.returncode != 0:
        raise CaptureFailure("BENCH_CMD failed on the stable baseline")
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    value_text = _last_numeric_text(combined)
    if value_text is None or watchdog_gate.extract_bench_value(combined) is None:
        raise CaptureFailure("BENCH_CMD must end with one numeric value")
    return 0, value_text


def _write_text(path: Path, value: str) -> None:
    path.write_text(value, encoding=TEXT_ENCODING, newline="\n")


def _write_command_records(staging: Path, commands: dict[str, str]) -> None:
    for label, command in commands.items():
        _write_text(staging / f"{label}.cmd", watchdog_gate.sha256_text(command) + "\n")


def _manifest_text(
    context: CaptureContext,
    statuses: dict[str, int],
    bench_value: str | None,
) -> str:
    shell = watchdog_gate.shell_executable() or ""
    lines = [
        f'BASELINE_SHA="{context.baseline_sha}"',
        f'BASELINE_REF="{context.stable_ref}"',
        f'BASELINE_CAPTURED_AT="{datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}"',
        f'BASELINE_CONTRACT_SHA256="{context.contract_sha256}"',
        f'BASELINE_TEST_STATUS="{statuses["test"]}"',
        f'BASELINE_CORE_STATUS="{statuses["core"]}"',
        f'BASELINE_SMOKE_STATUS="{statuses["smoke"]}"',
        f'BASELINE_LINT_STATUS="{statuses["lint"]}"',
        f'BASELINE_BENCH_STATUS="{statuses["bench"]}"',
        f'BASELINE_BENCH_THRESHOLD="{context.settings["BENCH_THRESHOLD"]}"',
        f'BASELINE_HIGHER_IS_BETTER="{context.settings["BENCH_HIGHER_IS_BETTER"]}"',
        f'BASELINE_PERF_CRITICAL="{context.settings["PERF_CRITICAL"]}"',
        f"BASELINE_PLATFORM={PLATFORM}",
        'BASELINE_CAPTURE_IMPL="scripts/capture_baseline.py"',
        f'BASELINE_SHELL="{shell}"',
        f'BASELINE_ENCODING="{TEXT_ENCODING}"',
    ]
    if bench_value is None:
        lines.append("BASELINE_BENCH_HAS_VALUE=0")
    else:
        lines.append("BASELINE_BENCH_HAS_VALUE=1")
    return "\n".join(lines) + "\n"


def _publish(staging: Path, baseline_dir: Path) -> None:
    previous: Path | None = None
    try:
        if baseline_dir.exists():
            previous = baseline_dir.with_name(
                f"{baseline_dir.name}.previous.{os.getpid()}.{uuid.uuid4().hex}"
            )
            baseline_dir.rename(previous)
        staging.rename(baseline_dir)
    except BaseException:
        if previous is not None and previous.exists() and not baseline_dir.exists():
            previous.rename(baseline_dir)
        raise
    if previous is not None:
        shutil.rmtree(previous, ignore_errors=True)


def _capture(stable_ref: str, allow_known_test_failures: bool, root: Path) -> Path:
    if os.name != "nt":
        raise CaptureFailure(
            "scripts/capture_baseline.py is the Windows capture path; use "
            "scripts/capture_baseline.sh on macOS"
        )

    context = _preflight(root, stable_ref)
    settings = context.settings
    test_command = watchdog_gate.detect_test_command(
        settings["TEST_CMD"], root / settings["TEST_DIR"]
    )
    lint_command = watchdog_gate.detect_lint_command(settings["LINT_CMD"])
    commands = {
        "test": test_command,
        "core": settings["CORE_REGRESSION_CMD"],
        "smoke": settings["SMOKE_CMD"],
        "lint": lint_command,
        "bench": settings["BENCH_CMD"],
        "signature": settings["FAILURE_SIGNATURE_CMD"],
    }

    agents_dir = root / ".agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    if agents_dir.resolve() != agents_dir:
        raise CaptureFailure("the local evidence directory must stay inside the checkout")
    baseline_dir = agents_dir / BASELINE_DIRNAME
    if baseline_dir.exists() and baseline_dir.resolve() != baseline_dir:
        raise CaptureFailure("the existing baseline directory must stay inside the checkout")
    staging = Path(tempfile.mkdtemp(prefix="baseline.staging.", dir=str(agents_dir)))
    try:
        _write_command_records(staging, commands)
        print(
            f"[capture] Capturing a Windows trusted baseline at stable commit "
            f"{context.baseline_sha[:12]}..."
        )

        test_status, signatures = _capture_test(
            context, test_command, allow_known_test_failures
        )
        core_status = _capture_optional(settings["CORE_REGRESSION_CMD"])
        smoke_status = _capture_optional(settings["SMOKE_CMD"])
        lint_status = _capture_optional(lint_command)
        bench_status, bench_value = _capture_bench(settings["BENCH_CMD"])

        failures = {
            "core": core_status,
            "smoke": smoke_status,
            "lint": lint_status,
        }
        bad = {label: status for label, status in failures.items() if status not in {0, 127}}
        if bad:
            detail = " ".join(f"{label}={status}" for label, status in bad.items())
            raise CaptureFailure(f"configured baseline checks failed: {detail}")

        signature_text = "\n".join(signatures)
        if signature_text:
            signature_text += "\n"
        _write_text(staging / "test.signatures", signature_text)
        if bench_value is not None:
            _write_text(staging / "bench.value", bench_value + "\n")

        statuses = {
            "test": test_status,
            "core": core_status,
            "smoke": smoke_status,
            "lint": lint_status,
            "bench": bench_status,
        }
        _write_text(staging / "manifest.env", _manifest_text(context, statuses, bench_value))
        _write_text(
            staging / "evidence.sha256",
            watchdog_gate.evidence_digest(staging) + "\n",
        )
        _publish(staging, baseline_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    print(f"[capture] Windows trusted baseline written to {baseline_dir / 'manifest.env'}")
    print(
        "[capture] Missing test/core/smoke/lint/bench commands remain unverified in the watchdog; "
        "only an explicit waiver may produce PARTIAL."
    )
    return baseline_dir


def capture_baseline(
    stable_ref: str,
    *,
    allow_known_test_failures: bool = False,
    root: str | os.PathLike[str] | None = None,
) -> Path:
    """Capture ``.agents/baseline`` for ``stable_ref`` and return its directory."""

    if not stable_ref or not stable_ref.strip():
        raise CaptureFailure(
            "usage: python scripts/capture_baseline.py <stable-git-ref> "
            "[--allow-known-test-failures]"
        )
    resolved_root = _resolved_root(root)
    with _watchdog_root(resolved_root):
        return _capture(stable_ref, allow_known_test_failures, resolved_root)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stable_ref", nargs="?")
    parser.add_argument("--allow-known-test-failures", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_args(argv)
    if not arguments.stable_ref:
        print(
            "usage: python scripts/capture_baseline.py <stable-git-ref> "
            "[--allow-known-test-failures]",
            file=sys.stderr,
        )
        return 1
    try:
        capture_baseline(
            arguments.stable_ref,
            allow_known_test_failures=arguments.allow_known_test_failures,
        )
    except (CaptureFailure, OSError) as error:
        print(f"[capture] ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    raise SystemExit(main())

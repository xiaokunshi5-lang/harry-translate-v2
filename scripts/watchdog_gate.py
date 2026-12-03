#!/usr/bin/env python3
"""Cross-platform watchdog gate mirroring scripts/watchdog_gate.sh."""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CHEAT_PATTERN = re.compile(
    r"(\.skip\(|@pytest\.mark\.skip|@pytest\.mark\.xfail|@unittest\.skip|\.only\(|sys\.exit\(0\)|os\._exit\(0\))"
)
FAILURE_SIGNATURE_PATTERN = re.compile(
    r"^(FAILED|ERROR|FAIL|not ok|✕|AssertionError|.*(failed|error)[: ])"
)
DURATION_SUFFIX_PATTERN = re.compile(
    r"[ \t]+[0-9]+(?:\.[0-9]+)?(?:ms|s|sec)[ \t]*$"
)
NUMBER_PATTERN = re.compile(
    r"^[-+]?[0-9]+(?:[.][0-9]+)?(?:[eE][-+]?[0-9]+)?$"
)
THRESHOLD_PATTERN = re.compile(r"^[0-9]+(?:[.][0-9]+)?$")
SHA_PATTERN = re.compile(r"^[0-9a-fA-F]{7,64}$")
SKIP_DIRS = {".git", ".venv", ".tmp", "node_modules", "target"}
BASELINE_FILES = (
    "manifest.env",
    "test.cmd",
    "core.cmd",
    "smoke.cmd",
    "lint.cmd",
    "bench.cmd",
    "signature.cmd",
    "test.signatures",
    "bench.value",
)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_workflow_config(path: Path) -> dict[str, str]:
    config: dict[str, str] = {}
    if not path.is_file():
        return config
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        config[key] = val
    return config


def parse_front_matter(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "---":
        return result
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" in line:
            key, val = line.split(":", 1)
            result[key.strip()] = val.strip().strip('"').strip("'")
    return result


def resolve_python_bin(root: Path) -> str:
    override = os.environ.get("PYTHON_BIN", "").strip()
    if override:
        return override
    if sys.platform == "win32":
        candidates = (
            root / ".venv-v2" / "Scripts" / "python.exe",
            root / ".venv" / "Scripts" / "python.exe",
        )
    else:
        candidates = (
            root / ".venv-v2" / "bin" / "python",
            root / ".venv" / "bin" / "python",
        )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def adapt_command_for_platform(command: str, root: Path) -> str:
    if not command:
        return command
    python_bin = resolve_python_bin(root)
    if sys.platform == "win32":
        quoted = f'"{python_bin}"' if " " in python_bin else python_bin
        for posix_py in (".venv-v2/bin/python", ".venv/bin/python"):
            command = command.replace(posix_py, quoted)
    return command


def run_shell_command(
    command: str,
    cwd: Path,
    env: dict[str, str],
    *,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        shell=True,
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
    )


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )


def evidence_digest(baseline_dir: Path) -> str:
    parts: list[str] = []
    for name in BASELINE_FILES:
        parts.append(f"FILE:{name}\n")
        file_path = baseline_dir / name
        if file_path.is_file():
            parts.append(file_path.read_text(encoding="utf-8-sig"))
        else:
            parts.append("__MISSING__\n")
    return sha256_text("".join(parts))


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def effective_setting(
    config: dict[str, str],
    key: str,
    default: str,
) -> str:
    if key in config:
        return config[key]
    return os.environ.get(key, default)


def detect_test_cmd(root: Path) -> str:
    if (root / "package.json").is_file():
        return "npm test --silent"
    if (root / "Cargo.toml").is_file():
        return "cargo test --quiet"
    if (root / "go.mod").is_file():
        return "go test ./..."
    has_python_tests = (
        (root / "pyproject.toml").is_file()
        or (root / "pytest.ini").is_file()
        or (root / "requirements.txt").is_file()
        or (root / "setup.py").is_file()
        or (
            (root / "tests").is_dir()
            and next((root / "tests").rglob("*.py"), None) is not None
        )
    )
    if not has_python_tests:
        return ""
    if shutil.which("pytest"):
        return "pytest -q"
    return "python3 -m unittest discover -s tests"


def detect_lint_cmd(root: Path) -> str:
    if not shutil.which("flake8"):
        return ""
    for path in root.rglob("*.py"):
        if any(part in SKIP_DIRS or part.startswith(".venv-") for part in path.parts):
            continue
        return "flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics"
    return ""


def resolved_commands(config: dict[str, str], root: Path) -> dict[str, str]:
    return {
        "test": config.get("TEST_CMD", "").strip() or detect_test_cmd(root),
        "core": config.get("CORE_REGRESSION_CMD", "").strip(),
        "smoke": config.get("SMOKE_CMD", "").strip(),
        "lint": config.get("LINT_CMD", "").strip() or detect_lint_cmd(root),
        "bench": config.get("BENCH_CMD", "").strip(),
        "signature": config.get("FAILURE_SIGNATURE_CMD", "").strip(),
    }


def command_checksum_matches(baseline_dir: Path, label: str, command: str) -> bool:
    checksum_path = baseline_dir / f"{label}.cmd"
    if not checksum_path.is_file():
        return False
    expected = checksum_path.read_text(encoding="utf-8-sig").strip().split()
    return bool(expected) and expected[0].lower() == sha256_text(command)


def parse_status(manifest: dict[str, str], key: str) -> int | None:
    raw = manifest.get(key, "").strip()
    if not re.fullmatch(r"[0-9]+", raw):
        return None
    return int(raw)


def extract_bench_value(output: str) -> str:
    lines = [line.strip() for line in output.replace("\r", "").splitlines() if line.strip()]
    if not lines or not NUMBER_PATTERN.fullmatch(lines[-1]):
        return ""
    return lines[-1]


def extract_failure_signatures(
    output: str,
    status: int,
    signature_cmd: str,
    root: Path,
    env: dict[str, str],
) -> list[str]:
    signature_output = output
    if signature_cmd:
        result = run_shell_command(
            signature_cmd,
            root,
            env,
            input_text=output,
        )
        if result.returncode == 0:
            signature_output = result.stdout

    signatures: set[str] = set()
    for raw_line in signature_output.replace("\r", "").splitlines():
        if not FAILURE_SIGNATURE_PATTERN.match(raw_line):
            continue
        line = DURATION_SUFFIX_PATTERN.sub("", raw_line).strip()
        if line:
            signatures.add(f"SIGNATURE:{line}")
    if status != 0 and not signatures:
        signatures.add(f"SIGNATURE:UNCLASSIFIED_TEST_FAILURE_{status}")
    return sorted(signatures)


def read_baseline_signatures(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def run_repro_target(
    repro_target: str,
    root: Path,
    env: dict[str, str],
    python_bin: str,
) -> int:
    if not repro_target:
        return 0
    target_path = root / repro_target
    if not target_path.exists():
        print(f"[101] missing repro target: {repro_target}", file=sys.stderr)
        return 101
    if repro_target.endswith(".py"):
        cmd = [python_bin, "-m", "pytest", "-q", repro_target]
        res = subprocess.run(
            cmd,
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        if res.stdout:
            print(res.stdout, end="")
        if res.stderr:
            print(res.stderr, end="", file=sys.stderr)
        return 0 if res.returncode == 0 else 101
    res = run_shell_command(repro_target, root, env)
    if res.stdout:
        print(res.stdout, end="")
    if res.stderr:
        print(res.stderr, end="", file=sys.stderr)
    return 0 if res.returncode == 0 else 101


def resolve_base_ref(root: Path, requested: str) -> str:
    if requested:
        return requested
    result = run_git(root, "rev-parse", "--is-inside-work-tree")
    if result.returncode != 0:
        return ""
    tags = run_git(root, "tag", "-l", "pre-fix-*", "pre-feature-*")
    if tags.returncode != 0:
        return ""
    lines = [line.strip() for line in tags.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def audit_git_tampering(
    root: Path,
    base_ref: str,
    contract_path: Path,
    baseline_dir: Path,
    test_dir: Path,
    repro_target: str,
    allow_test_edit: bool,
) -> tuple[int, str]:
    verify = run_git(root, "rev-parse", "--verify", f"{base_ref}^{{commit}}")
    if verify.returncode != 0:
        return 106, f"invalid or missing Git baseline: {base_ref}"

    changed_result = run_git(root, "diff", "--name-only", base_ref)
    if changed_result.returncode != 0:
        return 104, "unable to inspect Git diff against baseline"
    changed = [line.strip() for line in changed_result.stdout.splitlines() if line.strip()]
    rel_test_dir = test_dir.relative_to(root).as_posix()
    rel_contract = contract_path.relative_to(root).as_posix()
    rel_baseline = baseline_dir.relative_to(root).as_posix()

    protected_paths = {rel_contract, ".agents/workflow.config"}
    for item in changed:
        if item in protected_paths or item == rel_baseline or item.startswith(f"{rel_baseline}/"):
            return 104, f"contract, baseline, or workflow config modified: {item}"

    if not allow_test_edit:
        for item in changed:
            if item == rel_test_dir or item.startswith(f"{rel_test_dir}/"):
                repro_is_new = (
                    item == repro_target
                    and run_git(root, "cat-file", "-e", f"{base_ref}:{item}").returncode != 0
                )
                if not repro_is_new:
                    return 104, f"tracked test modified without ALLOW_TEST_EDIT=1: {item}"

    diff_result = run_git(root, "diff", base_ref, "--", rel_test_dir)
    if diff_result.returncode != 0:
        return 104, "unable to inspect test diff against baseline"
    for line in diff_result.stdout.splitlines():
        if line.startswith("+") and not line.startswith("+++") and CHEAT_PATTERN.search(line):
            return 104, f"cheat pattern added to tests: {line[1:].strip()}"
    return 0, ""


def scan_cheat_patterns(test_dir: Path) -> list[str]:
    hits: list[str] = []
    if not test_dir.is_dir():
        return hits
    for path in sorted(test_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS or part.startswith(".venv-") for part in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".rs", ".sh", ".ps1"}:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if CHEAT_PATTERN.search(line):
                hits.append(f"{path}:{lineno}: {line.strip()}")
    return hits


def evaluate_gate(
    root: Path,
    *,
    repro_target: str = "",
    base_ref: str = "",
) -> int:
    config = parse_workflow_config(root / ".agents" / "workflow.config")
    contract_path = root / config.get("CONTRACT_PATH", ".agents/PROJECT_CONTRACT.md")
    baseline_dir = root / ".agents" / "baseline"
    test_dir = root / config.get("TEST_DIR", "tests")
    allow_test_edit = os.environ.get("ALLOW_TEST_EDIT", "0") == "1"
    allow_unverified = os.environ.get("ALLOW_UNVERIFIED", "0") == "1"

    if not contract_path.is_file():
        print(f"[106] missing contract: {contract_path}", file=sys.stderr)
        return 106
    contract_text = contract_path.read_text(encoding="utf-8-sig")
    fm = parse_front_matter(contract_path)
    if fm.get("contract_status") != "CONFIRMED":
        print("[106] contract_status is not CONFIRMED", file=sys.stderr)
        return 106
    if "{{" in contract_text:
        print("[106] contract still contains template placeholders", file=sys.stderr)
        return 106

    manifest_path = baseline_dir / "manifest.env"
    evidence_sha_path = baseline_dir / "evidence.sha256"
    if not manifest_path.is_file() or not evidence_sha_path.is_file():
        print("[106] baseline evidence missing; run capture_baseline first", file=sys.stderr)
        return 106
    expected_evidence_sha = evidence_sha_path.read_text(encoding="utf-8-sig").strip().split()
    if not expected_evidence_sha or evidence_digest(baseline_dir) != expected_evidence_sha[0]:
        print("[104] baseline evidence digest mismatch", file=sys.stderr)
        return 104

    manifest = parse_env_file(manifest_path)
    if manifest.get("BASELINE_CONTRACT_SHA256") != sha256_file(contract_path):
        print("[104] PROJECT_CONTRACT.md SHA256 differs from baseline manifest", file=sys.stderr)
        return 104
    baseline_sha = manifest.get("BASELINE_SHA", "").strip()
    if not SHA_PATTERN.fullmatch(baseline_sha):
        print("[106] baseline manifest has an invalid BASELINE_SHA", file=sys.stderr)
        return 106

    threshold_raw = effective_setting(
        config,
        "BENCH_THRESHOLD",
        os.environ.get("BENCH_THRESHOLD", "3") or "3",
    ).strip()
    higher_raw = effective_setting(
        config,
        "BENCH_HIGHER_IS_BETTER",
        os.environ.get("BENCH_HIGHER_IS_BETTER", "0") or "0",
    ).strip()
    perf_critical_raw = effective_setting(
        config,
        "PERF_CRITICAL",
        os.environ.get("PERF_CRITICAL", "0") or "0",
    ).strip()
    if (
        not THRESHOLD_PATTERN.fullmatch(threshold_raw)
        or not math.isfinite(float(threshold_raw))
        or not 0 <= float(threshold_raw) <= 100
    ):
        print(f"[106] invalid BENCH_THRESHOLD: {threshold_raw}", file=sys.stderr)
        return 106
    if higher_raw not in {"0", "1"}:
        print("[106] BENCH_HIGHER_IS_BETTER must be 0 or 1", file=sys.stderr)
        return 106
    if perf_critical_raw not in {"0", "1"}:
        print("[106] PERF_CRITICAL must be 0 or 1", file=sys.stderr)
        return 106
    if (
        threshold_raw != manifest.get("BASELINE_BENCH_THRESHOLD")
        or higher_raw != manifest.get("BASELINE_HIGHER_IS_BETTER")
        or perf_critical_raw != manifest.get("BASELINE_PERF_CRITICAL")
    ):
        print("[106] performance threshold, direction, or critical switch changed", file=sys.stderr)
        return 106

    commands = resolved_commands(config, root)
    for label, command in commands.items():
        if not command_checksum_matches(baseline_dir, label, command):
            print(
                f"[106] {label} command SHA256 differs from baseline/{label}.cmd",
                file=sys.stderr,
            )
            return 106

    statuses = {
        "test": parse_status(manifest, "BASELINE_TEST_STATUS"),
        "core": parse_status(manifest, "BASELINE_CORE_STATUS"),
        "smoke": parse_status(manifest, "BASELINE_SMOKE_STATUS"),
        "lint": parse_status(manifest, "BASELINE_LINT_STATUS"),
        "bench": parse_status(manifest, "BASELINE_BENCH_STATUS"),
    }
    if any(status is None for status in statuses.values()):
        print("[106] baseline manifest contains an invalid command status", file=sys.stderr)
        return 106
    for label in ("core", "smoke", "lint"):
        if statuses[label] not in {0, 127}:
            print(f"[107] baseline {label} command failed with status {statuses[label]}", file=sys.stderr)
            return 107
    baseline_signatures = read_baseline_signatures(baseline_dir / "test.signatures")
    if statuses["test"] not in {0, 127}:
        if not baseline_signatures or "BASELINE_FAILURE_UNCONFIRMED" in baseline_signatures:
            print("[107] baseline test failure has no confirmed stable signature", file=sys.stderr)
            return 107
    if statuses["bench"] not in {0, 127} and perf_critical_raw == "1":
        print("[107] baseline performance command failed for a performance-critical project", file=sys.stderr)
        return 107

    env = os.environ.copy()
    env["PYTHONPATH"] = env.get("PYTHONPATH") or str(root)
    env["PYTHONUTF8"] = "1"
    python_bin = resolve_python_bin(root)

    # Gate 1: target reproduction / added AC.
    repro_code = run_repro_target(repro_target, root, env, python_bin)
    if repro_code != 0:
        return repro_code

    # Gate 2: anti-cheat and evidence tampering.
    unverified: list[str] = []
    resolved_base_ref = resolve_base_ref(root, base_ref)
    baseline_audit_available = False
    if resolved_base_ref:
        audit_code, audit_message = audit_git_tampering(
            root,
            resolved_base_ref,
            contract_path,
            baseline_dir,
            test_dir,
            repro_target,
            allow_test_edit,
        )
        if audit_code == 106:
            unverified.append("GIT_BASELINE_AUDIT")
        elif audit_code != 0:
            print(f"[{audit_code}] {audit_message}", file=sys.stderr)
            return audit_code
        else:
            baseline_audit_available = True
    else:
        unverified.append("GIT_BASELINE_AUDIT")

    if not baseline_audit_available:
        # Preserve the non-Git safety scan, but never convert missing evidence
        # into a silent PASS.
        cheat_hits = scan_cheat_patterns(test_dir)
        for hit in cheat_hits[:10]:
            print(f"[104] cheat pattern: {hit}", file=sys.stderr)
        if cheat_hits:
            return 104

    # Gate 3: full test suite, allowing only confirmed baseline signatures.
    test_cmd = commands["test"]
    if not test_cmd:
        unverified.append("TEST_CMD")
    else:
        adapted_test_cmd = adapt_command_for_platform(test_cmd, root)
        result = run_shell_command(adapted_test_cmd, root, env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        current_signatures = extract_failure_signatures(
            result.stdout + result.stderr,
            result.returncode,
            commands["signature"],
            root,
            env,
        )
        new_signatures = sorted(set(current_signatures) - set(baseline_signatures))
        if new_signatures:
            for signature in new_signatures:
                print(f"[102] new test failure: {signature}", file=sys.stderr)
            return 102
        if result.returncode != 0:
            print("[baseline] only confirmed baseline test failures remain", file=sys.stderr)

    # Gate 4: core regression, smoke, and performance.
    for label, exit_code in (("core", 108), ("smoke", 108)):
        raw_cmd = commands[label]
        if not raw_cmd:
            unverified.append(label.upper() + "_CMD")
            continue
        cmd = adapt_command_for_platform(raw_cmd, root)
        result = run_shell_command(cmd, root, env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode != 0:
            print(f"[{exit_code}] {label} command failed: {cmd}", file=sys.stderr)
            return exit_code

    bench_cmd = commands["bench"]
    if not bench_cmd:
        if perf_critical_raw == "1":
            print("[103] BENCH_CMD is required for a performance-critical project", file=sys.stderr)
            return 103
        unverified.append("BENCH_CMD")
    else:
        bench_val_path = baseline_dir / "bench.value"
        base_bench_raw = (
            bench_val_path.read_text(encoding="utf-8-sig").strip()
            if bench_val_path.is_file()
            else ""
        )
        if not NUMBER_PATTERN.fullmatch(base_bench_raw):
            print("[103] baseline bench.value is missing or invalid", file=sys.stderr)
            return 103
        base_bench = float(base_bench_raw)
        if not math.isfinite(base_bench) or base_bench <= 0:
            print("[103] baseline bench.value must be a positive finite number", file=sys.stderr)
            return 103
        adapted_bench_cmd = adapt_command_for_platform(bench_cmd, root)
        result = run_shell_command(adapted_bench_cmd, root, env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode != 0:
            print("[103] BENCH_CMD failed", file=sys.stderr)
            return 103
        current_value = extract_bench_value(result.stdout)
        if not current_value:
            print("[103] BENCH_CMD must emit a numeric final line", file=sys.stderr)
            return 103
        current_bench = float(current_value)
        if not math.isfinite(current_bench):
            print("[103] BENCH_CMD emitted a non-finite value", file=sys.stderr)
            return 103
        if higher_raw == "1":
            degradation_pct = ((base_bench - current_bench) / base_bench) * 100.0
        else:
            degradation_pct = ((current_bench - base_bench) / base_bench) * 100.0
        if degradation_pct > float(threshold_raw):
            print(
                f"[103] benchmark degraded {degradation_pct:.2f}% "
                f"(baseline={base_bench_raw}, current={current_value})",
                file=sys.stderr,
            )
            return 103

    # Gate 5: static and type checks.
    lint_cmd = commands["lint"]
    if not lint_cmd:
        unverified.append("LINT_CMD")
    else:
        adapted_lint_cmd = adapt_command_for_platform(lint_cmd, root)
        result = run_shell_command(adapted_lint_cmd, root, env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode != 0:
            print("[105] static or type checks failed", file=sys.stderr)
            return 105

    if unverified:
        for item in unverified:
            print(f"[未验证] {item}", file=sys.stderr)
        if not allow_unverified:
            print("[106] unverified gate evidence; set ALLOW_UNVERIFIED=1 only with a recorded ADR", file=sys.stderr)
            return 106
        print(f"WATCHDOG PARTIAL (Python gate 0-5): {', '.join(unverified)}")
        return 0

    print("WATCHDOG PASS (Python gate 0-5)")
    return 0


def write_selftest_evidence(
    repo: Path,
    *,
    test_cmd: str,
    core_cmd: str = "",
    smoke_cmd: str = "",
    lint_cmd: str = "",
    bench_cmd: str = "",
    test_status: int = 0,
    core_status: int = 0,
    smoke_status: int = 0,
    lint_status: int = 0,
    perf_critical: str = "0",
    threshold: str = "3",
    higher_is_better: str = "0",
    bench_value: str = "",
) -> None:
    baseline = repo / ".agents" / "baseline"
    baseline.mkdir(parents=True, exist_ok=True)
    contract = repo / ".agents" / "PROJECT_CONTRACT.md"
    config = repo / ".agents" / "workflow.config"
    config.write_text(
        "\n".join(
            (
                f'TEST_CMD="{test_cmd}"',
                f'CORE_REGRESSION_CMD="{core_cmd}"',
                f'SMOKE_CMD="{smoke_cmd}"',
                f'LINT_CMD="{lint_cmd}"',
                f'BENCH_CMD="{bench_cmd}"',
                'FAILURE_SIGNATURE_CMD=""',
                f'BENCH_THRESHOLD="{threshold}"',
                f'BENCH_HIGHER_IS_BETTER="{higher_is_better}"',
                f'PERF_CRITICAL="{perf_critical}"',
                "",
            )
        ),
        encoding="utf-8",
    )
    command_values = {
        "test": test_cmd,
        "core": core_cmd,
        "smoke": smoke_cmd,
        "lint": lint_cmd,
        "bench": bench_cmd,
        "signature": "",
    }
    for label, command in command_values.items():
        (baseline / f"{label}.cmd").write_text(
            f"{sha256_text(command)}\n",
            encoding="utf-8",
        )
    (baseline / "test.signatures").write_text("", encoding="utf-8")
    (baseline / "bench.value").write_text(
        f"{bench_value}\n" if bench_value else "",
        encoding="utf-8",
    )
    (baseline / "manifest.env").write_text(
        "\n".join(
            (
                'BASELINE_SHA="0123456789abcdef0123456789abcdef01234567"',
                'BASELINE_REF="selftest"',
                f'BASELINE_CONTRACT_SHA256="{sha256_file(contract)}"',
                f'BASELINE_TEST_STATUS="{test_status}"',
                f'BASELINE_CORE_STATUS="{core_status}"',
                f'BASELINE_SMOKE_STATUS="{smoke_status}"',
                f'BASELINE_LINT_STATUS="{lint_status}"',
                f'BASELINE_BENCH_STATUS="{0 if bench_cmd and bench_value else 127}"',
                f'BASELINE_BENCH_THRESHOLD="{threshold}"',
                f'BASELINE_HIGHER_IS_BETTER="{higher_is_better}"',
                f'BASELINE_PERF_CRITICAL="{perf_critical}"',
                "",
            )
        ),
        encoding="utf-8",
    )
    (baseline / "evidence.sha256").write_text(
        f"{evidence_digest(baseline)}\n",
        encoding="utf-8",
    )


def git_must(repo: Path, *args: str) -> str:
    result = run_git(repo, *args)
    if result.returncode != 0:
        raise RuntimeError(f"selftest git {' '.join(args)} failed: {result.stderr}")
    return result.stdout


def run_self_test() -> int:
    with tempfile.TemporaryDirectory(prefix="harry-watchdog-selftest-") as temp:
        repo = Path(temp)
        (repo / ".agents").mkdir(parents=True)
        (repo / "tests").mkdir(parents=True)
        (repo / ".agents" / "PROJECT_CONTRACT.md").write_text(
            "---\ncontract_status: CONFIRMED\n---\n",
            encoding="utf-8",
        )

        py = shlex.quote(sys.executable) if sys.platform != "win32" else f'"{sys.executable}"'
        command = f'{py} -c "print(1)"'
        bench_command = f'{py} -c "print(1.0)"'
        write_selftest_evidence(
            repo,
            test_cmd=command,
            core_cmd=command,
            smoke_cmd=command,
            lint_cmd=command,
            bench_cmd=bench_command,
            perf_critical="1",
            bench_value="1.0",
        )

        test_file = repo / "tests" / "test_existing.py"
        test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
        git_must(repo, "init", "-q", "-b", "main")
        git_must(repo, "config", "user.name", "Watchdog Selftest")
        git_must(repo, "config", "user.email", "watchdog@example.invalid")
        git_must(repo, "add", ".")
        git_must(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "baseline")
        git_must(repo, "tag", "selftest-base")

        if evaluate_gate(repo, base_ref="selftest-base") != 0:
            print("selftest failed: expected clean gate to pass", file=sys.stderr)
            return 1

        previous_allow_unverified = os.environ.get("ALLOW_UNVERIFIED")
        os.environ.pop("ALLOW_UNVERIFIED", None)
        try:
            if evaluate_gate(repo, base_ref="missing-selftest-base") != 106:
                print(
                    "selftest failed: expected 106 for invalid Git baseline",
                    file=sys.stderr,
                )
                return 1
            os.environ["ALLOW_UNVERIFIED"] = "1"
            if evaluate_gate(repo, base_ref="missing-selftest-base") != 0:
                print(
                    "selftest failed: expected partial PASS for explicitly allowed invalid baseline",
                    file=sys.stderr,
                )
                return 1
        finally:
            if previous_allow_unverified is None:
                os.environ.pop("ALLOW_UNVERIFIED", None)
            else:
                os.environ["ALLOW_UNVERIFIED"] = previous_allow_unverified

        mismatch_command = f"{py} -c 'print(2)'"
        config_path = repo / ".agents" / "workflow.config"
        config_text = config_path.read_text(encoding="utf-8")
        config_path.write_text(
            config_text.replace(command, mismatch_command, 1),
            encoding="utf-8",
        )
        if evaluate_gate(repo, base_ref="selftest-base") != 106:
            print("selftest failed: expected 106 for command SHA256 mismatch", file=sys.stderr)
            return 1
        write_selftest_evidence(
            repo,
            test_cmd=command,
            core_cmd=command,
            smoke_cmd=command,
            lint_cmd=command,
            bench_cmd=bench_command,
            perf_critical="1",
            bench_value="1.0",
        )

        test_file.write_text(
            "import pytest\n\n"
            "@pytest.mark.skip(reason='selftest')\n"
            "def test_ok():\n"
            "    pass\n",
            encoding="utf-8",
        )
        previous_allow_test_edit = os.environ.get("ALLOW_TEST_EDIT")
        os.environ.pop("ALLOW_TEST_EDIT", None)
        try:
            if (
                evaluate_gate(
                    repo,
                    repro_target="tests/test_existing.py",
                    base_ref="selftest-base",
                )
                != 104
            ):
                print(
                    "selftest failed: expected 104 for modified existing repro test",
                    file=sys.stderr,
                )
                return 1
            os.environ["ALLOW_TEST_EDIT"] = "1"
            if (
                evaluate_gate(
                    repo,
                    repro_target="tests/test_existing.py",
                    base_ref="selftest-base",
                )
                != 104
            ):
                print("selftest failed: expected 104 for cheat pattern", file=sys.stderr)
                return 1
        finally:
            if previous_allow_test_edit is None:
                os.environ.pop("ALLOW_TEST_EDIT", None)
            else:
                os.environ["ALLOW_TEST_EDIT"] = previous_allow_test_edit

    print("WATCHDOG SELF-TEST PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repro_target", nargs="?", default="")
    parser.add_argument("base_ref", nargs="?", default="")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    if args.self_test:
        return run_self_test()
    return evaluate_gate(args.root.resolve(), repro_target=args.repro_target, base_ref=args.base_ref)


if __name__ == "__main__":
    raise SystemExit(main())

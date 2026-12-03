#!/usr/bin/env python3
"""Build and validate the public PyInstaller sidecar for macOS and Windows."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY_DIR = ROOT / "glossary_bank"
EXPECTED_PACKS = {"00_base_emergency.json", "01_curated_everyday.json"}
MAC_TARGET_TRIPLE = "aarch64-apple-darwin"
WIN_TARGET_TRIPLE = "x86_64-pc-windows-msvc"
SUPPORTED_TARGETS = (MAC_TARGET_TRIPLE, WIN_TARGET_TRIPLE)
TARGET_TRIPLE = (
    WIN_TARGET_TRIPLE if platform.system() == "Windows" else MAC_TARGET_TRIPLE
)
DEFAULT_OUTPUT = ROOT / "src-tauri" / "binaries" / f"harry-sidecar-{TARGET_TRIPLE}"


def default_output_for_target(target: str) -> Path:
    suffix = ".exe" if target == WIN_TARGET_TRIPLE else ""
    return ROOT / "src-tauri" / "binaries" / f"harry-sidecar-{target}{suffix}"


def glossary_count() -> int:
    total = 0
    for path in GLOSSARY_DIR.glob("*.json"):
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError(f"glossary pack must be an object: {path.name}")
        for key in ("asr_fixes", "terms_zh_to_en", "terms_en_to_zh"):
            value = payload.get(key, {})
            if isinstance(value, (dict, list)):
                total += len(value)
    return total


def check_static(target: str = TARGET_TRIPLE) -> list[str]:
    errors: list[str] = []
    if target not in SUPPORTED_TARGETS:
        return [f"unsupported sidecar target: {target}"]

    if target == MAC_TARGET_TRIPLE:
        if platform.system() != "Darwin":
            errors.append("build_sidecar requires macOS")
        if platform.machine().lower() not in {"arm64", "aarch64"}:
            errors.append("build_sidecar requires Apple Silicon arm64")

    found = {path.name for path in GLOSSARY_DIR.glob("*.json")}
    if found != EXPECTED_PACKS:
        errors.append(f"unexpected glossary packs: {sorted(found)}")
    try:
        count = glossary_count()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        errors.append(str(error))
        count = 999
    if count > 250:
        errors.append(f"glossary count exceeds 250: {count}")

    common_inputs = (
        ROOT / "config" / "provider_catalog.json",
        ROOT / "app" / "main.py",
        ROOT / "src-tauri" / "tauri.conf.json",
    )
    if target == MAC_TARGET_TRIPLE:
        required_inputs = (
            *common_inputs,
            ROOT / "src-tauri" / "tauri.macos.conf.json",
            ROOT / "src-tauri" / "Info.plist",
            ROOT / "src-tauri" / "Entitlements.plist",
        )
    else:
        required_inputs = (
            *common_inputs,
            ROOT / "src-tauri" / "tauri.windows.conf.json",
            ROOT / "src-tauri" / "icons" / "icon.ico",
        )

    for required in required_inputs:
        if not required.is_file():
            errors.append(f"missing packaging input: {required.relative_to(ROOT)}")

    if target == MAC_TARGET_TRIPLE:
        config_path = ROOT / "src-tauri" / "tauri.macos.conf.json"
        if config_path.is_file():
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if "binaries/harry-sidecar" not in config.get("bundle", {}).get("externalBin", []):
                errors.append("tauri externalBin does not declare binaries/harry-sidecar")
            if config.get("bundle", {}).get("macOS", {}).get("minimumSystemVersion") != "13.0":
                errors.append("tauri minimumSystemVersion must be 13.0")
    else:
        config_path = ROOT / "src-tauri" / "tauri.windows.conf.json"
        if config_path.is_file():
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if "binaries/harry-sidecar" not in config.get("bundle", {}).get("externalBin", []):
                errors.append("tauri.windows externalBin does not declare binaries/harry-sidecar")
    return errors


def pyinstaller_command(output: Path, *, target: str = TARGET_TRIPLE) -> list[str]:
    data_sep = ";" if target == WIN_TARGET_TRIPLE or os.name == "nt" else ":"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        "harry-sidecar",
        "--paths",
        str(ROOT),
        "--collect-submodules",
        "sounddevice",
        "--add-data",
        f"{GLOSSARY_DIR}{data_sep}glossary_bank",
        "--add-data",
        f"{ROOT / 'config' / 'provider_catalog.json'}{data_sep}config",
        "--distpath",
        str(ROOT / ".tmp" / "r16-sidecar-dist"),
        "--workpath",
        str(ROOT / ".tmp" / "r16-sidecar-work"),
        "--specpath",
        str(ROOT / ".tmp" / "r16-sidecar-spec"),
    ]
    frontend_dist = ROOT / "frontend" / "dist"
    if frontend_dist.is_dir():
        command.extend(["--add-data", f"{frontend_dist}{data_sep}frontend/dist"])
    command.append(str(ROOT / "app" / "main.py"))
    _ = output
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate inputs only")
    parser.add_argument("--dry-run", action="store_true", help="print build command")
    parser.add_argument(
        "--target",
        choices=SUPPORTED_TARGETS,
        default=TARGET_TRIPLE,
        help="target sidecar triple",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    target = args.target
    output = args.output or default_output_for_target(target)
    errors = check_static(target)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    count = glossary_count()
    print(f"sidecar target={target} glossary_terms={count}")
    if args.check:
        print("SIDECAR-CHECK PASS")
        return 0

    command = pyinstaller_command(output, target=target)
    if args.dry_run:
        print(" ".join(str(part) for part in command))
        return 0
    if target == WIN_TARGET_TRIPLE and platform.system() != "Windows":
        print(
            "ERROR: building Windows harry-sidecar.exe requires a Windows host.",
            file=sys.stderr,
        )
        return 1
    if target == MAC_TARGET_TRIPLE and platform.system() != "Darwin":
        print(
            "ERROR: building macOS harry-sidecar requires an Apple Silicon macOS host.",
            file=sys.stderr,
        )
        return 1
    if importlib.util.find_spec("PyInstaller") is None:
        hint = (
            ".venv-v2\\Scripts\\python.exe -m pip install pyinstaller"
            if target == WIN_TARGET_TRIPLE
            else ".venv-v2/bin/python -m pip install pyinstaller"
        )
        print(
            f"ERROR: PyInstaller is not installed. Install the public build tool with `{hint}`.",
            file=sys.stderr,
        )
        return 2

    completed = subprocess.run(command, cwd=ROOT, check=False)
    if completed.returncode != 0:
        return completed.returncode
    built_name = "harry-sidecar.exe" if target == WIN_TARGET_TRIPLE else "harry-sidecar"
    built = ROOT / ".tmp" / "r16-sidecar-dist" / built_name
    if not built.is_file():
        print(f"ERROR: PyInstaller did not create {built}", file=sys.stderr)
        return 3
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, output)
    if os.name != "nt":
        output.chmod(0o755)
    print(f"Sidecar written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

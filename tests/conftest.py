"""Assign native bootstrap fixtures to their supported operating systems."""

from __future__ import annotations

import os

import pytest


_POSIX_BOOTSTRAP_MODULE = "tests/unit/test_r155_bootstrap_runtime.py"
_POSIX_BOOTSTRAP_CASE = (
    "tests/unit/test_bootstrap_config.py::BootstrapScriptTests::"
    "test_prepare_only_initializes_env_without_overwriting"
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.name != "nt":
        return

    # These fixtures execute the macOS Bash launcher with POSIX permissions and
    # venv paths. Keep shared bootstrap assertions in both platform runs.
    selected = []
    deselected = []
    for item in items:
        module_name = item.nodeid.partition("::")[0]
        if module_name == _POSIX_BOOTSTRAP_MODULE or item.nodeid == _POSIX_BOOTSTRAP_CASE:
            deselected.append(item)
        else:
            selected.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected

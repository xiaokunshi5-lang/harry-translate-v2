"""Private persistence contract for the user-defined glossary and its lock."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.glossary.store import GlossaryStore
from app.secure_io import windows_acl_snapshot, windows_private_acl


class GlossaryPrivatePersistTests(unittest.TestCase):
    def _persist_term(self, root: Path, source: str, target: str) -> tuple[Path, Path]:
        (root / "config").mkdir(parents=True, exist_ok=True)
        store = GlossaryStore(root, start_background_load=False)
        try:
            store.promote_term(
                source,
                target,
                bucket="terms_trans",
                lang_key="zh->en",
            )
        finally:
            store.stop_background_load()
        return (
            root / "config" / "glossary.json",
            root / "config" / "glossary.json.lock",
        )

    def _grant_explicit_system(self, path: Path) -> None:
        icacls = shutil.which("icacls")
        self.assertIsNotNone(icacls, "icacls is required on Windows")
        result = subprocess.run(
            [icacls, str(path), "/grant", "*S-1-5-18:(R)"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = windows_acl_snapshot(path).entries
        self.assertTrue(
            any(entry.sid == "S-1-5-18" and not entry.inherited for entry in entries)
        )

    def _assert_private(self, path: Path) -> None:
        self.assertTrue(path.is_file())
        if os.name == "nt":
            self.assertTrue(windows_private_acl(path))
            snapshot = windows_acl_snapshot(path)
            self.assertTrue(snapshot.protected)
            self.assertFalse(any(entry.inherited for entry in snapshot.entries))
        else:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_custom_glossary_and_lock_follow_platform_private_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            glossary_path, lock_path = self._persist_term(
                Path(temporary), "测试词", "TestTerm"
            )
            for path in (glossary_path, lock_path):
                with self.subTest(path=path.name):
                    self._assert_private(path)
            persisted = json.loads(glossary_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["terms_zh_to_en"]["测试词"], "TestTerm")

    def test_existing_glossary_is_tightened_before_replace(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            existing = root / "config" / "glossary.json"
            existing.write_text("{}\n", encoding="utf-8")
            if os.name == "nt":
                self._grant_explicit_system(existing)
            glossary_path, lock_path = self._persist_term(root, "测试词", "TestTerm")
            self._assert_private(glossary_path)
            self._assert_private(lock_path)
            if os.name == "nt":
                entries = windows_acl_snapshot(glossary_path).entries
                self.assertTrue(
                    any(
                        entry.sid == "S-1-5-18" and not entry.inherited
                        for entry in entries
                    )
                )

    def test_lock_path_is_validated_before_open(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / "config" / "glossary.json.lock").mkdir()
            if os.name == "nt":
                with patch(
                    "app.glossary.store.os.open",
                    side_effect=AssertionError("os.open must not run"),
                ):
                    with self.assertRaises(OSError) as raised:
                        store = GlossaryStore(root, start_background_load=False)
                        try:
                            store.promote_term(
                                "测试词",
                                "TestTerm",
                                bucket="terms_trans",
                                lang_key="zh->en",
                            )
                        finally:
                            store.stop_background_load()
                self.assertNotIsInstance(raised.exception, AssertionError)
            else:
                with self.assertRaises(OSError):
                    store = GlossaryStore(root, start_background_load=False)
                    try:
                        store.promote_term(
                            "测试词",
                            "TestTerm",
                            bucket="terms_trans",
                            lang_key="zh->en",
                        )
                    finally:
                        store.stop_background_load()

    def test_repeated_persist_keeps_platform_private_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            glossary_path, lock_path = self._persist_term(
                root, "第一个词", "FirstTerm"
            )
            before: dict[str, int] = {}
            if os.name == "nt":
                before = {
                    path.name: len(windows_acl_snapshot(path).entries)
                    for path in (glossary_path, lock_path)
                }
            self._persist_term(root, "第二个词", "SecondTerm")
            for path in (glossary_path, lock_path):
                with self.subTest(path=path.name):
                    self._assert_private(path)
                    if os.name == "nt":
                        self.assertEqual(
                            len(windows_acl_snapshot(path).entries),
                            before[path.name],
                        )


if __name__ == "__main__":
    unittest.main()

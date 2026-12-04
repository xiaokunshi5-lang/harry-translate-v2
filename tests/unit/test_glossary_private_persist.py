"""Private persistence contract for the user-defined glossary and its lock."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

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

    def test_posix_custom_glossary_and_lock_remain_0600(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX mode check")
        with tempfile.TemporaryDirectory() as temporary:
            glossary_path, lock_path = self._persist_term(
                Path(temporary), "测试词", "TestTerm"
            )
            for path in (glossary_path, lock_path):
                with self.subTest(path=path.name):
                    self.assertTrue(path.is_file())
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_windows_custom_glossary_and_lock_have_private_dacl(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            glossary_path, lock_path = self._persist_term(
                Path(temporary), "测试词", "TestTerm"
            )
            for path in (glossary_path, lock_path):
                with self.subTest(path=path.name):
                    self.assertTrue(path.is_file())
                    snapshot = windows_acl_snapshot(path)
                    self.assertTrue(snapshot.protected)
                    self.assertEqual(len(snapshot.entries), 1)
                    self.assertFalse(snapshot.entries[0].inherited)
                    self.assertTrue(windows_private_acl(path))
            persisted = json.loads(glossary_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["terms_zh_to_en"]["测试词"], "TestTerm")

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_windows_replaces_existing_broad_glossary_with_private_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            existing = root / "config" / "glossary.json"
            existing.write_text("{}\n", encoding="utf-8")
            glossary_path, lock_path = self._persist_term(root, "测试词", "TestTerm")
            self.assertTrue(windows_private_acl(glossary_path))
            self.assertTrue(windows_private_acl(lock_path))

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_windows_repeated_persist_does_not_accumulate_aces(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            glossary_path, lock_path = self._persist_term(root, "第一个词", "FirstTerm")
            self._persist_term(root, "第二个词", "SecondTerm")
            for path in (glossary_path, lock_path):
                with self.subTest(path=path.name):
                    snapshot = windows_acl_snapshot(path)
                    self.assertEqual(len(snapshot.entries), 1)
                    self.assertTrue(windows_private_acl(path))


if __name__ == "__main__":
    unittest.main()

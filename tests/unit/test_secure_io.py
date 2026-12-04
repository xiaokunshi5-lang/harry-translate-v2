from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.secure_io import (
    atomic_write_text,
    secure_file,
    windows_acl_snapshot,
    windows_owner_only_acl,
)


class SecureIoTests(unittest.TestCase):
    def assert_private_file(self, path: Path) -> None:
        if os.name == "nt":
            self.assertTrue(windows_owner_only_acl(path))
            snapshot = windows_acl_snapshot(path)
            self.assertTrue(snapshot.protected)
            self.assertFalse(any(entry.inherited for entry in snapshot.entries))
        else:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_atomic_write_creates_private_file(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            atomic_write_text(path, "secret\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "secret\n")
            self.assert_private_file(path)

    def test_repeated_atomic_writes_do_not_duplicate_owner_ace(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            for index in range(3):
                atomic_write_text(path, f"value-{index}\n")
                self.assert_private_file(path)
            if os.name == "nt":
                snapshot = windows_acl_snapshot(path)
                self.assertEqual(len(snapshot.entries), 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "value-2\n")

    def test_replace_failure_preserves_original_and_removes_temp(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "private.txt"
            path.write_text("original\n", encoding="utf-8")
            with patch(
                "app.secure_io.os.replace",
                side_effect=OSError(errno.EIO, "synthetic replace failure"),
            ):
                with self.assertRaises(OSError):
                    atomic_write_text(path, "replacement\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(list(directory.glob("*.tmp")), [])

    def test_acl_failure_preserves_existing_content_and_removes_temp(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "private.txt"
            path.write_text("original\n", encoding="utf-8")
            with patch(
                "app.secure_io.secure_file",
                side_effect=OSError(errno.EACCES, "synthetic ACL failure"),
            ):
                with self.assertRaises(OSError):
                    atomic_write_text(path, "must-not-be-written\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(list(directory.glob("*.tmp")), [])
            self.assertNotIn("must-not-be-written", "".join(p.read_text() for p in directory.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_existing_explicit_acl_is_preserved(self) -> None:
        icacls = shutil.which("icacls")
        if not icacls:
            self.skipTest("icacls is unavailable")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            path.write_text("old\n", encoding="utf-8")
            result = subprocess.run(
                [icacls, str(path), "/grant", "*S-1-5-18:(R)"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("unable to add a synthetic explicit ACE")
            before = windows_acl_snapshot(path)
            system_before = [
                entry for entry in before.entries if not entry.inherited and entry.sid == "S-1-5-18"
            ]
            self.assertTrue(system_before)

            atomic_write_text(path, "new\n")

            after = windows_acl_snapshot(path)
            self.assertTrue(after.protected)
            self.assertFalse(any(entry.inherited for entry in after.entries))
            system_after = [
                entry for entry in after.entries if not entry.inherited and entry.sid == "S-1-5-18"
            ]
            self.assertTrue(system_after)
            self.assertFalse(windows_owner_only_acl(path))

    @unittest.skipUnless(os.name == "nt", "Windows ACL inheritance test")
    def test_inherited_parent_acl_is_not_kept_on_new_file(self) -> None:
        icacls = shutil.which("icacls")
        if not icacls:
            self.skipTest("icacls is unavailable")
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            result = subprocess.run(
                [icacls, str(directory), "/grant", "*S-1-1-0:(OI)(CI)(R)"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("unable to add a synthetic inherited ACE")
            path = directory / "private.txt"
            atomic_write_text(path, "secret\n")
            snapshot = windows_acl_snapshot(path)
            self.assertTrue(snapshot.protected)
            self.assertFalse(any(entry.inherited for entry in snapshot.entries))
            self.assertFalse(any(entry.sid == "S-1-1-0" for entry in snapshot.entries))
            self.assertTrue(windows_owner_only_acl(path))

    @unittest.skipUnless(os.name == "nt", "Windows reparse-point test")
    def test_junction_target_is_not_followed(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            target = directory / "target"
            link = directory / "link"
            target.mkdir()
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("junction creation unavailable")
            try:
                with self.assertRaises(OSError) as caught:
                    secure_file(link, 0o600)
                self.assertEqual(caught.exception.errno, errno.ELOOP)
            finally:
                if link.exists():
                    os.rmdir(link)

    @unittest.skipUnless(os.name == "nt", "Windows reparse-point test")
    def test_reparse_point_target_is_not_followed(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            real = directory / "real.txt"
            link = directory / "link.txt"
            real.write_text("original\n", encoding="utf-8")
            try:
                os.symlink(real, link)
            except OSError as exc:
                self.skipTest(f"file symlink creation unavailable: {exc}")
            with self.assertRaises(OSError):
                atomic_write_text(link, "changed\n")
            self.assertEqual(real.read_text(encoding="utf-8"), "original\n")
            self.assertTrue(link.is_symlink())


if __name__ == "__main__":
    unittest.main()

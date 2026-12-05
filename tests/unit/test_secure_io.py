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
    WindowsAclEntry,
    WindowsAclSnapshot,
    _ADMINISTRATORS_SID,
    _FILE_ALL_ACCESS,
    _LOCAL_SYSTEM_SID,
    atomic_write_text,
    secure_file,
    windows_acl_snapshot,
    windows_owner_only_acl,
    windows_private_acl,
)


class SecureIoTests(unittest.TestCase):
    def assert_private_file(self, path: Path) -> None:
        if os.name == "nt":
            self.assertTrue(windows_private_acl(path))
            snapshot = windows_acl_snapshot(path)
            self.assertTrue(snapshot.protected)
            self.assertTrue(snapshot.owner_sid)
            self.assertFalse(any(entry.inherited for entry in snapshot.entries))
        else:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


    def _snapshot_with_owner(
        self,
        owner_sid: str,
        current_sid: str,
        *,
        local_system_ace: bool = False,
    ) -> WindowsAclSnapshot:
        entries = [
            WindowsAclEntry(
                sid=current_sid,
                access_mask=_FILE_ALL_ACCESS,
                ace_type=0,
                inherited=False,
            )
        ]
        if local_system_ace:
            entries.append(
                WindowsAclEntry(
                    sid=_LOCAL_SYSTEM_SID,
                    access_mask=_FILE_ALL_ACCESS,
                    ace_type=0,
                    inherited=False,
                )
            )
        return WindowsAclSnapshot(
            protected=True,
            entries=tuple(entries),
            owner_sid=owner_sid,
        )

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

    @unittest.skipUnless(os.name == "nt", "Windows sharing test")
    def test_windows_replace_retries_share_conflicts(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            atomic_write_text(path, "original\n")
            replace = os.replace
            with (
                patch("app.secure_io.os.replace") as mocked_replace,
                patch("app.secure_io.time.sleep") as delay,
            ):
                def real_replace_after_conflicts(src: Path, dst: Path) -> None:
                    if mocked_replace.call_count <= 2:
                        status = 32 if mocked_replace.call_count == 1 else 5
                        raise OSError(0, "open reader", None, status)
                    replace(src, dst)

                mocked_replace.side_effect = real_replace_after_conflicts
                atomic_write_text(path, "replacement\n")
            self.assertEqual(mocked_replace.call_count, 3)
            self.assertEqual(delay.call_count, 2)
            self.assertEqual(path.read_text(encoding="utf-8"), "replacement\n")
            self.assert_private_file(path)

    @unittest.skipUnless(os.name == "nt", "Windows sharing test")
    def test_windows_replace_propagates_persistent_denial(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            atomic_write_text(path, "original\n")
            denied = OSError(0, "persistent denial", None, 5)
            with (
                patch("app.secure_io.os.replace", side_effect=denied) as replace,
                patch("app.secure_io.time.sleep") as delay,
            ):
                with self.assertRaises(PermissionError) as raised:
                    atomic_write_text(path, "replacement\n")
            self.assertIs(raised.exception, denied)
            self.assertGreater(delay.call_count, 0)
            self.assertEqual(replace.call_count, delay.call_count + 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(list(path.parent.glob("*.tmp")), [])
            self.assert_private_file(path)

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
    def test_snapshot_records_actual_owner_sid(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            atomic_write_text(path, "secret\n")
            snapshot = windows_acl_snapshot(path)
            self.assertTrue(snapshot.owner_sid.startswith("S-1-"))
            self.assertTrue(windows_private_acl(path))

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_private_acl_owner_boundaries(self) -> None:
        current = "S-1-5-21-10101-20202-30303-1001"
        other = "S-1-5-21-10101-20202-30303-2002"
        cases = (
            (current, True),
            (_ADMINISTRATORS_SID, True),
            (other, False),
            ("", False),
        )
        for owner_sid, expected in cases:
            with self.subTest(owner_sid=owner_sid):
                snapshot = self._snapshot_with_owner(owner_sid, current)
                with (
                    patch("app.secure_io.windows_acl_snapshot", return_value=snapshot),
                    patch("app.secure_io._current_user_sid_string", return_value=current),
                ):
                    self.assertIs(windows_private_acl("ignored"), expected)
                    self.assertIs(windows_owner_only_acl("ignored"), expected)

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_private_acl_local_system_owner_boundary(self) -> None:
        current = "S-1-5-21-10101-20202-30303-1001"
        snapshot = self._snapshot_with_owner(
            _LOCAL_SYSTEM_SID,
            current,
            local_system_ace=True,
        )
        with (
            patch("app.secure_io.windows_acl_snapshot", return_value=snapshot),
            patch("app.secure_io._current_user_sid_string", return_value=current),
        ):
            self.assertTrue(windows_private_acl("ignored"))
            self.assertFalse(
                windows_private_acl("ignored", allow_local_system=False)
            )
            self.assertFalse(windows_owner_only_acl("ignored"))

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_secure_file_fails_closed_for_untrusted_owner(self) -> None:
        current = "S-1-5-21-10101-20202-30303-1001"
        other = "S-1-5-21-10101-20202-30303-2002"
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            path.write_text("original\n", encoding="utf-8")
            with (
                patch(
                    "app.secure_io._get_security_info",
                    return_value=(None, None, 0, other),
                ),
                patch("app.secure_io._current_user_sid_string", return_value=current),
                patch("app.secure_io._kernel32.LocalFree", return_value=None),
            ):
                with self.assertRaises(OSError) as caught:
                    secure_file(path)
            self.assertEqual(caught.exception.errno, errno.EPERM)
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_atomic_write_fails_closed_for_untrusted_existing_owner(self) -> None:
        current = "S-1-5-21-10101-20202-30303-1001"
        other = "S-1-5-21-10101-20202-30303-2002"
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "private.txt"
            path.write_text("original\n", encoding="utf-8")
            with (
                patch(
                    "app.secure_io._get_security_info",
                    return_value=(None, None, 0, other),
                ),
                patch("app.secure_io._current_user_sid_string", return_value=current),
                patch("app.secure_io._kernel32.LocalFree", return_value=None),
            ):
                with self.assertRaises(OSError) as caught:
                    atomic_write_text(path, "replacement\n")
            self.assertEqual(caught.exception.errno, errno.EPERM)
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(list(directory.glob("*.tmp")), [])

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_explicit_local_system_acl_is_preserved(self) -> None:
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
            self.assertTrue(windows_private_acl(path))
            self.assertFalse(windows_owner_only_acl(path))

    @unittest.skipUnless(os.name == "nt", "Windows ACL test")
    def test_explicit_everyone_read_is_revoked(self) -> None:
        icacls = shutil.which("icacls")
        if not icacls:
            self.skipTest("icacls is unavailable")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private.txt"
            path.write_text("old\n", encoding="utf-8")
            # Hosted Windows runners can create files with an explicit
            # LocalSystem ACE from the token default DACL.  The production
            # contract intentionally preserves an explicit LocalSystem grant,
            # so remove it here to isolate the Everyone-revocation behavior.
            subprocess.run(
                [icacls, str(path), "/remove:g", "*S-1-5-18"],
                capture_output=True,
                text=True,
                check=False,
            )
            result = subprocess.run(
                [icacls, str(path), "/grant", "*S-1-1-0:(R)"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("unable to add a synthetic Everyone ACE")
            before = windows_acl_snapshot(path)
            self.assertFalse(
                any(
                    entry.sid == "S-1-5-18" and not entry.inherited
                    for entry in before.entries
                )
            )
            self.assertTrue(
                any(
                    entry.sid == "S-1-1-0" and not entry.inherited
                    for entry in before.entries
                )
            )

            atomic_write_text(path, "new\n")

            after = windows_acl_snapshot(path)
            self.assertTrue(after.protected)
            self.assertFalse(any(entry.inherited for entry in after.entries))
            self.assertFalse(any(entry.sid == "S-1-1-0" for entry in after.entries))
            self.assertTrue(windows_private_acl(path))
            self.assertTrue(windows_owner_only_acl(path))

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

    @unittest.skipUnless(os.name == "nt", "Windows reparse-point parent test")
    def test_parent_junction_is_not_followed(self) -> None:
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
                    atomic_write_text(link / "sub" / "private.txt", "secret\n")
                self.assertEqual(caught.exception.errno, errno.ELOOP)
                self.assertFalse((target / "sub").exists())
            finally:
                if link.exists():
                    os.rmdir(link)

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

    def test_hardlink_old_content_is_secured(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "private.txt"
            alias = directory / "alias.txt"
            path.write_text("old\n", encoding="utf-8")
            try:
                os.link(path, alias)
            except OSError as exc:
                self.skipTest(f"hard link creation unavailable: {exc}")
            self.assertEqual(path.stat().st_ino, alias.stat().st_ino)

            atomic_write_text(path, "new\n")

            self.assertEqual(path.read_text(encoding="utf-8"), "new\n")
            self.assertEqual(alias.read_text(encoding="utf-8"), "old\n")
            self.assertNotEqual(path.stat().st_ino, alias.stat().st_ino)
            self.assert_private_file(alias)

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

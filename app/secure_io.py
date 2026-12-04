"""Cross-platform private-file primitives used by config and transcript storage.

POSIX files use mode ``0600``.  Windows has no equivalent meaning for
``chmod(0600)``; it uses a protected DACL that grants the current user full
control while preserving explicit, non-inherited ACEs already present on an
existing target.  The DACL is applied to the temporary file *before* secret or
transcript content is written, so a parent directory's inherited ACL never
exposes partially written data.
"""

from __future__ import annotations

import ctypes
import errno
import os
import stat
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_FILE_ALL_ACCESS = 0x001F01FF


@dataclass(frozen=True, slots=True)
class WindowsAclEntry:
    """One basic ACE in a Windows DACL."""

    sid: str
    access_mask: int
    ace_type: int
    inherited: bool


@dataclass(frozen=True, slots=True)
class WindowsAclSnapshot:
    """Read-only view of a Windows DACL for verification and tests."""

    protected: bool
    entries: tuple[WindowsAclEntry, ...]


def _is_reparse_point(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


def assert_safe_regular_target(path: Path) -> None:
    """Reject symlinks, junctions and other reparse points before writing.

    Windows reparse points can redirect an ACL or write to another file.  They
    are never followed by this module.  ``os.lstat`` is used so the check itself
    does not follow a link.
    """

    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(path):
        raise OSError(errno.ELOOP, "refusing to write through a reparse point", os.fspath(path))
    if not stat.S_ISREG(info.st_mode):
        raise OSError(errno.EINVAL, "target is not a regular file", os.fspath(path))


def secure_file(
    path: Path | str,
    mode: int = 0o600,
    *,
    acl_template: Path | str | None = None,
) -> None:
    """Apply private-file permissions to *path*.

    On POSIX this is exactly ``chmod(mode)``.  On Windows it writes a protected
    DACL.  ``acl_template`` supplies explicit ACEs to preserve when *path* is a
    new temporary file replacing an existing target.
    """

    target = Path(path)
    assert_safe_regular_target(target)
    if os.name != "nt":
        os.chmod(target, mode)
        return

    template = Path(acl_template) if acl_template is not None else None
    if template is not None:
        assert_safe_regular_target(template)
    _set_windows_private_acl(target, template=template)


def atomic_write_text(path: Path | str, content: str, mode: int = 0o600) -> None:
    """Write text with a same-directory temporary file and atomic replace.

    The temporary file starts with inherited directory access.  It is secured
    before any content is written.  On Windows, replacing an existing file also
    copies its explicit ACL entries to the temporary file so unrelated ACL
    grants are not silently discarded by the rename.
    """

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    assert_safe_regular_target(target)

    template: Path | None = None
    try:
        target_info = os.lstat(target)
    except FileNotFoundError:
        target_info = None
    if target_info is not None:
        template = target

    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            temp_path = Path(temp_name)
            # Secure the inherited, empty temporary file before writing the
            # first byte of potentially sensitive content.
            secure_file(temp_path, mode, acl_template=template)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())

        assert_safe_regular_target(target)
        os.replace(temp_path, target)
        temp_name = ""
        _fsync_directory(target.parent)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


def _fsync_directory(path: Path) -> None:
    """Best-effort POSIX directory durability; Windows has no portable fd."""

    if os.name == "nt":
        return
    try:
        directory_fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(directory_fd)
    except OSError:
        pass
    finally:
        os.close(directory_fd)


def windows_acl_snapshot(path: Path | str) -> WindowsAclSnapshot:
    """Return a basic-ACE view of *path* for tests and diagnostics."""

    if os.name != "nt":
        raise OSError(errno.ENOTSUP, "Windows ACLs are only available on Windows")
    return _windows_acl_snapshot(Path(path))


def windows_owner_only_acl(path: Path | str) -> bool:
    """True when the DACL is protected and grants only the current user."""

    if os.name != "nt":
        return False
    snapshot = windows_acl_snapshot(path)
    if not snapshot.protected or not snapshot.entries:
        return False
    sid = _current_user_sid_string()
    for entry in snapshot.entries:
        if entry.inherited:
            return False
        if entry.ace_type != _ACCESS_ALLOWED_ACE_TYPE:
            return False
        if entry.sid != sid or (entry.access_mask & _FILE_ALL_ACCESS) != _FILE_ALL_ACCESS:
            return False
    return True


# ---------------------------------------------------------------------------
# Windows security-descriptor implementation (stdlib ctypes only).
# ---------------------------------------------------------------------------

_ACCESS_ALLOWED_ACE_TYPE = 0
_ACCESS_DENIED_ACE_TYPE = 1
_ACL_REVISION = 2
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_INHERITED_ACE = 0x10
_SE_FILE_OBJECT = 1
_SE_DACL_PROTECTED = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_SUCCESS = 0
_MAXDWORD = 0xFFFFFFFF


if os.name == "nt":  # pragma: no branch - platform import is inherently conditional
    from ctypes import wintypes

    class _ACL(ctypes.Structure):
        _fields_ = [
            ("AclRevision", wintypes.BYTE),
            ("Sbz1", wintypes.BYTE),
            ("AclSize", wintypes.WORD),
            ("AceCount", wintypes.WORD),
            ("Sbz2", wintypes.WORD),
        ]

    class _ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", wintypes.BYTE),
            ("AceFlags", wintypes.BYTE),
            ("AceSize", wintypes.WORD),
        ]

    class _ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [
            ("Header", _ACE_HEADER),
            ("Mask", wintypes.DWORD),
            ("SidStart", wintypes.DWORD),
        ]

    class _ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Sid", ctypes.c_void_p),
            ("Attributes", wintypes.DWORD),
        ]

    class _TOKEN_USER_STRUCT(ctypes.Structure):
        _fields_ = [("User", _SID_AND_ATTRIBUTES)]

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    _advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_int,
    ]
    _advapi32.GetAclInformation.restype = wintypes.BOOL
    _advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetAce.restype = wintypes.BOOL
    _advapi32.InitializeAcl.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
    _advapi32.InitializeAcl.restype = wintypes.BOOL
    _advapi32.AddAce.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _advapi32.AddAce.restype = wintypes.BOOL
    _advapi32.AddAccessAllowedAceEx.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _advapi32.AddAccessAllowedAceEx.restype = wintypes.BOOL
    _advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
    _advapi32.GetLengthSid.restype = wintypes.DWORD
    _advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi32.ConvertStringSidToSidW.argtypes = [
        wintypes.LPWSTR,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL

    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    _kernel32.LocalFree.restype = wintypes.HLOCAL


def _windows_error(code: int | None = None) -> OSError:
    error_code = ctypes.get_last_error() if code is None else code
    return OSError(error_code, ctypes.FormatError(error_code))


def _sid_to_string(sid_pointer: Any) -> str:
    string_sid = ctypes.c_wchar_p()
    if not _advapi32.ConvertSidToStringSidW(sid_pointer, ctypes.byref(string_sid)):
        raise _windows_error()
    try:
        return str(string_sid.value)
    finally:
        _kernel32.LocalFree(ctypes.cast(string_sid, wintypes.HLOCAL))


@lru_cache(maxsize=1)
def _current_user_sid_string() -> str:
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(
        _kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
    ):
        raise _windows_error()
    try:
        needed = wintypes.DWORD(0)
        if not _advapi32.GetTokenInformation(
            token, _TOKEN_USER, None, 0, ctypes.byref(needed)
        ):
            error = ctypes.get_last_error()
            if error != _ERROR_INSUFFICIENT_BUFFER or needed.value == 0:
                raise _windows_error(error)
        buffer = ctypes.create_string_buffer(needed.value)
        if not _advapi32.GetTokenInformation(
            token,
            _TOKEN_USER,
            buffer,
            needed.value,
            ctypes.byref(needed),
        ):
            raise _windows_error()
        token_user = ctypes.cast(buffer, ctypes.POINTER(_TOKEN_USER_STRUCT)).contents
        return _sid_to_string(token_user.User.Sid)
    finally:
        _kernel32.CloseHandle(token)


@lru_cache(maxsize=1)
def _current_user_sid_bytes() -> bytes:
    sid_string = _current_user_sid_string()
    sid_pointer = ctypes.c_void_p()
    if not _advapi32.ConvertStringSidToSidW(sid_string, ctypes.byref(sid_pointer)):
        raise _windows_error()
    try:
        length = _advapi32.GetLengthSid(sid_pointer)
        return ctypes.string_at(sid_pointer, length)
    finally:
        _kernel32.LocalFree(ctypes.cast(sid_pointer, wintypes.HLOCAL))


def _get_security_info(path: Path) -> tuple[Any, Any, Any]:
    """Return (security_descriptor, dacl, control_bits). Caller frees SD."""

    descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    group = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    sacl = ctypes.c_void_p()
    result = _advapi32.GetNamedSecurityInfoW(
        os.fspath(path),
        _SE_FILE_OBJECT,
        _DACL_SECURITY_INFORMATION,
        ctypes.byref(owner),
        ctypes.byref(group),
        ctypes.byref(dacl),
        ctypes.byref(sacl),
        ctypes.byref(descriptor),
    )
    if result != _ERROR_SUCCESS:
        raise _windows_error(result)

    control = wintypes.WORD(0)
    revision = wintypes.DWORD(0)
    if not _advapi32.GetSecurityDescriptorControl(
        descriptor, ctypes.byref(control), ctypes.byref(revision)
    ):
        _kernel32.LocalFree(descriptor)
        raise _windows_error()
    return descriptor, dacl, control.value


def _iter_aces(dacl: Any) -> list[tuple[int, bytes, Any, int]]:
    """Return (ace_type, raw_ace, sid_pointer, ace_flags) for basic ACEs."""

    if not dacl:
        return []
    size_info = _ACL_SIZE_INFORMATION()
    if not _advapi32.GetAclInformation(
        dacl,
        ctypes.byref(size_info),
        ctypes.sizeof(size_info),
        2,  # AclSizeInformation
    ):
        raise _windows_error()
    result: list[tuple[int, bytes, Any, int]] = []
    for index in range(size_info.AceCount):
        ace_pointer = ctypes.c_void_p()
        if not _advapi32.GetAce(dacl, index, ctypes.byref(ace_pointer)):
            raise _windows_error()
        header = ctypes.cast(ace_pointer, ctypes.POINTER(_ACE_HEADER)).contents
        raw = ctypes.string_at(ace_pointer, header.AceSize)
        sid_pointer: Any = None
        if header.AceType in {_ACCESS_ALLOWED_ACE_TYPE, _ACCESS_DENIED_ACE_TYPE}:
            sid_pointer = ctypes.c_void_p(ace_pointer.value + 8)
        result.append((header.AceType, raw, sid_pointer, header.AceFlags))
    return result


def _windows_acl_snapshot(path: Path) -> WindowsAclSnapshot:
    assert_safe_regular_target(path)
    descriptor, dacl, control = _get_security_info(path)
    try:
        entries: list[WindowsAclEntry] = []
        for ace_type, raw, sid_pointer, flags in _iter_aces(dacl):
            entries.append(
                WindowsAclEntry(
                    sid=_sid_to_string(sid_pointer) if sid_pointer is not None else "",
                    access_mask=_access_mask(raw),
                    ace_type=ace_type,
                    inherited=bool(flags & _INHERITED_ACE),
                )
            )
        return WindowsAclSnapshot(
            protected=bool(control & _SE_DACL_PROTECTED),
            entries=tuple(entries),
        )
    finally:
        _kernel32.LocalFree(descriptor)


def _access_mask(raw_ace: bytes) -> int:
    if len(raw_ace) < 8:
        return 0
    return int.from_bytes(raw_ace[4:8], "little")


def _set_windows_private_acl(path: Path, *, template: Path | None) -> None:
    source = template or path
    source_descriptor, source_dacl, _control = _get_security_info(source)
    try:
        current_sid = _current_user_sid_string()
        explicit_aces: list[bytes] = []
        for ace_type, raw, sid_pointer, flags in _iter_aces(source_dacl):
            if flags & _INHERITED_ACE:
                continue
            # Replace a basic allow ACE for the current user with one complete
            # full-control ACE.  Everything else stays untouched.
            if ace_type == _ACCESS_ALLOWED_ACE_TYPE and sid_pointer is not None:
                if _sid_to_string(sid_pointer) == current_sid:
                    continue
            explicit_aces.append(raw)

        sid_bytes = _current_user_sid_bytes()
        sid_buffer = ctypes.create_string_buffer(sid_bytes)
        owner_ace_size = (
            ctypes.sizeof(_ACCESS_ALLOWED_ACE) - ctypes.sizeof(wintypes.DWORD)
            + len(sid_bytes)
        )
        total_size = ctypes.sizeof(_ACL) + sum(len(raw) for raw in explicit_aces) + owner_ace_size
        if total_size > 0xFFFF:
            raise OSError(errno.EOVERFLOW, "Windows ACL is too large")
        acl_buffer = ctypes.create_string_buffer(total_size)
        if not _advapi32.InitializeAcl(acl_buffer, total_size, _ACL_REVISION):
            raise _windows_error()
        for raw in explicit_aces:
            raw_buffer = ctypes.create_string_buffer(raw)
            if not _advapi32.AddAce(
                acl_buffer,
                _ACL_REVISION,
                _MAXDWORD,
                raw_buffer,
                len(raw),
            ):
                raise _windows_error()
        if not _advapi32.AddAccessAllowedAceEx(
            acl_buffer,
            _ACL_REVISION,
            0,
            _FILE_ALL_ACCESS,
            sid_buffer,
        ):
            raise _windows_error()

        result = _advapi32.SetNamedSecurityInfoW(
            os.fspath(path),
            _SE_FILE_OBJECT,
            _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            ctypes.cast(acl_buffer, ctypes.c_void_p),
            None,
        )
        if result != _ERROR_SUCCESS:
            raise _windows_error(result)
    finally:
        _kernel32.LocalFree(source_descriptor)

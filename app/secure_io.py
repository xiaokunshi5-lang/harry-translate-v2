"""Cross-platform private-file primitives used by config and transcript storage.

POSIX files use mode ``0600``.  Windows has no equivalent meaning for
``chmod(0600)``; it uses a protected DACL containing the current user, plus an
explicit LocalSystem allow ACE only when the existing target already had one.
Inherited and broad-principal grants are removed.  The DACL is applied to the
temporary file *before* secret or transcript content is written.  The owner SID
is measured and must be the current user, Administrators, or (when compatibility
is allowed) LocalSystem; other owners fail closed.
"""

from __future__ import annotations

import ctypes
import errno
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_FILE_ALL_ACCESS = 0x001F01FF
_LOCAL_SYSTEM_SID = "S-1-5-18"
_ADMINISTRATORS_SID = "S-1-5-32-544"
_WINDOWS_REPLACE_RETRY_DELAYS = (0.01, 0.02, 0.04, 0.08, 0.16)


@dataclass(frozen=True, slots=True)
class WindowsAclEntry:
    """One basic ACE in a Windows DACL."""

    sid: str
    access_mask: int
    ace_type: int
    inherited: bool


@dataclass(frozen=True, slots=True)
class WindowsAclSnapshot:
    """Read-only view of a Windows owner and DACL for verification and tests."""

    protected: bool
    entries: tuple[WindowsAclEntry, ...]
    owner_sid: str = ""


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


def assert_safe_parent_path(path: Path) -> None:
    """Reject Windows parent directories reached through a reparse point.

    POSIX callers use a resolved project root and retain normal POSIX semantics;
    this check is intentionally Windows-only.  Target symlinks are rejected by
    :func:`assert_safe_regular_target` on every platform.
    """

    if os.name != "nt":
        return
    current = Path(os.path.abspath(path)).parent
    while True:
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            pass
        else:
            attributes = getattr(info, "st_file_attributes", 0)
            if attributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    errno.ELOOP,
                    "refusing to write through a reparse-point parent",
                    os.fspath(current),
                )
        parent = current.parent
        if parent == current:
            return
        current = parent


def secure_file(
    path: Path | str,
    mode: int = 0o600,
    *,
    acl_template: Path | str | None = None,
) -> None:
    """Apply private-file permissions to *path*.

    On POSIX this is exactly ``chmod(mode)``.  On Windows it writes a protected
    DACL with the current user and, only when present on the template, an
    explicit LocalSystem allow ACE.
    """

    target = Path(path)
    assert_safe_regular_target(target)
    assert_safe_parent_path(target)
    if os.name != "nt":
        os.chmod(target, mode)
        return

    template = Path(acl_template) if acl_template is not None else None
    if template is not None:
        assert_safe_regular_target(template)
        assert_safe_parent_path(template)
    _set_windows_private_acl(target, template=template)


def atomic_write_text(path: Path | str, content: str, mode: int = 0o600) -> None:
    """Write text with a same-directory temporary file and atomic replace.

    The temporary file starts with inherited directory access.  It is secured
    before any content is written.  An existing target is secured first as well,
    which protects old content reachable through a hard link and strips broad
    explicit or inherited grants before the new DACL is composed.
    """

    target = Path(path)
    # Check before creating directories so a reparse-point ancestor cannot
    # redirect the mkdir itself; check again after for the same TOCTOU reason.
    assert_safe_parent_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    assert_safe_parent_path(target)
    assert_safe_regular_target(target)

    template: Path | None = None
    try:
        os.lstat(target)
    except FileNotFoundError:
        pass
    else:
        # Secure the existing inode before replacing it.  If it has hard links,
        # the old content is still reachable through those links and must not
        # retain an inherited/broad ACL.
        secure_file(target, mode)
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

        _replace_private_file(temp_path, target)
        temp_name = ""
        _fsync_directory(target.parent)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


def _replace_private_file(temp_path: Path, target: Path) -> None:
    if os.name == "nt":
        for delay in _WINDOWS_REPLACE_RETRY_DELAYS:
            assert_safe_parent_path(target)
            assert_safe_regular_target(target)
            try:
                os.replace(temp_path, target)
                return
            except OSError as error:
                # An existing reader without delete sharing can make a rename
                # report either access denied (5) or a sharing violation (32).
                if getattr(error, "winerror", None) not in {5, 32}:
                    raise
            time.sleep(delay)
    assert_safe_parent_path(target)
    assert_safe_regular_target(target)
    os.replace(temp_path, target)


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
    """Return an owner-SID and basic-ACE view of *path* for tests and diagnostics."""

    if os.name != "nt":
        raise OSError(errno.ENOTSUP, "Windows ACLs are only available on Windows")
    return _windows_acl_snapshot(Path(path))


def _owner_allowed(owner_sid: str, current_sid: str, *, allow_local_system: bool) -> bool:
    """Accept normal user, elevated administrator, and optional LocalSystem owners."""

    if not owner_sid:
        return False
    if owner_sid == current_sid or owner_sid == _ADMINISTRATORS_SID:
        return True
    return allow_local_system and owner_sid == _LOCAL_SYSTEM_SID


def windows_private_acl(path: Path | str, *, allow_local_system: bool = True) -> bool:
    """True when the owner and protected DACL match the private-data contract.

    The owner must be the current user, Administrators, or LocalSystem when
    ``allow_local_system`` is true.  The current user must have full control.
    No inherited or broad-principal ACEs are allowed.  LocalSystem is accepted
    as an ACE only when ``allow_local_system`` is true and the ACE is explicit.
    """

    if os.name != "nt":
        return False
    snapshot = windows_acl_snapshot(path)
    if not snapshot.protected or not snapshot.entries:
        return False
    sid = _current_user_sid_string()
    if not _owner_allowed(snapshot.owner_sid, sid, allow_local_system=allow_local_system):
        return False
    seen_current = False
    for entry in snapshot.entries:
        if entry.inherited:
            return False
        if entry.ace_type != _ACCESS_ALLOWED_ACE_TYPE:
            return False
        full_control = (entry.access_mask & _FILE_ALL_ACCESS) == _FILE_ALL_ACCESS
        if entry.sid == sid:
            if not full_control:
                return False
            seen_current = True
        elif allow_local_system and entry.sid == _LOCAL_SYSTEM_SID:
            if not full_control:
                return False
        else:
            return False
    return seen_current


def windows_owner_only_acl(path: Path | str) -> bool:
    """True when the owner is trusted and the DACL grants only the current user.

    Administrators owners are accepted for elevated installs.  LocalSystem
    owners and ACEs are rejected by this stricter compatibility boundary.
    """

    if os.name != "nt":
        return False
    return windows_private_acl(path, allow_local_system=False)


# ---------------------------------------------------------------------------
# Windows security-descriptor implementation (stdlib ctypes only).
# ---------------------------------------------------------------------------

_ACCESS_ALLOWED_ACE_TYPE = 0
_ACCESS_DENIED_ACE_TYPE = 1
_OWNER_SECURITY_INFORMATION = 0x00000001
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_INHERITED_ACE = 0x10
_SE_FILE_OBJECT = 1
_SE_DACL_PROTECTED = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_SUCCESS = 0


if os.name == "nt":  # pragma: no branch - platform import is inherently conditional
    from ctypes import wintypes

    class _ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", wintypes.BYTE),
            ("AceFlags", wintypes.BYTE),
            ("AceSize", wintypes.WORD),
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
    _advapi32.GetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.BOOL),
    ]
    _advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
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
    _advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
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


def _get_security_info(path: Path) -> tuple[Any, Any, Any, str]:
    """Return (security_descriptor, dacl, control_bits, owner_sid). Caller frees SD."""

    descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    group = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    sacl = ctypes.c_void_p()
    result = _advapi32.GetNamedSecurityInfoW(
        os.fspath(path),
        _SE_FILE_OBJECT,
        _OWNER_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION,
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
    try:
        owner_sid = _sid_to_string(owner) if owner.value else ""
    except Exception:
        _kernel32.LocalFree(descriptor)
        raise
    return descriptor, dacl, control.value, owner_sid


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
    assert_safe_parent_path(path)
    descriptor, dacl, control, owner_sid = _get_security_info(path)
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
            owner_sid=owner_sid,
        )
    finally:
        _kernel32.LocalFree(descriptor)


def _access_mask(raw_ace: bytes) -> int:
    if len(raw_ace) < 8:
        return 0
    return int.from_bytes(raw_ace[4:8], "little")


def _has_explicit_local_system(dacl: Any) -> bool:
    for ace_type, _raw, sid_pointer, flags in _iter_aces(dacl):
        if flags & _INHERITED_ACE:
            continue
        if ace_type != _ACCESS_ALLOWED_ACE_TYPE or sid_pointer is None:
            continue
        if _sid_to_string(sid_pointer) == _LOCAL_SYSTEM_SID:
            return True
    return False


def _set_windows_private_acl(path: Path, *, template: Path | None) -> None:
    source = template or path
    source_descriptor, source_dacl, _control, source_owner_sid = _get_security_info(source)
    try:
        current_sid = _current_user_sid_string()
        if not _owner_allowed(source_owner_sid, current_sid, allow_local_system=True):
            raise OSError(
                errno.EPERM,
                "refusing to secure a file with an untrusted owner SID",
                source_owner_sid,
            )
        sddl = f"D:P(A;;FA;;;{current_sid})"
        if current_sid != _LOCAL_SYSTEM_SID and _has_explicit_local_system(source_dacl):
            sddl += f"(A;;FA;;;{_LOCAL_SYSTEM_SID})"

        descriptor = ctypes.c_void_p()
        descriptor_size = wintypes.DWORD(0)
        if not _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl,
            1,  # SDDL_REVISION_1
            ctypes.byref(descriptor),
            ctypes.byref(descriptor_size),
        ):
            raise _windows_error()
        try:
            present = wintypes.BOOL(False)
            defaulted = wintypes.BOOL(False)
            dacl = ctypes.c_void_p()
            if not _advapi32.GetSecurityDescriptorDacl(
                descriptor,
                ctypes.byref(present),
                ctypes.byref(dacl),
                ctypes.byref(defaulted),
            ):
                raise _windows_error()
            if not present.value or not dacl.value:
                raise OSError(errno.EINVAL, "constructed DACL is missing")
            result = _advapi32.SetNamedSecurityInfoW(
                os.fspath(path),
                _SE_FILE_OBJECT,
                _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                dacl,
                None,
            )
            if result != _ERROR_SUCCESS:
                raise _windows_error(result)
        finally:
            _kernel32.LocalFree(descriptor)
    finally:
        _kernel32.LocalFree(source_descriptor)

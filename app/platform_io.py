"""Cross-platform file locking, retry-safe atomic writes, BOM reads, and PID checks."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

LOCK_RETRY_DELAYS: tuple[float, ...] = (0.02, 0.04, 0.08, 0.16, 0.32)
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5


def _configure_windows_process_api(kernel32: Any) -> None:
    """Declare Win32 signatures so 64-bit process handles are not truncated."""

    from ctypes import wintypes

    kernel32.OpenProcess.argtypes = [
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD


def acquire_file_lock(fd: int) -> None:
    """Acquire an exclusive lock using lazy OS-specific imports."""

    if sys.platform == "win32":
        import msvcrt

        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX)


def release_file_lock(fd: int) -> None:
    """Release an exclusive file lock using lazy OS-specific imports."""

    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def chmod_if_posix(path: Path | str, mode: int) -> None:
    """Apply POSIX file permissions only on non-Windows platforms."""

    if sys.platform != "win32":
        os.chmod(path, mode)


def fsync_dir_if_posix(directory: Path) -> None:
    """Flush directory metadata on POSIX; Windows does not support O_RDONLY dir fds."""

    if sys.platform == "win32":
        return
    try:
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass


@contextmanager
def locked_file(lock_path: Path, mode: int = 0o600) -> Iterator[None]:
    """Serialize access across processes using a dedicated 1-byte lock file."""

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, mode)
    try:
        try:
            chmod_if_posix(lock_path, mode)
        except OSError:
            pass
        acquire_file_lock(lock_fd)
        try:
            yield
        finally:
            release_file_lock(lock_fd)
    finally:
        try:
            os.close(lock_fd)
        except OSError:
            pass


def replace_with_retry(
    src: Path | str,
    dst: Path | str,
    *,
    retry_delays: tuple[float, ...] = LOCK_RETRY_DELAYS,
    replace_fn: Callable[[Path | str, Path | str], None] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> None:
    """Retry atomic replace on transient Windows AV/indexer sharing violations."""

    op = replace_fn or os.replace
    sleeper = sleep_fn or time.sleep
    total_attempts = 1 + len(retry_delays)
    last_error: BaseException | None = None
    for attempt in range(total_attempts):
        try:
            op(src, dst)
            return
        except (PermissionError, OSError) as error:
            last_error = error
            if attempt < len(retry_delays):
                sleeper(retry_delays[attempt])
    assert last_error is not None
    raise last_error


def unlink_with_retry(
    path: Path,
    *,
    retry_delays: tuple[float, ...] = LOCK_RETRY_DELAYS,
    sleep_fn: Callable[[float], None] | None = None,
) -> None:
    """Delete a file, retrying transient Windows sharing/permission locks."""

    sleeper = sleep_fn or time.sleep
    total_attempts = 1 + len(retry_delays)
    last_error: BaseException | None = None
    for attempt in range(total_attempts):
        try:
            path.unlink(missing_ok=True)
            return
        except (PermissionError, OSError) as error:
            last_error = error
            if attempt < len(retry_delays):
                sleeper(retry_delays[attempt])
    assert last_error is not None
    raise last_error


def atomic_write_text(
    path: Path,
    content: str,
    *,
    mode: int = 0o600,
    prefix: str | None = None,
    suffix: str = ".tmp",
    fsync_dir: bool = False,
    retry_delays: tuple[float, ...] = LOCK_RETRY_DELAYS,
) -> None:
    """Atomically write UTF-8 text (LF) with Windows-safe retry and cleanup."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=prefix if prefix is not None else f".{path.name}.",
            suffix=suffix,
            delete=False,
        ) as handle:
            temp_name = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        chmod_if_posix(temp_name, mode)
        replace_with_retry(temp_name, path, retry_delays=retry_delays)
        temp_name = ""
        chmod_if_posix(path, mode)
        if fsync_dir:
            fsync_dir_if_posix(path.parent)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


def read_text_utf8(path: Path) -> str:
    """Read UTF-8 text while stripping an optional UTF-8 BOM from Windows editors."""

    return path.read_text(encoding="utf-8-sig")


def is_pid_alive(pid: int | None) -> bool:
    """Return whether a process ID is currently alive on POSIX or Windows."""

    if pid is None or pid <= 0:
        return False
    if sys.platform == "win32":
        from ctypes import wintypes

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        kernel32 = windll.kernel32
        _configure_windows_process_api(kernel32)
        handle = kernel32.OpenProcess(
            wintypes.DWORD(_PROCESS_QUERY_LIMITED_INFORMATION),
            wintypes.BOOL(False),
            wintypes.DWORD(int(pid)),
        )
        if not handle:
            get_last_err = getattr(ctypes, "get_last_error", None)
            last_error = (
                get_last_err() if callable(get_last_err) else kernel32.GetLastError()
            )
            return last_error == _ERROR_ACCESS_DENIED
        try:
            exit_code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True

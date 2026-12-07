"""Windows-only opt-in process-scoped temp cleanup for authorized CWA workers.

This helper does not authorize a command or a model request. It is not wired to
any existing send path. A separate watchdog attempts cleanup after a supervisor
crash; on watchdog failure or uncertain process state, files are retained.
"""

from __future__ import annotations

import ctypes
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from codexia_manual_agent.execution.windows_job import WindowsJobObject


@dataclass(frozen=True, slots=True)
class OwnedAttemptResult:
    exit_code: int
    timed_out: bool
    job_terminated: bool
    temp_removed: bool


class _Watchdog:
    """Transfer duplicated kernel handles to a separate, non-job process."""

    def __init__(self, job: WindowsJobObject, root: Path, target: Path) -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel = kernel
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CreateEventW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel.CreateEventW.restype = wintypes.HANDLE
        kernel.DuplicateHandle.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel.DuplicateHandle.restype = wintypes.BOOL
        kernel.SetEvent.argtypes = [wintypes.HANDLE]
        kernel.SetEvent.restype = wintypes.BOOL
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        self.done = None
        self.process = None
        parent = ready = None
        duplicates = []
        try:
            parent = kernel.OpenProcess(0x00100000, False, os.getpid())
            self.done = kernel.CreateEventW(None, True, False, None)
            ready = kernel.CreateEventW(None, True, False, None)
            if not parent or not self.done or not ready:
                raise ctypes.WinError(ctypes.get_last_error())
            current = kernel.GetCurrentProcess()
            for original in (parent, job._handle, self.done, ready):
                duplicate = wintypes.HANDLE()
                if not kernel.DuplicateHandle(
                    current, original, current, ctypes.byref(duplicate), 0, True, 2
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                duplicates.append(duplicate.value)
            startup = subprocess.STARTUPINFO()
            startup.lpAttributeList = {"handle_list": duplicates}
            # Preserve dynamically configured import paths without writing configuration.
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join(str(p) for p in sys.path if p)
            self.process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "codexia_manual_agent.execution.cwa_temp_watchdog",
                    *(str(handle) for handle in duplicates),
                    str(root),
                    str(target),
                ],
                env=env,
                startupinfo=startup,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if (
                kernel.WaitForSingleObject(ready, 10000) != 0
                or self.process.poll() is not None
            ):
                raise RuntimeError("temp watchdog failed to start")
        except BaseException:
            if self.process is not None:
                self.process.terminate()
                self.process.wait(timeout=10)
            if self.done:
                kernel.CloseHandle(self.done)
                self.done = None
            raise
        finally:
            for handle in (parent, ready, *duplicates):
                if handle:
                    kernel.CloseHandle(handle)

    def close(self) -> None:
        if self.done:
            self.kernel.SetEvent(self.done)
            self.kernel.CloseHandle(self.done)
            self.done = None
        if self.process is not None:
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=10)


def _remove_owned_tree(root: Path, target: Path) -> None:
    """Remove one generated direct child after its process tree has stopped."""
    root = root.resolve(strict=True)
    if target.is_symlink():
        raise ValueError("attempt directory is a link")
    resolved = target.resolve(strict=True)
    if resolved.parent != root or not resolved.name.startswith("codexia-cwa-attempt-"):
        raise ValueError("attempt directory escaped its designated root")
    if not (resolved / ".codexia-owned-attempt").is_file():
        raise ValueError("attempt marker missing")
    # Refuse links/junctions; do not traverse or clean arbitrary external paths.
    for current, dirs, files in os.walk(resolved, followlinks=False):
        for name in (*dirs, *files):
            entry = Path(current) / name
            metadata = entry.lstat()
            if stat.S_ISLNK(metadata.st_mode) or (
                getattr(metadata, "st_file_attributes", 0) & 0x400
            ):
                raise ValueError("attempt contains a link or reparse point")
            if not entry.resolve(strict=True).is_relative_to(resolved):
                raise ValueError("attempt entry escaped its directory")
    shutil.rmtree(resolved)


def run_owned_attempt(
    argv: Sequence[str],
    *,
    cwd: str | Path,
    temp_root: str | Path,
    timeout: float,
    inherit_stdio: bool = False,
) -> OwnedAttemptResult:
    """Run one already-authorized worker and clean only after its tree exits.

    Worker stdio is discarded by default. Explicit inherited stdio preserves the
    command's normal interaction and output; the caller owns its confidentiality.
    A timeout terminates the owned job, but never authorizes a retry. Requires a
    private temp root and an upstream authorization for the exact command.
    """
    if os.name != "nt":
        raise OSError("owned CWA attempt currently requires Windows Job Objects")
    if (
        isinstance(argv, (str, bytes))
        or not argv
        or any(not isinstance(x, str) or not x for x in argv)
    ):
        raise ValueError("argv must contain nonempty strings")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("timeout must be positive")
    if type(inherit_stdio) is not bool:
        raise ValueError("inherit_stdio must be a bool")
    root = Path(temp_root).expanduser().resolve(strict=True)
    workdir = Path(cwd).expanduser().resolve(strict=True)
    if not root.is_dir() or not workdir.is_dir():
        raise ValueError("temp root and cwd must be directories")
    with WindowsJobObject() as job:
        target = Path(tempfile.mkdtemp(prefix="codexia-cwa-attempt-", dir=root))
        (target / ".codexia-owned-attempt").write_text("v1\n", encoding="ascii")
        env = dict(os.environ)
        # Child-only settings; the parent and system temp configuration stay intact.
        env["TEMP"] = str(target)
        env["TMP"] = str(target)
        env["TMPDIR"] = str(target)
        env["CODEXIA_OWNED_ATTEMPT_TEMP"] = str(target)
        process = None
        assigned = False
        watchdog = None
        timed_out = False
        job_terminated = False
        try:
            flags = getattr(subprocess, "CREATE_SUSPENDED", 0x00000004)
            if not inherit_stdio:
                flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            process = subprocess.Popen(
                list(argv),
                cwd=workdir,
                env=env,
                stdin=None if inherit_stdio else subprocess.DEVNULL,
                stdout=None if inherit_stdio else subprocess.DEVNULL,
                stderr=None if inherit_stdio else subprocess.DEVNULL,
                shell=False,
                creationflags=flags,
            )
            job.assign(int(process._handle))
            assigned = True
            # The worker stays suspended until the watchdog holds both handles.
            watchdog = _Watchdog(job, root, target)
            job.resume(process.pid)
            try:
                exit_code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                job.terminate()
                job_terminated = True
                exit_code = process.wait(timeout=10)
            if job.active_processes() > 0:
                job.terminate()
                job_terminated = True
                deadline = time.monotonic() + 10
                while job.active_processes() > 0 and time.monotonic() < deadline:
                    time.sleep(0.05)
            if job.active_processes() != 0:
                raise RuntimeError(
                    "owned process tree did not terminate; temp retained"
                )
            _remove_owned_tree(root, target)
            return OwnedAttemptResult(exit_code, timed_out, job_terminated, True)
        except BaseException:
            if process is not None and process.poll() is None:
                if assigned:
                    job.terminate()
                else:
                    process.kill()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
            # Failure and uncertain tree state intentionally retain the directory.
            raise
        finally:
            if watchdog is not None:
                watchdog.close()

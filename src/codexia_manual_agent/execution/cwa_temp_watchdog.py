"""Private Windows watchdog for one already-contained temporary directory.

This process receives live kernel handles, not PIDs or an on-disk cleanup list.
It never launches work or authorizes a retry.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

from codexia_manual_agent.execution.cwa_owned_temp import _remove_owned_tree
from codexia_manual_agent.execution.windows_job import WindowsJobObject


def watch(
    parent: int, job_handle: int, done: int, ready: int, root: str, target: str
) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.SetEvent.restype = wintypes.BOOL
    kernel.WaitForMultipleObjects.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    kernel.WaitForMultipleObjects.restype = wintypes.DWORD
    # Adopt the inherited job handle; this is not a new or reopened job.
    job = object.__new__(WindowsJobObject)
    job._kernel32 = kernel
    job._configure_signatures()
    job._handle = job_handle
    try:
        handles = (wintypes.HANDLE * 2)(parent, done)
        if not kernel.SetEvent(ready):
            raise ctypes.WinError(ctypes.get_last_error())
        result = kernel.WaitForMultipleObjects(2, handles, False, 0xFFFFFFFF)
        if result == 1:  # Normal supervisor completion.
            return
        if result != 0:  # Fail closed: leave files untouched.
            raise OSError("watchdog wait failed")
        job.terminate()
        deadline = time.monotonic() + 10
        while job.active_processes() and time.monotonic() < deadline:
            time.sleep(0.05)
        if job.active_processes():
            raise RuntimeError("job did not stop; temp retained")
        _remove_owned_tree(Path(root), Path(target))
    finally:
        job.close()
        for handle in (parent, done, ready):
            kernel.CloseHandle(handle)


if __name__ == "__main__":
    if os.name != "nt" or len(sys.argv) != 7:
        raise SystemExit(2)
    watch(*(int(value) for value in sys.argv[1:5]), *sys.argv[5:])

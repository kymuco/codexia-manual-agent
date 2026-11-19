"""Windows-only opt-in process-scoped temp cleanup for authorized CWA workers.

This helper does not authorize a command or a model request. It is not wired to
any existing send path. If the supervisor itself dies, the attempt directory is
retained; no later process may infer that cleanup is safe from a PID alone.
"""

from __future__ import annotations

import math
import os
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from codexia_manual_agent.execution.windows_job import WindowsJobObject


@dataclass(frozen=True, slots=True)
class OwnedAttemptResult:
    exit_code: int
    timed_out: bool
    job_terminated: bool
    temp_removed: bool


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
    argv: Sequence[str], *, cwd: str | Path, temp_root: str | Path, timeout: float
) -> OwnedAttemptResult:
    """Run one already-authorized worker and clean only after its tree exits.

    Worker stdout/stderr are discarded so credentials and prompts are not logged.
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
        process = None
        assigned = False
        timed_out = False
        job_terminated = False
        try:
            flags = getattr(subprocess, "CREATE_SUSPENDED", 0x00000004) | getattr(
                subprocess, "CREATE_NO_WINDOW", 0x08000000
            )
            process = subprocess.Popen(
                list(argv),
                cwd=workdir,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                creationflags=flags,
            )
            job.assign(int(process._handle))
            assigned = True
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

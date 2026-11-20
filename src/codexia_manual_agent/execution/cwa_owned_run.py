"""Explicit Windows launcher for one already-authorized DW6/CWA command.

The launcher grants no authority, never retries, and preserves command stdio.
Use a private, existing temporary root; the child receives its own subdirectory.
"""

from __future__ import annotations

import argparse
import sys

from codexia_manual_agent.execution.cwa_owned_temp import run_owned_attempt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp-root", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--timeout", required=True, type=float)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("an already-authorized command is required after --")
    try:
        result = run_owned_attempt(
            command,
            cwd=args.cwd,
            temp_root=args.temp_root,
            timeout=args.timeout,
            inherit_stdio=True,
        )
    except (OSError, ValueError, RuntimeError):
        print(
            "Owned launch failed; inspect existing admission before any retry.",
            file=sys.stderr,
        )
        return 125
    if result.timed_out:
        print(
            "Owned launch timed out; inspect existing admission before any retry.",
            file=sys.stderr,
        )
        return 124
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only Gen2 CWA observer. It never sends or admits a model result."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from codexia_manual_agent.providers.cwa_durable_cognition import (
    DispatchJournal,
    observe_cwa_handoff,
)
from codexia_manual_agent.role_core import (
    project_cognition_handoff,
    project_cognition_handoffs,
    project_role_run,
)
from codexia_manual_agent.work_core import SqliteWorkStore


class _ReadOnlyWorkStore(SqliteWorkStore):
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve(strict=True)

    def _connect(self):
        connection = sqlite3.connect(
            self.path.as_uri() + "?mode=ro", uri=True, timeout=10
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection


def inspect_handoff(*, work_store, journal, work_id, request_id=None, runtime=None):
    """Report bounded local/readback state, with no result content or authority."""
    store = _ReadOnlyWorkStore(work_store)
    events = store.events(work_id)
    if request_id is None:
        handoffs = project_cognition_handoffs(events)
        if len(handoffs) != 1:
            raise ValueError(
                "an exact request ID is required when handoffs are ambiguous"
            )
        handoff = handoffs[0]
    else:
        handoff = project_cognition_handoff(events, request_id)
    role = project_role_run(events, handoff.role_run_id)
    readonly_journal = DispatchJournal.open_existing_read_only(journal)
    identity = readonly_journal.lookup(handoff.handoff_id)
    report = {
        "role_state": role.state.value,
        "journal_state": "missing" if identity is None else identity.stage,
        "chat_id_saved": bool(identity and identity.conversation_id),
        "user_message_id_saved": bool(identity and identity.user_message_id),
        "response_observation_saved": False,
        "transport_failure_recorded": False,
        "transport_failure": None,
        "observation": "not_requested",
        "work_modified": False,
        "model_post": False,
        "automatic_replay": False,
        "result_admission": False,
    }
    if identity is not None and (
        identity.handoff_digest != handoff.handoff_digest
        or identity.request_id != handoff.request_id
        or identity.work_id != handoff.work_id
    ):
        raise ValueError("journal binding does not match Work handoff")
    if identity is not None:
        report["response_observation_saved"] = (
            readonly_journal.lookup_response_observation(handoff.handoff_id) is not None
        )
        report["transport_failure"] = readonly_journal.lookup_failure(
            handoff.handoff_id
        )
        report["transport_failure_recorded"] = report["transport_failure"] is not None
    if runtime is not None:
        observed = observe_cwa_handoff(runtime, readonly_journal, handoff)
        report["observation"] = (
            "completed_match" if observed is not None else "unconfirmed"
        )
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-store", required=True)
    parser.add_argument("--journal", required=True)
    parser.add_argument("--work-id", required=True)
    parser.add_argument(
        "--request-id", help="Required if the Work has multiple handoffs"
    )
    parser.add_argument("--readback", action="store_true")
    parser.add_argument("--auth-file")
    args = parser.parse_args(argv)
    try:
        runtime = None
        if args.readback:
            if not args.auth_file:
                raise ValueError("--auth-file is required for readback")
            from chatgpt_web_adapter import BrowserlessHTTPClient

            runtime = BrowserlessHTTPClient(auth_file=args.auth_file, timeout=15)
        report = inspect_handoff(
            work_store=args.work_store,
            journal=args.journal,
            work_id=args.work_id,
            request_id=args.request_id,
            runtime=runtime,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as error:  # noqa: BLE001 - avoid exposing transport data
        allowed = {
            "AuthError",
            "RequestError",
            "ValueError",
            "TypeError",
            "PermissionError",
        }
        name = type(error).__name__
        print(
            json.dumps(
                {
                    "status": "inspection_failed",
                    "error_type": name if name in allowed else "other",
                    "automatic_replay": False,
                    "result_admission": False,
                }
            )
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())

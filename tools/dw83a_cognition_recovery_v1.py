"""Reconcile a finished Gen2 Supervisor attempt, without any send path.

One trusted owner must quiesce the original sender/observer before recovery.
A partial, missing or ambiguous journal is not a verified response.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codexia_manual_agent.role_core import (
    CognitionPortRequest, CognitionRequest, CognitionTransportBridge,
    RoleRunSnapshot, RoleRunState, project_cognition_handoff, project_role_run,
)
from codexia_manual_agent.standalone_host.persistent_cognition import (
    SingleTurnCognitionAuthority, VerifiedTurn,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_supervised_send_v1 as supervised

MAX_JOURNAL_BYTES = 32 * 1024 * 1024


def _require(ok, reason):
    if not ok:
        raise RuntimeError('COGNITION_RECOVERY_BLOCKED:' + reason)


def _read_journal(path: Path) -> bytes:
    _require(path.is_file() and not path.is_symlink()
             and path.resolve(strict=True) == path, 'JOURNAL_MISSING_OR_REDIRECTED')
    with path.open('rb') as handle:
        raw = handle.read(MAX_JOURNAL_BYTES + 1)
    _require(0 < len(raw) <= MAX_JOURNAL_BYTES and raw.endswith(b'\n'),
             'JOURNAL_INCOMPLETE_OR_TOO_LARGE')
    return raw


def _turn_from_journal(raw, *, grant, pending, client):
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    _require(all(isinstance(e, dict) for e in events), 'INVALID_JOURNAL_EVENT')

    def one(kind):
        found = [(i, e) for i, e in enumerate(events) if e.get('event') == kind]
        _require(len(found) == 1, 'EXPECTED_ONE_' + kind.upper())
        return found[0]

    bi, baseline = one('baseline')
    fi, fence = one('dw6_external_fence_committed')
    si, _ = one('sender_spawned')
    ii, _ = one('dispatch_identity')
    ei, summary = one('summary')
    _require(bi < fi < si < ii < ei == len(events) - 1,
             'JOURNAL_ORDER_INVALID')
    _require(not any(e.get('event') == 'read_only_resumed' for e in events),
             'WATCH_SESSION_NOT_SUPPORTED')
    _require(all(baseline.get(k) == v for k, v in {
        'conversation_id': grant.conversation_id,
        'baseline_assistant_id': grant.parent_message_id,
        'prompt_sha256': grant.prompt_sha256,
        'model': grant.model, 'effort': grant.reasoning_effort,
    }.items()) and baseline.get('dispatch_identity_required') is True
        and baseline.get('dispatch_ack_required') is True, 'BASELINE_BINDING_CHANGED')
    _require(all(fence.get(k) == v for k, v in {
        'role': 'gen2_cognition', 'work_id': grant.work_id,
        'request_id': grant.request_id, 'request_digest': grant.request_digest,
        'grant_digest': grant.digest, 'handoff_digest': pending.handoff.handoff_digest,
        'baseline_assistant_id': grant.parent_message_id,
        'chat_id': grant.conversation_id, 'prompt_sha256': grant.prompt_sha256,
    }.items()) and type(fence.get('model_sends')) is int
        and fence['model_sends'] == 0, 'FENCE_BINDING_CHANGED')
    proof = summary.get('verification')
    _require(summary.get('result') == 'VERIFIED' and isinstance(proof, dict)
             and proof.get('state') == 'verified' and proof.get('finish_reason') == 'stop',
             'FINAL_VERIFICATION_MISSING')
    user_id = supervised._require_request_identity(events, proof)
    assistant_id = proof.get('assistant_id')
    digest = proof.get('response_digest')
    _require(isinstance(assistant_id, str) and assistant_id.strip() == assistant_id
             and bool(assistant_id) and summary.get('assistant_id') == assistant_id
             and len({grant.parent_message_id, user_id, assistant_id}) == 3
             and isinstance(digest, str) and len(digest) == 64
             and all(c in '0123456789abcdef' for c in digest), 'RESPONSE_IDENTITY_INVALID')
    response = supervised._read_verified_lineage(
        client, chat_id=grant.conversation_id, baseline=grant.parent_message_id,
        expected_prompt_sha=grant.prompt_sha256, expected_assistant_id=assistant_id,
        expected_response_sha=digest, expected_user_id=user_id,
    )
    turn = VerifiedTurn(grant.conversation_id, grant.parent_message_id, user_id,
                        assistant_id, grant.prompt_sha256, digest, response.text, 'stop')
    turn.validate(grant)
    return turn


def reconcile(*, store: SqliteWorkStore, request: CognitionRequest,
              authority: SingleTurnCognitionAuthority, client: Any) -> RoleRunSnapshot:
    """Read existing receipt or verified journal; admit only an observed outcome.

    No preflight, new reservation, Supervisor load, sender, retry or grant renewal.
    The supplied exact materialized request must be retained by the trusted host.
    """
    _require(authority.path == authority.ledger_path(store, request.request_id),
             'STORE_BINDING_CHANGED')
    events = store.events(request.work_id)
    pending = CognitionPortRequest(project_cognition_handoff(events, request.request_id), request)
    grant = authority.read_reserved_grant(pending)
    role = project_role_run(events, request.role_run_id)
    outcome = authority.read_outcome(pending)
    if role.state is RoleRunState.COMPLETED:
        _require(outcome is not None and role.terminal_event_id == outcome.outcome_id
                 and role.output_text == outcome.output_text, 'CANONICAL_OUTCOME_CONFLICT')
        return role
    _require(role.state is RoleRunState.REQUESTED, 'ROLE_NOT_PENDING')
    snap = store.snapshot(request.work_id)
    _require(snap.state is WorkState.ACTIVE and snap.revision == len(events)
             and snap.last_event_digest == events[-1].event_digest, 'WORK_NOT_CURRENT')
    if outcome is None:
        # Deliberately narrower than generic async outcome admission: do not
        # reconcile into a moved frontier without an already durable receipt.
        _require(events[-1].event_id == pending.handoff.handoff_id,
                 'FRONTIER_MOVED')
        journal = (authority.path.parent / 'dw6_supervised_journals' / 'gen2_cognition'
                   / (supervised._sha(grant.conversation_id + '|' + grant.parent_message_id) + '.jsonl'))
        raw = _read_journal(journal)
        turn = _turn_from_journal(raw, grant=grant, pending=pending, client=client)
        _require(_read_journal(journal) == raw, 'JOURNAL_CHANGED_DURING_READBACK')
        _require(store.snapshot(request.work_id) == snap, 'FRONTIER_MOVED_DURING_READBACK')
        outcome = authority.record_verified(pending, turn)
    # Receipt is persisted before WorkStore admission. If this call fails, the
    # next recovery reads the exact same outcome, not a new provider response.
    return CognitionTransportBridge(store).record_outcome(outcome, port_id=pending.handoff.port_id)

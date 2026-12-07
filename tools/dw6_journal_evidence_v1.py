"""Pure journal evidence selection shared by the DW6 and Supervisor copies.

This selects a local observation, never authorizes transport or result admission.
Unscoped legacy multiple summaries deliberately fail closed.
"""
from __future__ import annotations

import re

_SESSION = re.compile(r'[0-9a-f]{32}\Z')
_UNRESOLVED = {'UNRESOLVED_TIMEOUT', 'UNRESOLVED_INSUFFICIENT_HISTORY'}
_SENDER_ONLY = {'baseline', 'dw6_external_fence_committed', 'dispatch_identity',
                'sender_spawned', 'send_return', 'send_error'}


def final_summary(events: list[dict]) -> dict:
    """One summary per ordered send/watch session; latest session must finish.

    A watch may follow a crashed/incomplete or unresolved send. A previous
    explicit BLOCKED result cannot be replaced by a later observation. A
    previous VERIFIED result cannot be replaced with different evidence.
    """
    current = None
    seen = set()
    summary = None
    prior_verified = None
    baselines = 0
    for e in events:
        if not isinstance(e, dict):
            raise ValueError('journal event must be an object')
        kind = e.get('event')
        if kind == 'baseline':
            baselines += 1
            if baselines != 1 or current is not None or summary is not None:
                raise ValueError('journal baseline repeated or out of order')
        if kind == 'read_only_resumed':
            session = e.get('watch_session_id')
            if (not isinstance(session, str) or not _SESSION.fullmatch(session)
                    or session in seen or e.get('model_sends') != 0 or baselines != 1):
                raise ValueError('invalid or legacy unscoped watch session')
            if summary is not None and summary.get('result') not in _UNRESOLVED | {'VERIFIED'}:
                raise ValueError('blocked journal cannot be superseded by observation')
            current = session
            seen.add(session)
            summary = None
        elif kind == 'summary':
            if summary is not None or e.get('watch_session_id') != current:
                raise ValueError('duplicate or out-of-session summary')
            if current is not None and e.get('model_sends') != 0:
                raise ValueError('watch summary is not read-only')
            if baselines != 1:
                raise ValueError('summary before baseline')
            if e.get('result') == 'VERIFIED':
                evidence = (e.get('assistant_id'), e.get('verification'))
                if prior_verified is not None and prior_verified != evidence:
                    raise ValueError('conflicting verified observations')
                prior_verified = evidence
            elif prior_verified is not None:
                raise ValueError('later observation invalidates previous verified evidence')
            summary = e
        elif current is not None and kind in _SENDER_ONLY:
            raise ValueError('sender activity after read-only observation started')
    if summary is None:
        raise ValueError('latest observation has no summary')
    return summary


def bounded_messages(client, chat_id, predecessor):
    """Grow the canonical window only for a missing predecessor; no writes."""
    for limit in (10, 40, 80):
        messages = client.get_messages(chat_id, limit=limit, include_empty=True)
        count = sum(m.message_id == predecessor for m in messages)
        if count > 1:
            raise ValueError('canonical predecessor repeated')
        if count == 1:
            return messages
    raise ValueError('canonical predecessor outside bounded history')

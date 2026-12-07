"""Explicit host composition of DW8 persistent cognition with DW6 Supervisor.

No implicit authorization, CLI, scheduler, registry mutation or transport retry.
Only the trusted host constructs this adapter for one materialized request.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from codexia_manual_agent.role_core import CognitionPortRequest, CognitionRequest, project_cognition_handoff
from codexia_manual_agent.standalone_host.persistent_cognition import (
    SingleTurnCognitionAuthority, SingleTurnGrant, VerifiedTurn, render_prompt,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw6_supervised_send_v1 as supervised


class SupervisorCognitionTransport:
    def __init__(self, *, store: SqliteWorkStore, request: CognitionRequest,
                 authority: SingleTurnCognitionAuthority, client: Any,
                 supervisor_file: str | Path, auth_file: str | Path):
        if authority.path != authority.ledger_path(store, request.request_id):
            raise RuntimeError('Gen2 authority/store binding differs; NO SEND')
        self.store = store
        self.request = request
        self.authority = authority
        self.client = client
        self.supervisor_file = supervisor_file
        self.auth_file = str(auth_file)

    def send_once(self, grant: SingleTurnGrant, prompt: str) -> VerifiedTurn:
        grant.verify_request(self.request)
        if prompt != render_prompt(self.request):
            raise RuntimeError('Gen2 prompt differs; NO SEND')
        handoff = project_cognition_handoff(self.store.events(grant.work_id), grant.request_id)
        request = CognitionPortRequest(handoff, self.request)
        self.authority.assert_reserved(request, grant)
        with supervised.prepared_supervised_turn(
            supervisor_file=self.supervisor_file, auth_file=self.auth_file,
            client=self.client, chat_id=grant.conversation_id,
            expected_baseline=grant.parent_message_id, prompt=prompt,
            model=grant.model, effort=grant.reasoning_effort,
            registry_directory=self.authority.path.parent, role='gen2_cognition',
        ) as prepared:
            receipt = prepared.bind_cognition_fence(
                authority=self.authority, request=request, grant=grant,
            ).execute(self.client)
        turn = VerifiedTurn(
            conversation_id=receipt.conversation_id,
            parent_message_id=grant.parent_message_id,
            user_message_id=receipt.user_message_id,
            assistant_message_id=receipt.assistant_id,
            prompt_sha256=grant.prompt_sha256,
            response_sha256=receipt.assistant_sha256,
            response_text=receipt.assistant_text,
            finish_reason='stop',
        )
        turn.validate(grant)
        return turn

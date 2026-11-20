"""Opt-in live CWA callback into the claimed Work boundary; not recovery.

No production CLI registers this bridge. Provider/account attestation and
historical coverage are the caller's unresolved obligations. Never use it to
admit a readback or resume an already dispatched handoff.
"""

from __future__ import annotations

import hmac
import threading
from contextlib import closing

from codexia_manual_agent.providers.cwa_durable_cognition import (
    DispatchJournal,
    DurableCwaCognitionPort,
)
from codexia_manual_agent.reconciliation.claimed_outcome import ClaimedOutcomeAdmission
from codexia_manual_agent.reconciliation.experimental_claim_gate import _require_gate
from codexia_manual_agent.reconciliation.provider_claim_index import (
    ProviderResultClaimIndex,
    ProviderResultIdentity,
    ResultClaimBinding,
)
from codexia_manual_agent.role_core import (
    CognitionOutcome,
    CognitionOutcomeStatus,
    CognitionRequest,
    CognitionTransportBridge,
    project_cognition_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore


class _PortReturnSentinel:
    """Mark a return only after the CWA port and its verifier have completed."""

    def __init__(self, port, bridge):
        self._port, self._bridge = port, bridge

    def __getattr__(self, name):
        return getattr(self._port, name)

    def complete(self, request):
        outcome = self._port.complete(request)
        self._bridge._port_returned = True
        return outcome


class ClaimedCwaLiveBridge(CognitionTransportBridge):
    """Bridge an in-process verified response; no recovered-outcome admission.

    `identity_attestor` is a caller-supplied trust boundary. This class cannot
    authenticate it or prove account identity, causal receipt or old coverage.
    Use only on disposable WorkStores until those obligations are met.
    """

    def __init__(self, store, *, journal, index, identity_attestor):
        if type(store) is not SqliteWorkStore or type(journal) is not DispatchJournal:
            raise TypeError("requires exact SQLite WorkStore and CWA dispatch journal")
        if type(index) is not ProviderResultClaimIndex or not callable(
            identity_attestor
        ):
            raise TypeError("requires claim index and explicit identity attestor")
        if journal._read_only:
            raise ValueError("live dispatch requires a writable journal")
        if store.path.expanduser().resolve(strict=True) != index.path:
            raise ValueError("claim index must be inside the Work database")
        self._journal = journal
        self._index = index
        self._attest = identity_attestor
        self._lock = threading.Lock()
        self._active_thread = None
        self._active_request = None
        self._port_returned = False
        with closing(store._connect()) as db:
            db.execute("BEGIN")
            _require_gate(db)
        self._claimed = ClaimedOutcomeAdmission(
            store, index, require_experimental_gate=True
        )
        super().__init__(store)

    def dispatch_once(self, request, port):
        if not isinstance(request, CognitionRequest):
            raise TypeError("expected CognitionRequest")
        if (
            type(port) is not DurableCwaCognitionPort
            or port._journal is not self._journal
        ):
            raise ValueError("requires the CWA port bound to the same dispatch journal")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("claimed live bridge already in use")
        try:
            # Refuse before any new handoff or send if fencing is absent.
            with closing(self._store._connect()) as db:
                db.execute("BEGIN")
                _require_gate(db)
            self._active_thread = threading.get_ident()
            self._active_request = request.request_id
            return super().dispatch_once(request, _PortReturnSentinel(port, self))
        finally:
            self._active_thread = None
            self._active_request = None
            self._port_returned = False
            self._lock.release()

    def record_outcome(self, outcome, *, port_id):
        if (
            not isinstance(outcome, CognitionOutcome)
            or outcome.status is not CognitionOutcomeStatus.SUCCEEDED
            or not self._port_returned
            or self._active_thread != threading.get_ident()
            or outcome.request_id != self._active_request
        ):
            raise RuntimeError(
                "claimed live bridge does not admit external callbacks or readbacks"
            )
        self._port_returned = False
        handoff = project_cognition_handoff(
            self._store.events(outcome.work_id), outcome.request_id
        )
        dispatch = self._journal.lookup(handoff.handoff_id)
        observed = self._journal.lookup_response_observation(handoff.handoff_id)
        if (
            dispatch is None
            or observed is None
            or dispatch.stage != "identity_saved"
            or handoff.port_id != port_id
            or dispatch.handoff_digest != handoff.handoff_digest
            or dispatch.request_id != outcome.request_id
            or dispatch.work_id != outcome.work_id
            or not dispatch.user_message_id
            or (
                dispatch.conversation_id is not None
                and dispatch.conversation_id != observed.conversation_id
            )
            or not hmac.compare_digest(observed.response_sha256, outcome.output_digest)
        ):
            raise ValueError("live response evidence does not match durable handoff")
        identity = self._attest(handoff, observed)
        if (
            not isinstance(identity, ProviderResultIdentity)
            or identity.provider != "chatgpt"
            or identity.execution_namespace != observed.conversation_id
            or identity.response_id != observed.assistant_message_id
        ):
            raise ValueError("identity attestor did not bind the observed CWA response")
        binding = ResultClaimBinding(
            outcome.work_id,
            outcome.request_id,
            handoff.handoff_id,
            observed.response_sha256,
        )
        bound = outcome.bind_to_snapshot(self._store.snapshot(outcome.work_id))
        self._index.claim(identity, binding)
        return self._claimed.admit(
            bound, port_id=port_id, identity=identity, binding=binding
        )

"""Exact reviewed Work trace and evidence projection (DW9.2B wire identity).

These pure helpers preserve historical JSON, ordering and digest semantics.
No authority or external effect is granted by a projection.
"""
from codexia_manual_agent.capability_core import CapabilityNeedState
from codexia_manual_agent.evidence_core import EvidenceRef
from codexia_manual_agent.role_core import RoleRunState
from codexia_manual_agent.standalone_host.program_authority import canonical, require, sha


def plain(value):
    # Core JSON observations may use MappingProxyType and tuples.
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


def same(a, b):
    """JSON type-sensitive equality: 14.0 != 14, true != 1."""
    return canonical(plain(a)) == canonical(plain(b))


def role_ref(role):
    require(role.state is RoleRunState.COMPLETED, 'ROLE_NOT_COMPLETE')
    return dict(role_id=role.run.binding.role_id, run_id=role.run.role_run_id,
                request_digest=role.request_digest, context_sha256=role.run.context.content_digest,
                text=role.output_text, output_sha256=sha(role.output_text))


def outcome_ref(cap):
    require(cap.state is CapabilityNeedState.SUCCEEDED and cap.outcome is not None, 'CAPABILITY_UNVERIFIED')
    return dict(need_id=cap.need.need_id, need_digest=cap.need.need_digest,
                outcome_id=cap.outcome.outcome_id, outcome_digest=cap.outcome.outcome_digest,
                operation=cap.need.operation, observation=plain(cap.outcome.observation))


def evidence(n):
    return EvidenceRef.create(evidence_id=n.outcome.outcome_id,evidence_digest=n.outcome.outcome_digest,evidence_kind='dw92b-verified-observation',locator=f'work-event://{n.need.work_id}/{n.outcome.outcome_id}')


def trace_of(roles,caps):
    entries=[(r.run.start_revision,dict(role=role_ref(r))) for r in roles]
    entries += [(n.need.start_revision,dict(capability=outcome_ref(n))) for n in caps]
    require(len({i for i,_ in entries})==len(entries),'TRACE_ORDER')
    return [v for _,v in sorted(entries,key=lambda x:x[0])]

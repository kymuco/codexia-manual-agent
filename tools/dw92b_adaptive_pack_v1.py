"""Reviewed draft development Pack: canonical preparation, publication, CI and review.
No merge, no rerun, one publication per Work, pinned acceptance criteria.
"""
from dataclasses import dataclass
from codexia_manual_agent.attention_core import AttentionNeed
from codexia_manual_agent.capability_core import CapabilityBinding, CapabilityNeed, CapabilityNeedState
from codexia_manual_agent.completion_core import CompletionClaim, CompletionCriterionResult
from codexia_manual_agent.pack_core import PackBinding, PackMemberBinding, PackMemberKind
from codexia_manual_agent.role_core import ContextProjection, RoleBinding, RoleRun, RoleRunState
from codexia_manual_agent.standalone_work import StandaloneWorkSelector
from codexia_manual_agent.workflow_core import WorkflowBinding
from tools import dw92a_iterative_work_v1 as old, dw92b_dynamic_work_v1 as dynamic, dw89_program_v1 as j, dw92b_preparation_ports_v1 as ports, dw92b_adaptive_ports_v1 as execution

from codexia_manual_agent.standalone_host.adaptive_development_pack import (
    VERSION, POLICY, STAGES, ACTION, SEAL, PUBLISH, CI, OPERATIONS, INSTRUCTIONS,
    Profile, material, decode, observation, seal, replay, completion_basis, Provider, Criterion,
)

"""Compatibility import for the historical DW8.4.1 host composition.

The implementation now lives in the installed package. Keep the historical
symbols identical so existing pilots, tests and Work bindings remain valid.
"""
from codexia_manual_agent.standalone_host.composition import (
    CapabilityBinding,
    CapabilityNeedState,
    CapabilityRoute,
    CognitionRoute,
    CompositionError,
    ComposedWorkHost,
    InvariantPackDistributionBridge,
    RoleBinding,
    RoleRunState,
    StandaloneWorkHost,
    StandaloneWorkSelector,
    StandaloneWorkSurface,
    WorkConcurrencyError,
    WorkState,
    project_capability_handoffs,
    project_capability_needs,
    project_cognition_handoffs,
    project_durable_work_yield,
    project_role_runs,
    project_workflow_pack_binding,
    project_workflow_runs,
)

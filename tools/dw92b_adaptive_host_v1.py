"""Compose reviewed draft development with native cognition and a trusted GitHub port.
One owner, one Work, at most two isolated publications. External effects are separately fenced.
"""
from dataclasses import asdict
import json
import time
from codexia_manual_agent.capability_core import CapabilityNeedState,project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from tools import dw92b_native_host_v1 as native, dw92b_adaptive_pack_v1 as p, dw92b_adaptive_ports_v1 as execution, dw92a_iterative_work_v1 as old, dw89_program_v1 as j

from tools.dw92b_reviewed_host_common_v1 import ReviewedWorkHost

from codexia_manual_agent.standalone_host.adaptive_development_host import Host as InstalledHost, HOST_ID, config_for, PORT_ID
from tools.dw92b_native_transport_compat_v1 import recover_saved_turn


class Host(InstalledHost):
    """Compatibility composition; historical runtime supplies saved-turn reader."""
    recover_saved_turn=recover_saved_turn

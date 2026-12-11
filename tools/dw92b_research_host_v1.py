"""Canonical research composition. Fixture or explicitly pinned DW89 live admission.
Reuses the shared reviewed Work host's reservation, frontier, progression and recovery.
"""
from dataclasses import asdict
import json
from pathlib import Path
import time
from codexia_manual_agent.capability_core import CapabilityNeedState,project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from tools import dw92b_native_host_v1 as native,dw92b_research_pack_v1 as p,dw92b_research_ports_v1 as ports,dw89_program_v1 as j,dw92a_iterative_work_v1 as old

from tools.dw92b_reviewed_host_common_v1 import ReviewedWorkHost

from codexia_manual_agent.standalone_host.research_host import Host as InstalledHost, HOST_ID, config_for
from tools.dw92b_native_transport_compat_v1 import recover_saved_turn


class Host(InstalledHost):
    """Compatibility composition; historical runtime supplies saved-turn reader."""
    recover_saved_turn=recover_saved_turn

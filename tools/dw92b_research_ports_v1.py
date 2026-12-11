"""DW89 research execution primitives for canonical Work. Trusted host only.
No Program lifecycle. One dispatch intent per exact campaign; no POST retry.
The new canonical host admits fixture transport only until live acceptance.
"""
import base64
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import stat
import time
from urllib.parse import urlencode
from urllib.request import Request

from tools import dw89_program_v1 as j, dw89_short_protocol_v1 as science, dw89_remote_entry_v1 as entry, dw89_deployment_v1 as deployment, dw88_research_remote_v1 as previous, dw87e_regime_workflow_v1 as workflow, dw87e_regime_campaign_v1 as campaign, dw92b_preparation_ports_v1 as prep

from codexia_manual_agent.standalone_host.research_identity import (
    check, MODEL_STEPS, DEPLOYMENT_FIELDS, deployment_identity, request_identity, expected_identity, verify_summary,
)

from codexia_manual_agent.standalone_host.research_ports import (
    verify_run, verify_jobs, verify_artifact, verify_archive, Port,
)

from codexia_manual_agent.standalone_host.research_transport import ResearchTransport, PinnedDw89Transport


class Dw89Transport(ResearchTransport):
    """Existing audited deployment/API, new typed dispatch boundary. Not enabled in
    the fixture-only canonical Host. Operator must use a new approved live path.
    """
    def __init__(self,api,publication,full_deployment):
        check(type(api) is deployment.API,'RESEARCH_LIVE_API');self.api=api;self.publication=publication;self.full_deployment=full_deployment;self.scope=deployment_identity(full_deployment)
    def preflight(self):
        actual=deployment.deployed(self.api,self.publication);check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED');return self.scope

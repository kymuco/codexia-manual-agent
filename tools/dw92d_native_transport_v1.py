"""CWA Unified transport for new reviewed-draft sessions; no external Supervisor.
Trusted local host/process boundary, not an OS sandbox. One durable dispatch
claim per reserved request. No generation replay; incomplete observations block.
Explicit remote observation is GET-only and never admits new authority.
"""
from dataclasses import asdict
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from codexia_manual_agent.role_core import CognitionPortRequest, RoleRunState, project_role_runs, project_cognition_handoff
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority as Ledger, VerifiedTurn, render_prompt
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt
from tools import dw92d_cwa_preflight_v1 as preflight

from codexia_manual_agent.standalone_host import cwa_transport as installed
from codexia_manual_agent.standalone_host.cwa_transport import (
    MODE, SCHEMA, MAX_TEXT, SEND_SECONDS, READ_SECONDS,
    settings, validate_settings, check_settings, sha, seal, read_sealed, directory,
    record_path, identity_fields, check_prepared, canonical_observation, perform,
    write_receipt, saved_dispatch, observe, saved_turn, client_for, latest_from_payload,
)

ROOT = Path(__file__).resolve().parents[1]


def request_binding(root,request_id,*,active):
    from tools import dw92c_host_v1 as persistent
    return installed.request_binding(root,request_id,active=active,runtime_factory=persistent.runtime)


def recover_saved(store,request,grant):
    return installed.recover_saved(store,request,grant,bind=request_binding)


def run_child(args,timeout,*,capture=False):
    return installed.launch_child(args,timeout,module='tools.dw92d_native_transport_v1',
                                  cwd=ROOT,pythonpath=(ROOT,ROOT/'src'),capture=capture)


def latest(value,cid):
    return installed.latest(value,cid,launch=run_child)


class Transport(installed.Transport):
    def __init__(self,store,value):
        super().__init__(store,value,bind=lambda *a,**k:request_binding(*a,**k),
                         check=lambda v:check_settings(v),launch=lambda *a,**k:run_child(*a,**k))


def observe_remote(registry,wid,approval,*,previous_owner_stopped=False):
    from tools import dw92c_registry_v1 as r, dw92c_host_v1 as h
    return installed.observe_remote(registry,wid,approval,previous_owner_stopped=previous_owner_stopped,
                                    registry_api=r,host_api=h,bind=request_binding,
                                    check=check_settings,launch=run_child)


def main(argv=None):
    from codexia_manual_agent.standalone_host import cwa_child
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    cwa_child.add_child_parsers(sub)
    p=sub.add_parser('observe');p.add_argument('--registry',type=Path,required=True);p.add_argument('--work',required=True);p.add_argument('--intent-sha256',required=True);p.add_argument('--previous-owner-stopped',action='store_true')
    a=parser.parse_args(argv)
    if a.action=='observe':
        print(j.canonical(observe_remote(a.registry,a.work,a.intent_sha256,previous_owner_stopped=a.previous_owner_stopped)));return
    result=cwa_child.execute(a,bind=request_binding,client_for=client_for)
    if result is not None:print(j.canonical(result),flush=True)


if __name__=='__main__':main()

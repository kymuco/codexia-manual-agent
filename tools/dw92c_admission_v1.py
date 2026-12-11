"""Trusted local operator admission for the proven reviewed-draft v1 Pack.
Plan is GET-only; submit creates/registers an ungranted Work. No model sends,
GitHub writes, execution, grant creation or renewal here. Use registry start.
"""
import argparse
import base64
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from tools import dw92c_registry_v1 as reg
from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research
from tools import dw92b_execution_cli_v1 as dev
from tools import dw92b_execution_ports_v1 as ex
from tools import dw92b_preparation_ports_v1 as prep
from tools import dw89_program_v1 as j
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_live_smoke_cli_v1 as live

REQUEST='codexia.dw92c.development-request.v1'
from codexia_manual_agent.standalone_host.admission import Admission, PLAN, TTL
FIELDS={'schema','pack','purpose','repository','paths','edit_paths','execution','max_rounds','chats','transport'}


from codexia_manual_agent.standalone_host import product_admission as product
from codexia_manual_agent.standalone_host.product_admission import pin, create_session


def normalize(request):
    return product.normalize(request,allow_supervisor=True,parse_chat=live.chat_id)


def catalog():return product.catalog(include_legacy=True)


def _settings_for(request):
    if 'supervisor_file' in request['transport']:
        settings=dict(request['transport'],supervisor_sha256=live.SUP);rt.check_live_settings(settings);mode='supervisor-live'
    else:
        from tools import dw92d_native_transport_v1 as unified
        settings=unified.settings(request['transport']['auth_file']);unified.check_settings(settings);mode=unified.MODE
    return settings,mode


def scope_for(request,latest):
    return product.scope_for(request,latest,settings_for=_settings_for,parse_chat=live.chat_id)


def _admission():
    return Admission(reg,normalize=normalize,pin=pin,scope_for=scope_for,
                     create_session=create_session,owner_lock=rt.owner)


def free_chats(registry,request):return _admission().free_chats(registry,request)


def make_plan(registry,request,*,api,latest,now=None):
    return _admission().make_plan(registry,request,api=api,latest=latest,now=now)


def submit(registry,plan,approval,*,api,latest,now=None):
    return _admission().submit(registry,plan,approval,api=api,latest=latest,now=now)


def adapters(request):
    # Validate before initializing either external read adapter. No auth contents returned.
    request=normalize(request);api=research.pinned.api_for() if request['pack']=='reviewed-research' else ex.GhApi(request['repository'])
    if 'supervisor_file' not in request['transport']:
        from tools import dw92d_native_transport_v1 as unified
        settings=unified.settings(request['transport']['auth_file']);unified.check_settings(settings)
        return dict(api=api,latest=lambda cid:unified.latest(settings,cid))
    history=rt.LazyHistory(request['transport']['auth_file'])
    return dict(api=api,latest=lambda cid:live.latest(history.get(),cid))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('catalog','plan','submit'));p.add_argument('--registry',type=Path);p.add_argument('--request',type=Path);p.add_argument('--plan',type=Path);p.add_argument('--plan-sha256');x=p.parse_args(argv)
    if x.action=='catalog':out=catalog()
    elif x.action=='plan':
        j.require(x.registry and x.request and x.plan and not x.plan.exists() and not x.plan.is_symlink() and x.plan_sha256 is None,'ADMISSION_PLAN_OPTIONS')
        request=rt.read_json(x.request);plan=make_plan(x.registry,request,**adapters(request));rt.write_new(x.plan,plan)
        out=dict(plan=str(x.plan.absolute()),plan_sha256=plan['plan_sha256'],repository=research.pinned.REPO if plan['request']['pack']=='reviewed-research' else plan['request']['repository'],head=plan['workflow']['head'] if plan['request']['pack']=='reviewed-research' else plan['profile']['basis']['profile']['commit'],expires=plan['expires'],execution_authorized=False,model_sends=0,github_writes=0)
    else:
        j.require(x.registry and x.plan and x.plan_sha256 and x.request is None,'ADMISSION_SUBMIT_OPTIONS');plan=rt.read_json(x.plan)
        j.require(x.plan_sha256==plan.get('plan_sha256')==j.digest({k:v for k,v in plan.items() if k!='plan_sha256'}),'ADMISSION_EXACT_PLAN_REQUIRED')
        out=submit(x.registry,plan,x.plan_sha256,**adapters(plan['request']))
    print(json.dumps(out,indent=2,ensure_ascii=False),flush=True)

if __name__=='__main__':main()

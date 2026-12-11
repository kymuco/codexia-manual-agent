"""Explicitly approved, single-owner reviewed draft development session.
Prepare is GET-only. Start requires exact session digest, never renews a grant.
Resume recovers exact receipts; ambiguous writes block. No merge/rerun/cleanup.
"""
import argparse
import json
from pathlib import Path
import time
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.role_core import project_role_runs,project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs,CapabilityNeedState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw92b_execution_pack_v1 as p,dw92b_execution_ports_v1 as e,dw92b_execution_host_v1 as host,dw92b_preparation_ports_v1 as a,dw92a_iterative_work_v1 as old,dw89_program_v1 as j,dw84_host_composition_v1 as h,dw85_standalone_driver_v1 as rt,dw87d_live_smoke_cli_v1 as live,dw92a_native_smoke_cli_v1 as native

from codexia_manual_agent.standalone_host.development_session import SCHEMA, MARKERS, read_profile, create, validate, load

def status(root):
    s,store,v=load(root);wid=s['work_id'];ev=store.events(wid);snap=store.snapshot(wid);completion=project_work_completion(ev);path=host.Host.ledger_path(store,wid)
    out=dict(work_id=wid,state=snap.state.value,revision=snap.revision,roles=len(project_role_runs(ev)),native_handoffs=len(project_cognition_handoffs(ev)),yield_kind=project_durable_work_yield(wid,store=store).kind.value,completion_id=completion.completion_id if completion else None,grant_admitted=path.is_file(),session_sha256=s['session_sha256'],effect_mode=s['effect_mode'],branch=e.branch_for(wid),publication=None,ci=None)
    for n in project_capability_needs(ev):
        if n.state is CapabilityNeedState.SUCCEEDED and n.need.binding in (p.PUBLISH,p.CI):out['publication' if n.need.binding==p.PUBLISH else 'ci']=old.plain(n.outcome.observation)
    if path.is_file():
        ledger=j.Journal(path,s['config']);events=ledger.events();keys=lambda kind:{x['data']['key'] for x in events if x['kind']==kind}
        out.update(usage=ledger.usage(),revoked=events[-1]['kind']=='stop',expired=time.time()>=s['config']['expires'],pending_intents=sorted(keys('intent')-keys('receipt')))
        cps=keys('checkpoint');out['pending_post_intents']=sorted(k for k in cps if '/write/' in k and k.endswith('/intent') and k.removesuffix('/intent')+'/receipt' not in cps)
    return out


def require_legacy_progress(session):
    """Modern live development must use the common Host arm/slice protocol."""
    j.require(not (session['effect_mode']=='github-live' and
                   session['scope']['mode']=='cwa-unified-live'),'USE_COMMON_HOST')


def run(root,action,*,transport,latest,api,approved=None,sleep=time.sleep):
    s,store,v=load(root);require_legacy_progress(s)
    wid=s['work_id'];cfg=s['config'];scope=s['scope'];path=host.Host.ledger_path(store,wid);kw=dict(scope=scope,effect_mode=s['effect_mode'],api=api,transport=transport,latest=latest,sleep=sleep)
    if action=='start':
        j.require(approved==s['session_sha256'] and not path.exists(),'EXEC_EXACT_APPROVAL_REQUIRED')
        j.require(all(latest(x['conversation_id'])==x for x in scope['anchors'].values()),'EXEC_INITIAL_ANCHOR_CHANGED')
        # No write in preflight. Confirm initial head and branch before admitting grant.
        port=e.Port(v.profile.git,v.profile.execution,api,sleep=sleep);port.check_base(lambda:None);j.require(port.head(e.branch_for(wid),lambda:None) is None,'EXEC_BRANCH_EXISTS')
        runtime=host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),**kw)
    else:
        j.require(action=='resume' and path.is_file(),'EXEC_RESUME_REQUIRES_GRANT');runtime=host.Host(store,v,wid,j.Journal(path,cfg),**kw)
    for _ in range(4):
        out=runtime.drive(max_steps=64)
        if out['reason']!='bound_exhausted':break
    if project_work_completion(store.events(wid)):runtime.revoke()
    return dict(reason=out['reason'],**status(root))


def emit(x):print(json.dumps(x,ensure_ascii=False,indent=2),flush=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('prepare','start','resume','status','revoke'));parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--profile',type=Path);parser.add_argument('--worker');parser.add_argument('--controller');parser.add_argument('--supervisor-file',type=Path);parser.add_argument('--auth-file',type=Path);parser.add_argument('--previous-owner-stopped',action='store_true')
    x=parser.parse_args(argv);root=x.root.resolve()
    if x.action=='prepare':
        j.require(all((x.profile,x.worker,x.controller,x.supervisor_file,x.auth_file)) and not root.exists(),'EXEC_PREPARE_REQUIRED')
        spec=rt.read_json(x.profile);git=a.GitProfile.restore(spec['git']);profile=read_profile(spec,e.GhApi(git.repository))
        settings=dict(supervisor_file=str(x.supervisor_file.resolve(strict=True)),supervisor_sha256=live.SUP,auth_file=str(x.auth_file.resolve(strict=True)));rt.check_live_settings(settings)
        history=rt.LazyHistory(settings['auth_file']);anchors={}
        for role,cid in (('worker',x.worker),('controller',x.controller)):
            anchor,text=live.latest(history.get(),live.chat_id(cid));j.require(text.strip()==MARKERS[role],'READY_MARKER_MISMATCH:'+role);anchors[role]=anchor
        scope=dict(mode='supervisor-live',anchors=anchors,transport=settings,reasoning_effort='high');s=create(root,profile,scope);emit(s);print('PREPARED_GET_ONLY_NO_SENDS_NO_GRANT_NO_PUBLICATION');return
    j.require(not any((x.profile,x.worker,x.controller,x.supervisor_file,x.auth_file)),'PREPARE_OPTIONS_ONLY')
    if x.action=='status':emit(status(root));return
    with rt.owner(root):
        s,store,v=load(root);j.require(s['effect_mode']=='github-live','CLI_LIVE_ONLY')
        if x.action=='revoke':
            challenge='REVOKE '+s['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'REVOCATION_DECLINED');j.Journal(host.Host.ledger_path(store,s['work_id']),s['config']).stop('DEVELOPMENT_OPERATOR_REVOKED');emit(status(root));return
        require_legacy_progress(s)
        approved=None
        if x.action=='start':
            emit(s);print('WARNING: candidate code can run in CI, including push-triggered workflows. Use only an isolated public test repository with restricted CI credentials. No merge. Review source for secrets before approving.',flush=True)
            challenge='START '+s['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED');approved=s['session_sha256']
        else:j.require(x.previous_owner_stopped,'CONFIRM_PREVIOUS_SENDER_AND_OBSERVER_STOPPED')
        t,latest=native.transport_for(store,s['scope'])
        try:emit(run(root,x.action,transport=t,latest=latest,api=e.GhApi(v.profile.git.repository),approved=approved))
        except Exception:
            emit(status(root));raise

if __name__=='__main__':main()

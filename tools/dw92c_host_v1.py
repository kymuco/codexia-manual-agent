"""Persistent local host for explicitly armed reviewed-draft sessions.
Serial bounded slices. Service records are operational fences, not Work state.
No automatic grant renewal, ambiguous resend, or child-process cancellation.
"""
import argparse
import json
from pathlib import Path
import time
from tools import dw92c_registry_v1 as r, dw92b_execution_cli_v1 as dev
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt

from codexia_manual_agent.standalone_host.persistent_host import (
    PersistentHost, SCHEMA, SLICE, MAX_SLICES, sealed, read, directory, binding, history,
)

def runtime(root,*,admit=False,approved=None,recovery_only=False):
    from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research
    schema=rt.read_json(r.safe_path(Path(root)/'session.json'))['schema']
    module=research if schema==research.SCHEMA else adaptive if schema==adaptive.SCHEMA else dev
    s,store,v=module.load(root);wid=s['work_id'];cfg=s['config'];scope=s['scope'];path=module.host.Host.ledger_path(store,wid)
    j.require(s['effect_mode']=='github-live' and scope['mode'] in ('supervisor-live','cwa-unified-live'),'HOST_LIVE_ONLY')
    if recovery_only:
        j.require(not admit,'HOST_RECOVERY_CANNOT_ADMIT')
        def denied(*args,**kwargs):raise j.Blocked('HOST_RECOVERY_EXTERNAL_EFFECT_DENIED')
        class Offline:
            send_once=staticmethod(denied)
        t,latest=Offline(),denied
        api=research.ports.PinnedDw89Transport(research.pinned.api_for(offline=True),s['deployment']) if module is research else module.e.GhApi(v.profile.git.repository,run=denied)
    else:
        t,latest=dev.native.transport_for(store,scope)
        api=research.ports.PinnedDw89Transport(research.pinned.api_for(),s['deployment']) if module is research else module.e.GhApi(v.profile.git.repository)
    kw=dict(scope=scope,api=api,transport=t,latest=latest)
    if module is research:kw['root']=Path(root)
    else:kw['effect_mode']=s['effect_mode']
    if admit:
        j.require(approved==s['session_sha256'] and not path.exists() and cfg['created']<=time.time()<cfg['expires'],'HOST_EXACT_FRESH_APPROVAL')
        j.require(all(latest(x['conversation_id'])==x for x in scope['anchors'].values()),'EXEC_INITIAL_ANCHOR_CHANGED')
        if module is research:
            j.require(api.preflight()==v.profile.deployment,'RESEARCH_DEPLOYMENT_CHANGED')
            return module.host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),live_deployment=s['deployment'],**kw)
        port=module.e.Port(v.profile.git,v.profile.execution,api);port.check_base(lambda:None)
        branches=[module.e.branch_for(module.e.slot_for(wid,i)) for i in range(v.profile.max_rounds)] if module is adaptive else [dev.e.branch_for(wid)]
        j.require(all(port.head(b,lambda:None) is None for b in branches),'EXEC_BRANCH_EXISTS')
        return module.host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),**kw)
    j.require(path.is_file(),'HOST_EXISTING_GRANT_REQUIRED');return module.host.Host(store,v,wid,j.Journal(path,cfg),**kw)


def _service():
    # Resolve trusted compatibility adapters at invocation, including test seams.
    return PersistentHost(r,runtime,write_record=rt.write_new,owner_lock=rt.owner)


def load_arm(registry,wid):return _service().load_arm(registry,wid)


def arm(registry,wid,approval):return _service().arm(registry,wid,approval)


def tick(registry,wid,*,steps=8):return _service().tick(registry,wid,steps=steps)


def reconcile(registry,wid,approval,*,previous_owner_stopped=False):
    return _service().reconcile(registry,wid,approval,previous_owner_stopped=previous_owner_stopped)


def enrolled(registry):return _service().enrolled(registry)


def inspect(registry):return _service().inspect(registry)


def sweep(registry,*,steps=8):return _service().sweep(registry,steps=steps)


def serve(registry,*,sweeps=120,poll_seconds=5,steps=8,emit=print,sleep=time.sleep):
    return _service().serve(registry,sweeps=sweeps,poll_seconds=poll_seconds,steps=steps,emit=emit,sleep=sleep)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('arm','tick','sweep','serve','reconcile','status'));a.add_argument('--registry',type=Path,required=True);a.add_argument('--work');a.add_argument('--session-sha256');a.add_argument('--intent-sha256');a.add_argument('--previous-owner-stopped',action='store_true');a.add_argument('--steps',type=int,default=8);a.add_argument('--sweeps',type=int,default=120);a.add_argument('--poll-seconds',type=int,default=5);x=a.parse_args(argv)
    emit=lambda v:print(json.dumps(v,ensure_ascii=False),flush=True)
    if x.action=='arm':
        rec=r.entry(x.registry,x.work);s,*_=r.load_session(rec['root']);j.require(x.session_sha256==rec['session_sha256'],'HOST_EXACT_FRESH_APPROVAL')
        print(json.dumps(s,ensure_ascii=False,indent=2),flush=True);print('WARNING: up to two bounded remote experiments on pinned DW89 infrastructure; review scope and budget.' if rec['kind']=='reviewed-research' else 'WARNING: candidate code can run in CI. Isolated public repository only; no merge. Review the scope before approval.',flush=True)
        challenge='START '+x.session_sha256;j.require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED');emit(arm(x.registry,x.work,x.session_sha256))
    elif x.action=='status':emit(inspect(x.registry))
    elif x.action=='tick':emit(tick(x.registry,x.work,steps=x.steps))
    elif x.action=='sweep':emit(sweep(x.registry,steps=x.steps))
    elif x.action=='reconcile':emit(reconcile(x.registry,x.work,x.intent_sha256,previous_owner_stopped=x.previous_owner_stopped))
    else:serve(x.registry,sweeps=x.sweeps,poll_seconds=x.poll_seconds,steps=x.steps,emit=emit)


if __name__=='__main__':main()

"""Local durable discovery/inspection of existing DW9.2 sessions, not a Work owner.
Only the established native and reviewed-draft CLIs can perform effects.
Trusted local operator; no daemon, network listener, or grant renewal.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat
import time
from uuid import UUID

from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs, RoleRunState
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs, CapabilityNeedState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw85_standalone_driver_v1 as rt, dw89_program_v1 as j
from tools import dw92a_native_smoke_cli_v1 as native, dw92b_execution_cli_v1 as dev

from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research

from codexia_manual_agent.standalone_host import registry_storage as storage
from codexia_manual_agent.standalone_host.registry_storage import (
    SCHEMA, REGISTRY, safe_path, Closing, ReadStore, ReadJournal, identity, init, base, ids,
)

def load_session(root):
    root=safe_path(root);s=rt.read_json(safe_path(root/'session.json'));wid=identity(s['work_id'])
    j.require(s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'REGISTRY_SESSION_CHANGED')
    store=ReadStore(root/'work.sqlite3');cfg=s['config'];kw=dict(budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires'])
    if s['schema']==dev.SCHEMA:
        j.require(set(s)=={'schema','profile','work_id','scope','effect_mode','config','session_sha256'},'REGISTRY_SESSION_FIELDS')
        v=dev.p.Provider(dev.p.Profile.restore(s['profile']));expected=dev.host.config_for(store,v,wid,s['scope'],s['effect_mode'],**kw)
        path=dev.host.Host.ledger_path(store,wid);kind='reviewed-draft';module=dev
    elif s['schema']==adaptive.SCHEMA:
        v=adaptive.validate(s,store);expected=cfg
        path=adaptive.host.Host.ledger_path(store,wid);kind='adaptive-development';module=adaptive
    elif s['schema']==research.SCHEMA:
        v=research.validate(s,store);expected=cfg
        path=research.host.Host.ledger_path(store,wid);kind='reviewed-research';module=research
    elif s['schema']==native.SCHEMA:
        j.require(set(s)=={'schema','kind','work_id','scope','config','session_sha256'},'REGISTRY_SESSION_FIELDS')
        v=native.provider(s['kind']);expected=native.n.config_for(store,v,wid,s['scope'],**kw)
        path=native.f.Host.ledger_path(store,wid);kind='native-smoke';module=native
    else:raise j.Blocked('REGISTRY_UNSUPPORTED_SESSION')
    j.require(expected==cfg,'REGISTRY_SCOPE_CHANGED')
    # Only project one actual Work per registered root. No path relocation.
    with store._connect() as db:
        j.require([r[0] for r in db.execute('SELECT work_id FROM g2_work_v1')]==[wid],'REGISTRY_STORE_WORK_COUNT')
    return s,store,path,kind,module


def inspect(root,*,timeline=False):
    s,store,path,kind,module=load_session(root);wid=s['work_id'];front=project_durable_work_yield(wid,store=store);snap=front.snapshot;events=store.events(wid)
    j.require(len(events)==snap.revision and (events[-1].event_digest if events else None)==snap.last_event_digest,'REGISTRY_CONCURRENT_OBSERVATION')
    roles=project_role_runs(events);caps=project_capability_needs(events);rh={x.role_run_id for x in project_cognition_handoffs(events)};ch={x.need_id for x in project_capability_handoffs(events)}
    pending_roles=[r.run.role_run_id for r in roles if r.run.role_run_id in rh and r.state in (RoleRunState.REQUESTED,RoleRunState.OUTCOME_UNKNOWN)]
    pending_caps=[n.need.need_id for n in caps if n.need.need_id in ch and n.state in (CapabilityNeedState.PENDING,CapabilityNeedState.OUTCOME_UNKNOWN)]
    out=dict(work_id=wid,session_sha256=s['session_sha256'],kind=kind,state=snap.state.value,revision=snap.revision,head_digest=snap.last_event_digest,yield_kind=front.kind.value,completion_id=front.completion.completion_id if front.completion else None,attention_id=front.attention.attention_id if front.attention else None,role_handoffs_unresolved=pending_roles,capability_handoffs_unresolved=pending_caps,grant_admitted=False,revoked=None,expired=time.time()>=s['config']['expires'],budget=s['config']['budget'],usage=None,pending_intents=[],pending_post_intents=[],publication=None,ci=None)
    out.update(roles=len(roles),capabilities=len(caps),objective_sha256=dev.old.sha(snap.work.objective))
    if kind in ('reviewed-draft','adaptive-development'):
        policy=dev.p if kind=='reviewed-draft' else adaptive.p
        if kind=='adaptive-development':out.update(publications=[],ci_runs=[])
        out['repository']=s['profile']['basis']['profile']['repository']
        for n in caps:
            if n.state is CapabilityNeedState.SUCCEEDED:
                obs=dev.old.plain(n.outcome.observation)
                if n.need.binding==policy.PUBLISH:
                    out['publication']={k:obs[k] for k in ('pr','head','draft','merged','writes')}
                    if kind=='adaptive-development':out['publications'].append(out['publication'])
                if n.need.binding==policy.CI:
                    out['ci']={k:obs[k] for k in ('run_id','status','conclusion','attempt','head')}
                    if kind=='adaptive-development':out['ci_runs'].append(out['ci'])
    if kind=='reviewed-research':
        out.update(repository=research.pinned.REPO,research_runs=[])
        for n in caps:
            if n.state is CapabilityNeedState.SUCCEEDED and n.need.binding==research.p.RUN:
                obs=dev.old.plain(n.outcome.observation)
                out['research_runs'].append({**{k:obs[k] for k in ('assessment','protocol_sha256','result_sha256','model_steps','scientific_validity_verified')},'run_id':obs['identity']['run_id'],'artifact_sha256':obs['artifact']['sha256']})
    if path.exists() or path.is_symlink():
        ledger=ReadJournal(path,s['config']);rows=ledger.events();keys=lambda kind:{x['data']['key'] for x in rows if x['kind']==kind};cps=keys('checkpoint')
        out.update(grant_admitted=True,revoked=rows[-1]['kind']=='stop',usage=ledger._usage(rows),pending_intents=sorted(keys('intent')-keys('receipt')),pending_post_intents=sorted(k for k in cps if ('/write/' in k or (kind=='reviewed-research' and '/dispatch/' in k)) and k.endswith('/intent') and k.removesuffix('/intent')+'/receipt' not in cps))
    # No readiness assertion from a partial observation. Unresolved handoffs may
    # have receipts, or may be genuinely unknown: the native host reconciles.
    if out['pending_intents'] or out['pending_post_intents'] or pending_roles or pending_caps:phase='recovery_required'
    elif front.kind.value=='completion':phase='completed'
    elif front.kind.value=='attention':phase='attention'
    elif snap.state.value!='active':phase='terminal'
    elif out['revoked'] or out['expired']:phase='authority_inactive'
    elif not out['grant_admitted']:phase='approval_required'
    else:phase='active_observed'
    out['observed_phase']=phase
    j.require(store.snapshot(wid)==snap,'REGISTRY_CONCURRENT_OBSERVATION')
    if timeline:out['timeline']=[dict(sequence=x.sequence,kind=x.kind,event_id=x.event_id,event_digest=x.event_digest,created_at=x.created_at) for x in events]
    return out


def entry(registry,wid):
    return storage.entry(registry,wid,load_session=load_session)


def register(registry,root,approval):
    return storage.register(registry,root,approval,load_session=load_session)

def status(registry,wid,*,timeline=False):return inspect(entry(registry,wid)['root'],timeline=timeline)


def invoke(registry,wid,action,*,approval,previous_owner_stopped=False):
    """Route to the established CLI; the registry cannot admit an effect itself."""
    j.require(action in ('start','advance','revoke'),'REGISTRY_ACTION')
    registry,_=base(registry)
    with rt.owner(registry):
        r=entry(registry,wid);root=r['root'];s,_,_,_,module=load_session(root);view=inspect(root)
        j.require(approval==r['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
        j.require(s['scope']['mode'] in ('supervisor-live','cwa-unified-live') and s.get('effect_mode','github-live')=='github-live','REGISTRY_LIVE_ONLY')
        if action=='start':j.require(view['observed_phase']=='approval_required','REGISTRY_NOT_STARTABLE')
        else:j.require(view['grant_admitted'],'REGISTRY_NO_GRANT')
        if action=='advance':
            j.require(previous_owner_stopped,'REGISTRY_CONFIRM_PREVIOUS_OWNER_STOPPED')
            # Terminal status is returned locally without touching provider.
            if view['observed_phase']=='completed' and view['revoked']:return view
        if action=='revoke' and view['revoked']:return view
        if action in ('start','advance'):
            # The registry lock also protects Host directory reservation. An
            # incomplete arm is a fence, not permission to use the old CLI.
            host_root=registry/'host-v1'
            if host_root.exists() or host_root.is_symlink():
                host_root=safe_path(host_root)
                j.require(host_root.is_dir(),'REGISTRY_HOST_ROOT_INVALID')
                reservation=host_root/r['work_id']
                j.require(not (reservation.exists() or reservation.is_symlink()),'USE_COMMON_HOST')
            if module is dev:dev.require_legacy_progress(s)
        if module in (adaptive,research):
            j.require(action=='revoke','USE_COMMON_HOST')
            with rt.owner(Path(root)):
                session,store,v=module.load(root)
                challenge='REVOKE '+session['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'REVOCATION_DECLINED')
                j.Journal(module.host.Host.ledger_path(store,wid),session['config']).stop('OPERATOR_REVOKED')
                return inspect(root)
        argv=['resume' if action=='advance' else action,'--root',root]
        if action=='advance':argv+=['--previous-owner-stopped']
        module.main(argv) # existing per-Work owner lock, exact START/REVOKE challenge
        return inspect(root)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('init','register','list','status','timeline','start','advance','revoke'));a.add_argument('--registry',required=True,type=Path);a.add_argument('--pilots',type=Path);a.add_argument('--root',type=Path);a.add_argument('--work');a.add_argument('--session-sha256');a.add_argument('--previous-owner-stopped',action='store_true');x=a.parse_args(argv)
    if x.action=='init':out={'registry':str(init(x.registry,x.pilots))}
    elif x.action=='register':
        r=register(x.registry,x.root,x.session_sha256);out={'work_id':r['work_id'],'session_sha256':r['session_sha256'],'kind':r['kind']}
    elif x.action=='list':
        out=[]
        for wid in ids(x.registry):
            try:out.append(status(x.registry,wid))
            except Exception:out.append(dict(work_id=wid,observed_phase='inspection_blocked'))
    elif x.action in ('status','timeline'):out=status(x.registry,x.work,timeline=x.action=='timeline')
    else:out=invoke(x.registry,x.work,x.action,approval=x.session_sha256,previous_owner_stopped=x.previous_owner_stopped)
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()

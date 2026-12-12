"""Read-only session verification and canonical Work observation.

Trusted adapters validate the pinned Pack configuration and project its
results. This layer has no effect or grant admission entrypoint.
"""
import time
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs, RoleRunState
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs, CapabilityNeedState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host import program_authority as j, adaptive_quality_judgment as quality
from codexia_manual_agent.standalone_host.local_storage import read_json
from codexia_manual_agent.standalone_host.registry_storage import safe_path, identity, ReadStore, ReadJournal


def load_session(root,*,validate_session):
    root=safe_path(root);s=read_json(safe_path(root/'session.json'));wid=identity(s['work_id'])
    j.require(s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'REGISTRY_SESSION_CHANGED')
    store=ReadStore(root/'work.sqlite3');cfg=s['config'];kw=dict(budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires'])
    expected,path,kind,module=validate_session(s,store,kw)
    j.require(expected==cfg,'REGISTRY_SCOPE_CHANGED')
    # Only project one actual Work per registered root. No path relocation.
    with store._connect() as db:
        j.require([r[0] for r in db.execute('SELECT work_id FROM g2_work_v1')]==[wid],'REGISTRY_STORE_WORK_COUNT')
    return s,store,path,kind,module


def inspect(root,*,load_session,project_results,timeline=False):
    s,store,path,kind,module=load_session(root);wid=s['work_id'];front=project_durable_work_yield(wid,store=store);snap=front.snapshot;events=store.events(wid)
    j.require(len(events)==snap.revision and (events[-1].event_digest if events else None)==snap.last_event_digest,'REGISTRY_CONCURRENT_OBSERVATION')
    roles=project_role_runs(events);caps=project_capability_needs(events);rh={x.role_run_id for x in project_cognition_handoffs(events)};ch={x.need_id for x in project_capability_handoffs(events)}
    pending_roles=[r.run.role_run_id for r in roles if r.run.role_run_id in rh and r.state in (RoleRunState.REQUESTED,RoleRunState.OUTCOME_UNKNOWN)]
    pending_caps=[n.need.need_id for n in caps if n.need.need_id in ch and n.state in (CapabilityNeedState.PENDING,CapabilityNeedState.OUTCOME_UNKNOWN)]
    out=dict(work_id=wid,session_sha256=s['session_sha256'],kind=kind,state=snap.state.value,revision=snap.revision,head_digest=snap.last_event_digest,yield_kind=front.kind.value,completion_id=front.completion.completion_id if front.completion else None,attention_id=front.attention.attention_id if front.attention else None,role_handoffs_unresolved=pending_roles,capability_handoffs_unresolved=pending_caps,grant_admitted=False,revoked=None,expired=time.time()>=s['config']['expires'],budget=s['config']['budget'],usage=None,pending_intents=[],pending_post_intents=[],publication=None,ci=None)
    out.update(roles=len(roles),capabilities=len(caps),objective_sha256=j.sha(snap.work.objective))
    project_results(out,s,kind,caps)
    if path.exists() or path.is_symlink():
        ledger=ReadJournal(path,s['config']);rows=ledger.events();keys=lambda kind:{x['data']['key'] for x in rows if x['kind']==kind};cps=keys('checkpoint')
        out.update(grant_admitted=True,revoked=rows[-1]['kind']=='stop',usage=ledger._usage(rows),pending_intents=sorted(keys('intent')-keys('receipt')),pending_post_intents=sorted(k for k in cps if ('/write/' in k or (kind=='reviewed-research' and '/dispatch/' in k)) and k.endswith('/intent') and k.removesuffix('/intent')+'/receipt' not in cps))
        if kind=='adaptive-development' and s['profile'].get('quality_revision') is True and out['revoked'] and rows[-1]['data']['reason'] in quality.BLOCKERS:
            out['operational_blocker']=rows[-1]['data']['reason']
    # No readiness assertion from a partial observation. Unresolved handoffs may
    # have receipts, or may be genuinely unknown: the native host reconciles.
    if out['pending_intents'] or out['pending_post_intents'] or pending_roles or pending_caps:phase='recovery_required'
    elif front.kind.value=='completion':phase='completed'
    elif front.kind.value=='attention':phase='attention'
    elif snap.state.value!='active':phase='terminal'
    elif 'operational_blocker' in out:phase='operational_blocked'
    elif out['revoked'] or out['expired']:phase='authority_inactive'
    elif not out['grant_admitted']:phase='approval_required'
    else:phase='active_observed'
    out['observed_phase']=phase
    j.require(store.snapshot(wid)==snap,'REGISTRY_CONCURRENT_OBSERVATION')
    if timeline:out['timeline']=[dict(sequence=x.sequence,kind=x.kind,event_id=x.event_id,event_digest=x.event_digest,created_at=x.created_at) for x in events]
    return out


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

SCHEMA='codexia.dw92c.host-arm.v1'
SLICE='codexia.dw92c.host-slice.v1'
MAX_SLICES=256


def sealed(body):return dict(body,sha256=j.digest(body))


def read(path):
    x=rt.read_json(r.safe_path(path));j.require(type(x) is dict and x.get('sha256')==j.digest({k:v for k,v in x.items() if k!='sha256'}),'HOST_RECORD_CHANGED');return x


def directory(registry,wid,*,create=False):
    registry,_=r.base(registry);root=registry/'host-v1';path=root/r.identity(wid)
    if create:
        root.mkdir(exist_ok=True);r.safe_path(root);path.mkdir(exist_ok=False)
    return r.safe_path(path)


def binding(view):
    # Clock-dependent expiry is not a mutation of a canonical frontier.
    return {k:view[k] for k in ('work_id','session_sha256','state','revision','head_digest','yield_kind','completion_id','attention_id','grant_admitted','revoked','usage','pending_intents','pending_post_intents','role_handoffs_unresolved','capability_handoffs_unresolved')}


def load_arm(registry,wid):
    record=r.entry(registry,wid);path=directory(registry,wid);a=read(path/'arm.json')
    j.require(set(a)=={'schema','work_id','session_sha256','initial','sha256'} and a['schema']==SCHEMA and a['work_id']==wid and a['session_sha256']==record['session_sha256'],'HOST_ARM_CHANGED')
    return record,path,a


def history(path,a):
    files={x.name for x in path.iterdir()};j.require('arm.json' in files,'HOST_ARM_MISSING');files.remove('arm.json')
    prior=a['sha256'];after=a['initial'];last=None
    for index in range(1,MAX_SLICES+1):
        stem=f'{index:04d}';i=stem+'.intent.json';o=stem+'.receipt.json'
        if i not in files:
            j.require(not files,'HOST_HISTORY_GAP');return index,prior,after,last,None
        files.remove(i);intent=read(path/i)
        j.require(set(intent)=={'schema','arm','index','prior','before','steps','sha256'} and intent['schema']==SLICE and intent['arm']==a['sha256'] and intent['index']==index and intent['prior']==prior and intent['before']==after and type(intent['steps']) is int and 1<=intent['steps']<=16,'HOST_INTENT_CHANGED')
        if o not in files:
            j.require(not files,'HOST_HISTORY_GAP');return index,prior,after,last,intent
        files.remove(o);receipt=read(path/o)
        j.require(set(receipt)=={'intent','reason','after','sha256'} and receipt['intent']==intent['sha256'] and receipt['after']['work_id']==a['work_id'] and receipt['after']['session_sha256']==a['session_sha256'] and receipt['after']['revision']>=after['revision'],'HOST_RECEIPT_CHANGED')
        prior=receipt['sha256'];after=receipt['after'];last=receipt
    j.require(not files,'HOST_HISTORY_LIMIT');return MAX_SLICES+1,prior,after,last,None


def runtime(root,*,admit=False,approved=None,recovery_only=False):
    from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research
    schema=rt.read_json(r.safe_path(Path(root)/'session.json'))['schema']
    from tools import dw92d_project_execution_v1 as project_exec
    from tools import dw92e_developer_session_v2 as developer
    if schema==developer.SCHEMA:return developer.runtime(root,admit=admit,approved=approved,recovery_only=recovery_only)
    if schema==project_exec.SCHEMA:return project_exec.runtime(root,admit=admit,approved=approved,recovery_only=recovery_only)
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


def arm(registry,wid,approval):
    registry,_=r.base(registry)
    with rt.owner(registry):
        record=r.entry(registry,wid);root=Path(record['root'])
        with rt.owner(root):
            view=r.inspect(root);j.require(record['kind'] in ('reviewed-draft','adaptive-development','reviewed-research','project-execution') and approval==record['session_sha256'] and view['observed_phase']=='approval_required','HOST_EXACT_FRESH_APPROVAL')
            session,*_=r.load_session(root);j.require(session['effect_mode'] in ('github-live','local-project-live') and session['scope']['mode'] in ('supervisor-live','cwa-unified-live'),'HOST_LIVE_ONLY')
            if record['kind']=='project-execution':
                from tools import dw92d_project_execution_ports_v1 as project_ports
                project_ports.check_pin(session['profile']);project_ports.preflight(session['profile']['recipe'])
            # Reserve directory BEFORE admitting authority. Interrupted arm cannot
            # be silently repeated; serve requires the final arm record.
            path=directory(registry,wid,create=True)
            runtime(root,admit=True,approved=approval)
            view=r.inspect(root);j.require(view['observed_phase']=='active_observed','HOST_ARM_NOT_ACTIVE')
            a=sealed(dict(schema=SCHEMA,work_id=wid,session_sha256=approval,initial=binding(view)));rt.write_new(path/'arm.json',a)
            return dict(work_id=wid,armed=True,session_sha256=approval,model_sends=0,github_writes=0)


def tick(registry,wid,*,steps=8):
    j.require(type(steps) is int and 1<=steps<=16,'HOST_STEP_BOUND');registry,_=r.base(registry)
    with rt.owner(registry):
        record,path,a=load_arm(registry,wid);root=Path(record['root'])
        with rt.owner(root):
            index,prior,after,last,pending=history(path,a);view=r.inspect(root)
            if pending:return dict(work_id=wid,reason='slice_recovery_required',intent_sha256=pending['sha256'])
            if view['observed_phase']!='active_observed':return dict(work_id=wid,reason=view['observed_phase'])
            if index>MAX_SLICES:return dict(work_id=wid,reason='slice_limit')
            if binding(view)!=after:return dict(work_id=wid,reason='frontier_changed_outside_host')
            if last and last['reason'] not in ('bound_exhausted','reconciled'):return dict(work_id=wid,reason='host_yielded',previous_reason=last['reason'])
            intent=sealed(dict(schema=SLICE,arm=a['sha256'],index=index,prior=prior,before=after,steps=steps));stem=f'{index:04d}'
            rt.write_new(path/(stem+'.intent.json'),intent)
            # Exceptions deliberately leave a pending operational fence.
            h=runtime(root);out=h.drive(max_steps=steps);view=r.inspect(root)
            if view['observed_phase'] in ('completed','attention') and not view['revoked']:
                h.revoke();view=r.inspect(root)
            reason=out['reason']
            if reason=='bound_exhausted' and binding(view)==after:reason='no_progress'
            rt.write_new(path/(stem+'.receipt.json'),sealed(dict(intent=intent['sha256'],reason=reason,after=binding(view))))
            return dict(work_id=wid,reason=reason,revision=view['revision'],observed_phase=view['observed_phase'],usage=view['usage'])


def reconcile(registry,wid,approval,*,previous_owner_stopped=False):
    """Explicit offline recovery of the exact interrupted slice; never drive."""
    j.require(previous_owner_stopped,'HOST_CONFIRM_PREVIOUS_OWNER_STOPPED');registry,_=r.base(registry)
    with rt.owner(registry):
        record,path,a=load_arm(registry,wid);root=Path(record['root'])
        with rt.owner(root):
            index,_,_,_,pending=history(path,a);j.require(pending is not None and approval==pending['sha256'],'HOST_EXACT_INTERRUPTED_SLICE')
            view=r.inspect(root)
            _,store,_,_,_=r.load_session(root);before=pending['before'];events=store.events(wid)
            j.require(view['revision']>=before['revision']>0 and events[before['revision']-1].event_digest==before['head_digest'],'HOST_RECOVERY_PREFIX_CHANGED')
            if view['observed_phase']=='recovery_required':
                h=runtime(root,recovery_only=True)
                for _ in range(16):
                    if not h.recover():break
                view=r.inspect(root)
            j.require(view['observed_phase']!='recovery_required','HOST_UNRESOLVED_EFFECT_NO_REPLAY')
            if view['observed_phase'] in ('completed','attention') and not view['revoked']:
                runtime(root,recovery_only=True).revoke();view=r.inspect(root)
            rt.write_new(path/(f'{index:04d}.receipt.json'),sealed(dict(intent=pending['sha256'],reason='reconciled',after=binding(view))))
            return dict(work_id=wid,reason='reconciled',revision=view['revision'],observed_phase=view['observed_phase'])


def enrolled(registry):
    registry,_=r.base(registry);p=registry/'host-v1'
    if not p.exists() and not p.is_symlink():return []
    return sorted(r.identity(x.name) for x in r.safe_path(p).iterdir())


def inspect(registry):
    out=[]
    selected=set(enrolled(registry))
    for wid in r.ids(registry):
        try:
            view=r.status(registry,wid);row=dict(work_id=wid,observed_phase=view['observed_phase'],revision=view['revision'],armed=False)
            if wid in selected:
                _,path,a=load_arm(registry,wid);index,_,after,last,pending=history(path,a)
                row.update(armed=True,slices=index-1,last_reason=last['reason'] if last else None,pending_slice_sha256=pending['sha256'] if pending else None,frontier_matches=binding(view)==after)
            out.append(row)
        except Exception as exc:out.append(dict(work_id=wid,observed_phase='inspection_blocked',error_type=type(exc).__name__))
    return out


def sweep(registry,*,steps=8):
    out=[]
    for wid in enrolled(registry):
        try:out.append(tick(registry,wid,steps=steps))
        except Exception as exc:out.append(dict(work_id=wid,reason='host_blocked',error_type=type(exc).__name__))
    return out


def serve(registry,*,sweeps=120,poll_seconds=5,steps=8,emit=print,sleep=time.sleep):
    j.require(type(sweeps) is int and 1<=sweeps<=10000 and type(poll_seconds) is int and 1<=poll_seconds<=300 and type(steps) is int and 1<=steps<=16,'HOST_SERVICE_BOUNDS')
    registry,_=r.base(registry)
    # One service loop, while registry/root locks are released between slices.
    # Lock in separate directory: registry owner can still register/arm/revoke.
    loop=registry/'host-loop-v1';loop.mkdir(exist_ok=True);r.safe_path(loop)
    with rt.owner(loop):
        for index in range(sweeps):
            emit(dict(sweep=index+1,works=sweep(registry,steps=steps)))
            if index+1<sweeps:sleep(poll_seconds)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('arm','tick','sweep','serve','reconcile','status'));a.add_argument('--registry',type=Path,required=True);a.add_argument('--work');a.add_argument('--session-sha256');a.add_argument('--intent-sha256');a.add_argument('--previous-owner-stopped',action='store_true');a.add_argument('--steps',type=int,default=8);a.add_argument('--sweeps',type=int,default=120);a.add_argument('--poll-seconds',type=int,default=5);x=a.parse_args(argv)
    emit=lambda v:print(json.dumps(v,ensure_ascii=False),flush=True)
    if x.action=='arm':
        rec=r.entry(x.registry,x.work);s,*_=r.load_session(rec['root']);j.require(x.session_sha256==rec['session_sha256'],'HOST_EXACT_FRESH_APPROVAL')
        print(json.dumps(s,ensure_ascii=False,indent=2),flush=True);print('WARNING: up to two bounded remote experiments on pinned DW89 infrastructure; review scope and budget.' if rec['kind']=='reviewed-research' else 'WARNING: local candidate execution in a pinned Docker image; tracked snapshot and output may contain private source; review full tracked contents, recipe and scope. No publication.' if rec['kind']=='project-execution' else 'WARNING: candidate code can run in CI. Draft branches only; no merge. Selected source is sent to the configured model. CI (including other triggered workflows) may run candidate code. Review repository identity, visibility, scope and CI credentials before approval.',flush=True)
        challenge='START '+x.session_sha256;j.require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED');emit(arm(x.registry,x.work,x.session_sha256))
    elif x.action=='status':emit(inspect(x.registry))
    elif x.action=='tick':emit(tick(x.registry,x.work,steps=x.steps))
    elif x.action=='sweep':emit(sweep(x.registry,steps=x.steps))
    elif x.action=='reconcile':emit(reconcile(x.registry,x.work,x.intent_sha256,previous_owner_stopped=x.previous_owner_stopped))
    else:serve(x.registry,sweeps=x.sweeps,poll_seconds=x.poll_seconds,steps=x.steps,emit=emit)


if __name__=='__main__':main()

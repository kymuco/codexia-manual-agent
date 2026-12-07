"""Bounded native-cognition smoke CLI. Only fixture calculations; no GitHub effects.
Prepare reads two operator-created chats. Start explicitly approves exact scope.
Resume is receipt-only for handed-off turns; missing receipt blocks, never resends.
"""
import argparse
import json
from pathlib import Path
import time

from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from tools import dw92a_native_cognition_v1 as n, dw92a_iterative_work_v1 as p
from tools import dw92a_fixture_host_v1 as f, dw89_program_v1 as j, dw84_host_composition_v1 as h
from tools import dw85_standalone_driver_v1 as rt, dw87d_live_smoke_cli_v1 as live

SCHEMA='codexia.dw92a.native-smoke-session.v1'
MARKERS={'worker':'CODEXIA_DW92A_WORKER_READY','controller':'CODEXIA_DW92A_CONTROLLER_READY'}

def provider(kind):return p.Provider(p.FixtureProfile(kind,'native-smoke-v1'))

def create(root,kind,scope,*,now=None):
    root=Path(root).resolve();j.require(not root.exists(),'NATIVE_ROOT_EXISTS')
    now=int(time.time()) if now is None else now
    root.mkdir(parents=True,exist_ok=False);store=SqliteWorkStore(root/'work.sqlite3');v=provider(kind)
    wid=h.ComposedWorkHost(store=store,selector=v.selector,plugin_service=v).start(objective=v.profile.objective,source_id='dw92a-native:'+root.name)['work']['work_id']
    cfg=n.config_for(store,v,wid,scope,budget=j.Budget(8,4,4,2,0),created=now,expires=now+7200)
    body=dict(schema=SCHEMA,kind=kind,work_id=wid,scope=scope,config=cfg)
    session=dict(body,session_sha256=j.digest(body));rt.write_new(root/'session.json',session);return session

def load(root):
    root=Path(root).resolve();session=rt.read_json(root/'session.json')
    j.require(set(session)=={'schema','kind','work_id','scope','config','session_sha256'} and session['schema']==SCHEMA and j.digest({k:v for k,v in session.items() if k!='session_sha256'})==session['session_sha256'],'NATIVE_SESSION_CHANGED')
    path=root/'work.sqlite3';j.require(path.is_file() and not path.is_symlink(),'NATIVE_WORKSTORE_MISSING')
    store=SqliteWorkStore(path);v=provider(session['kind']);cfg=session['config'];wid=session['work_id']
    j.require(n.config_for(store,v,wid,session['scope'],budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires'])==cfg,'NATIVE_SESSION_SCOPE_CHANGED')
    return session,store,v

def status(root):
    s,store,v=load(root);wid=s['work_id'];path=f.Host.ledger_path(store,wid);ev=store.events(wid);snap=store.snapshot(wid);completion=project_work_completion(ev)
    result=dict(work_id=wid,state=snap.state.value,revision=snap.revision,roles=len(project_role_runs(ev)),native_handoffs=len(project_cognition_handoffs(ev)),completion_id=completion.completion_id if completion else None,grant_admitted=path.is_file(),session_sha256=s['session_sha256'])
    if path.is_file():
        ledger=j.Journal(path,s['config']);result.update(usage=ledger.usage(),revoked=ledger.events()[-1]['kind']=='stop',expired=time.time()>=s['config']['expires'])
    return result

def transport_for(store,scope):
    if scope['mode']=='cwa-unified-live':
        from tools import dw92d_native_transport_v1 as unified
        settings=scope['transport'];unified.check_settings(settings)
        return unified.Transport(store,settings),lambda cid:unified.latest(settings,cid)[0]
    j.require(scope['mode']=='supervisor-live','LIVE_MODE_REQUIRED');settings=scope['transport'];rt.check_live_settings(settings)
    history=rt.LazyHistory(settings['auth_file']);return live.LiveTransport(store,settings,history),lambda cid:live.latest(history.get(),cid)[0]

def run(root,action,*,transport,latest,approved=None):
    s,store,v=load(root);wid=s['work_id'];cfg=s['config'];scope=s['scope'];path=f.Host.ledger_path(store,wid)
    if action=='start':
        j.require(approved==s['session_sha256'] and not path.exists(),'EXACT_NEW_SESSION_APPROVAL_REQUIRED')
        j.require(all(latest(a['conversation_id'])==a for a in scope['anchors'].values()),'NATIVE_INITIAL_ANCHOR_CHANGED')
        host=n.NativeHost.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,transport=transport,latest=latest)
    else:
        j.require(action=='resume' and path.is_file(),'NATIVE_RESUME_REQUIRES_EXISTING_GRANT')
        host=n.NativeHost(store,v,wid,j.Journal(path,cfg),scope=scope,transport=transport,latest=latest)
    # Finite host advancement; no external retry and no additional grant.
    for _ in range(4):
        out=host.drive(max_steps=64)
        if out['reason']!='bound_exhausted':break
    completion=project_work_completion(store.events(wid))
    if completion is not None:host.revoke()
    return dict(reason=out['reason'],**status(root))

def emit(x):print(json.dumps(x,ensure_ascii=False,indent=2),flush=True)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('prepare','start','resume','status','revoke'));parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--worker');parser.add_argument('--controller');parser.add_argument('--supervisor-file',type=Path);parser.add_argument('--auth-file',type=Path);parser.add_argument('--kind',choices=('research','development'),default='research');parser.add_argument('--previous-owner-stopped',action='store_true')
    a=parser.parse_args(argv);root=a.root.resolve()
    if a.action=='prepare':
        j.require(all((a.worker,a.controller,a.supervisor_file,a.auth_file)) and not root.exists(),'PREPARE_INPUT_REQUIRED')
        settings=dict(supervisor_file=str(a.supervisor_file.resolve(strict=True)),supervisor_sha256=live.SUP,auth_file=str(a.auth_file.resolve(strict=True)))
        rt.check_live_settings(settings);history=rt.LazyHistory(settings['auth_file']);anchors={}
        for role,cid in (('worker',a.worker),('controller',a.controller)):
            anchor,text=live.latest(history.get(),live.chat_id(cid));j.require(text.strip()==MARKERS[role],'READY_MARKER_MISMATCH:'+role);anchors[role]=anchor
        j.require(anchors['worker']['conversation_id']!=anchors['controller']['conversation_id'],'NATIVE_CHAT_COLLISION')
        scope=dict(mode='supervisor-live',anchors=anchors,transport=settings,reasoning_effort='high');s=create(root,a.kind,scope);emit(s);print('PREPARED_NO_SENDS_NO_GRANT');return
    j.require(not any((a.worker,a.controller,a.supervisor_file,a.auth_file)),'PREPARE_OPTIONS_ONLY')
    if a.action=='status':emit(status(root));return
    with rt.owner(root):
        s,store,v=load(root);path=f.Host.ledger_path(store,s['work_id'])
        if a.action=='revoke':
            challenge='REVOKE '+s['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'REVOCATION_DECLINED');j.Journal(path,s['config']).stop('NATIVE_OPERATOR_REVOKED');emit(status(root));return
        t,latest=transport_for(store,s['scope']);approved=None
        if a.action=='start':
            emit(s);challenge='START '+s['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED');approved=s['session_sha256']
        else:j.require(a.previous_owner_stopped,'CONFIRM_PREVIOUS_SENDER_AND_OBSERVER_STOPPED')
        emit(run(root,a.action,transport=t,latest=latest,approved=approved))

if __name__=='__main__':main()

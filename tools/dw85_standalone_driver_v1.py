"""DW8.5.3: bounded local CLI over the existing Unified Pack and reconciliation.
No new semantic engine, no grant renewal, no replay. Trusted local operator only.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from uuid import UUID

from tools import dw85_external_reconciliation_v1 as ext
from tools import dw83a_supervisor_cognition_v1 as supervisor
from tools import dw6_github_pr_gate_v1 as gate
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.standalone_work import StandaloneWorkSurface

u,p=ext.u,ext.p
SCHEMA='codexia.dw853.session.v1'
CONFIG_SCHEMA='codexia.dw853.config.v1'
CONFIG_SCHEMA_V2='codexia.dw861.config.v2'
CONFIG_SCHEMA_V3='codexia.dw862.config.v3'

class DriverStop(RuntimeError): pass

def require(ok,reason):
    if not ok: raise DriverStop(reason)

def sha(raw): return hashlib.sha256(raw).hexdigest()
def canonical(v): return p.canonical(v)

def read_json(path):
    require(path.is_file() and not path.is_symlink(),'MISSING_OR_REDIRECTED_JSON')
    with path.open('rb') as f: raw=f.read(262145)
    require(len(raw)<=262144,'JSON_TOO_LARGE')
    def pairs(items):
        out={}
        for k,v in items:
            require(k not in out,'DUPLICATE_JSON_KEY'); out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(DriverStop('NONFINITE_JSON')))

def write_new(path,value):
    raw=(canonical(value)+'\n').encode('utf-8')
    with path.open('xb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
    require(path.read_bytes()==raw,'SESSION_READBACK_FAILED')

class _ClosingConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try: return super().__exit__(*args)
        finally: self.close()

class RuntimeStore(SqliteWorkStore):
    """Host-local connection lifetime fix; no core code or schema change."""
    def __init__(self,path,*,existing=False):
        self.existing=existing
        if existing: require(Path(path).is_file() and not Path(path).is_symlink(),'WORK_STORE_MISSING')
        super().__init__(path)
    def _initialize(self):
        if not self.existing: super()._initialize()
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=30,factory=_ClosingConnection)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db

@contextmanager
def owner(root):
    """OS advisory lock; crash releases lock, NOT proof child processes stopped."""
    path=root/'owner.lock'
    require(not path.is_symlink(),'OWNER_LOCK_REDIRECTED')
    with path.open('a+b') as f:
        if path.stat().st_size==0: f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc: raise DriverStop('WORK_OWNER_BUSY') from exc
        try: yield
        finally:
            f.seek(0)
            if os.name=='nt': msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(f.fileno(),fcntl.LOCK_UN)

def provider_for(config):
    require(type(config) is dict,'INVALID_CONFIG')
    fields={'schema','objective','development','research','authority','runtime','transport'}
    schema=config.get('schema')
    require((schema==CONFIG_SCHEMA and set(config)==fields) or (schema==CONFIG_SCHEMA_V2 and set(config)==fields|{'role_format'} and config['role_format']==u.decoder.ESCAPE) or (schema==CONFIG_SCHEMA_V3 and set(config)==fields|{'role_format','deployment_mode'} and config['role_format']==u.decoder.ESCAPE and config['deployment_mode']==u.SPLIT_MAIN),'INVALID_CONFIG')
    require(type(config['objective']) is str and 0<len(config['objective'])<=4096,'INVALID_OBJECTIVE')
    dev=dict(config['development']); dev['paths']=tuple(dev['paths']); scope=u.dev.DevelopmentScope(**dev)
    probe=dict(config['research']); probe['candidates_json']=canonical(probe.pop('candidates')); probe=p.ProbeScope(**probe)
    provider=u.UnifiedProvider(scope,probe,role_format=config.get('role_format',u.decoder.STRICT),deployment_mode=config.get('deployment_mode',u.SAME_REF))
    require(len({x['actor'] for x in probe.candidates})==1,'ACTOR_CHANGED_ACROSS_CANDIDATES')
    auth=config['authority']; require(set(auth)=={'worker_conversation','worker_parent','controller_conversation','controller_parent','max_observations','expires_unix','reasoning_effort'},'INVALID_AUTH_CONFIG')
    for k in ('worker_conversation','worker_parent','controller_conversation','controller_parent'):
        require(type(auth[k]) is str and str(UUID(auth[k]))==auth[k],'INVALID_CHAT_OR_PARENT')
    require(auth['worker_conversation']!=auth['controller_conversation'],'CHAT_COLLISION')
    require(type(auth['max_observations']) is int and 1<=auth['max_observations']<=scope.max_observations and type(auth['expires_unix']) is int and auth['expires_unix']>0 and auth['reasoning_effort'] in ('medium','high'),'INVALID_AUTH_LIMIT')
    runtime=config['runtime']; require(set(runtime)=={'poll_seconds','max_steps','max_seconds'},'INVALID_RUNTIME_CONFIG')
    for k,lo,hi in [('poll_seconds',15,300),('max_steps',8,512),('max_seconds',60,14400)]:
        require(type(runtime[k]) is int and lo<=runtime[k]<=hi,'INVALID_RUNTIME_LIMIT:'+k)
    t=config['transport']; require(set(t)=={'auth_file','supervisor_file','supervisor_sha256'},'INVALID_TRANSPORT_CONFIG')
    require(all(type(t[k]) is str and Path(t[k]).is_absolute() for k in ('auth_file','supervisor_file')),'ABSOLUTE_TRANSPORT_PATH_REQUIRED')
    require(type(t['supervisor_sha256']) is str and len(t['supervisor_sha256'])==64 and all(c in '0123456789abcdef' for c in t['supervisor_sha256']),'INVALID_SUPERVISOR_DIGEST')
    return provider

def prepare_session(root,config):
    root=Path(root).resolve(); provider=provider_for(config)
    require(time.time()<config['authority']['expires_unix'],'GOAL_EXPIRED')
    root.mkdir(parents=True,exist_ok=False)
    with owner(root):
        store=RuntimeStore(root/'work.sqlite3')
        wid=u.h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective=config['objective'],source_id='dw853:'+sha(canonical(config).encode()))['work']['work_id']
        grant=u.UnifiedGrant.for_work(store,wid,provider,**config['authority'])
        body=dict(schema=SCHEMA,config=config,grant=asdict(grant),grant_digest=grant.digest)
        session={**body,'session_digest':sha(canonical(body).encode())}
        write_new(root/'session.json',session)
        return session

def load_session(root):
    root=Path(root).resolve(); session=read_json(root/'session.json')
    require(type(session) is dict and set(session)=={'schema','config','grant','grant_digest','session_digest'} and session['schema']==SCHEMA,'INVALID_SESSION')
    body={k:v for k,v in session.items() if k!='session_digest'}
    require(sha(canonical(body).encode())==session['session_digest'],'SESSION_DIGEST_CHANGED')
    provider=provider_for(session['config']); grant=u.UnifiedGrant(**session['grant'])
    require(grant.digest==session['grant_digest'] and grant.store_path==str(root/'work.sqlite3'),'SESSION_GRANT_CHANGED')
    store=RuntimeStore(root/'work.sqlite3',existing=True)
    expected=u.UnifiedGrant.for_work(store,grant.work_id,provider,**session['config']['authority'])
    require(expected==grant and store.snapshot(grant.work_id).work.objective==session['config']['objective'],'SESSION_WORK_CHANGED')
    return session,store,provider,grant

def admit_session(root,approval):
    session,store,provider,grant=load_session(root)
    require(approval==session['session_digest'],'EXACT_SESSION_APPROVAL_REQUIRED')
    require(not u.UnifiedAuthority.ledger_path(store,grant.work_id).exists(),'GOAL_ALREADY_ADMITTED_USE_RESUME')
    require(time.time()<grant.expires_unix,'GOAL_EXPIRED')
    write_new(Path(root)/'approval.json',dict(session_digest=approval,grant_digest=grant.digest))
    return u.UnifiedAuthority.admit(store,provider,grant,approved_digest=grant.digest)

def open_authority(root):
    session,store,provider,grant=load_session(root)
    require(read_json(Path(root)/'approval.json')==dict(session_digest=session['session_digest'],grant_digest=grant.digest),'SESSION_APPROVAL_CHANGED')
    return session,u.UnifiedAuthority(store,provider,grant)

def status(root):
    session,store,provider,grant=load_session(root)
    view=StandaloneWorkSurface(store).status(grant.work_id)
    ledger=u.UnifiedAuthority.ledger_path(store,grant.work_id)
    auth=open_authority(root)[1].status() if ledger.exists() else None
    return dict(session_digest=session['session_digest'],authority=auth,work=view)

def revoke(root,approval):
    session,auth=open_authority(root)
    require(approval==session['session_digest'],'EXACT_SESSION_REVOCATION_REQUIRED')
    auth.revoke(); return auth.status()

class LazyHistory:
    def __init__(self,auth_file): self.auth_file=auth_file; self.client=None
    def get(self):
        if self.client is None:
            from tools.dw_codexia_controller_command_v1 import _client
            self.client=_client(self.auth_file)
        return self.client
    def get_messages(self,*args,**kwargs): return self.get().get_messages(*args,**kwargs)

class LiveCognition:
    def __init__(self,auth,history,settings): self.auth,self.history,self.settings=auth,history,settings
    def send_once(self,grant,prompt):
        store=self.auth.store; ev=store.events(grant.work_id)
        roles=[r for r in u.project_role_runs(ev) if r.request_id==grant.request_id and r.state is u.RoleRunState.REQUESTED]
        require(len(roles)==1,'LIVE_REQUEST_FRONTIER_CHANGED')
        service=u.RoleCognitionMaterializationService(store=store,instructions=self.auth.provider,context=u.UnifiedContext(store,grant.work_id,self.auth.provider))
        request=service.rematerialize_request(work_id=grant.work_id,role_run_id=roles[0].run.role_run_id).request
        ledger=u.SingleTurnCognitionAuthority(u.SingleTurnCognitionAuthority.ledger_path(store,request.request_id),store)
        path=Path(self.settings['supervisor_file']); require(path.is_file() and not path.is_symlink() and sha(path.read_bytes())==self.settings['supervisor_sha256'],'SUPERVISOR_CHANGED')
        require(Path(self.settings['auth_file']).is_file(),'AUTH_FILE_MISSING')
        return supervisor.SupervisorCognitionTransport(store=store,request=request,authority=ledger,client=self.history.get(),supervisor_file=path,auth_file=self.settings['auth_file']).send_once(grant,prompt)

def check_live_settings(settings):
    path=Path(settings['supervisor_file'])
    require(path.is_file() and not path.is_symlink() and sha(path.read_bytes())==settings['supervisor_sha256'],'SUPERVISOR_CHANGED')
    require(Path(settings['auth_file']).is_file(),'AUTH_FILE_MISSING')

def live_driver(session,auth):
    settings=session['config']['transport']
    history=LazyHistory(settings['auth_file']); transport=LiveCognition(auth,history,settings)
    def gh(_): return gate.GhApi()
    apis={ext.pub.OPERATION:gh,ext.rep.OPERATION:gh,ext.ci.OPERATION:gh,u.r.preview.OPERATION:gh,ext.d.OPERATION:ext.d.GitHubDispatchApi,ext.o.OPERATION:ext.o.GitHubRunObservationApi,ext.a.OPERATION:ext.a.GitHubArtifactEvidenceApi}
    return ext.ReconcilingDriver(auth,transports={p.WORKER:transport,p.CONTROLLER:transport},apis=apis,read_apis={ext.pub.OPERATION:gh,ext.rep.OPERATION:gh,ext.d.OPERATION:ext.d.GitHubDispatchApi},history_client=history)

def has_handoff(events):
    caps={n.need.need_id for n in u.project_capability_needs(events) if n.state is u.CapabilityNeedState.PENDING}
    roles={r.request_id for r in u.project_role_runs(events) if r.state is u.RoleRunState.REQUESTED}
    return any(h.need_id in caps for h in u.project_capability_handoffs(events)) or any(h.request_id in roles for h in u.project_cognition_handoffs(events))

def poll_delay(events,interval,now):
    caps=u.project_capability_needs(events)
    # Pending Need may already be admitted after the previous observation.
    latest=next((n for n in reversed(caps) if n.outcome is not None),None)
    if latest is None or latest.state is not u.CapabilityNeedState.SUCCEEDED: return 0
    ob=latest.outcome.observation
    pending=(latest.need.binding==ext.ci.BINDING and ob['ci']['status'] in ('CI_PENDING','CI_NOT_OBSERVED')) or (latest.need.binding==ext.o.BINDING and not ob['terminal'])
    if not pending: return 0
    event=next(e for e in events if e.event_id==latest.outcome.outcome_id)
    # Canonical admission time, not a volatile timer or remote timestamp.
    elapsed=max(0,now-datetime.fromisoformat(event.created_at).timestamp())
    return max(0,interval-elapsed)

def run_loop(auth,driver,limits,*,sleep=time.sleep,clock=time.monotonic,wall=time.time,emit=lambda _:None):
    """Bounded foreground caller. Deadlines are checked BETWEEN synchronous slices."""
    used=0; deadline=clock()+limits['max_seconds']; wid=auth.grant.work_id; store=auth.store
    def end(reason):
        snap=store.snapshot(wid)
        return dict(reason=reason,steps_used=used,revision=snap.revision,work_id=wid,work_state=snap.state.value,reservations=dict(Counter(r['kind'] for r in auth.status()['reservations'])))
    while True:
        if used>=limits['max_steps'] or clock()>=deadline: return end('invocation_bound')
        ev=store.events(wid); before=store.snapshot(wid); pending=has_handoff(ev); state=auth.status()
        if (state['revoked'] or state['expired']) and not pending: return end('authority_inactive')
        if not pending:
            delay=poll_delay(ev,limits['poll_seconds'],wall())
            if delay>0:
                emit(dict(reason='poll_wait',seconds=round(delay,2),revision=before.revision))
                # Check revoke/deadline regularly while waiting. No network.
                sleep(min(delay,2,max(0,deadline-clock()))); continue
        # Recovery gets a separate one-step slice, so a recovered pending
        # observation cannot immediately trigger another remote observation.
        bound=1 if pending else min(8,limits['max_steps']-used)
        if not pending and bound<2: return end('invocation_bound')
        out=driver.drive(max_steps=bound); count=out['steps_used']
        require(type(count) is int and 0<=count<=bound,'DRIVER_STEP_BOUND_CHANGED')
        used+=count; after=store.snapshot(wid); reason=out['reason']
        emit(dict(reason=reason,steps_used=used,revision=after.revision))
        if reason not in ('bound_exhausted','observation_pending'): return end(reason)
        if after.revision<=before.revision: return end('no_progress')

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','start','resume','status','revoke'))
    parser.add_argument('--root',required=True,type=Path); parser.add_argument('--config',type=Path)
    parser.add_argument('--previous-owner-stopped',action='store_true')
    args=parser.parse_args(argv); root=args.root.resolve()
    require((args.action=='prepare')==(args.config is not None),'CONFIG_ONLY_ON_PREPARE')
    require(args.action=='resume' or not args.previous_owner_stopped,'RESUME_FLAG_ONLY')
    def emit(v): print(json.dumps(v,ensure_ascii=False,sort_keys=True),flush=True)
    if args.action=='prepare': emit(prepare_session(root,read_json(args.config))); return
    if args.action=='status': emit(status(root)); return
    if args.action=='revoke':
        session,auth=open_authority(root); challenge='REVOKE '+session['session_digest'][:12]
        require(input('Type '+challenge+': ').strip()==challenge,'REVOCATION_DECLINED'); emit(revoke(root,session['session_digest'])); return
    os.environ['GH_HOST']='github.com'; os.environ['GH_PROMPT_DISABLED']='1'
    with owner(root):
        session,store,provider,grant=load_session(root)
        if args.action=='start':
            require(not u.UnifiedAuthority.ledger_path(store,grant.work_id).exists(),'GOAL_ALREADY_ADMITTED_USE_RESUME')
            require(not (root/'approval.json').exists(),'APPROVAL_ALREADY_RECORDED_INSPECT')
            check_live_settings(session['config']['transport'])
            print(json.dumps(session,ensure_ascii=False,indent=2),flush=True)
            challenge='START '+session['session_digest'][:12]
            require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED')
            auth=admit_session(root,session['session_digest'])
        else:
            require(args.previous_owner_stopped,'CONFIRM_PREVIOUS_SENDER_AND_OBSERVER_STOPPED')
            session,auth=open_authority(root)
        driver=live_driver(session,auth)
        emit(run_loop(auth,driver,session['config']['runtime'],emit=emit))

if __name__=='__main__': main()

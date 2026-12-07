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

from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research, dw92d_project_execution_v1 as project_exec, dw92e_developer_session_v2 as developer

SCHEMA='codexia.dw92c.registry-entry.v1'
REGISTRY='codexia.dw92c.registry.v1'


def safe_path(path):
    p=Path(path).absolute()
    j.require(p==p.resolve(strict=True),'REGISTRY_REDIRECTED_PATH')
    for part in (p,*p.parents):
        s=part.lstat()
        j.require(not stat.S_ISLNK(s.st_mode) and not (getattr(s,'st_file_attributes',0)&0x400),'REGISTRY_REPARSE_PATH')
    return p


class Closing(sqlite3.Connection):
    def __exit__(self,*args):
        try:return super().__exit__(*args)
        finally:self.close()


class ReadStore(SqliteWorkStore):
    def __init__(self,path):
        self.path=safe_path(path)
        j.require(self.path.is_file(),'REGISTRY_STORE_MISSING')
    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5,factory=Closing)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        return db


class ReadJournal(j.Journal):
    def tx(self):
        raise j.Blocked('REGISTRY_READ_ONLY')
    def __init__(self,path,config):
        self.path=safe_path(path);self.config=config;self.id=j.digest(config);self.budget=j.Budget(**config['budget'])
    def events(self):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN');return self._read(db)


def identity(wid):
    j.require(type(wid) is str and str(UUID(wid))==wid,'REGISTRY_WORK_ID');return wid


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
    elif s['schema'] in (project_exec.SCHEMA,developer.SCHEMA):
        module=developer if s['schema']==developer.SCHEMA else project_exec
        v=module.validate(s,store);expected=cfg
        path=module.host.Host.ledger_path(store,wid);kind='project-execution'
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
    if kind=='project-execution':
        out.update(project=s['profile']['project'],repository=s['profile']['project'],commit=s['profile']['pin']['commit'],project_attempts=[],source_reads=0)
        for n in caps:
            if n.state is not CapabilityNeedState.SUCCEEDED:continue
            obs=dev.old.plain(n.outcome.observation)
            if n.need.binding==module.p.READ:out['source_reads']+=1
            if n.need.binding==module.p.TEST:
                if 'result' in obs:out['project_attempts'].append(dict(attempt=obs['attempt'],exit_code=obs['result']['exit_code'],candidate_sha256=obs['candidate']['tree_sha256'],output_sha256=obs['result']['output_sha256']))
                else:out['project_attempts'].append(dict(error=obs['error']))
    if path.exists() or path.is_symlink():
        ledger=ReadJournal(path,s['config']);rows=ledger.events();keys=lambda kind:{x['data']['key'] for x in rows if x['kind']==kind};cps=keys('checkpoint')
        out.update(grant_admitted=True,revoked=rows[-1]['kind']=='stop',usage=ledger._usage(rows),pending_intents=sorted(keys('intent')-keys('receipt')),pending_post_intents=sorted(k for k in cps if ('/write/' in k or (kind=='reviewed-research' and '/dispatch/' in k) or (kind=='project-execution' and '/container/' in k)) and k.endswith('/intent') and k.removesuffix('/intent')+'/receipt' not in cps))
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


def init(registry,pilots):
    pilots=safe_path(pilots);j.require(pilots.is_dir(),'REGISTRY_PILOTS_REQUIRED');registry=Path(registry).absolute()
    j.require(not registry.exists() and not registry.is_symlink() and safe_path(registry.parent)==registry.parent and not registry.is_relative_to(pilots),'REGISTRY_NEW_ROOT_REQUIRED')
    registry.mkdir();rt.write_new(registry/'registry.json',dict(schema=REGISTRY,pilots=str(pilots)));return registry


def base(registry):
    registry=safe_path(registry);m=rt.read_json(safe_path(registry/'registry.json'));j.require(set(m)=={'schema','pilots'} and m['schema']==REGISTRY,'REGISTRY_METADATA');return registry,safe_path(m['pilots'])


def entry(registry,wid):
    registry,pilots=base(registry);wid=identity(wid);r=rt.read_json(safe_path(registry/(wid+'.json')))
    j.require(set(r)=={'schema','work_id','root','session_sha256','kind','entry_sha256'} and r['schema']==SCHEMA and r['work_id']==wid and r['entry_sha256']==j.digest({k:v for k,v in r.items() if k!='entry_sha256'}),'REGISTRY_ENTRY_CHANGED')
    root=safe_path(r['root']);j.require(root.is_relative_to(pilots) and root!=pilots,'REGISTRY_ROOT_SCOPE')
    s,_,_,kind,_=load_session(root);j.require(s['work_id']==wid and s['session_sha256']==r['session_sha256'] and kind==r['kind'],'REGISTRY_BINDING_CHANGED');return r


def ids(registry):
    registry,_=base(registry);return sorted(identity(p.stem) for p in registry.glob('*.json') if p.name!='registry.json')


def register(registry,root,approval):
    registry,pilots=base(registry);root=safe_path(root);j.require(root.is_relative_to(pilots) and root!=pilots,'REGISTRY_ROOT_SCOPE')
    with rt.owner(registry):
        s,_,_,kind,_=load_session(root);wid=s['work_id'];j.require(approval==s['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
        body=dict(schema=SCHEMA,work_id=wid,root=str(root),session_sha256=approval,kind=kind);record=dict(body,entry_sha256=j.digest(body));path=registry/(wid+'.json')
        if path.exists() or path.is_symlink():j.require(entry(registry,wid)==record,'REGISTRY_ID_CONFLICT');return record
        # Permanent distinct chat lanes among enrolled sessions, even terminal ones.
        chats={a['conversation_id'] for a in s['scope']['anchors'].values()}
        for other in ids(registry):
            prior=entry(registry,other);old,*_=load_session(prior['root']);j.require(not chats.intersection(a['conversation_id'] for a in old['scope']['anchors'].values()),'REGISTRY_CHAT_COLLISION')
        rt.write_new(path,record);return record


def status(registry,wid,*,timeline=False):return inspect(entry(registry,wid)['root'],timeline=timeline)


def invoke(registry,wid,action,*,approval,previous_owner_stopped=False):
    """Route to the established CLI; the registry cannot admit an effect itself."""
    j.require(action in ('start','advance','revoke'),'REGISTRY_ACTION')
    registry,_=base(registry)
    with rt.owner(registry):
        r=entry(registry,wid);root=r['root'];s,_,_,_,module=load_session(root);view=inspect(root)
        j.require(approval==r['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
        j.require(s['scope']['mode'] in ('supervisor-live','cwa-unified-live') and s.get('effect_mode','github-live') in ('github-live','local-project-live'),'REGISTRY_LIVE_ONLY')
        if action=='start':j.require(view['observed_phase']=='approval_required','REGISTRY_NOT_STARTABLE')
        else:j.require(view['grant_admitted'],'REGISTRY_NO_GRANT')
        if action=='advance':
            j.require(previous_owner_stopped,'REGISTRY_CONFIRM_PREVIOUS_OWNER_STOPPED')
            # Terminal status is returned locally without touching provider.
            if view['observed_phase']=='completed' and view['revoked']:return view
        if action=='revoke' and view['revoked']:return view
        if module in (adaptive,research,project_exec):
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

"""Persistent bounded service for explicitly armed Work sessions.

Trusted adapters supply registry observation and executor construction. Slice
records remain operational fences, not a second Work lifecycle or authority.
"""
from pathlib import Path
import time

from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.local_storage import read_json, write_new, owner
from codexia_manual_agent.standalone_host.registry_storage import base as registry_base, safe_path, identity


SCHEMA='codexia.dw92c.host-arm.v1'
SLICE='codexia.dw92c.host-slice.v1'
MAX_SLICES=256


def sealed(body):return dict(body,sha256=j.digest(body))


def read(path):
    x=read_json(safe_path(path));j.require(type(x) is dict and x.get('sha256')==j.digest({k:v for k,v in x.items() if k!='sha256'}),'HOST_RECORD_CHANGED');return x


def directory(registry,wid,*,create=False):
    registry,_=registry_base(registry);root=registry/'host-v1';path=root/identity(wid)
    if create:
        root.mkdir(exist_ok=True);safe_path(root);path.mkdir(exist_ok=False)
    return safe_path(path)


def binding(view):
    # Clock-dependent expiry is not a mutation of a canonical frontier.
    return {k:view[k] for k in ('work_id','session_sha256','state','revision','head_digest','yield_kind','completion_id','attention_id','grant_admitted','revoked','usage','pending_intents','pending_post_intents','role_handoffs_unresolved','capability_handoffs_unresolved')}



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



class PersistentHost:
    """Serial Work service using the existing registry and exact authority."""

    def __init__(self, registry_api, runtime_factory, *, write_record=write_new, owner_lock=owner):
        self.registry=registry_api
        self.runtime_factory=runtime_factory
        self.write_record=write_record
        self.owner_lock=owner_lock

    def load_arm(self,registry,wid):
        record=self.registry.entry(registry,wid);path=directory(registry,wid);a=read(path/'arm.json')
        j.require(set(a)=={'schema','work_id','session_sha256','initial','sha256'} and a['schema']==SCHEMA and a['work_id']==wid and a['session_sha256']==record['session_sha256'],'HOST_ARM_CHANGED')
        return record,path,a


    def arm(self,registry,wid,approval):
        registry,_=registry_base(registry)
        with self.owner_lock(registry):
            record=self.registry.entry(registry,wid);root=Path(record['root'])
            with self.owner_lock(root):
                view=self.registry.inspect(root);j.require(record['kind'] in ('reviewed-draft','adaptive-development','reviewed-research') and approval==record['session_sha256'] and view['observed_phase']=='approval_required','HOST_EXACT_FRESH_APPROVAL')
                session,*_=self.registry.load_session(root);j.require(session['effect_mode']=='github-live' and session['scope']['mode'] in ('supervisor-live','cwa-unified-live'),'HOST_LIVE_ONLY')
                # Reserve directory BEFORE admitting authority. Interrupted arm cannot
                # be silently repeated; serve requires the final arm record.
                path=directory(registry,wid,create=True)
                self.runtime_factory(root,admit=True,approved=approval)
                view=self.registry.inspect(root);j.require(view['observed_phase']=='active_observed','HOST_ARM_NOT_ACTIVE')
                a=sealed(dict(schema=SCHEMA,work_id=wid,session_sha256=approval,initial=binding(view)));self.write_record(path/'arm.json',a)
                return dict(work_id=wid,armed=True,session_sha256=approval,model_sends=0,github_writes=0)


    def tick(self,registry,wid,*,steps=8):
        j.require(type(steps) is int and 1<=steps<=16,'HOST_STEP_BOUND');registry,_=registry_base(registry)
        with self.owner_lock(registry):
            record,path,a=self.load_arm(registry,wid);root=Path(record['root'])
            with self.owner_lock(root):
                index,prior,after,last,pending=history(path,a);view=self.registry.inspect(root)
                if pending:return dict(work_id=wid,reason='slice_recovery_required',intent_sha256=pending['sha256'])
                if view['observed_phase']!='active_observed':return dict(work_id=wid,reason=view['observed_phase'])
                if index>MAX_SLICES:return dict(work_id=wid,reason='slice_limit')
                if binding(view)!=after:return dict(work_id=wid,reason='frontier_changed_outside_host')
                if last and last['reason'] not in ('bound_exhausted','reconciled'):return dict(work_id=wid,reason='host_yielded',previous_reason=last['reason'])
                intent=sealed(dict(schema=SLICE,arm=a['sha256'],index=index,prior=prior,before=after,steps=steps));stem=f'{index:04d}'
                self.write_record(path/(stem+'.intent.json'),intent)
                # Exceptions deliberately leave a pending operational fence.
                h=self.runtime_factory(root);out=h.drive(max_steps=steps);view=self.registry.inspect(root)
                if view['observed_phase'] in ('completed','attention') and not view['revoked']:
                    h.revoke();view=self.registry.inspect(root)
                reason=out['reason']
                if reason=='bound_exhausted' and binding(view)==after:reason='no_progress'
                self.write_record(path/(stem+'.receipt.json'),sealed(dict(intent=intent['sha256'],reason=reason,after=binding(view))))
                return dict(work_id=wid,reason=reason,revision=view['revision'],observed_phase=view['observed_phase'],usage=view['usage'])


    def reconcile(self,registry,wid,approval,*,previous_owner_stopped=False):
        """Explicit offline recovery of the exact interrupted slice; never drive."""
        j.require(previous_owner_stopped,'HOST_CONFIRM_PREVIOUS_OWNER_STOPPED');registry,_=registry_base(registry)
        with self.owner_lock(registry):
            record,path,a=self.load_arm(registry,wid);root=Path(record['root'])
            with self.owner_lock(root):
                index,_,_,_,pending=history(path,a);j.require(pending is not None and approval==pending['sha256'],'HOST_EXACT_INTERRUPTED_SLICE')
                view=self.registry.inspect(root)
                _,store,_,_,_=self.registry.load_session(root);before=pending['before'];events=store.events(wid)
                j.require(view['revision']>=before['revision']>0 and events[before['revision']-1].event_digest==before['head_digest'],'HOST_RECOVERY_PREFIX_CHANGED')
                if view['observed_phase']=='recovery_required':
                    h=self.runtime_factory(root,recovery_only=True)
                    for _ in range(16):
                        if not h.recover():break
                    view=self.registry.inspect(root)
                j.require(view['observed_phase']!='recovery_required','HOST_UNRESOLVED_EFFECT_NO_REPLAY')
                if view['observed_phase'] in ('completed','attention') and not view['revoked']:
                    self.runtime_factory(root,recovery_only=True).revoke();view=self.registry.inspect(root)
                self.write_record(path/(f'{index:04d}.receipt.json'),sealed(dict(intent=pending['sha256'],reason='reconciled',after=binding(view))))
                return dict(work_id=wid,reason='reconciled',revision=view['revision'],observed_phase=view['observed_phase'])


    def enrolled(self,registry):
        registry,_=registry_base(registry);p=registry/'host-v1'
        if not p.exists() and not p.is_symlink():return []
        return sorted(identity(x.name) for x in safe_path(p).iterdir())


    def inspect(self,registry):
        out=[]
        selected=set(self.enrolled(registry))
        for wid in self.registry.ids(registry):
            try:
                view=self.registry.status(registry,wid);row=dict(work_id=wid,observed_phase=view['observed_phase'],revision=view['revision'],armed=False)
                if wid in selected:
                    _,path,a=self.load_arm(registry,wid);index,_,after,last,pending=history(path,a)
                    row.update(armed=True,slices=index-1,last_reason=last['reason'] if last else None,pending_slice_sha256=pending['sha256'] if pending else None,frontier_matches=binding(view)==after)
                out.append(row)
            except Exception as exc:out.append(dict(work_id=wid,observed_phase='inspection_blocked',error_type=type(exc).__name__))
        return out


    def sweep(self,registry,*,steps=8):
        out=[]
        for wid in self.enrolled(registry):
            try:out.append(self.tick(registry,wid,steps=steps))
            except Exception as exc:out.append(dict(work_id=wid,reason='host_blocked',error_type=type(exc).__name__))
        return out


    def observe_native(self,registry):
        from codexia_manual_agent.standalone_host import native_work
        out=[]
        for wid in self.registry.ids(registry):
            try:
                if self.registry.entry(registry,wid)['kind']==native_work.KIND:
                    out.append(native_work.observe_registered(registry,wid))
            except Exception as exc:
                out.append(dict(work_id=wid,state='native_observation_blocked',error_type=type(exc).__name__))
        return out

    def serve(self,registry,*,sweeps=120,poll_seconds=5,steps=8,emit=print,sleep=time.sleep,native_observation_only=False):
        j.require(type(sweeps) is int and 1<=sweeps<=10000 and type(poll_seconds) is int and 1<=poll_seconds<=300 and type(steps) is int and 1<=steps<=16,'HOST_SERVICE_BOUNDS')
        j.require(type(native_observation_only) is bool,'NATIVE_OBSERVER_MODE')
        if native_observation_only:
            j.require(sweeps<=120 and poll_seconds>=30,'NATIVE_OBSERVER_BOUNDS')
        registry,_=registry_base(registry)
        # One service loop, while registry/root locks are released between slices.
        # Lock in separate directory: registry owner can still register/arm/revoke.
        loop=registry/'host-loop-v1';loop.mkdir(exist_ok=True);safe_path(loop)
        with self.owner_lock(loop):
            for index in range(sweeps):
                if native_observation_only:
                    emit(dict(sweep=index+1,mode='native-observation-only',works=self.observe_native(registry)))
                else:
                    emit(dict(sweep=index+1,works=self.sweep(registry,steps=steps)))
                if index+1<sweeps:sleep(poll_seconds)

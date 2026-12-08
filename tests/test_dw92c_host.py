import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tools import dw92c_host_v1 as h,dw92c_registry_v1 as r,dw89_program_v1 as j
from test_dw92c_registry import make,create,enroll


@pytest.fixture
def env(tmp_path,monkeypatch):
    pilots,reg=make(tmp_path);adapters={};gh=h.dev.e.GhApi
    def transport(store,scope):
        t,api=adapters[str(store.path.parent)];current['api']=api
        return t,t.latest
    current={}
    def run(args,**kw):
        api=current['api'];method=args[6];body=json.loads(kw['input']) if method=='POST' else None
        return SimpleNamespace(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(h.dev.native,'transport_for',transport)
    # Preserve exact class check in Host, while injecting only subprocess.
    original=gh.__init__
    monkeypatch.setattr(gh,'__init__',lambda self,repo,**kw:original(self,repo,run=kw.get('run',run)))
    monkeypatch.setattr(h.dev.e.time,'sleep',lambda _:None)
    def new(name='a',mode='supervisor-live',now=None):
        root,s,t,api=create(pilots,name,mode=mode,now=now);enroll(reg,root,s);adapters[str(root)]=(t,api);return root,s,t,api
    return reg,new


def arm(reg,s):return h.arm(reg,s['work_id'],s['session_sha256'])


def advance(reg,s,limit=40):
    for _ in range(limit):
        x=h.tick(reg,s['work_id'],steps=8)
        if x['reason']!='bound_exhausted':return x
    raise AssertionError('did not yield')


def test_arm_is_separate_no_effects(env):
    reg,new=env;root,s,t,api=new();wid=s['work_id'];assert h.sweep(reg)==[]
    with pytest.raises(j.Blocked):h.arm(reg,wid,'0'*64)
    assert arm(reg,s)['model_sends']==0 and not api.writes and not t.calls
    assert r.status(reg,wid)['grant_admitted']
    with pytest.raises(j.Blocked):arm(reg,s)
    assert not api.writes and not t.calls


def test_two_works_restart_and_completion(env):
    reg,new=env;a,sa,ta,aa=new('a');b,sb,tb,ab=new('b');arm(reg,sa);arm(reg,sb)
    # One serial sweep advances both, then restart via the same durable registry.
    first=h.sweep(reg,steps=4);assert len(first)==2 and all(x['reason']=='bound_exhausted' for x in first)
    for _ in range(30):
        out=h.sweep(Path(str(reg)),steps=8)
        if all(r.status(reg,s['work_id'])['state']=='completed' for s in (sa,sb)):break
    for s,t,api in [(sa,ta,aa),(sb,tb,ab)]:
        v=r.status(reg,s['work_id']);assert v['completion_id'] and v['revoked'] and len(t.calls)==4 and len(api.writes)==5
    assert all(x['reason']=='completed' for x in h.sweep(reg))


def test_interrupted_before_drive_requires_exact_ack(env,monkeypatch):
    reg,new=env;root,s,t,api=new();arm(reg,s);wid=s['work_id']
    with monkeypatch.context() as m:
        m.setattr(h,'runtime',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('interruption')))
        assert h.sweep(reg)[0]['reason']=='host_blocked'
    pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required' and not t.calls and not api.writes
    with pytest.raises(j.Blocked):h.reconcile(reg,wid,pending['intent_sha256'])
    with pytest.raises(j.Blocked):h.reconcile(reg,wid,'0'*64,previous_owner_stopped=True)
    h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert not t.calls and not api.writes
    assert advance(reg,s)['observed_phase']=='completed'


def test_unknown_post_never_replayed(env):
    reg,new=env;root,s,t,api=new();api.mode='unknown';arm(reg,s);wid=s['work_id']
    for _ in range(25):
        result=h.sweep(reg)[0]
        if result['reason']=='host_blocked':break
    assert len(api.writes)==1 and r.status(reg,wid)['pending_post_intents']
    pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required'
    with pytest.raises(Exception):h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert h.tick(reg,wid)['reason']=='slice_recovery_required' and len(api.writes)==1


def test_attention_no_automatic_resume(env):
    reg,new=env;root,s,t,api=new();api.mode='failed-ci';arm(reg,s)
    assert advance(reg,s)['observed_phase']=='attention';v=r.status(reg,s['work_id']);assert v['revoked'] and not v['completion_id'] and len(api.writes)==5
    assert h.tick(reg,s['work_id'])['reason']=='attention'


def test_revocation_stops_service(env):
    reg,new=env;root,s,t,api=new();arm(reg,s);h.runtime(root).revoke()
    assert h.tick(reg,s['work_id'])['reason']=='authority_inactive' and not t.calls and not api.writes


def test_fixture_arm_rejected(env):
    reg,new=env;root,s,t,api=new(mode='fixture-transport')
    with pytest.raises(j.Blocked):arm(reg,s)
    assert not r.status(reg,s['work_id'])['grant_admitted'] and not t.calls and not api.writes


def test_record_tamper(env):
    reg,new=env;root,s,t,api=new();arm(reg,s);path=h.directory(reg,s['work_id'])/'arm.json';a=json.loads(path.read_text());a['initial']['revision']+=1;path.write_text(json.dumps(a))
    assert h.sweep(reg)[0]['reason']=='host_blocked' and not t.calls and not api.writes


def test_service_bounds_and_idle(env):
    reg,new=env;root,s,t,api=new();out=[];sleeps=[];h.serve(reg,sweeps=3,poll_seconds=2,emit=out.append,sleep=sleeps.append)
    assert out==[dict(sweep=i,works=[]) for i in range(1,4)] and sleeps==[2,2] and not t.calls and not api.writes
    with pytest.raises(j.Blocked):h.serve(reg,sweeps=0)


def test_foreign_progress_detected(env):
    reg,new=env;root,s,t,api=new();arm(reg,s);h.runtime(root).drive(max_steps=1)
    assert h.tick(reg,s['work_id'])['reason']=='frontier_changed_outside_host'


def test_no_repeat_after_lost_slice_receipt(env,monkeypatch):
    reg,new=env;root,s,t,api=new();arm(reg,s);wid=s['work_id'];orig=h.rt.write_new
    with monkeypatch.context() as m:
        def write(path,value):
            if path.name.endswith('.receipt.json'):raise OSError('crash before receipt')
            orig(path,value)
        m.setattr(h.rt,'write_new',write)
        assert h.sweep(reg,steps=8)[0]['reason']=='host_blocked'
    sent=len(t.calls);writes=len(api.writes);pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required'
    h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True);assert len(t.calls)==sent and len(api.writes)==writes
    assert advance(reg,s)['observed_phase']=='completed' and len(t.calls)==4 and len(api.writes)==5


def test_recover_native_receipt_without_send(env,monkeypatch):
    reg,new=env;root,s,t,api=new();arm(reg,s);wid=s['work_id'];original=h.runtime
    with monkeypatch.context() as m:
        def interrupt(*args,**kw):
            runtime=original(*args,**kw)
            def stop():raise RuntimeError('durable native receipt before admission')
            runtime.after_native_receipt=stop
            return runtime
        m.setattr(h,'runtime',interrupt)
        for _ in range(8):
            result=h.sweep(reg,steps=4)[0]
            if result['reason']=='host_blocked':break
    assert len(t.calls)==1 and not api.writes
    view=r.status(reg,wid);assert view['role_handoffs_unresolved']
    pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required'
    status=h.inspect(reg)[0];assert status['pending_slice_sha256']==pending['intent_sha256']
    with monkeypatch.context() as m:
        def no_transport(*args,**kw):raise AssertionError('recovery opened live transport')
        m.setattr(h.dev.native,'transport_for',no_transport)
        h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert len(t.calls)==1 and not r.status(reg,wid)['role_handoffs_unresolved']
    assert advance(reg,s)['observed_phase']=='completed' and len(t.calls)==4 and len(api.writes)==5


def test_incomplete_arm_is_not_executed(env,monkeypatch):
    reg,new=env;root,s,t,api=new();wid=s['work_id'];orig=h.rt.write_new
    with monkeypatch.context() as m:
        def fail(path,value):
            if path.name=='arm.json':raise OSError('crash after grant')
            orig(path,value)
        m.setattr(h.rt,'write_new',fail)
        with pytest.raises(OSError):arm(reg,s)
    assert r.status(reg,wid)['grant_admitted']
    assert h.sweep(reg)[0]['reason']=='host_blocked' and not t.calls and not api.writes
    with pytest.raises(j.Blocked):arm(reg,s)


def test_host_status_is_read_only(env):
    from test_dw92c_registry import bytes_of
    reg,new=env;root,s,t,api=new();before=bytes_of(root)
    h.main(['status','--registry',str(reg)])
    assert h.inspect(reg)==[dict(work_id=s['work_id'],observed_phase='approval_required',revision=r.status(reg,s['work_id'])['revision'],armed=False)]
    assert bytes_of(root)==before and not t.calls and not api.writes


def test_expired_grant_not_advanced(env,monkeypatch):
    reg,new=env;root,s,t,api=new();arm(reg,s)
    monkeypatch.setattr(h.time,'time',lambda:s['config']['expires']+1)
    assert h.tick(reg,s['work_id'])['reason']=='authority_inactive' and not t.calls and not api.writes


def test_reserved_arm_blocks_legacy_registry_start(env,monkeypatch):
    reg,new=env;root,s,t,api=new();wid=s['work_id']
    h.directory(reg,wid,create=True)
    before=r.status(reg,wid)
    monkeypatch.setattr(h.dev,'main',lambda argv:pytest.fail('legacy executor entered'))
    with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
        r.invoke(reg,wid,'start',approval=s['session_sha256'])
    assert r.status(reg,wid)==before and not t.calls and not api.writes


@pytest.mark.parametrize('interrupted',[False,True])
def test_host_owned_grant_blocks_legacy_registry_advance(env,monkeypatch,interrupted):
    reg,new=env;root,s,t,api=new();wid=s['work_id']
    if interrupted:
        with monkeypatch.context() as m:
            original=h.rt.write_new
            def fail(path,value):
                if path.name=='arm.json':raise OSError('crash after grant')
                original(path,value)
            m.setattr(h.rt,'write_new',fail)
            with pytest.raises(OSError):arm(reg,s)
    else:
        arm(reg,s)
    before=r.status(reg,wid);assert before['grant_admitted']
    monkeypatch.setattr(h.dev,'main',lambda argv:pytest.fail('legacy executor entered'))
    with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
        r.invoke(reg,wid,'advance',approval=s['session_sha256'],previous_owner_stopped=True)
    assert r.status(reg,wid)==before and not t.calls and not api.writes

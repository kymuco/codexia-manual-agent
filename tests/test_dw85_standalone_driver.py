import inspect
import json
import time
from pathlib import Path
import pytest
from tools import dw85_standalone_driver_v1 as rt
from test_dw84_unified_research import setup
from test_dw85_receipt_recovery import interrupt,counts
from tools import dw85_external_reconciliation_v1 as ext


def config(s,tmp_path):
    return dict(schema=rt.CONFIG_SCHEMA,objective='Standalone bounded smoke',development=s.scope.to_dict(),research=s.probe.to_dict(),authority={k:getattr(s.grant,k) for k in ('worker_conversation','worker_parent','controller_conversation','controller_parent','max_observations','expires_unix','reasoning_effort')},runtime=dict(poll_seconds=15,max_steps=512,max_seconds=600),transport=dict(auth_file=str(tmp_path/'auth.json'),supervisor_file=str(tmp_path/'sup.py'),supervisor_sha256='0'*64))


def driver(s,auth):
    apis=inspect.getclosurevars(s.drive).nonlocals['apis']
    return ext.ReconcilingDriver(auth,transports=s.ts,apis=apis,read_apis={})

class Clock:
    def __init__(self): self.t=0; self.sleeps=[]; self.base=time.time()+1
    def monotonic(self): return self.t
    def wall(self): return self.base+self.t
    def sleep(self,seconds): self.sleeps.append(seconds); self.t+=seconds


def loop(auth,d,clock=None,**kw):
    clock=clock or Clock()
    return rt.run_loop(auth,d,dict(max_steps=512,max_seconds=600,poll_seconds=15)|kw,sleep=clock.sleep,clock=clock.monotonic,wall=clock.wall)


def test_prepare_admit_status_revoke(setup,tmp_path):
    c=config(setup,tmp_path); root=tmp_path/'epoch'; session=rt.prepare_session(root,c)
    assert rt.status(root)['authority'] is None
    with pytest.raises(rt.DriverStop,match='APPROVAL'): rt.admit_session(root,'0'*64)
    auth=rt.admit_session(root,session['session_digest']); before=auth.store.events(auth.grant.work_id)
    assert rt.status(root)['authority']['reservations']==[]
    with pytest.raises(rt.DriverStop,match='ALREADY_ADMITTED'): rt.admit_session(root,session['session_digest'])
    assert rt.revoke(root,session['session_digest'])['revoked']
    assert rt.open_authority(root)[1].status()['revoked']
    assert auth.store.events(auth.grant.work_id)==before
    assert not setup.sends


def test_session_tamper(setup,tmp_path):
    root=tmp_path/'epoch'; session=rt.prepare_session(root,config(setup,tmp_path))
    session['config']['runtime']['poll_seconds']=30
    (root/'session.json').write_text(json.dumps(session))
    with pytest.raises(rt.DriverStop,match='SESSION_DIGEST_CHANGED'): rt.status(root)


def test_approved_session_cannot_be_rebound(setup,tmp_path):
    root=tmp_path/'epoch'; session=rt.prepare_session(root,config(setup,tmp_path)); rt.admit_session(root,session['session_digest'])
    session['config']['runtime']['poll_seconds']=30
    body={k:v for k,v in session.items() if k!='session_digest'}; session['session_digest']=rt.sha(rt.canonical(body).encode())
    (root/'session.json').write_text(json.dumps(session))
    with pytest.raises(rt.DriverStop,match='SESSION_APPROVAL_CHANGED'): rt.open_authority(root)


def test_owner_exclusive(tmp_path):
    with rt.owner(tmp_path):
        with pytest.raises(rt.DriverStop,match='WORK_OWNER_BUSY'):
            with rt.owner(tmp_path): pytest.fail('second owner')
    with rt.owner(tmp_path): pass


def test_runtime_store_closes_connections(tmp_path,monkeypatch):
    real=rt.sqlite3.connect; opened=[]
    def connect(*args,**kwargs):
        db=real(*args,**kwargs); opened.append(db); return db
    monkeypatch.setattr(rt.sqlite3,'connect',connect)
    path=tmp_path/'closing.sqlite'; store=rt.RuntimeStore(path)
    assert opened
    for db in opened:
        with pytest.raises(rt.sqlite3.ProgrammingError,match='closed'): db.execute('SELECT 1')
    path.unlink()
    with pytest.raises(rt.DriverStop,match='STORE_MISSING'): rt.RuntimeStore(path,existing=True)
    assert not path.exists()


def test_end_to_end_sliced(setup):
    s=setup;s.mode.first='success';s.mode.choices=[0,None];auth=s.admit()
    out=loop(auth,driver(s,auth)); assert out['reason']=='quiescent' and len(s.dispatches)==1 and len(s.sends)==5
    rev=out['revision']; before=counts(s); out=loop(auth,driver(s,auth))
    assert out['reason']=='quiescent' and out['revision']==rev and counts(s)==before


@pytest.mark.parametrize('revoke',[False,True])
def test_pending_ci_waits_after_restart(setup,revoke):
    s=setup;s.mode.first=None;auth=s.admit(); d=driver(s,auth)
    base=d.driver.apis[ext.ci.OPERATION]
    def api(child):
        raw=base(child); orig=raw.call
        class Wrapped:
            def call(self,method,endpoint,body=None,**kwargs):
                result=orig(method,endpoint,body,**kwargs)
                if 'actions/runs?' in endpoint and s.mode.first is None:
                    for item in result['workflow_runs']: item['status']='in_progress'
                return result
        return Wrapped()
    d.driver.apis=dict(d.driver.apis); d.driver.apis[ext.ci.OPERATION]=api
    for _ in range(16):
        out=d.drive(max_steps=8)
        if out['reason']=='observation_pending': break
    else: pytest.fail('no pending observation')
    clock=Clock(); initial=rt.poll_delay(s.store.events(s.wid),15,clock.wall()); assert initial>0
    s.mode.first='success';s.mode.stop=True
    if revoke:
        before=counts(s);rev=s.store.snapshot(s.wid).revision
        def sleep_and_revoke(seconds): clock.sleep(seconds); auth.revoke()
        result=rt.run_loop(auth,driver(s,auth),dict(max_steps=512,max_seconds=600,poll_seconds=15),sleep=sleep_and_revoke,clock=clock.monotonic,wall=clock.wall)
        assert result['reason']=='authority_inactive' and counts(s)==before and result['revision']==rev
    else:
        result=loop(auth,driver(s,auth),clock); assert result['reason']=='quiescent' and sum(clock.sleeps)>=initial-0.01


def test_revoked_recovery(setup):
    s=setup;auth=s.admit(); s.mode.first='success';interrupt(s,auth,'ci-observation'); auth.revoke()
    before=counts(s); rev=s.store.snapshot(s.wid).revision
    out=loop(auth,driver(s,auth)); assert out['reason']=='authority_inactive' and out['revision']==rev+1 and counts(s)==before


def test_no_progress_does_not_spin(setup):
    auth=setup.admit(); calls=[]
    class Idle:
        def drive(self,*,max_steps): calls.append(max_steps);return dict(reason='bound_exhausted',steps_used=0)
    assert loop(auth,Idle())['reason']=='no_progress' and calls==[8]


def test_live_route_construction_no_network(setup,tmp_path,monkeypatch):
    s=setup; auth=s.admit(); c=config(s,tmp_path); t=c['transport']; Path(t['auth_file']).write_text('{}'); Path(t['supervisor_file']).write_text('# test only\n'); t['supervisor_sha256']=rt.sha(Path(t['supervisor_file']).read_bytes())
    monkeypatch.setattr(rt.LazyHistory,'get',lambda _:pytest.fail('unexpected client'))
    d=rt.live_driver(dict(config=c),auth)
    assert isinstance(d,ext.ReconcilingDriver) and set(d.driver.apis)=={ext.pub.OPERATION,ext.rep.OPERATION,ext.ci.OPERATION,ext.u.r.preview.OPERATION,ext.d.OPERATION,ext.o.OPERATION,ext.a.OPERATION}
    Path(t['supervisor_file']).write_text('# changed')
    with pytest.raises(rt.DriverStop,match='SUPERVISOR_CHANGED'):rt.check_live_settings(t)
    assert isinstance(rt.live_driver(dict(config=c),auth),ext.ReconcilingDriver) # receipt-only resume needs no live credentials


def test_supervisor_binding_real_adapter(setup,tmp_path,monkeypatch):
    from test_dw83a_supervisor_cognition import FakeSupervisor
    from tools import dw6_supervised_send_v1 as supervised
    from codexia_manual_agent.role_core import CognitionPortRequest
    s=setup; auth=s.admit(); c=config(s,tmp_path); t=c['transport']; Path(t['auth_file']).write_text('{}'); Path(t['supervisor_file']).write_text('# fake supervisor\n'); t['supervisor_sha256']=rt.sha(Path(t['supervisor_file']).read_bytes())
    original=rt.supervisor.SupervisorCognitionTransport; fakes=[]
    def construct(**kw):
        req=kw['request']; hand=rt.u.project_cognition_handoffs(kw['store'].events(req.work_id))[-1]
        grant=kw['authority'].read_reserved_grant(CognitionPortRequest(hand,req)); f=FakeSupervisor(grant); fakes.append(f)
        preflight=f.preflight; f.preflight=lambda args:dict(preflight(args),model=args.model,effort=args.effort)
        monkeypatch.setattr(supervised,'_supervisor_from_file',lambda _:f)
        return original(**(kw|dict(client=f)))
    monkeypatch.delenv('CODEXIA_OWNED_ATTEMPT_TEMP',raising=False)
    monkeypatch.setattr(rt.LazyHistory,'get',lambda _:None)
    monkeypatch.setattr(rt.supervisor,'SupervisorCognitionTransport',construct)
    d=rt.live_driver(dict(config=c),auth)
    out=d.drive(max_steps=3)
    assert out['reason']=='bound_exhausted' and len(fakes)==1 and fakes[0].spawns==1
    roles=rt.u.project_role_runs(s.store.events(s.wid)); assert roles[0].output_text=='reply'
    assert len(auth.status()['reservations'])==1


def test_cli_resume_requires_quiesced_owner(setup,tmp_path,monkeypatch):
    root=tmp_path/'epoch'; session=rt.prepare_session(root,config(setup,tmp_path)); rt.admit_session(root,session['session_digest'])
    monkeypatch.setattr(rt,'live_driver',lambda *a:pytest.fail('unexpected external route'))
    with pytest.raises(rt.DriverStop,match='PREVIOUS_SENDER'): rt.main(['resume','--root',str(root)])
    with pytest.raises(rt.DriverStop,match='ALREADY_ADMITTED'): rt.main(['start','--root',str(root)])


def test_invocation_bound_no_spin(setup):
    s=setup; auth=s.admit(); clock=Clock(); calls=[]
    d=driver(s,auth)
    class Timed:
        def drive(self,*,max_steps):
            calls.append(max_steps); out=d.drive(max_steps=max_steps); clock.t+=601; return out
    result=loop(auth,Timed(),clock)
    assert result['reason']=='invocation_bound' and calls==[8] and result['steps_used']<=8
    assert len(s.dispatches)==0


def test_cli_session_start_and_resume_same_work(setup,tmp_path,monkeypatch,capsys):
    s=setup;s.mode.first='success';s.mode.stop=True
    c=config(s,tmp_path); t=c['transport']; Path(t['auth_file']).write_text('{}');Path(t['supervisor_file']).write_text('# fixture');t['supervisor_sha256']=rt.sha(Path(t['supervisor_file']).read_bytes())
    root=tmp_path/'runtime'; cfg=tmp_path/'config.json';cfg.write_text(json.dumps(c))
    monkeypatch.setattr(rt,'live_driver',lambda session,auth:driver(s,auth))
    rt.main(['prepare','--root',str(root),'--config',str(cfg)])
    session=rt.read_json(root/'session.json'); challenges=[]
    def approve(prompt):
        challenges.append(prompt);return 'START '+session['session_digest'][:12]
    monkeypatch.setattr('builtins.input',approve)
    rt.main(['start','--root',str(root)])
    first=rt.status(root); before=counts(s); assert len(challenges)==1 and len(s.sends)==3 and not s.dispatches
    rt.main(['resume','--root',str(root),'--previous-owner-stopped'])
    assert rt.status(root)==first and counts(s)==before and len(challenges)==1
    assert 'quiescent' in capsys.readouterr().out

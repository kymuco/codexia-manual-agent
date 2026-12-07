import hashlib
import json
import time
import pytest
from tools import dw92c_registry_v1 as r,dw92b_execution_cli_v1 as dev,dw92a_native_smoke_cli_v1 as native,dw89_program_v1 as j
from test_dw92b_execution import Api,Transport,xp


def make(tmp_path):
    pilots=tmp_path/'pilots';pilots.mkdir();reg=r.init(tmp_path/'registry',pilots);return pilots,reg


def create(pilots,name='dev',mode='fixture-transport',now=None):
    api=Api();t=Transport();anchors={k:dict(v,conversation_id=name+'-'+k) for k,v in t.anchors.items()};t.anchors={v['conversation_id']:v for v in anchors.values()}
    scope=dict(mode=mode,anchors=anchors,transport={} if mode=='fixture-transport' else dict(auth_file='auth-private.json',supervisor_file='supervisor-private.py',supervisor_sha256='a'*64),reasoning_effort='medium')
    profile=dev.p.Profile.create('Correct square and verify CI.',api.basis,xp());root=pilots/name;s=dev.create(root,profile,scope,effect_mode='fixture-api' if mode=='fixture-transport' else 'github-live',now=now);return root,s,t,api


def enroll(reg,root,s):return r.register(reg,root,s['session_sha256'])


def bytes_of(root):return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}


def test_multiple_sessions_restart_and_read_only(tmp_path):
    pilots,reg=make(tmp_path);a,sa,_,_=create(pilots,'a');b,sb,_,_=create(pilots,'b');before=bytes_of(pilots)
    x=enroll(reg,a,sa);assert enroll(reg,a,sa)==x;enroll(reg,b,sb)
    assert r.ids(reg)==sorted([sa['work_id'],sb['work_id']]);v=r.status(reg,sa['work_id'],timeline=True);assert v['observed_phase']=='approval_required' and v['timeline'][-1]['event_digest']==v['head_digest'];assert r.status(reg,sb['work_id'])['observed_phase']=='approval_required';assert bytes_of(pilots)==before
    assert 'scope' not in v and 'config' not in v and 'payload' not in json.dumps(v)


def test_registry_wrong_digest_and_outside_scope(tmp_path):
    pilots,reg=make(tmp_path);root,s,*_=create(pilots)
    with pytest.raises(j.Blocked,match='REGISTRY_EXACT_SESSION_REQUIRED'):r.register(reg,root,'0'*64)
    out,other,*_=create(tmp_path,'outside')
    with pytest.raises(j.Blocked,match='REGISTRY_ROOT_SCOPE'):enroll(reg,out,other)
    assert not r.ids(reg)


def test_duplicate_chats(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots,'a');enroll(reg,a,s);api=Api();profile=dev.p.Profile.create('Second objective.',api.basis,xp());b=pilots/'b';other=dev.create(b,profile,s['scope'],effect_mode='fixture-api')
    with pytest.raises(j.Blocked,match='REGISTRY_CHAT_COLLISION'):enroll(reg,b,other)


def test_session_tamper(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots);enroll(reg,a,s);s['config']['expires']+=1;(a/'session.json').write_text(j.canonical(s))
    with pytest.raises(j.Blocked,match='REGISTRY_SESSION_CHANGED'):r.status(reg,s['work_id'])


def test_fixture_cannot_be_activated_by_service(tmp_path):
    pilots,reg=make(tmp_path);a,s,t,api=create(pilots);enroll(reg,a,s)
    with pytest.raises(j.Blocked,match='REGISTRY_LIVE_ONLY'):r.invoke(reg,s['work_id'],'start',approval=s['session_sha256'])
    assert not t.calls and not api.writes


def test_existing_live_cli_route_exact_scope(tmp_path,monkeypatch):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots,mode='supervisor-live');enroll(reg,a,s);calls=[];monkeypatch.setattr(dev,'main',lambda argv:calls.append(argv))
    with pytest.raises(j.Blocked,match='REGISTRY_EXACT_SESSION_REQUIRED'):r.invoke(reg,s['work_id'],'start',approval='wrong')
    with pytest.raises(j.Blocked,match='REGISTRY_NO_GRANT'):r.invoke(reg,s['work_id'],'advance',approval=s['session_sha256'],previous_owner_stopped=True)
    assert not calls
    r.invoke(reg,s['work_id'],'start',approval=s['session_sha256']);assert calls==[['start','--root',str(a)]]
    assert 'auth-private' not in json.dumps(r.status(reg,s['work_id'],timeline=True))


def test_terminal_projection_and_no_source_mutation(tmp_path):
    pilots,reg=make(tmp_path);a,s,t,api=create(pilots);enroll(reg,a,s)
    # Reuse original canonical CLI with injected external fixtures.
    v=dev.run(a,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)
    assert v['state']=='completed';before=bytes_of(pilots);out=r.status(reg,s['work_id'],timeline=True)
    assert out['observed_phase']=='completed' and out['completion_id']==v['completion_id'] and out['revoked'] and out['publication']['pr']==7 and out['ci']['run_id']==33 and not out['pending_intents'];assert bytes_of(pilots)==before


def test_unknown_publication_visible(tmp_path):
    pilots,reg=make(tmp_path);a,s,t,api=create(pilots);enroll(reg,a,s);api.mode='unknown'
    with pytest.raises(Exception):dev.run(a,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)
    out=r.status(reg,s['work_id']);assert out['observed_phase']=='recovery_required' and len(out['pending_post_intents'])==1 and len(out['pending_intents'])==1 and not out['completion_id'];assert len(api.writes)==1


def test_native_session(tmp_path):
    pilots,reg=make(tmp_path);root=pilots/'native';t=Transport();scope=dict(mode='fixture-transport',anchors=t.anchors,transport={},reasoning_effort='medium');s=native.create(root,'research',scope);enroll(reg,root,s);v=r.status(reg,s['work_id']);assert v['kind']=='native-smoke' and v['observed_phase']=='approval_required'


def test_expiry(tmp_path):
    pilots,reg=make(tmp_path);root,s,*_=create(pilots,now=int(time.time())-7201);enroll(reg,root,s);assert r.status(reg,s['work_id'])['observed_phase']=='authority_inactive'


def test_attention_projection(tmp_path):
    pilots,reg=make(tmp_path);a,s,t,api=create(pilots);enroll(reg,a,s);api.mode='failed-ci'
    v=dev.run(a,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)
    out=r.status(reg,s['work_id']);assert v['yield_kind']=='attention' and out['observed_phase']=='attention' and out['attention_id'] and out['revoked'] and out['ci']['conclusion']=='failure' and not out['completion_id']


def test_entry_tamper(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots);enroll(reg,a,s);path=reg/(s['work_id']+'.json');e=json.loads(path.read_text());e['kind']='native-smoke';path.write_text(j.canonical(e))
    with pytest.raises(j.Blocked,match='REGISTRY_ENTRY_CHANGED'):r.status(reg,s['work_id'])


def test_registry_owner_contention(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots);enroll(reg,a,s)
    # A second service owner cannot start a command while a first owns registry.
    import os,subprocess,sys
    with r.rt.owner(reg):
        child=subprocess.run([sys.executable,'-B','-m','tools.dw92c_registry_v1','register','--registry',str(reg),'--root',str(a),'--session-sha256',s['session_sha256']],capture_output=True,text=True,timeout=30)
        assert child.returncode!=0 and 'WORK_OWNER_BUSY' in child.stderr
    assert r.status(reg,s['work_id'])['observed_phase']=='approval_required'


def test_registry_no_source_db_write(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots);enroll(reg,a,s);store=r.ReadStore(a/'work.sqlite3')
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        with store._connect() as db:db.execute('DELETE FROM g2_work_v1')
    assert r.status(reg,s['work_id'])['work_id']==s['work_id']

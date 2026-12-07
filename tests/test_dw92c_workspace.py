import http.client
import json
from threading import Thread
import pytest
from tools import dw92c_workspace_v1 as w, dw92c_registry_v1 as r
from tools import dw92c_host_v1 as h
from tools import dw92b_execution_cli_v1 as dev
from test_dw92c_registry import make,create,enroll,bytes_of
from test_dw92c_host import env,arm,advance


@pytest.fixture
def service(tmp_path):
    pilots,reg=make(tmp_path);root,s,t,api=create(pilots);enroll(reg,root,s)
    with w.WorkspaceServer(reg,0) as server:
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:yield server,root,s,t,api
        finally:server.shutdown();thread.join(timeout=5)


def request(server,path='/',*,method='GET',headers=None,token=True):
    args={'X-Codexia-Token':server.token} if token else {};args.update(headers or {})
    c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
    try:
        c.request(method,path,headers=args);res=c.getresponse();return res.status,dict(res.getheaders()),res.read()
    finally:c.close()


def test_static_assets_and_security_headers(service):
    server,*_=service
    for path in ('/','/app.js','/style.css'):
        code,headers,body=request(server,path,token=False)
        assert code==200 and body and headers['Cache-Control']=='no-store'
        assert "frame-ancestors 'none'" in headers['Content-Security-Policy']
        assert headers['X-Content-Type-Options']=='nosniff' and headers['Referrer-Policy']=='no-referrer'
        assert server.token.encode() not in body and 'Access-Control-Allow-Origin' not in headers
    assert b'Operator workspace' in request(server)[2]


def test_overview_detail_and_no_writes(service):
    server,root,s,t,api=service;before=bytes_of(root.parent);reg_before=bytes_of(server.registry)
    status,_,raw=request(server,'/api/works');assert status==200
    x=json.loads(raw);assert len(x['works'])==1 and x['works'][0]['objective']==s['profile']['objective'];wid=s['work_id']
    code,_,body=request(server,'/api/works/'+wid);d=json.loads(body)
    assert code==200 and d['work_id']==wid and d['timeline'][-1]['event_digest']==d['head_digest']
    assert d['observed_phase']=='approval_required' and d['host']=={'armed':False}
    assert d['usage'] is None and d['completion_id'] is None
    assert bytes_of(root.parent)==before and bytes_of(server.registry)==reg_before and not t.calls and not api.writes
    for forbidden in ('auth_file','supervisor_file','conversation_id','scope','payload','root','transport'):
        assert '"'+forbidden+'"' not in body.decode()


@pytest.mark.parametrize('headers,token',[({},False),({'X-Codexia-Token':'wrong'},True),({'Host':'evil.example'},True),({'Origin':'https://evil.example'},True),({'Sec-Fetch-Site':'cross-site'},True)])
def test_access_denied(service,headers,token):
    server,*_=service;assert request(server,'/api/works',headers=headers,token=token)[0]==403


@pytest.mark.parametrize('method',['POST','PUT','PATCH','DELETE','OPTIONS'])
def test_mutations_denied(service,method):
    server,root,s,t,api=service;before=bytes_of(root.parent)
    assert request(server,'/api/works/'+s['work_id'],method=method)[0]==405
    assert bytes_of(root.parent)==before and not t.calls and not api.writes


def test_no_arbitrary_path_or_unknown_id(service):
    server,*_=service
    assert request(server,'/../../session.json')[0]==404
    assert request(server,'/api/works/../../session.json')[0]==409
    assert request(server,'/api/works/00000000-0000-0000-0000-000000000000')[0]==404


def test_completed_projection_and_attention(tmp_path):
    pilots,reg=make(tmp_path)
    for name,mode in [('ok','success'),('bad','failed-ci')]:
        root,s,t,api=create(pilots,name);enroll(reg,root,s)
        if mode=='failed-ci':api.mode=mode
        dev.run(root,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)
        v=w.observe(reg,s['work_id'],True)
        assert v['publication']['pr'] and v['revoked'] and v['ci']['conclusion']==('failure' if mode=='failed-ci' else 'success')
        if mode=='success':assert v['completion_digest'] and v['completion_id'] and v['attention'] is None
        else:assert v['attention']['question'] and v['attention']['reason'] and v['completion_id'] is None


def test_host_arm_and_interruption_observed(env,monkeypatch):
    reg,new=env;root,s,t,api=new();arm(reg,s);wid=s['work_id'];assert w.observe(reg,wid)['host']['armed']
    with monkeypatch.context() as m:
        m.setattr(h,'runtime',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('interruption')))
        assert h.sweep(reg)[0]['reason']=='host_blocked'
    v=w.observe(reg,wid);assert v['host']['pending_slice_sha256'] and not t.calls and not api.writes


def test_corrupt_session_isolated(tmp_path):
    pilots,reg=make(tmp_path);a,s,*_=create(pilots,'a');b,t,*_=create(pilots,'b');enroll(reg,a,s);enroll(reg,b,t)
    (a/'session.json').write_text('{}')
    rows={x['work_id']:x for x in w.overview(reg)['works']}
    assert rows[s['work_id']]=={'work_id':s['work_id'],'observed_phase':'inspection_blocked'} and rows[t['work_id']]['objective']


def test_concurrent_frontier_blocked(service,monkeypatch):
    server,root,s,*_=service;original=r.inspect
    def changed(*args,**kwargs):return dict(original(*args,**kwargs),revision=999)
    monkeypatch.setattr(r,'inspect',changed)
    assert request(server,'/api/works/'+s['work_id'])[0]==409

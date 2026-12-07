"""Synthetic remote results, real independent scorer and canonical Gen2.
No actual model sends, GitHub dispatch or scientific experiment.
"""
import copy, hashlib, io, time, zipfile, json
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw92b_research_ports_v1 as e,dw92b_research_pack_v1 as p,dw92b_research_host_v1 as h,dw89_program_v1 as j,dw84_host_composition_v1 as composed
from test_dw92b_preparation import Transport,finish,protocol

SCOPE=dict(head='a'*40,workflow_id=123,audit_sha256='b'*64,workflow_sha256='c'*64)
def archive_for(plan,ident):
    rows=[];online=[]
    for i in range(2):
        for seed in plan['seeds']:
            samples=[[0.,0.,1.,.5,0.] for _ in range(4096)];rows.append(dict(schedule=i,seed=seed,samples=samples));selected=e.science.c.policy_selection(samples,{'candidate':'joint','thresholds':plan['selector']['thresholds']})
            online.append(dict(schedule=i,seed=seed,decisions=[[t,selected[t]] for t in e.science.c.TIMES],output_sha256=e.science.c.digest([v[3 if selected[t] else 2] for t,v in enumerate(samples)]),model_steps=8192))
    trace=dict(schema='codexia.dw89.short-trace.v1',protocol_sha256=plan['protocol_sha256'],rows=rows);files=e.entry.manifest(plan,trace,online,ident)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,raw in files.items():z.writestr(name,raw)
    return buf.getvalue()

class Api:
    def __init__(self,mode='normal'):self.mode=mode;self.dispatches=[];self.data={};self.ids={};self.calls=[]
    def preflight(self):self.calls.append('preflight');return SCOPE
    def matching(self,cid,created):self.calls.append('matching');return [self.run(self.ids[cid])] if cid in self.ids else []
    def dispatch_once(self,cid,plan,expires):
        self.dispatches.append((cid,copy.deepcopy(plan)));rid=10+len(self.dispatches);self.ids[cid]=rid
        if self.mode=='unknown':raise TimeoutError('uncertain')
        ident=dict(campaign_id=cid,head=SCOPE['head'],run_id=rid,attempt=1,audit_sha256=SCOPE['audit_sha256'],workflow_sha256=SCOPE['workflow_sha256']);raw=archive_for(plan,ident)
        self.data[rid]=(cid,raw);return None
    def run(self,rid):
        self.calls.append('run');cid,raw=self.data[rid]
        return dict(id=rid,workflow_id=SCOPE['workflow_id'],run_attempt=1,head_sha=SCOPE['head'],head_branch='main',event='workflow_dispatch',path=e.deployment.WORKFLOW,display_title='DW89 Short '+cid,repository=dict(id=e.workflow.REPO_ID),head_repository=dict(id=e.workflow.REPO_ID),actor=dict(login=e.workflow.ACTOR),triggering_actor=dict(login=e.workflow.ACTOR),status='completed',conclusion='success')
    def jobs(self,rid):
        self.calls.append('jobs');return dict(total_count=1,jobs=[dict(name='short',run_id=rid,head_sha=SCOPE['head'],status='completed',conclusion='success',steps=[dict(name=s,status='completed',conclusion='success') for s in e.deployment.STEPS])])
    def artifacts(self,rid):
        self.calls.append('artifacts');raw=self.data[rid][1];return dict(total_count=1,artifacts=[dict(name='dw89-short-evidence',expired=False,id=100+rid,size_in_bytes=len(raw),digest='sha256:'+hashlib.sha256(raw).hexdigest(),workflow_run=dict(id=rid,repository_id=e.workflow.REPO_ID,head_repository_id=e.workflow.REPO_ID,head_branch='main',head_sha=SCOPE['head']))])
    def archive(self,aid):self.calls.append('archive');return self.data[aid-100][1]

class Cognition(Transport):
    def send_once(self,g,prompt):
        assert g.parent_message_id==self.anchors[g.conversation_id]['parent_message_id'];ctx=json.loads(json.loads(prompt)['context']);self.calls.append((g,ctx));stage=ctx['stage'];r=ctx['round'];v=dict(response_binding=ctx['response_binding'])
        if stage=='plan':
            q=protocol()
            if r==1:
                for sched in q['schedules']:sched[0]['samples']+=64;sched[-1]['samples']-=64
            v.update(decision='propose',proposal=q)
        elif stage=='critique':v['decision']='approve'
        elif stage=='interpret':v.update(decision='valid',assessment='hypothesis_fail',rationale='Negative synthetic result; no causal or scientific validity claim.')
        else:v.update(decision='continue' if r==0 and self.mode=='continue' else 'complete',assessment='hypothesis_fail',rationale='Bounded result reviewed, no generalization.')
        raw=j.canonical(v);mid=str(uuid4());digest=e.prep.sha(raw.encode());self.anchors[g.conversation_id]=dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=digest);return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,g.prompt_sha256,digest,raw,'stop')

def make(tmp,mode='normal',api_mode='normal',**kw):
    api=Api(api_mode);t=Cognition(mode);profile=p.Profile.create('Assess bounded synthetic trace.', 'd'*64,SCOPE);s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(profile);wid=composed.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='research')['work']['work_id'];scope=dict(mode='fixture-transport',anchors=copy.deepcopy(t.anchors),transport={},reasoning_effort='medium');now=int(time.time());cfg=h.config_for(s,v,wid,scope,tmp,budget=j.Budget(16,5,98307,2,4),created=now,expires=now+3600)
    return h.Host.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,root=tmp,api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw),t,api

def reopen(host,t,api,**kw):return h.Host(SqliteWorkStore(host.store.path),p.Provider(p.Profile.restore(host.provider.profile.manifest)),host.wid,j.Journal(host.journal.path,host.journal.config),scope=host.scope,root=host.root,api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw)

@pytest.mark.parametrize('mode,cycles',[('normal',1),('continue',2)])
def test_canonical_research(tmp_path,mode,cycles):
    host,t,api=make(tmp_path,mode);assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid);assert host.store.snapshot(host.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    caps=project_capability_needs(ev);runs=[n for n in caps if n.need.binding==p.RUN];assert len(runs)==cycles==len(api.dispatches);assert len(t.calls)==4*cycles and all(g.work_id==host.wid for g,_ in t.calls)
    assert all(n.outcome.observation['assessment']=='hypothesis_fail' and n.outcome.observation['replay']['selector_decisions']==360 for n in runs)
    assert host.journal.usage()==dict(sends=4*cycles,dispatches=2*cycles+1,steps=49153*cycles+1,cycles=cycles,repairs=0)
    if cycles==2:
        assert not set(api.dispatches[0][1]['seeds'])&set(api.dispatches[1][1]['seeds'])
        assert api.dispatches[1][1]['predecessor_sha256']==j.digest(p.old.plain(runs[0].outcome.observation))
    assert host.journal.events()[-1]['kind']=='stop'
    before=len(api.calls);assert finish(reopen(host,t,api))['reason']=='yielded' and len(api.calls)==before

def test_recover_verified_research_receipt(tmp_path):
    calls=[]
    def crash(kind):
        calls.append(kind)
        if len(calls)==2:raise RuntimeError('after saved outcome')
    host,t,api=make(tmp_path,after_receipt=crash)
    with pytest.raises(Exception):finish(host)
    host=reopen(host,t,api);before=len(api.calls);assert host.recover() and len(api.calls)==before
    assert finish(host)['reason']=='yielded' and len(api.dispatches)==1 and project_work_completion(host.store.events(host.wid))

def test_unknown_dispatch_not_repeated(tmp_path):
    host,t,api=make(tmp_path,api_mode='unknown')
    with pytest.raises(Exception):finish(host)
    assert len(api.dispatches)==1;host=reopen(host,t,api)
    with pytest.raises(j.Blocked,match='RECOVERY_RECEIPT_MISSING_OR_CHANGED'):finish(host)
    assert len(api.dispatches)==1 and not project_work_completion(host.store.events(host.wid))

def test_archive_changed_before_seal(tmp_path):
    host,t,api=make(tmp_path);orig=t.send_once
    def send(g,prompt):
        result=orig(g,prompt)
        if len(t.calls)==4:
            path=next(tmp_path.glob('dw92b-research-*.zip'));path.write_bytes(path.read_bytes()+b'x')
        return result
    t.send_once=send
    from codexia_manual_agent.capability_core.host_bridge import CapabilityHostPortError
    with pytest.raises(CapabilityHostPortError) as error:finish(host)
    assert isinstance(error.value.__cause__,j.Blocked) and str(error.value.__cause__)=='RESEARCH_ARCHIVE_HASH'
    assert not project_work_completion(host.store.events(host.wid)) and len(api.dispatches)==1

def test_research_archive_and_wrong_identity():
    plan=e.prep.compile_protocol('d'*64,0,protocol());params=dict(work_id=str(uuid4()),profile_sha256='f'*64,plan=plan,trace_sha256='a'*64);raw=archive_for(plan,e.expected_identity(params,SCOPE,1));meta=dict(id=5,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw));value=e.verify_archive(params,SCOPE,1,meta,raw);assert e.verify_summary(params,SCOPE,value)==value
    with pytest.raises(j.Blocked,match='RESEARCH_EVIDENCE_RECOMPUTATION'):e.verify_archive(params,SCOPE,2,meta,raw)
    with pytest.raises(j.Blocked,match='RESEARCH_ARCHIVE_HASH'):e.verify_archive(params,SCOPE,1,meta,raw+b'x')
    with pytest.raises(j.Blocked,match='RESEARCH_SUMMARY_GATES'):e.verify_summary(params,SCOPE,dict(value,assessment='hypothesis_pass'))

def test_live_transport_exact_post_without_network(monkeypatch):
    import base64
    calls=[]
    class Response:
        status=204
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,n):return b''
    class Opener:
        def open(self,request,timeout):calls.append((request,timeout));return Response()
    api=object.__new__(e.deployment.API);api.token='fixture-not-a-credential';api.opener=Opener()
    full=dict(SCOPE,tree='f'*40);pub={'fixture':True};transport=e.Dw89Transport(api,pub,full)
    monkeypatch.setattr(e.deployment,'deployed',lambda a,p:copy.deepcopy(full))
    assert transport.preflight()==SCOPE
    plan=e.prep.compile_protocol('d'*64,0,protocol());cid='a'*64;expires=2000000000
    assert transport.dispatch_once(cid,plan,expires) is None and len(calls)==1
    request,timeout=calls[0];assert request.method=='POST' and request.full_url=='https://api.github.com/repos/'+e.workflow.REPO+'/actions/workflows/123/dispatches' and timeout==45
    body=json.loads(request.data);assert body['ref']=='main' and body['inputs']['campaign_id']==cid and body['inputs']['expected_head']==SCOPE['head'] and json.loads(base64.b64decode(body['inputs']['plan_b64']))==plan
    assert body['inputs']['confirmation']==e.entry.confirmation(cid,SCOPE['head'],expires,plan,SCOPE['audit_sha256'])
    monkeypatch.setattr(e.deployment,'deployed',lambda a,p:dict(full,tree='0'*40))
    with pytest.raises(j.Blocked,match='RESEARCH_LIVE_DEPLOYMENT_CHANGED'):transport.preflight()
    with pytest.raises(j.Blocked):transport.dispatch_once('bad',plan,expires)
    assert len(calls)==1


def test_remote_identity_refuses_moved_head():
    api=Api();plan=e.prep.compile_protocol('d'*64,0,protocol());params=dict(work_id=str(uuid4()),profile_sha256='f'*64,plan=plan,trace_sha256='a'*64);cid=e.request_identity(params,SCOPE);api.dispatch_once(cid,plan,2000000000);r=api.run(11)
    assert e.verify_run(r,params,SCOPE,11,complete=True)['identity']==e.expected_identity(params,SCOPE,11)
    for bad in (dict(r,head_sha='0'*40),dict(r,run_attempt=2),dict(r,event='pull_request')):
        with pytest.raises(j.Blocked,match='RESEARCH_RUN_BINDING'):e.verify_run(bad,params,SCOPE,11,complete=True)
    with pytest.raises(j.Blocked,match='RESEARCH_ARTIFACT_SOURCE'):e.verify_artifact(api.artifacts(11),12,SCOPE['head'])

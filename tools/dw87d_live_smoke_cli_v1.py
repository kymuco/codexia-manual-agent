"""DW8.7D.4: explicit local live launcher, one fresh mixed approval, no replay.
Four operator-created ready chats plus two verified historic smoke chats.
No live calls in tests. Never renew/reuse a stopped session.
"""
import argparse, json, os, time, re
from dataclasses import asdict
from pathlib import Path
from uuid import UUID
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_live_mixed_runtime_v1 as m, dw87d_live_smoke_history_v1 as hist
from tools import dw87d_smoke_profile_v1 as smoke, dw87d_live_smoke_effects_v1 as e
from tools import dw87b_program_cognition_host_v1 as c, dw87b_program_continuation_v1 as cont
from tools import dw87b_program_progression_v1 as prog, dw87b_program_conversation_v1 as v
from tools import dw86_research_synthesis_v1 as syn, dw84_unified_research_v1 as u
from tools import dw83a_supervisor_cognition_v1 as supervisor
from codexia_manual_agent.work_core import SqliteWorkStore, Work, WorkIngressBinding
from codexia_manual_agent.delegation_core import Delegation, DelegationAdmission, project_delegations
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from codexia_manual_agent.pack_core import PackAdmission, PackWorkflowBinding
from codexia_manual_agent.role_core import CognitionRequest, RoleRunState, project_role_runs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority as Ledger, render_prompt

SCHEMA='codexia.dw87d.live-smoke-cli.v1'
MARKERS={k:'CODEXIA_SMOKE_'+k.upper()+'_READY' for k in ('pre_worker','pre_controller','post_worker','post_controller')}
ROOT_OBJECTIVE='Live mixed smoke: review historical smoke evidence, create a fresh bounded draft predictor PR, verify both modes, analyze newly acquired reports. No merge, publication beyond draft PR, or TDNR-02B.'
PRE_OBJECTIVE='Assess historical DW854 evidence and whether a fresh, strictly bounded smoke repetition is justified. Interpret only the three catalog comparisons. Recommend no expansion of scope; approval does not itself confer execution authority.'
EFFECT_OBJECTIVE='Implement only experiments/dw854/predictor.py with one restricted predict(x) function computing x*x+x. Create a fresh draft PR from pinned main; no changes to old PR, workflow, or main. Verify CI; select both negative and positive modes exactly once using verified head. No merge, no extra files or experiments.'
PARENTS={'pre':'Pre-effect smoke review','effect':'Bounded smoke effects','post':'Post-effect analysis of new smoke reports'}
HISTORY_BASIS='22f949f7e7302201911d04ec49ca4ef73ad0c598aacc9e987449b6eea70b64d6'
SUP='7828999b2df59869a457ecf4e6f2689caeed864cd6565c93c92a9652d4d5e2d8'
require=smoke.require


def chat_id(value):
    value=value.strip(); match=re.fullmatch(r'(?:https://chatgpt\.com/c/)?([0-9a-f-]{36})/?',value)
    require(match is not None,'CHAT_URL_OR_UUID_REQUIRED')
    x=match.group(1); require(str(UUID(x))==x,'CHAT_UUID_INVALID'); return x


def latest(client,chat):
    messages=client.get_messages(chat,limit=1,roles=('user','assistant'),include_empty=True)
    require(len(messages)==1,'CHAT_FRONTIER_MISSING')
    msg=messages[0]
    require(msg.role=='assistant' and msg.finish_reason=='stop' and isinstance(msg.text,str) and bool(msg.text.strip()),'CHAT_NOT_COMPLETED')
    return dict(conversation_id=chat,parent_message_id=chat_id(msg.message_id),response_sha256=c.sha(msg.text)),msg.text


def check_history(h):
    require(h['schema']=='codexia.dw87d.smoke-history.v1' and h['work_id']==hist.WID and h['grant_digest']==hist.GRANT and h['source_head']==hist.HEAD and h['source_grant_revoked'] is True and h['execution_authorized'] is False,'HISTORY_SCOPE')
    require(h['basis_sha256']==HISTORY_BASIS==c.sha(c.canonical({k:v for k,v in h.items() if k!='basis_sha256'})),'HISTORY_DIGEST')
    metrics=smoke.validate_pair(h['reports']); require(metrics==h['metrics'] and smoke.comparison_catalog(metrics)==h['comparison_catalog'],'HISTORY_METRICS')
    require(all(x['exact_match'] for x in metrics.values()),'HISTORY_EXACT_MATCH')


def anchors(client,h,ids):
    require(set(ids)==set(MARKERS),'CHAT_KEYS')
    ids={k:chat_id(x) for k,x in ids.items()}; out={}
    for k in ('worker','controller'):
        a=h['anchors'][k]; key='effect_'+k; obs,_=latest(client,a['conversation_id'])
        matches=[x for x in h['roles'] if x['assistant_message_id']==a['parent_message_id'] and x['conversation_id']==a['conversation_id']]
        require(len(matches)==1 and obs['parent_message_id']==a['parent_message_id'] and obs['response_sha256']==matches[0]['response_sha256'],'HISTORICAL_CHAT_MOVED:'+k)
        out[key]=obs
    require(len(set(ids.values())|{x['conversation_id'] for x in out.values()})==6,'CHAT_COLLISION')
    for k,chat in ids.items():
        obs,text=latest(client,chat); require(text.strip()==MARKERS[k],'READY_MARKER_MISMATCH:'+k); out[k]=obs
    return out


def check_anchors(client,h,saved):
    ids={k:saved[k]['conversation_id'] for k in MARKERS}
    require(anchors(client,h,ids)==saved,'CHAT_ANCHORS_CHANGED')


def transport_settings(source):
    ss,_,_,_=rt.load_session(source); t=ss['config']['transport']
    require(t['supervisor_sha256']==SUP,'UNEXPECTED_SUPERVISOR')
    rt.check_live_settings(t); return t


def pre_material(h):
    check_history(h); cat=h['comparison_catalog']
    mat=dict(source={'grant_revoked':True,'history':h},evidence_sha256=h['basis_sha256'],validator_id=SCHEMA,comparisons=cat,required_ids=sorted(cat),expected_assessment='mixed',limitations=['Historical smoke only; seven negative and seven positive finite inputs.','Repeat is a runtime integration check, not a new scientific hypothesis or proof of generalization.','Old grant revoked; old PR untouched; no merge or TDNR-02B.'],aggregation='Exact arithmetic; independently recomputed absolute errors and MAE for both modes.',protocol={'profile':smoke.profile(),'objective':EFFECT_OBJECTIVE,'approval_scope':'semantic review only; host authorization is separate'})
    base=syn.SynthesisScope(c.canonical(mat)); plan=cont.Plan(cont.evidence_digest(base),'pre',(prog.Stage('pre'),)); return base,plan


def make_work(store,h):
    root=Work.create(objective=ROOT_OBJECTIVE,ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='dw87d-live:'+h['basis_sha256'],payload_digest=c.sha(ROOT_OBJECTIVE))); store.create(root)
    def child(parent,objective):
        d=Delegation.create(parent=store.snapshot(parent),child_objective=objective); DelegationAdmission(store).admit(d); return d.child_work
    parents={k:child(root.work_id,o) for k,o in PARENTS.items()}; w=child(parents['effect'].work_id,EFFECT_OBJECTIVE); p=smoke.provider()
    wr=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=store.snapshot(w.work_id),binding=p.binding)); PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=wr,snapshot=store.snapshot(w.work_id),pack=p.pack))
    return {'root':root.work_id,**{k:x.work_id for k,x in parents.items()},'effect_work':w.work_id}


def scope_for(store,h,a,ids,expires):
    require(set(ids)=={'root','pre','effect','post','effect_work'} and len(set(ids.values()))==5,'WORK_IDS')
    works={k:store.snapshot(w).work for k,w in ids.items()}
    require(works['root'].objective==ROOT_OBJECTIVE and works['root'].ingress.source_id=='dw87d-live:'+h['basis_sha256'] and works['effect_work'].objective==EFFECT_OBJECTIVE and all(works[k].objective==o for k,o in PARENTS.items()),'WORK_OBJECTIVE_CHANGED')
    for k,expected in [('root',{ids[x] for x in PARENTS}),('effect',{ids['effect_work']})]:
        links=project_delegations(store.events(ids[k])); require({x.child_work.work_id for x in links}==expected and len(links)==len(expected),'WORK_OWNERSHIP_CHANGED')
    def pair(k): return (a[k]['conversation_id'],a[k]['parent_message_id'])
    base,plan=pre_material(h); pre=cont.Provider(base,plan,'pre'); p=smoke.provider(); path=str(store.path.resolve(strict=True))
    slot=c.ChildSlot('pre',PRE_OBJECTIVE,pre.pack.binding_digest,pre.binding.binding_digest,tuple(c.TurnSlot(b.binding_digest,*pair(k)) for b,k in zip(pre.roles,('pre_worker','pre_controller'))))
    cog=c.CognitionProgram(ids['pre'],works['pre'].work_digest,path,v.basis(plan),expires,2,(slot,),'high')
    g=u.UnifiedGrant.for_work(store,ids['effect_work'],p,worker_conversation=pair('effect_worker')[0],worker_parent=pair('effect_worker')[1],controller_conversation=pair('effect_controller')[0],controller_parent=pair('effect_controller')[1],max_observations=smoke.OBS,expires_unix=expires,reasoning_effort='high')
    eff=e.EffectEnvelope(ids['effect'],works['effect'].work_digest,path,p.pack.binding_digest,expires,1,2,8,smoke.OBS,2,1,1,(g,),h['basis_sha256'])
    initial=m.Envelope(ids['root'],works['root'].work_digest,expires,10,cog,eff)
    scope=m.Scope(initial,ids['post'],works['post'].work_digest,(pair('post_worker'),pair('post_controller')),12)
    return scope,base,plan,p


def body_for(root,source,store,h,a,ids,expires,t):
    scope,base,plan,p=scope_for(store,h,a,ids,expires)
    return dict(schema=SCHEMA,root=str(root),source=str(source),store_path=str(store.path.resolve()),history=h,anchors=a,work_ids=ids,expires_unix=expires,transport=t,scope=asdict(scope),program_digest=scope.digest,profile=smoke.profile(),policy=m.POLICY,model='gpt-6',reasoning_effort='high',max_model_sends=12,max_draft_prs=1,max_repairs=1,max_dispatches=2,max_artifacts=2,max_observations=30,merge=False,tdnr02b=False)


def prepare(root,source,ids,*,client_factory=rt.LazyHistory):
    root=Path(root).resolve(); source=Path(source).resolve(strict=True)
    require(not root.exists() and not root.is_relative_to(source) and not source.is_relative_to(root),'ROOT_ALREADY_EXISTS_OR_OVERLAP')
    h=hist.reconstruct(source); check_history(h); t=transport_settings(source)
    smoke.remote_preflight(); a=anchors(client_factory(t['auth_file']).get(),h,ids)
    root.mkdir(parents=True,exist_ok=False); (root/'cli-control').mkdir(); store=SqliteWorkStore(root/'work.sqlite3')
    w=make_work(store,h); body=body_for(root,source,store,h,a,w,int(time.time())+7200,t); sess={**body,'session_digest':c.sha(c.canonical(body))}
    rt.write_new(root/'session.json',sess); return rt.read_json(root/'session.json')


def load(root):
    root=Path(root).resolve(strict=True); sess=rt.read_json(root/'session.json'); body={k:v for k,v in sess.items() if k!='session_digest'}
    require(body['schema']==SCHEMA and sess['session_digest']==c.sha(c.canonical(body)) and body['root']==str(root),'SESSION_CHANGED')
    path=root/'work.sqlite3'; require(path.is_file() and not path.is_symlink(),'STORE_MISSING'); store=SqliteWorkStore(path)
    expected=body_for(root,Path(body['source']),store,body['history'],body['anchors'],body['work_ids'],body['expires_unix'],body['transport'])
    require(c.canonical(expected)==c.canonical(body),'SESSION_SCOPE_CHANGED')
    scope,base,plan,p=scope_for(store,body['history'],body['anchors'],body['work_ids'],body['expires_unix']); return sess,store,scope,base,plan,p


class LiveTransport:
    def __init__(self,store,settings,history): self.store,self.settings,self.history=store,settings,history
    def send_once(self,grant,prompt):
        # The prompt is the exact native materialization, not arbitrary model output.
        # Rehydrate from the canonical durable request and check all digests before transport.
        ev=self.store.events(grant.work_id); roles=[r for r in project_role_runs(ev) if r.request_id==grant.request_id and r.state is RoleRunState.REQUESTED]
        require(len(roles)==1 and roles[0].run.binding.role_id==grant.role_id,'LIVE_REQUEST_FRONTIER')
        x=json.loads(prompt); require(set(x)=={'instructions','context'} and all(type(z) is str for z in x.values()),'LIVE_PROMPT_SCHEMA')
        record=RoleCognitionMaterializationService._durable_request_record(events=ev,request_id=grant.request_id)
        req=CognitionRequest.from_durable_dict(record,**x); grant.verify_request(req)
        require(req.role_run_digest==roles[0].run.run_digest and req.context_digest==roles[0].run.context.content_digest and req.instructions_digest==roles[0].run.binding.instructions_digest and render_prompt(req)==prompt,'LIVE_PROMPT_CHANGED')
        rt.check_live_settings(self.settings); ledger=Ledger(Ledger.ledger_path(self.store,grant.request_id),self.store)
        return supervisor.SupervisorCognitionTransport(store=self.store,request=req,authority=ledger,client=self.history.get(),supervisor_file=self.settings['supervisor_file'],auth_file=self.settings['auth_file']).send_once(grant,prompt)


def build(sess,store,scope,base,plan,p,*,transport_factory=LiveTransport,apis=None):
    history=rt.LazyHistory(sess['transport']['auth_file']); t=transport_factory(store,sess['transport'],history); pre=cont.Provider(base,plan,'pre')
    if apis is None:
        def gh(_): return rt.gate.GhApi()
        apis={u.r.pub.OPERATION:gh,u.r.rep.OPERATION:gh,u.ci.OPERATION:gh,u.r.preview.OPERATION:gh,u.d.OPERATION:u.d.GitHubDispatchApi,u.o.OPERATION:u.o.GitHubRunObservationApi,u.a.OPERATION:u.a.GitHubArtifactEvidenceApi}
    return m.Runtime(store,scope,plan=plan,base=base,provider=p,pre_transports={'pre':{b.binding_digest:t for b in pre.roles}},effect_transports={b.role_id:t for b in p.roles},apis=apis,post_transports={b.binding_digest:t for b in pre.roles})


def verify_start(sess):
    require(time.time()<sess['expires_unix'],'SESSION_EXPIRED')
    source=Path(sess['source']); require(hist.reconstruct(source)==sess['history'] and transport_settings(source)==sess['transport'],'SOURCE_CHANGED')
    smoke.remote_preflight(); check_anchors(rt.LazyHistory(sess['transport']['auth_file']).get(),sess['history'],sess['anchors'])


def acceptance(out):
    if out['reason']!='post_review_approved_stop' or out['error'] is not None: return False
    evidence=out['results']['effect_evidence']; rows=smoke.validate_pair(evidence['reports'])
    require(rows==evidence['metrics'],'STOP_METRICS_CHANGED')
    return all(x['exact_match'] and x['run_id'] not in hist.RUNS.values() for x in rows.values())

def export(root,out):
    path=root/'mixed-stop.json'
    if path.exists(): require(path.read_bytes()==(c.canonical(out)+'\n').encode('utf-8'),'STOP_EXPORT_CHANGED')
    else: rt.write_new(path,out)
    print('RESULT_PATH='+str(path)); print('FILE_SHA256='+rt.sha(path.read_bytes()))
    print(json.dumps({k:v for k,v in out.items() if k!='results'},indent=2)); print('DW87D_LIVE_MIXED_STOP_RECORDED; MASTER_REVOKED=YES; NO_REPLAY; WORK_COMPLETION=NO')
    print('DW87D_LIVE_MIXED_ACCEPTANCE_CANDIDATE' if acceptance(out) else 'DW87D_LIVE_MIXED_STOP_NOT_ACCEPTED')


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=('prepare','start','status','seal')); p.add_argument('--root',type=Path,required=True); p.add_argument('--source',type=Path,default=Path(os.environ.get('LOCALAPPDATA','.'))/'Codexia/smokes/dw854_live_unified_v1'); p.add_argument('--previous-owner-stopped',action='store_true'); a=p.parse_args(); root=a.root.resolve()
    if a.action=='prepare':
        require(not root.exists(),'ROOT_ALREADY_EXISTS'); ids={k:input('Chat URL for '+marker+': ') for k,marker in MARKERS.items()}; sess=prepare(root,a.source,ids); print(json.dumps({k:v for k,v in sess.items() if k!='history'},indent=2)); print('DW87D_LIVE_MIXED_PREPARED; GRANT_ADMITTED=NO; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0'); return
    with rt.owner(root/'cli-control'):
        sess,store,scope,base,plan,provider=load(root); runtime=build(sess,store,scope,base,plan,provider); approval=root/'approval.json'; expected=dict(session_digest=sess['session_digest'],program_digest=scope.digest)
        if a.action=='start':
            require(not approval.exists() and not runtime.path.exists(),'SESSION_ALREADY_APPROVED_NO_REPLAY')
            verify_start(sess); print(json.dumps({k:v for k,v in sess.items() if k!='history'},indent=2)); token='RUN '+sess['session_digest']; require(input('Type '+token+': ')==token,'EXACT_SESSION_APPROVAL_REQUIRED'); verify_start(sess)
            rt.write_new(approval,expected); runtime.admit(scope.digest); out=runtime.run(); export(root,out); return
        if not approval.exists(): require(not runtime.path.exists(),'UNAPPROVED_LEDGER'); print('DW87D_LIVE_MIXED_NOT_APPROVED'); return
        require(rt.read_json(approval)==expected,'APPROVAL_CHANGED')
        require(runtime.path.is_file(),'PARTIAL_ADMISSION_NO_REPLAY')
        if a.action=='status': print(json.dumps(runtime.status(),indent=2)); return
        require(a.previous_owner_stopped,'PREVIOUS_OWNER_STOPPED_REQUIRED'); token='SEAL '+sess['session_digest']; require(input('Type '+token+': ')==token,'EXACT_SEAL_REQUIRED'); export(root,runtime.revoke())
if __name__=='__main__': main()

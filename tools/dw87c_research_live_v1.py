"""One approved foreground cognition program over previously validated TDNR02A.
No GitHub calls, execution, holdout, protocol freeze, completion or auto regrant.
Local historical sessions and scripts remain unchanged (advisory locks only).
"""
import argparse
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
import time
from tools import dw87c_continuous_runtime_v1 as run
from tools import dw87b_program_cognition_host_v1 as m, dw87b_program_conversation_v1 as d, dw87b_program_continuation_v1 as c, dw87b_program_progression_v1 as r
from tools import dw85_standalone_driver_v1 as rt, dw86_synthesis_live_v1 as syn, dw83a_supervisor_cognition_v1 as transport
from tools.dw86_research_evidence_v1 import digest
from codexia_manual_agent.work_core import Work, WorkIngressBinding, SqliteWorkStore
from codexia_manual_agent.role_core import RoleRunState, project_role_runs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority as Ledger

require=m.require
SCHEMA='codexia.dw87c.research-live-session.v1'
ROOT='dw87c_tdnr02a_continuous_v1'
RECOVERY='dw87b_tdnr02b_recovery_review_v1'
RECOVERY_SCRIPT='cc6219101ac33693b12a416098130d3c69cbcdfb51b6bfcfaf780f8039da786b'
RECOVERY_SESSION='21484d3ff52fa6dfb4fec6b1d74c66a7fb2d69cec443b4f69eeaf4d1633f49cb'
RECOVERY_FILE='6d4ff156c9cb5f594ed683e581d255e03b9c44b71ece8edbd82793bbacaf5b16'
RECOVERY_RESULT='82e69745f0a39a2be50fe1106d8f393653c118acd6d6e9a32e2ed53e4eca43b7'
PLANNING_SESSION='a2a734c3b0dedd7f1bc11453e866f028e503ecdf991e2534d008884d2920c607'
ANCHORS=(('6b0c1581-3610-83ed-90b7-dedf790c6b68','ec6a84c7-5319-4b73-9be1-a8fd26e32194'),('6b0c159a-5b58-83ed-9dab-704fcc5cf2f1','bf17b4cc-86f2-4c84-a3e2-360e95160631'))
OBJECTIVE='Assess the validated TDNR-02A exploratory evidence, and produce a reviewed research follow-up or bounded correction. Cognition only. TDNR-02B remains blocked; no protocol freeze, execution, publication or scientific sign-off.'
OBJECTIVES={'synthesis':'Review the actual TDNR-02A exploratory tradeoffs and propose a testable follow-up hypothesis. Do not alter the rejected TDNR-02B protocol or claim authorization.', 'followup':'Develop the reviewed hypothesis into a more discriminating scientific question and identify its evidential limits. No implementation or execution; TDNR-02B remains blocked.', 'revision':'Address the exact preceding rejection while preserving the source evidence and its limitations. One correction only. No implementation or execution; TDNR-02B remains blocked.'}

def source_material(root,script):
    root=Path(root).resolve(); require(root.name==ROOT,'LIVE_ROOT_NAME')
    pilot=root.parent; recovery=pilot/RECOVERY; planning=pilot/'dw87a_tdnr02b_planning_v1'
    script=Path(script).resolve(strict=True)
    require(script.name=='dw87b_validation_recovery_review_v1.py' and rt.sha(script.read_bytes())==RECOVERY_SCRIPT,'RECOVERY_SCRIPT_CHANGED')
    spec=importlib.util.spec_from_file_location('dw87c_pinned_recovery',script); old=importlib.util.module_from_spec(spec); sys.modules[spec.name]=old; spec.loader.exec_module(old)
    with rt.owner(recovery):
        sess,store,provider=old.load(recovery); old.check_approval(recovery,sess)
        require(sess['session_digest']==RECOVERY_SESSION and sess['work_id']=='f61c8891-e61f-4e94-9d0b-bd2e5b80667b' and rt.read_json(recovery/'revoked.json')=={'session_digest':RECOVERY_SESSION},'RECOVERY_SOURCE_SCOPE')
        ev=store.events(sess['work_id']); roles=project_role_runs(ev)
        require(len(roles)==1 and roles[0].state is RoleRunState.COMPLETED,'RECOVERY_ROLE_FRONTIER')
        proof=old.receipt(sess,store,provider,roles[0],ev); result=old.reviewed_result(store,sess['work_id'],provider)
        body=dict(schema='codexia.dw87b.recovery-reviewed.v1',session_digest=RECOVERY_SESSION,receipts=[proof],result=result)
        require(digest(body)==RECOVERY_RESULT and rt.sha((recovery/'reviewed-recovery.json').read_bytes())==RECOVERY_FILE and rt.read_json(recovery/'reviewed-recovery.json')=={**body,'result_sha256':RECOVERY_RESULT},'RECOVERY_EXPORT_CHANGED')
        require(result['review_approved'] is False and result['protocol_frozen'] is False and result['execution_authorized'] is False and result['worker_receipt']['assistant_id']==ANCHORS[0][1] and proof['assistant_id']==ANCHORS[1][1], 'RECOVERY_REVIEW_CHANGED')
        require(store.events(sess['work_id'])==ev,'RECOVERY_FRONTIER_CHANGED')
    ps=rt.read_json(planning/'session.json'); require(ps['session_digest']==PLANNING_SESSION and digest({k:v for k,v in ps.items() if k!='session_digest'})==PLANNING_SESSION and rt.read_json(planning/'revoked.json')=={'session_digest':PLANNING_SESSION},'PLANNING_SOURCE_SCOPE')
    closure=Path(ps['closure']).resolve(strict=True); publication=Path(rt.read_json(closure/'session.json')['publication']).resolve(strict=True); synthesis=Path(rt.read_json(publication/'session.json')['synthesis']).resolve(strict=True)
    require(all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in (recovery,planning,closure,publication,synthesis)), 'LIVE_SOURCE_ROOT_OVERLAP')
    with rt.owner(synthesis):
        ss,_,sp=syn.load(synthesis)
        require(rt.read_json(synthesis/'revoked.json')=={'session_digest':ss['session_digest']} and ss['transport']==sess['transport'] and ps['transport']==sess['transport'],'LIVE_SOURCE_GRANTS_OR_TRANSPORT_CHANGED')
    rt.check_live_settings(ss['transport'])
    return sp.scope,ss['transport'],str(synthesis)

def make_plan(base):
    return c.Plan(c.evidence_digest(base),'synthesis',(r.Stage('synthesis',on_approve='followup',on_reject='revision'),r.Stage('followup'),r.Stage('revision')))

def scope_for(store,parent,base,expires):
    plan=make_plan(base); slots=[]
    for stage in plan.stages:
        k=stage.slot_id; p=c.Provider(base,plan,k)
        turns=tuple(m.TurnSlot(b.binding_digest,chat,anchor if k==plan.entry else d.marker(k)) for b,(chat,anchor) in zip(p.roles,ANCHORS))
        slots.append(m.ChildSlot(k,OBJECTIVES[k],p.pack.binding_digest,p.binding.binding_digest,turns))
    scope=m.CognitionProgram(parent.work_id,parent.work_digest,str(store.path.resolve(strict=True)),d.basis(plan),expires,4,tuple(slots),'high')
    d.validate_scope(scope,plan,base); return plan,scope

def session_body(root,store,parent,base,settings,synthesis,script,expires):
    plan,scope=scope_for(store,parent,base,expires)
    return dict(schema=SCHEMA,root=str(root),store_path=str(store.path.resolve()),parent_id=parent.work_id,parent_digest=parent.work_digest,source_synthesis=synthesis,source_evidence_sha256=base.value['evidence_sha256'],source_material_sha256=c.evidence_digest(base),rejected_protocol_result=RECOVERY_RESULT,recovery_script=str(script),plan=asdict(plan),program_scope=asdict(scope),program_digest=scope.digest,transport=settings,model='gpt-6',runtime_policy=run.POLICY,github_writes=0,experiment_dispatches=0,protocol_frozen=False)

def prepare(root,script):
    root=Path(root).resolve(); script=Path(script).resolve(strict=True)
    require(not root.exists(),'LIVE_ROOT_ALREADY_EXISTS')
    base,settings,synthesis=source_material(root,script)
    root.mkdir(parents=True,exist_ok=False); (root/'runtime-control').mkdir(); (root/'cli-control').mkdir()
    store=SqliteWorkStore(root/'work.sqlite3')
    parent=Work.create(objective=OBJECTIVE,ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='dw87c:'+c.evidence_digest(base),payload_digest=m.sha(OBJECTIVE)))
    store.create(parent)
    body=session_body(root,store,parent,base,settings,synthesis,script,int(time.time())+7200)
    sess={**body,'session_digest':m.sha(m.canonical(body))}; rt.write_new(root/'session.json',sess); return sess

def load(root):
    root=Path(root).resolve(strict=True); sess=rt.read_json(root/'session.json'); body={k:v for k,v in sess.items() if k!='session_digest'}
    require(sess['session_digest']==m.sha(m.canonical(body)) and body['schema']==SCHEMA,'LIVE_SESSION_CHANGED')
    script=Path(sess['recovery_script']); base,settings,synthesis=source_material(root,script)
    path=root/'work.sqlite3'; require(path.is_file() and not path.is_symlink(),'LIVE_STORE_MISSING')
    store=SqliteWorkStore(path); parent=store.snapshot(sess['parent_id']).work
    require(parent.objective==OBJECTIVE and parent.ingress.source_id=='dw87c:'+c.evidence_digest(base),'LIVE_PARENT_CHANGED')
    expires=sess['program_scope']['expires_unix']; plan,scope=scope_for(store,parent,base,expires)
    expected=session_body(root,store,parent,base,settings,synthesis,script,expires)
    require(m.canonical(expected)==m.canonical(body),'LIVE_SCOPE_CHANGED')
    return sess,store,base,plan,scope

class LiveTransport:
    def __init__(self,store,settings,history,provider): self.store,self.settings,self.history,self.provider=store,settings,history,provider
    def send_once(self,grant,prompt):
        p=self.provider(); store=self.store; ev=store.events(grant.work_id)
        roles=[role for role in project_role_runs(ev) if role.request_id==grant.request_id and role.state is RoleRunState.REQUESTED]
        require(len(roles)==1,'LIVE_REQUEST_FRONTIER')
        svc=RoleCognitionMaterializationService(store=store,instructions=p,context=c.Context(store,grant.work_id,p))
        req=svc.rematerialize_request(work_id=grant.work_id,role_run_id=roles[0].run.role_run_id).request
        grant.verify_request(req)
        rt.check_live_settings(self.settings)
        ledger=Ledger(Ledger.ledger_path(store,grant.request_id),store)
        return transport.SupervisorCognitionTransport(store=store,request=req,authority=ledger,client=self.history.get(),supervisor_file=self.settings['supervisor_file'],auth_file=self.settings['auth_file']).send_once(grant,prompt)

def build_runtime(a,plan,base,settings,*,factory=LiveTransport):
    history=rt.LazyHistory(settings['auth_file']); box={}; ts={}
    for stage in plan.stages:
        k=stage.slot_id; p=c.Provider(base,plan,k)
        ts[k]={b.binding_digest:factory(a.store,settings,history,lambda k=k:box['program'].providers[k]) for b in p.roles}
    box['program']=d.Program(a,plan,scope=base,transports=ts)
    return run.Runtime(box['program'])

def export(root,value):
    path=root/'program-stop.json'
    if path.exists(): require(rt.read_json(path)==value,'LIVE_STOP_EXPORT_CHANGED')
    else: rt.write_new(path,value)
    print('RESULT_PATH='+str(path)); print('FILE_SHA256='+rt.sha(path.read_bytes()))
    print(json.dumps({k:v for k,v in value.items() if k!='result'},indent=2))
    print('DW87C_RUNTIME_STOP_RECORDED; GRANT_REVOKED=YES; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; EXECUTION_AUTHORIZED=NO; WORK_COMPLETION=NO')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('action',choices=('prepare','start','resume','status','revoke')); ap.add_argument('--root',type=Path,required=True); ap.add_argument('--recovery-script',type=Path); ap.add_argument('--previous-owner-stopped',action='store_true'); args=ap.parse_args(); root=args.root.resolve()
    if args.action=='prepare':
        require(args.recovery_script is not None,'RECOVERY_SCRIPT_REQUIRED'); print(json.dumps(prepare(root,args.recovery_script),indent=2)); print('DW87C_PREPARED; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0'); return
    require(root.is_dir(),'LIVE_ROOT_MISSING')
    with rt.owner(root/'cli-control'):
        sess,store,base,plan,scope=load(root); approval=root/'approval.json'; ledger=d.Authority.ledger_path(store,scope.parent_id)
        if args.action=='status' and not approval.exists():
            require(not ledger.exists(),'UNAPPROVED_LEDGER'); print('DW87C_NOT_APPROVED'); return
        expected={'session_digest':sess['session_digest'],'program_digest':scope.digest}
        if args.action=='start':
            require(not approval.exists() and not ledger.exists() and time.time()<scope.expires_unix,'LIVE_START_NOT_AVAILABLE')
            print(json.dumps(sess,indent=2)); token='RUN '+sess['session_digest']
            require(input('Type '+token+': ')==token,'EXACT_RUNTIME_APPROVAL_REQUIRED')
            rt.write_new(approval,expected)
            a=d.Authority.admit(store,scope,approved_digest=scope.digest,plan=plan,base=base)
        else:
            require(rt.read_json(approval)==expected,'LIVE_APPROVAL_CHANGED'); a=d.Authority(store,scope)
        runtime=build_runtime(a,plan,base,sess['transport'])
        if args.action=='status': print(json.dumps(runtime.status(),indent=2)); return
        if args.action=='revoke':
            token='REVOKE '+sess['session_digest']; require(input('Type '+token+': ')==token,'REVOKE_NOT_APPROVED'); value=runtime.revoke()
        else:
            if args.action=='resume': require(args.previous_owner_stopped,'PREVIOUS_OWNER_STOPPED_ATTESTATION_REQUIRED')
            value=runtime.run()
        export(root,value)
if __name__=='__main__': main()

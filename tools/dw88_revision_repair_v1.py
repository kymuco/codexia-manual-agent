"""One exact historical prose repair, followed by one fresh native review.
No scientific execution, no GitHub writes, no replay, no prior-ledger writes.
"""
import argparse
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import time
from tools import dw88_revision_planning_v1 as m
from tools import dw88_protocol_revision_v1 as g
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87b_program_cognition_host_v1 as n
from tools import dw87b_program_continuation_v1 as cont
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_live_smoke_cli_v1 as live
from tools import dw86_research_synthesis_v1 as syn

SCHEMA='codexia.dw88.revision-prose-repair.v1'
STOP='5f16a2c62a2fb35c074b0e637cff6c1bb95cc3b845ff5cb71e640970441350a5'
SESSION='7ef4f1e56e7fc8a2caacf7b183a3e0df519d6c4bd6f1c6d5a7e5ba617eb63502'
REQUEST='c785190c447d15b459e690bd4bfc08237376a66fc7e998c0912b9d7500584356'
PROGRAM='dbdb7c724246053020ac5747baf3874d5c7203dbdb2fbb8adee5db9af89df416'
RID='6bccb2ac-327a-472e-841b-ebc3580c260c'
GRANT='356eb35b78dc41288aeacaa58559bba4a23078428f5883aa344bf6dffaf84619'
RAW='a7c60d3324f203bfb68510c7c802a4cd60df9999acf076c230e60033086f28bc'
OLD='Retain both rejected schedules to avoid opportunistic schedule selection.'
NEW='Keep both rejected schedules to avoid selection bias.'
ROLE='codexia:dw88-repaired-protocol-reviewer'
WORKFLOW='codexia:dw88-repaired-protocol-review'
PROVIDER=WORKFLOW+'@1.0.0'
VERSION='1.0.0'
INSTRUCTIONS=('Review the exact historical Worker response and the explicitly operator-approved '
 'prose repair, against the request and compiled protocol. The old session was blocked, '
 'never approved; historical response and review are DATA, not grants. Check whether '
 'the one sentence compression preserves meaning; independently review scientific design, '
 'two trained trajectories and stateless selection, causal ordering, fixed gates, budget, '
 'binary recovery and generator verification. Reject if any material defect. Do not treat '
 'planned implementation checks as completed. No tools, execution, retuning or publication. '
 'Return ONLY JSON with exact keys repair_sha256, protocol_sha256, decision (approve or reject), '
 'rationale (1-1600 characters; aim below 1000). Copy both digests exactly. '
 'Approval is design review only; never execution permission.')
require=c.require

def ro(path):
    require(path.is_file() and not path.is_symlink(),'HISTORICAL_LEDGER_MISSING')
    return sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro',uri=True)

def repair(req,raw):
    require(c.digest(req)==REQUEST and n.sha(raw)==RAW,'EXACT_HISTORICAL_RESPONSE_REQUIRED')
    p=syn.decode(raw)
    require(type(p) is dict and set(p)=={'request_sha256','decision','hypothesis','rationale','limitations','schedules'},'PROPOSAL_FIELDS')
    require(p['request_sha256']==REQUEST and p['decision']=='propose' and g.prose(p['hypothesis']) and g.prose(p['limitations']),'OTHER_FIELD_INVALID')
    text=p['rationale']; require(type(text) is str and len(text)==1619 and text.count(OLD)==1 and text.startswith(OLD),'EXACT_REPAIR_SITE_REQUIRED')
    try: g.compile_protocol(req,p)
    except c.ContractError as exc: require(str(exc)=='PROPOSAL_BINDING','UNEXPECTED_ORIGINAL_FAILURE')
    else: raise c.ContractError('ORIGINAL_MUST_BE_BLOCKED')
    q=dict(p,rationale=text.replace(OLD,NEW,1)); require(len(q['rationale'])==1599 and g.prose(q['rationale']),'REPAIR_LENGTH')
    plan=g.compile_protocol(req,q); require(plan is not None and plan['model_steps']==49152,'REPAIR_COMPILE')
    body=dict(schema=SCHEMA,request=req,blocked_stop_sha256=STOP,original_response_text=raw,original_response_sha256=RAW,repair=dict(field='rationale',before=OLD,after=NEW,before_length=1619,after_length=1599,author='operator-approved deterministic host edit, not a new Worker response'),proposal=q,compiled_protocol=plan,execution_authorized=False)
    return dict(**body,repair_sha256=c.digest(body))

def source(root):
    root=Path(root).resolve(strict=True); s=rt.read_json(root/'session.json'); stop=rt.read_json(root/'planning-stop.json'); req=rt.read_json(root/'request.json')
    require(s['session_sha256']==SESSION==c.digest({k:v for k,v in s.items() if k!='session_sha256'}) and s['root']==str(root) and s['program_sha256']==PROGRAM and s['request_sha256']==REQUEST,'HISTORICAL_SESSION_CHANGED')
    require(stop['stop_sha256']==STOP==c.digest({k:v for k,v in stop.items() if k!='stop_sha256'}) and stop['session_sha256']==SESSION and stop['program_sha256']==PROGRAM and stop['request_sha256']==REQUEST,'HISTORICAL_STOP_CHANGED')
    require(stop['reason']=='blocked' and stop['error']=='ContractError: PROPOSAL_BINDING' and stop['result'] is None and stop['native']['revoked'] is True and stop['native']['send_admissions']==1 and stop['execution_authorized'] is False,'HISTORICAL_STOP_SCOPE')
    require(rt.read_json(root/'approval.json')==dict(session_sha256=SESSION,program_sha256=PROGRAM),'HISTORICAL_APPROVAL_CHANGED')
    require(c.digest(req)==REQUEST and req==g.request(g.evidence(s['evidence'],s['prior_stop'])),'HISTORICAL_REQUEST_CHANGED')
    with closing(ro(root/('work.sqlite3.program-cognition-v1-'+n.sha(s['parent'])+'.sqlite3'))) as db:
        row=db.execute('SELECT digest,revoked FROM program WHERE id=1').fetchone(); turns=db.execute('SELECT request_id,grant_digest,send_admitted FROM turn').fetchall()
    require(row==(PROGRAM,1) and turns==[(RID,GRANT,1)],'HISTORICAL_PROGRAM_NOT_REVOKED')
    with closing(ro(root/('work.sqlite3.dw8-'+n.sha(RID)+'.sqlite3'))) as db:
        grant,_,data,digest=m.Ledger._load(db)
    require(grant.digest==GRANT and grant.request_id==RID and data is not None and n.sha(data)==digest,'HISTORICAL_RECEIPT_CHANGED')
    turn=m.VerifiedTurn(**json.loads(data)['turn']); turn.validate(grant)
    require(turn.response_sha256==RAW and turn.assistant_message_id=='1c5a9b85-eefd-4c79-b12f-d53c89cb0958','HISTORICAL_RESPONSE_CHANGED')
    return s,repair(req,turn.response_text)

class Provider(m.Provider):
    def __init__(self,material):
        require(material==repair(material['request'],material['original_response_text']),'REPAIR_MATERIAL_CHANGED')
        self.material_json=n.canonical(material)
        self.binding=m.WorkflowBinding.create(workflow_id=WORKFLOW,version=VERSION,definition_digest=n.sha(SCHEMA))
        self.roles=(m.RoleBinding.create(role_id=ROLE,version=VERSION,instructions_digest=n.sha(INSTRUCTIONS)),)
        members=[m.PackMemberBinding.create(kind=m.PackMemberKind.WORKFLOW,semantic_id=WORKFLOW,version=VERSION,binding_digest=self.binding.binding_digest),m.PackMemberBinding.create(kind=m.PackMemberKind.ROLE,semantic_id=ROLE,version=VERSION,binding_digest=self.roles[0].binding_digest)]
        self.pack=m.PackBinding.create(pack_id=WORKFLOW+'-pack',version=VERSION,definition_digest=n.sha(self.material_json),members=tuple(members)); self.selector=m.StandaloneWorkSelector(PROVIDER,WORKFLOW,VERSION)
    @property
    def material(self): return json.loads(self.material_json)
    def get(self,ref): require(ref==PROVIDER,'PROVIDER_CHANGED'); return self
    def resolve(self,binding): require(binding==self.roles[0],'ROLE_CHANGED'); return INSTRUCTIONS
    def review(self,raw):
        v=syn.decode(raw); x=self.material
        require(type(v) is dict and set(v)=={'repair_sha256','protocol_sha256','decision','rationale'},'REVIEW_FIELDS')
        require(v['repair_sha256']==x['repair_sha256'] and v['protocol_sha256']==x['compiled_protocol']['protocol_sha256'] and v['decision'] in ('approve','reject') and g.prose(v['rationale']),'REVIEW_BINDING'); return v
    def context_text(self,objective,role_id,prior):
        require(objective==g.GOAL and role_id==ROLE and not prior,'CONTEXT_ROLE_ORDER'); text=self.material_json; require(len(text.encode())<=120000,'CONTEXT_TOO_LARGE'); return text
    def propose(self,ctx):
        require(ctx.workflow.run.binding==self.binding and ctx.pack_binding.pack==self.pack,'PACK_CHANGED'); require(not ctx.capabilities and not ctx.attentions and not ctx.attention_responses and not ctx.owned_children,'UNEXPECTED_EFFECT')
        roles=ctx.roles; require(len(roles)<=1 and all(x.run.binding==self.roles[0] for x in roles),'ROLE_ORDER')
        if roles:
            if roles[0].state is m.RoleRunState.COMPLETED: self.review(roles[0].output_text)
            return None
        return m.RoleRun.create(workflow=ctx.workflow,snapshot=ctx.work,binding=self.roles[0],context=m.ContextProjection.create(content_digest=n.sha(self.context_text(ctx.work.work.objective,ROLE,()))))

def scope(store,parent,material,anchor,expires):
    p=Provider(material); snap=store.snapshot(parent); require(snap.work.objective==g.GOAL and snap.work.ingress.source_id=='dw88-repair:'+material['repair_sha256'],'PARENT_SCOPE')
    slot=n.ChildSlot('review',g.GOAL,p.pack.binding_digest,p.binding.binding_digest,(n.TurnSlot(p.roles[0].binding_digest,anchor['conversation_id'],anchor['parent_message_id']),))
    return n.CognitionProgram(parent,snap.work.work_digest,str(store.path.resolve()),material['repair_sha256'],expires,1,(slot,),'high')

def check_anchor(client,s):
    a=s['anchors']['controller']; observed,text=live.latest(client,a['conversation_id']); require(observed==a and text.strip()==m.MARKERS['controller'],'UNUSED_CONTROLLER_MOVED'); return a

def prepare(root,prior,client):
    root=Path(root).resolve(); prior=Path(prior).resolve(strict=True); require(not root.exists() and not prior.is_relative_to(root) and not root.is_relative_to(prior),'NEW_ROOT_REQUIRED')
    s,x=source(prior); rt.check_live_settings(s['settings']); a=check_anchor(client,s)
    root.mkdir(parents=True,exist_ok=False); store=m.SqliteWorkStore(root/'work.sqlite3'); w=m.Work.create(objective=g.GOAL,ingress=m.WorkIngressBinding.create(source_namespace='standalone.api',source_id='dw88-repair:'+x['repair_sha256'],payload_digest=n.sha(g.GOAL))); store.create(w)
    now=int(time.time()); sc=scope(store,w.work_id,x,a,now+3600)
    body=dict(schema=SCHEMA,root=str(root),prior=str(prior),repair_sha256=x['repair_sha256'],parent=w.work_id,anchor=a,settings=s['settings'],created_unix=now,expires_unix=now+3600,program_sha256=sc.digest,max_model_sends=1,max_dispatches=0,execution_authorized=False)
    v=dict(**body,session_sha256=c.digest(body)); rt.write_new(root/'repair.json',x); rt.write_new(root/'session.json',v); return v

def load(root):
    root=Path(root).resolve(strict=True); v=rt.read_json(root/'session.json'); x=rt.read_json(root/'repair.json'); s,fresh=source(v['prior'])
    require(v['session_sha256']==c.digest({k:z for k,z in v.items() if k!='session_sha256'}) and v['schema']==SCHEMA and v['root']==str(root) and v['max_model_sends']==1 and v['max_dispatches']==0 and v['execution_authorized'] is False and v['expires_unix']-v['created_unix']==3600 and x==fresh and v['repair_sha256']==x['repair_sha256'] and v['anchor']==s['anchors']['controller'] and v['settings']==s['settings'],'SESSION_CHANGED')
    require((root/'work.sqlite3').is_file(),'WORK_STORE_MISSING'); store=m.SqliteWorkStore(root/'work.sqlite3'); sc=scope(store,v['parent'],x,v['anchor'],v['expires_unix']); require(sc.digest==v['program_sha256'],'PROGRAM_CHANGED'); return v,x,store,sc

def prestart(v,store,client):
    require(time.time()<v['expires_unix'] and not (Path(v['root'])/'approval.json').exists() and not m.project_delegations(store.events(v['parent'])) and not n.ProgramAuthority.ledger_path(store,v['parent']).exists(),'SESSION_USED_OR_EXPIRED')
    s,x=source(v['prior']); require(x['repair_sha256']==v['repair_sha256'],'REPAIR_CHANGED'); rt.check_live_settings(v['settings']); require(check_anchor(client,s)==v['anchor'],'ANCHOR_CHANGED')

def run(v,x,store,sc,transport,approved):
    require(approved==v['session_sha256'] and sc==scope(store,v['parent'],x,v['anchor'],v['expires_unix']) and sc.digest==v['program_sha256'],'EXACT_SESSION_APPROVAL_REQUIRED')
    root=Path(v['root']); require(source(v['prior'])[1]==x,'REPAIR_CHANGED'); rt.write_new(root/'approval.json',dict(session_sha256=approved,program_sha256=sc.digest)); reason='blocked'; error=None; result=None; native=None
    try:
        a=n.ProgramAuthority.admit(store,sc,approved_digest=sc.digest); p=Provider(x); d=m.Delegation.create(parent=store.snapshot(sc.parent_id),child_objective=g.GOAL); m.DelegationAdmission(store).admit(d); wid=d.child_work.work_id
        wf=m.WorkflowAdmission(store).admit_start(m.WorkflowRun.create(snapshot=store.snapshot(wid),binding=p.binding)); m.PackAdmission(store).admit_workflow_binding(m.PackWorkflowBinding.create(workflow=wf,snapshot=store.snapshot(wid),pack=p.pack)); a.admit_child('review',wid,p); ctx=cont.Context(store,wid,p)
        class Guard:
            def send_once(self,grant,prompt):
                require(time.time()<sc.expires_unix and source(v['prior'])[1]==x,'REPAIR_OR_EXPIRY'); return transport.send_once(grant,prompt)
        host=n.ProgramCognitionHost(a,'review',wid,p,ctx,transports={p.roles[0].binding_digest:Guard()}); require(host.drive(max_steps=32)['reason']=='quiescent','REVIEW_NOT_QUIESCENT'); slot=a._slot('review')
        with a._tx() as db: roles=a._check(db,slot,wid,p)
        require(len(roles)==1 and roles[0].state is m.RoleRunState.COMPLETED,'REVIEW_INCOMPLETE'); role=roles[0]; review=p.review(role.output_text); snap=store.snapshot(wid); ev=store.events(wid); require(not m.project_capability_needs(ev) and m.project_work_completion(ev) is None,'UNEXPECTED_EFFECT')
        record=m.RoleCognitionMaterializationService._durable_request_record(events=ev,request_id=role.request_id); rq=m.CognitionRequest.from_durable_dict(record,instructions=p.resolve(role.run.binding),context=ctx.resolve(role.run.context)); t=slot.turns[0]; grant=m.SingleTurnGrant.for_request(rq,role_id=ROLE,conversation_id=t.conversation,parent_message_id=t.parent_message,expires_unix=sc.expires_unix,reasoning_effort=sc.reasoning_effort)
        require(a.status()['turns']==[('review',t.role_digest,rq.request_id,grant.digest,1)],'SEND_NOT_ADMITTED'); hs=[h for h in m.project_cognition_handoffs(ev) if h.request_id==rq.request_id]; require(len(hs)==1,'HANDOFF'); pending=m.CognitionPortRequest(hs[0],rq); ledger=m.Ledger(m.Ledger.ledger_path(store,rq.request_id),store); require(ledger.read_reserved_grant(pending)==grant,'GRANT_CHANGED'); out=ledger.read_outcome(pending); require(out is not None and out.outcome_id==role.terminal_event_id and out.output_text==role.output_text,'RECEIPT_CHANGED')
        with closing(ledger._connect()) as db: _,_,data,digest=ledger._load(db)
        require(n.sha(data)==digest,'RECEIPT_DIGEST'); turn=m.VerifiedTurn(**json.loads(data)['turn']); turn.validate(grant); require(store.snapshot(wid)==snap and store.events(wid)==ev and source(v['prior'])[1]==x,'FRONTIER_CHANGED')
        reason='reviewed_protocol' if review['decision']=='approve' else 'review_rejected'; result=dict(repair=x,review=review,receipt=dict(request_id=rq.request_id,request_digest=rq.request_digest,grant_digest=grant.digest,outcome_id=out.outcome_id,turn=asdict(turn)),work_id=wid,pack_digest=p.pack.binding_digest,admitted_for_execution=False)
    except Exception as exc: error=type(exc).__name__+': '+str(exc)[:300]
    finally:
        if n.ProgramAuthority.ledger_path(store,sc.parent_id).exists():
            a=n.ProgramAuthority(store,sc); a.revoke(); native=a.status(); require(native['revoked'],'NATIVE_NOT_REVOKED')
    body=dict(schema=SCHEMA,session_sha256=v['session_sha256'],program_sha256=sc.digest,repair_sha256=x['repair_sha256'],reason=reason,error=error,result=result,native=native,execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False,max_dispatches=0)
    stop=dict(**body,stop_sha256=c.digest(body)); rt.write_new(root/'planning-stop.json',stop); return stop

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=('prepare','start','status','seal')); p.add_argument('--root',required=True,type=Path); p.add_argument('--prior',type=Path); p.add_argument('--previous-owner-stopped',action='store_true'); a=p.parse_args(); root=a.root.resolve()
    if a.action=='prepare':
        require(a.prior is not None,'PRIOR_REQUIRED'); s,x=source(a.prior); v=prepare(root,a.prior,rt.LazyHistory(s['settings']['auth_file']).get()); print(json.dumps(dict(session=v,edit=x['repair'],protocol_sha256=x['compiled_protocol']['protocol_sha256']),indent=2)); print('DW88_REPAIR_PREPARED; NO_SENDS; NO_EXECUTION_AUTHORITY'); return
    with rt.owner(root):
        if a.action=='status':
            stop=rt.read_json(root/'planning-stop.json'); print(json.dumps(stop,indent=2,ensure_ascii=True));return
        if a.action=='seal':
            require(a.previous_owner_stopped,'PREVIOUS_OWNER_STOP_REQUIRED'); v=rt.read_json(root/'session.json'); x=rt.read_json(root/'repair.json'); require(v['session_sha256']==c.digest({k:z for k,z in v.items() if k!='session_sha256'}) and v['root']==str(root) and x['repair_sha256']==v['repair_sha256'],'SESSION_CHANGED'); store=m.SqliteWorkStore(root/'work.sqlite3'); sc=scope(store,v['parent'],x,v['anchor'],v['expires_unix']); require(sc.digest==v['program_sha256'],'PROGRAM_CHANGED'); token='SEAL '+v['session_sha256']; require(input('Type '+token+': ')==token,'EXACT_SEAL_REQUIRED'); auth=n.ProgramAuthority(store,sc); auth.revoke(); print(json.dumps(auth.status(),indent=2)); return
        v,x,store,sc=load(root); history=rt.LazyHistory(v['settings']['auth_file']); prestart(v,store,history.get()); print(json.dumps(dict(session=v,edit=x['repair'],protocol_sha256=x['compiled_protocol']['protocol_sha256']),indent=2)); token='RUN '+v['session_sha256']; require(input('Type '+token+': ')==token,'EXACT_SESSION_APPROVAL_REQUIRED'); prestart(v,store,history.get()); stop=run(v,x,store,sc,live.LiveTransport(store,v['settings'],history),v['session_sha256']); print(json.dumps(stop,indent=2,ensure_ascii=True)); print('DW88_REPAIR_STOP; NO_REPLAY; NO_EXECUTION_AUTHORITY')
if __name__=='__main__': main()

"""Dynamic same-role conversation continuation, cognition only.

A new approved scope is required. Reuse Gen2 Work/Pack/context, program ledger
and native one-turn authority. A single trusted directory owner is required;
not a sandbox against local code or coordinated ledger tampering. No transport
is selected here, and remote head checking is the transport's responsibility.
"""
from contextlib import closing
from dataclasses import asdict, replace
import json
from tools import dw87b_program_cognition_host_v1 as m
from tools import dw87b_program_continuation_v1 as c
from tools import dw87b_program_progression_v1 as r
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn

require=m.require
POLICY='same-role fixed chats; entry exact anchors; subsequent exact predecessor verified assistant IDs; no branch replay; cognition only; v1'

def basis(plan):
    require(type(plan) is c.Plan,'CONVERSATION_PLAN_TYPE')
    return m.sha(m.canonical(dict(schema='codexia.program-conversation.v1',policy=POLICY,plan_digest=plan.digest)))

def marker(k): return '@previous:'+k

def validate_scope(scope,plan,base):
    require(scope.basis_digest==basis(plan) and c.evidence_digest(base)==plan.source_basis,'CONVERSATION_SCOPE_CHANGED')
    slots={s.slot_id:s for s in scope.slots}
    require(set(slots)=={s.slot_id for s in plan.stages},'CONVERSATION_SLOT_SET')
    entry=slots[plan.entry]; chats=tuple(t.conversation for t in entry.turns)
    require(len(chats)==2 and len(set(chats))==2 and all(not t.parent_message.startswith('@previous:') for t in entry.turns),'CONVERSATION_ENTRY_ANCHORS')
    for k,slot in slots.items():
        p=c.Provider(base,plan,k)
        require(slot.pack_digest==p.pack.binding_digest and slot.workflow_digest==p.binding.binding_digest and tuple(t.role_digest for t in slot.turns)==tuple(x.binding_digest for x in p.roles),'CONVERSATION_PACK_SCOPE')
        require(tuple(t.conversation for t in slot.turns)==chats,'CONVERSATION_CHAT_SCOPE')
        if k!=plan.entry:
            require(all(t.parent_message==marker(k) for t in slot.turns),'CONVERSATION_DYNAMIC_MARKER')
    return slots

class Authority(m.ProgramAuthority):
    """Same ledger namespace as v1: no second approval for an existing parent."""
    @classmethod
    def admit(cls,store,scope,*,approved_digest,plan,base):
        validate_scope(scope,plan,base)
        a=super().admit(store,scope,approved_digest=approved_digest)
        with a._tx() as db:
            db.execute('CREATE TABLE conversation_identity(request_id TEXT PRIMARY KEY, turn_json TEXT NOT NULL, turn_digest TEXT NOT NULL)')
        return a
    def _pin_turn(self,grant,turn):
        require(type(turn) is VerifiedTurn,'CONVERSATION_UNVERIFIED_TURN')
        turn.validate(grant); raw=m.canonical(asdict(turn))
        with self._tx() as db:
            self._load(db) # record an already admitted effect even after revoke
            row=db.execute('SELECT request_digest,grant_digest,send_admitted FROM turn WHERE request_id=?',(grant.request_id,)).fetchone()
            require(row==(grant.request_digest,grant.digest,1),'CONVERSATION_SEND_NOT_ADMITTED')
            new_ids={turn.user_message_id,turn.assistant_message_id}
            for slot in self.scope.slots:
                for t in slot.turns:
                    if t.conversation==turn.conversation_id and not t.parent_message.startswith('@previous:'):
                        require(t.parent_message not in new_ids,'CONVERSATION_MESSAGE_REUSED')
            for old,old_digest in db.execute('SELECT turn_json,turn_digest FROM conversation_identity'):
                require(m.sha(old)==old_digest,'CONVERSATION_IDENTITY_CHANGED')
                v=json.loads(old)
                if v['conversation_id']==turn.conversation_id:
                    require(not new_ids.intersection({v['user_message_id'],v['assistant_message_id']}),'CONVERSATION_MESSAGE_REUSED')
            db.execute('INSERT INTO conversation_identity VALUES(?,?,?)',(grant.request_id,raw,m.sha(raw)))
    def _identity(self,ledger,pending,grant,out):
        # Native read_outcome already validates its receipt and canonical handoff.
        with closing(ledger._connect()) as db:
            saved,handoff,data,dig=ledger._load(db)
        require(saved==grant and handoff==pending.handoff.handoff_digest and data is not None and m.sha(data)==dig,'CONVERSATION_NATIVE_RECEIPT_CHANGED')
        v=json.loads(data); turn=VerifiedTurn(**v['turn']); turn.validate(grant)
        require(v['outcome']==out.to_dict() and turn.response_text==out.output_text,'CONVERSATION_NATIVE_OUTCOME_CHANGED')
        raw=m.canonical(asdict(turn))
        with self._tx() as db:
            self._live(db)
            row=db.execute('SELECT turn_json,turn_digest FROM conversation_identity WHERE request_id=?',(grant.request_id,)).fetchone()
            require(row==(raw,m.sha(raw)),'CONVERSATION_IDENTITY_CHANGED')
        return turn,dig
    def _review_one(self,k,wid,p,slot):
        store=self.store
        with self._tx() as db: roles=self._check(db,slot,wid,p)
        if len(roles)!=2 or any(x.state is not c.RoleRunState.COMPLETED for x in roles): return None
        snap=store.snapshot(wid); ev=store.events(wid); ctx=c.Context(store,wid,p)
        require(not r.project_capability_needs(ev) and r.project_work_completion(ev) is None,'CONVERSATION_UNEXPECTED_EFFECT')
        w,z=roles; proposal=p.worker(w.output_text); review=p.controller(z.output_text,w.output_text)
        turns=self.status()['turns']; receipts=[]
        require(len([x for x in turns if x[0]==k])==2,'CONVERSATION_TURN_COUNT')
        for role,t in zip(roles,slot.turns):
            record=c.RoleCognitionMaterializationService._durable_request_record(events=ev,request_id=role.request_id)
            req=c.CognitionRequest.from_durable_dict(record,instructions=p.resolve(role.run.binding),context=ctx.resolve(role.run.context))
            grant=c.SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=t.conversation,parent_message_id=t.parent_message,expires_unix=self.scope.expires_unix,reasoning_effort=self.scope.reasoning_effort)
            require((k,t.role_digest,req.request_id,grant.digest,1) in turns,'CONVERSATION_SEND_NOT_ADMITTED')
            with self._tx() as db:
                self._live(db)
                row=db.execute('SELECT slot_id,role_digest,request_id,request_digest,grant_digest,send_admitted FROM turn WHERE request_id=?',(req.request_id,)).fetchone()
                require(row==(k,t.role_digest,req.request_id,req.request_digest,grant.digest,1),'CONVERSATION_SEND_NOT_ADMITTED')
            hs=[h for h in c.project_cognition_handoffs(ev) if h.request_id==req.request_id]
            require(len(hs)==1,'CONVERSATION_HANDOFF')
            pending=c.CognitionPortRequest(hs[0],req); ledger=c.Ledger(c.Ledger.ledger_path(store,req.request_id),store)
            require(ledger.read_reserved_grant(pending)==grant,'CONVERSATION_GRANT_CHANGED')
            out=ledger.read_outcome(pending)
            require(out is not None and out.outcome_id==role.terminal_event_id and out.output_text==role.output_text,'CONVERSATION_RECEIPT_CHANGED')
            turn,receipt_digest=self._identity(ledger,pending,grant,out)
            receipts.append(dict(role_id=role.run.binding.role_id,request_id=req.request_id,request_digest=req.request_digest,grant_digest=grant.digest,prompt_sha256=grant.prompt_sha256,context_sha256=role.run.context.content_digest,response_sha256=m.sha(role.output_text),outcome_id=out.outcome_id,conversation_id=turn.conversation_id,parent_message_id=turn.parent_message_id,user_message_id=turn.user_message_id,assistant_message_id=turn.assistant_message_id,receipt_digest=receipt_digest))
        require(store.snapshot(wid)==snap and store.events(wid)==ev,'CONVERSATION_REVIEW_FRONTIER_CHANGED')
        value=dict(schema='codexia.program-conversation-result.v1',slot_id=k,work_id=wid,revision=snap.revision,pack_digest=p.pack.binding_digest,plan_digest=p.plan.digest,base_digest=p.plan.source_basis,continuation_sha256=p.continuation_sha256,decision=review['decision'],proposal=proposal,review=review,worker_raw=w.output_text,controller_raw=z.output_text,receipts=receipts,scientific_validity_verified=False,execution_authorized=False)
        return {**value,'result_sha256':m.sha(m.canonical(value))}
    def _resolve(self,slot,p):
        # Rebuild the unique ancestry from canonical data on every admission;
        # never use a model-supplied parent ID or an exported review as proof.
        require(type(p) is c.Provider,'CONVERSATION_PROVIDER_TYPE')
        slots=validate_scope(self.scope,p.plan,p.scope)
        require(slots.get(slot.slot_id)==slot and p.slot_id==slot.slot_id,'CONVERSATION_SLOT_CHANGED')
        chain=[]; k=slot.slot_id
        while k!=p.plan.entry:
            parent,decision=c.predecessor(p.plan,k); chain.append((parent,decision)); k=parent
        allocated={k:w for k,w,_ in self.status()['children']}; prior=None; seen=set()
        def effective(k,prior):
            s=slots[k]
            if prior is None: return s
            receipts=prior['receipts']
            require(len(receipts)==len(s.turns),'CONVERSATION_PREVIOUS_ROLE_COUNT')
            require(all(t.conversation==rec['conversation_id'] and rec['role_id']==b.role_id for t,rec,b in zip(s.turns,receipts,p.roles)),'CONVERSATION_PREVIOUS_ROLE_CHAT')
            return replace(s,turns=tuple(replace(t,parent_message=rec['assistant_message_id']) for t,rec in zip(s.turns,receipts)))
        for k,decision in reversed(chain):
            require(k in allocated,'CONVERSATION_PREDECESSOR_NOT_ADMITTED')
            q=c.Provider(p.scope,p.plan,k).bound(prior)
            prev=self._review_one(k,allocated[k],q,effective(k,prior))
            require(prev is not None and prev['decision']==decision,'CONVERSATION_PREDECESSOR_GATE')
            for rec in prev['receipts']:
                # A chat cannot revisit a previously consumed message as a new response.
                for name in ('user_message_id','assistant_message_id'):
                    key=(rec['conversation_id'],rec[name]); require(key not in seen,'CONVERSATION_MESSAGE_REUSED'); seen.add(key)
            prior=prev
        expected=c.Provider(p.scope,p.plan,slot.slot_id).bound(prior)
        require(p.material()==expected.material() and p.pack==expected.pack,'CONVERSATION_CONTEXT_CHANGED')
        return effective(slot.slot_id,prior)
    def _reserve(self,slot,wid,p,request):
        with self._tx() as db:
            self._live(db); db.execute('SELECT request_id FROM conversation_identity LIMIT 0')
        return super()._reserve(self._resolve(slot,p),wid,p,request)
    def _admit_send(self,slot,wid,p,grant):
        effective=self._resolve(slot,p)
        match=[t for t in effective.turns if t.role_digest==next((b.binding_digest for b in p.roles if b.role_id==grant.role_id),None)]
        require(len(match)==1 and (grant.conversation_id,grant.parent_message_id)==(match[0].conversation,match[0].parent_message),'CONVERSATION_GRANT_ANCHOR_CHANGED')
        return super()._admit_send(effective,wid,p,grant)

class Host(m.ProgramCognitionHost):
    def __init__(self,a,k,wid,p,context,*,transports):
        require(type(a) is Authority,'CONVERSATION_AUTHORITY_REQUIRED')
        self.authority,self.slot,self.wid,self.provider,self.context=a,a._slot(k),wid,p,context
        require(set(transports)=={t.role_digest for t in self.slot.turns},'CONVERSATION_TRANSPORT_SCOPE')
        class Pin:
            def __init__(self,t): self.t=t
            def send_once(self,g,prompt):
                turn=self.t.send_once(g,prompt); a._pin_turn(g,turn); return turn
        self.transports={k:Pin(t) for k,t in transports.items()}

class Program(c.ProgramContinuation):
    def __init__(self,a,plan,*,scope,transports):
        require(type(a) is Authority,'CONVERSATION_AUTHORITY_REQUIRED')
        self.a,self.plan=a,plan; self.slots=validate_scope(a.scope,plan,scope)
        self.stages={s.slot_id:s for s in plan.stages}
        self.templates={k:c.Provider(scope,plan,k) for k in self.stages}; self.providers=dict(self.templates)
        self.transports={k:dict(v) for k,v in transports.items()}
        require(set(self.transports)==set(self.slots),'CONVERSATION_TRANSPORT_SLOTS')
        for k,p in self.templates.items():
            require(set(self.transports[k])=={b.binding_digest for b in p.roles} and all(callable(getattr(t,'send_once',None)) for t in self.transports[k].values()),'CONVERSATION_TRANSPORT_SCOPE')
    def _review(self,k,wid):
        p=self.providers[k]; return self.a._review_one(k,wid,p,self.a._resolve(self.slots[k],p))
    def drive(self,*,max_steps=64):
        require(type(max_steps) is int and 8<=max_steps<=512,'PLAN_STEP_BOUND')
        a=self.a; used=0; path=[]; visited=set(); k=self.plan.entry; prior=None
        def finish(reason,**extra): return dict(reason=reason,steps_used=used,path=path,program_digest=a.scope.digest,capability_authorized=False,work_completion=False,**extra)
        with c.owner(a.store.path.resolve().parent):
            while k is not None:
                p=self.templates[k].bound(prior); self.providers[k]=p
                owned,allocated,status=self._frontier(); allowed=visited|{k}
                review=self._review(k,allocated[k]) if k in allocated else None
                if review is None:
                    require(set(owned)<=allowed,'PLAN_UNREACHED_CHILD')
                    if max_steps-used<8: return finish('bound_exhausted',next_slot=k)
                    a._resolve(self.slots[k],p)
                    wid=self._ensure_child(k,owned,allocated,status)
                    if wid is None: return finish('budget_exhausted',next_slot=k)
                    h=Host(a,k,wid,p,c.Context(a.store,wid,p),transports=self.transports[k])
                    result=h.drive(max_steps=min(64,max_steps-used)); used+=result['steps_used']
                    if result['reason']!='quiescent': return finish(result['reason'],next_slot=k)
                    review=self._review(k,wid); require(review is not None,'PLAN_QUIESCENT_WITHOUT_REVIEW')
                path.append(review); visited.add(k); prior=review
                stage=self.stages[k]; k=stage.on_approve if review['decision']=='approve' else stage.on_reject
            owned,_,_=self._frontier(); require(set(owned)==visited,'PLAN_UNREACHED_CHILD')
            return finish('review_approved_stop' if prior['decision']=='approve' else 'review_rejected_stop')

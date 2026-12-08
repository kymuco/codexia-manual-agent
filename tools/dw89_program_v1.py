"""Historical DW8.9 coordinator over the installed program authority.
The shared journal and validation primitives are imported without changing
class identities or persisted formats. Program remains a historical pilot.
"""
import time  # Historical callers use this shared clock module.
from codexia_manual_agent.standalone_host.program_authority import (
    Blocked, require, canonical, digest, sha, hex64, strict,
    Budget, Capability, Registry, Journal,
)


class Program:
    """Multi-cycle coordinator over registered trusted ports and model port.
    Model port must enforce native grants/receipts before returning raw text.
    This kernel does not itself authenticate a live transport or confer authority.
    """
    def __init__(self,journal,registry,model):
        require(journal.config['registry']==registry.manifest,'REGISTRY_CHANGED');self.j=journal;self.registry=registry;self.model=model
    def ask(self,key,request,validate):
        def check(raw):
            require(type(raw) is str,'MODEL_RECEIPT_TYPE');v=strict(raw)
            require(v.get('request_sha256')==digest(request),'MODEL_REQUEST_BINDING');return validate(v)
        try:return self.j.effect(key,request,{'sends':1},self.model,check)
        except Blocked as e:
            # Only presentation/JSON/field failures may receive ONE correction.
            # Never repair a lost send, invalid authority, expired or rejected decision.
            if str(e) not in {'INVALID_JSON','JSON_OBJECT_REQUIRED','ENVELOPE_END','DUPLICATE_KEY','NONFINITE_JSON','RESPONSE_SIZE','MODEL_FIELDS','MODEL_REQUEST_BINDING','MODEL_PROSE'}:raise
            entries=[v['data'] for v in self.j.events() if v['kind']=='receipt' and v['data']['key']==key]
            require(len(entries)==1,'REPAIR_NO_RECEIPT')
            correction=dict(stage='repair',original_request=request,original_request_sha256=digest(request),raw_sha256=entries[0]['raw_sha256'],raw=entries[0]['raw'],error=str(e),authority='none; correct response only')
            # Repaired response must bind ORIGINAL request and undergo same validator.
            return self.j.effect(key+'/repair',correction,{'sends':1,'repairs':1},self.model,check)
    def run(self,basis):
        require(digest(basis)==self.j.config['basis_sha256'],'BASIS_CHANGED');history=basis
        for i in range(self.j.budget.cycles):
            prefix=f'cycle/{i}'
            def plan_check(v):
                require(set(v)=={'request_sha256','decision','capability','capability_id','proposal'},'MODEL_FIELDS')
                require(v['decision'] in ('plan','stop'),'PLAN_DECISION');return v
            req=dict(stage='plan',cycle=i,objective=self.j.config['objective'],history=history,registry=self.registry.manifest,authority='none; proposals only')
            proposal=self.ask(prefix+'/plan',req,plan_check)
            if proposal['decision']=='stop':return self.j.stop('PLANNER_STOP')
            spec,port=self.registry.resolve(proposal['capability'],proposal['capability_id']);plan=port.compile(proposal['proposal'],history)
            require(type(plan) is dict and type(plan.get('model_steps')) is int and 0<plan['model_steps']<=spec.max_steps,'COMPILED_BUDGET')
            def review_check(v):
                require(set(v)=={'request_sha256','decision','rationale'},'MODEL_FIELDS');require(v['decision'] in ('approve','reject'),'REVIEW_DECISION');require(type(v['rationale']) is str and 0<len(v['rationale'])<=1600,'MODEL_PROSE');return v
            review_req=dict(stage='critique',cycle=i,plan=plan,proposal=proposal,authority='none; review only')
            review=self.ask(prefix+'/critique',review_req,review_check)
            if review['decision']=='reject':return self.j.stop('PLAN_REJECTED')
            dispatch=dict(program=self.j.id,cycle=i,capability_id=spec.id,plan=plan,review_sha256=digest(review))
            if not any(e['kind']=='intent' and e['data']['key']==prefix+'/execute' for e in self.j.events()):
                require(self.j.usage()['sends']+2<=self.j.budget.sends,'REVIEW_BUDGET_REQUIRED')
            evidence=self.j.effect(prefix+'/execute',dispatch,{'dispatches':1,'steps':plan['model_steps'],'cycles':1},port.execute,lambda raw:port.verify(dispatch,raw))
            require(type(evidence) is dict and evidence.get('assessment') in ('hypothesis_pass','hypothesis_fail'),'EVIDENCE_CONTRACT')
            def result_check(v):
                require(set(v)=={'request_sha256','decision','assessment','next_hypothesis','limitations'},'MODEL_FIELDS');require(v['decision'] in ('continue','stop') and v['assessment']==evidence['assessment'],'ASSESSMENT_BINDING');require(all(type(v[k]) is str and 0<len(v[k])<=1600 for k in ('next_hypothesis','limitations')),'MODEL_PROSE');return v
            result_req=dict(stage='interpret',cycle=i,plan=plan,evidence=evidence,authority='none; interpretation only')
            result=self.ask(prefix+'/interpret',result_req,result_check)
            final=self.ask(prefix+'/review',dict(stage='review',cycle=i,evidence=evidence,result=result,authority='none; review only'),review_check)
            if final['decision']=='reject':return self.j.stop('RESULT_REJECTED')
            history=dict(prior_sha256=digest(history),plan=plan,evidence=evidence,interpretation=result,review=final)
            self.j.checkpoint(prefix,history)
            if result['decision']=='stop':return self.j.stop('RESEARCH_STOP')
        return self.j.stop('CYCLE_LIMIT')

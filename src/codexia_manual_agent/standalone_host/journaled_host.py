"""Shared bounded Work progression backed by a program authority journal.

Subclasses supply configuration, admission, recovery, evidence and composition.
This base introduces no persisted state, capabilities or authority of its own.
"""
from dataclasses import asdict
import time

from codexia_manual_agent.work_core import WorkState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host import program_authority as j


class JournaledWorkHost:
    """Common journal and canonical frontier operations for governed hosts."""

    def view(self):
        snap=self.store.snapshot(self.wid); ev=self.store.events(self.wid)
        j.require(len(ev)==snap.revision and ev[-1].event_digest==snap.last_event_digest and self.store.snapshot(self.wid)==snap,'FIXTURE_FRONTIER_CHANGED')
        cfg=self.journal.config
        j.require(cfg==self.configuration(self.store,self.provider,self.wid,budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires']),'FIXTURE_GRANT_CHANGED')
        return snap,ev

    def live(self):
        return self.journal.events()[-1]['kind']!='stop' and self.journal.config['created']<=time.time()<self.journal.config['expires']

    def room(self,cost):
        used=self.journal.usage(); budget=asdict(self.journal.budget)
        return self.live() and all(used[k]+v<=budget[k] for k,v in cost.items())

    @staticmethod
    def request_data(hand):
        return dict(handoff=hand.to_dict())

    def receipt(self,key,hand,cost):
        """Read only. Never call Journal.effect to recover an ambiguous intent."""
        return self.journal.read_receipt(key,self.request_data(hand),cost)

    def validate_frontier(self,hand):
        snap,ev=self.view();j.require(snap.state is WorkState.ACTIVE and snap.last_event_digest==hand.to_event().event_digest,'HANDOFF_FRONTIER_CHANGED')
        return ev

    def drive(self,*,max_steps):
        j.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND');used=0
        host=self.composed()
        def result(reason):return dict(reason=reason,steps_used=used,status=host.surface.status(self.wid))
        while used<max_steps:
            frontier=project_durable_work_yield(self.wid,store=self.store)
            if frontier.kind.value!='none':return result('yielded')
            if frontier.snapshot.state is not WorkState.ACTIVE:return result('terminal_non_yield')
            if self.recover():used+=1;continue
            if not self.live():return result('authority_inactive')
            if self.register_one():used+=1;continue
            out=host.drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']!='bound_exhausted':return result(out['reason'])
        return result('bound_exhausted')

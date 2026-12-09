"""Reconstruct exact historical role context from canonical Work events.

Provider supplies Pack semantics; this adapter owns no lifecycle or authority.
"""
from codexia_manual_agent.attention_core import project_attention_responses
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.standalone_host.program_authority import require, sha


class Context:
    def __init__(self,store,wid,provider): self.store,self.wid,self.provider=store,wid,provider
    def resolve(self,projection):
        ev=self.store.events(self.wid); snap=self.store.snapshot(self.wid)
        require(len(ev)==snap.revision and ev[-1].event_digest==snap.last_event_digest,'CONTEXT_FRONTIER_CHANGED')
        runs=project_workflow_runs(ev)
        require(len(runs)==1 and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==self.provider.pack,'CONTEXT_PACK_CHANGED')
        matches=[r for r in project_role_runs(ev) if r.run.context==projection]
        require(len(matches)==1,'CONTEXT_ROLE_CHANGED'); r=matches[0]
        prefix=ev[:r.run.start_revision]
        text=self.provider.context_text(self.wid,snap.work.objective,project_role_runs(prefix),project_capability_needs(prefix),project_attention_responses(prefix),r.run.binding)
        require(sha(text)==projection.content_digest,'CONTEXT_DIGEST_CHANGED'); return text

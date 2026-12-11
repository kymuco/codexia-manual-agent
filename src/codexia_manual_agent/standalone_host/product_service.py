"""Installed product composition; no historical CLI or Supervisor dependency."""
from pathlib import Path
from types import SimpleNamespace

from codexia_manual_agent.standalone_host import (
    cwa_transport as u, product_registry as r, program_authority as j,
    local_storage as rt,
)
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
from codexia_manual_agent.standalone_host.persistent_host import PersistentHost, history

CHILD_MODULE='codexia_manual_agent.standalone_host.cwa_child'


def launch(args,timeout,*,capture=False):
    # Trusted package directory, never the task checkout. No inherited PYTHONPATH.
    return u.launch_child(args,timeout,module=CHILD_MODULE,cwd=Path(__file__).resolve().parent,capture=capture)


class ProductService:
    def __init__(self,*,launch=launch):
        self.launch=launch
        self.factory=RuntimeFactory(launch=launch)
        self.host=PersistentHost(r,self.factory)

    def native_session(self,registry,wid):
        rec=r.entry(registry,wid);s,*_=r.load_session(rec['root'])
        j.require(s['effect_mode']=='github-live' and s['scope']['mode']==u.MODE,'HOST_NATIVE_TRANSPORT_REQUIRED')
        return rec,s

    def arm(self,registry,wid,approval):
        self.native_session(registry,wid)
        return self.host.arm(registry,wid,approval)

    def observe(self,registry,wid,approval,*,previous_owner_stopped=False):
        return u.observe_remote(registry,wid,approval,previous_owner_stopped=previous_owner_stopped,
                                registry_api=r,host_api=SimpleNamespace(load_arm=self.host.load_arm,history=history),
                                bind=self.factory.request_binding,check=u.check_settings,launch=self.launch)

    def revoke(self,registry,wid,approval):
        """Stop existing local authority; never claim to cancel external work."""
        registry,_=r.base(registry)
        with rt.owner(registry):
            rec,s=self.native_session(registry,wid);root=Path(rec['root'])
            j.require(approval==rec['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
            with rt.owner(root):
                view=r.inspect(root);j.require(view['grant_admitted'],'REGISTRY_NO_GRANT')
                if not view['revoked']:
                    self.factory(root,recovery_only=True).revoke()
                return r.inspect(root)

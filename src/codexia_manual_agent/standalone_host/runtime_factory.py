"""Trusted composition of the installed reviewed Work runtime.

This factory does not own Work semantics, scheduling, or execution authority.
The caller must hold the existing owner boundary. Only exact fresh approval
can admit a journal. Recovery reconstructs the same host with denied effects.
Legacy cognition is available only through an explicitly injected adapter.
"""
from pathlib import Path
import time

from codexia_manual_agent.standalone_host import (
    development_session as dev, adaptive_development_session as adaptive,
    research_session as research, research_transport,
    cwa_transport as unified, local_storage as rt, program_authority as j,
)
from codexia_manual_agent.standalone_host.registry_storage import safe_path


def denied(*args,**kwargs):
    raise j.Blocked('HOST_RECOVERY_EXTERNAL_EFFECT_DENIED')


class Offline:
    send_once=staticmethod(denied)


class RuntimeFactory:
    """Compose exact installed sessions; injected adapters are trusted code."""

    def __init__(self,*,launch=None,transport_factory=None,saved_turn_reader=None):
        self.launch=launch
        self.transport_factory=transport_factory
        self.saved_turn_reader=saved_turn_reader

    def request_binding(self,root,request_id,*,active):
        return unified.request_binding(root,request_id,active=active,runtime_factory=self)

    def recover_saved(self,store,pending,grant):
        if self.saved_turn_reader is not None:
            return self.saved_turn_reader(store,pending,grant)
        return unified.recover_saved(store,pending,grant,bind=self.request_binding)

    def transport_for(self,store,scope):
        if self.transport_factory is not None:
            return self.transport_factory(store,scope)
        j.require(scope['mode']==unified.MODE and callable(self.launch),'HOST_NATIVE_TRANSPORT_REQUIRED')
        settings=scope['transport']
        unified.check_settings(settings)
        transport=unified.Transport(store,settings,bind=self.request_binding,
                                    check=unified.check_settings,launch=self.launch)
        return transport,lambda cid:unified.latest(settings,cid,launch=self.launch)[0]

    def __call__(self,root,*,admit=False,approved=None,recovery_only=False):
        j.require(not (recovery_only and admit),'HOST_RECOVERY_CANNOT_ADMIT')
        root=safe_path(root)
        schema=rt.read_json(safe_path(root/'session.json'))['schema']
        modules={dev.SCHEMA:dev,adaptive.SCHEMA:adaptive,research.SCHEMA:research}
        j.require(schema in modules,'HOST_UNSUPPORTED_SESSION')
        module=modules[schema]
        s,store,v=module.load(root)
        wid=s['work_id'];cfg=s['config'];scope=s['scope'];path=module.host.Host.ledger_path(store,wid)
        j.require(s['effect_mode']=='github-live' and scope['mode'] in ('supervisor-live',unified.MODE),'HOST_LIVE_ONLY')
        j.require(scope['mode']==unified.MODE or self.transport_factory is not None,'HOST_NATIVE_TRANSPORT_REQUIRED')
        if admit:
            j.require(approved==s['session_sha256'] and not path.exists() and not path.is_symlink() and cfg['created']<=time.time()<cfg['expires'],'HOST_EXACT_FRESH_APPROVAL')
        else:
            j.require(path.is_file(),'HOST_EXISTING_GRANT_REQUIRED')
            safe_path(path)
        if recovery_only:
            t,latest=Offline(),denied
            api=research_transport.PinnedDw89Transport(research.pinned.api_for(offline=True),s['deployment']) if module is research else module.e.GhApi(v.profile.git.repository,run=denied)
        else:
            t,latest=self.transport_for(store,scope)
            api=research_transport.PinnedDw89Transport(research.pinned.api_for(),s['deployment']) if module is research else module.e.GhApi(v.profile.git.repository)
        kw=dict(scope=scope,api=api,transport=t,latest=latest,saved_turn_reader=self.recover_saved)
        if module is research:kw['root']=root
        else:kw['effect_mode']=s['effect_mode']
        if admit:
            j.require(all(latest(x['conversation_id'])==x for x in scope['anchors'].values()),'EXEC_INITIAL_ANCHOR_CHANGED')
            if module is research:
                j.require(api.preflight()==v.profile.deployment,'RESEARCH_DEPLOYMENT_CHANGED')
                return module.host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),live_deployment=s['deployment'],**kw)
            port=module.e.Port(v.profile.git,v.profile.execution,api);port.check_base(lambda:None)
            branches=[module.e.branch_for(module.e.slot_for(wid,i)) for i in range(v.profile.max_rounds)] if module is adaptive else [dev.e.branch_for(wid)]
            j.require(all(port.head(b,lambda:None) is None for b in branches),'EXEC_BRANCH_EXISTS')
            return module.host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),**kw)
        return module.host.Host(store,v,wid,j.Journal(path,cfg),**kw)

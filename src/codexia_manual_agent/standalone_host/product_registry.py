"""Installed registry composition for the three reviewed product Packs.

Observation and registration are read-only with respect to Work authority.
Historical native-smoke execution and direct CLI routing are not product routes.
"""
from codexia_manual_agent.capability_core import CapabilityNeedState
from codexia_manual_agent.standalone_host import (
    development_session as dev, adaptive_development_session as adaptive,
    research_session as research, program_authority as j,
    registry_storage as storage, registry_observation as observation,
)
from codexia_manual_agent.standalone_host.reviewed_projection import plain
from codexia_manual_agent.standalone_host.registry_storage import (
    SCHEMA, REGISTRY, safe_path, identity, init, base, ids,
)


def validate_session(s,store,kw):
    wid=s['work_id'];cfg=s['config']
    if s['schema']==dev.SCHEMA:
        j.require(set(s)=={'schema','profile','work_id','scope','effect_mode','config','session_sha256'},'REGISTRY_SESSION_FIELDS')
        v=dev.p.Provider(dev.p.Profile.restore(s['profile']));expected=dev.host.config_for(store,v,wid,s['scope'],s['effect_mode'],**kw)
        path=dev.host.Host.ledger_path(store,wid);kind='reviewed-draft';module=dev
    elif s['schema']==adaptive.SCHEMA:
        v=adaptive.validate(s,store);expected=cfg
        path=adaptive.host.Host.ledger_path(store,wid);kind='adaptive-development';module=adaptive
    elif s['schema']==research.SCHEMA:
        v=research.validate(s,store);expected=cfg
        path=research.host.Host.ledger_path(store,wid);kind='reviewed-research';module=research
    else:raise j.Blocked('REGISTRY_UNSUPPORTED_SESSION')
    return expected,path,kind,module


def project_results(out,s,kind,caps):
    if kind in ('reviewed-draft','adaptive-development'):
        policy=dev.p if kind=='reviewed-draft' else adaptive.p
        if kind=='adaptive-development':out.update(publications=[],ci_runs=[])
        out['repository']=s['profile']['basis']['profile']['repository']
        for n in caps:
            if n.state is CapabilityNeedState.SUCCEEDED:
                obs=plain(n.outcome.observation)
                if n.need.binding==policy.PUBLISH:
                    out['publication']={k:obs[k] for k in ('pr','head','draft','merged','writes')}
                    if kind=='adaptive-development':out['publications'].append(out['publication'])
                if n.need.binding==policy.CI:
                    out['ci']={k:obs[k] for k in ('run_id','status','conclusion','attempt','head')}
                    if kind=='adaptive-development':out['ci_runs'].append(out['ci'])
    if kind=='reviewed-research':
        out.update(repository=research.pinned.REPO,research_runs=[])
        for n in caps:
            if n.state is CapabilityNeedState.SUCCEEDED and n.need.binding==research.p.RUN:
                obs=plain(n.outcome.observation)
                out['research_runs'].append({**{k:obs[k] for k in ('assessment','protocol_sha256','result_sha256','model_steps','scientific_validity_verified')},'run_id':obs['identity']['run_id'],'artifact_sha256':obs['artifact']['sha256']})


def load_session(root):
    from codexia_manual_agent.standalone_host import native_work
    if observation.read_json(safe_path(safe_path(root)/'session.json')).get('schema')==native_work.SCHEMA:
        return native_work.load_session(root)
    return observation.load_session(root,validate_session=validate_session)


def inspect(root,*,timeline=False):
    from codexia_manual_agent.standalone_host import native_work
    if observation.read_json(safe_path(safe_path(root)/'session.json')).get('schema')==native_work.SCHEMA:
        return native_work.inspect(root,timeline=timeline)
    return observation.inspect(root,load_session=load_session,project_results=project_results,timeline=timeline)

def _registry_loader(registry):
    """Bind observational native sessions to their original registry."""
    registry,_=base(registry)
    def load(root):
        row=load_session(root)
        if row[3]=='native-observation':
            j.require(row[0]['registry']==str(registry),'NATIVE_WORK_REGISTRY_CHANGED')
        return row
    return load


def entry(registry,wid):
    return storage.entry(registry,wid,load_session=_registry_loader(registry))


def register(registry,root,approval):
    return storage.register(registry,root,approval,load_session=_registry_loader(registry))

def status(registry,wid,*,timeline=False):return inspect(entry(registry,wid)['root'],timeline=timeline)



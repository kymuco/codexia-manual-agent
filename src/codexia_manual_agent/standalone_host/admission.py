"""Plan and admit an ungranted Work through trusted product adapters.

No executor, grant creation, or model transport is constructed here. The
adapter contract is local Work creation and read-only basis verification.
"""
import time
from uuid import uuid4

from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.local_storage import owner
from codexia_manual_agent.standalone_host.registry_storage import base as registry_base, identity

PLAN='codexia.dw92c.admission-plan.v1'
TTL=1800


class Admission:
    """Preserve exact plan approval, revalidation and registration boundaries."""

    def __init__(self, registry_api, *, normalize, pin, scope_for, create_session, owner_lock=owner):
        self.registry=registry_api
        self.normalize=normalize
        self.pin=pin
        self.scope_for=scope_for
        self.create_session=create_session
        self.owner_lock=owner_lock

    def free_chats(self,registry,request):
        for wid in self.registry.ids(registry):
            record=self.registry.entry(registry,wid);s,*_=self.registry.load_session(record['root'])
            j.require(not set(request['chats'].values()).intersection(a['conversation_id'] for a in s['scope']['anchors'].values()),'ADMISSION_CHAT_IN_USE')


    def make_plan(self,registry,request,*,api,latest,now=None):
        registry,pilots=registry_base(registry);request=self.normalize(request)
        self.free_chats(registry,request)
        profile,workflow=self.pin(request,api);scope=self.scope_for(request,latest)
        now=int(time.time()) if now is None else now
        body=dict(schema=PLAN,plan_id=str(uuid4()),registry=str(registry),pilots=str(pilots),created=now,expires=now+TTL,request=request,profile=profile.manifest,workflow=workflow,scope=scope,authority='none; local admission only; separate START required')
        plan=dict(body,plan_sha256=j.digest(body));j.require(len(j.canonical(plan).encode())<262144,'ADMISSION_PLAN_SIZE');return plan


    def submit(self,registry,plan,approval,*,api,latest,now=None):
        registry,pilots=registry_base(registry);clock=time.time if now is None else lambda:now;now=int(clock())
        j.require(type(plan) is dict and set(plan)=={'schema','plan_id','registry','pilots','created','expires','request','profile','workflow','scope','authority','plan_sha256'} and plan['schema']==PLAN and plan['authority']=='none; local admission only; separate START required','ADMISSION_PLAN_FIELDS')
        j.require(approval==plan['plan_sha256']==j.digest({k:v for k,v in plan.items() if k!='plan_sha256'}),'ADMISSION_EXACT_PLAN_REQUIRED')
        j.require(plan['registry']==str(registry) and plan['pilots']==str(pilots),'ADMISSION_REGISTRY_CHANGED')
        j.require(type(plan['created']) is int and type(plan['expires']) is int and plan['expires']==plan['created']+TTL and plan['created']<=now<plan['expires'],'ADMISSION_PLAN_EXPIRED')
        pid=identity(plan['plan_id']);request=self.normalize(plan['request']);j.require(request==plan['request'],'ADMISSION_REQUEST_CHANGED')
        root=pilots/('dw92c-admission-'+pid)
        with self.owner_lock(registry):
            j.require(not root.exists() and not root.is_symlink(),'ADMISSION_ROOT_EXISTS_DO_NOT_RECREATE')
            self.free_chats(registry,request)
            profile,workflow=self.pin(request,api);scope=self.scope_for(request,latest)
            j.require(profile.manifest==plan['profile'] and workflow==plan['workflow'] and scope==plan['scope'],'ADMISSION_BASIS_CHANGED')
            admission_time=int(clock());j.require(plan['created']<=admission_time<plan['expires'],'ADMISSION_PLAN_EXPIRED')
            session=self.create_session(request,root,profile,scope,workflow,now=admission_time)
        # Existing registry registration obtains its own owner lock. If interrupted,
        # the ungranted root remains; operator may register that exact session once.
        record=self.registry.register(registry,root,session['session_sha256'])
        view=self.registry.status(registry,session['work_id'])
        j.require(view['observed_phase']=='approval_required' and view['grant_admitted'] is False,'ADMISSION_UNEXPECTED_GRANT')
        return dict(work_id=record['work_id'],root=str(root),session_sha256=record['session_sha256'],plan_sha256=approval,observed_phase=view['observed_phase'],execution_authorized=False,model_sends=0,github_writes=0)

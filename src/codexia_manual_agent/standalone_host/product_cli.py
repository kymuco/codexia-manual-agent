"""Public CLI for the installed delegated Work runtime."""
import argparse
import json
from pathlib import Path
import sys

from codexia_manual_agent.standalone_host import (
    product_admission as a, product_registry as r, program_authority as j, local_storage as rt,
)
from codexia_manual_agent.standalone_host.product_service import ProductService, launch


def add_parser(subparsers):
    parser=subparsers.add_parser('runtime',help='Operate the installed delegated Work runtime.')
    sub=parser.add_subparsers(dest='runtime_action',required=True)
    sub.add_parser('catalog',help='List admitted product Packs and bounds.')
    def command(name,*,work=False,session=False,intent=False):
        p=sub.add_parser(name);p.add_argument('--registry',type=Path,required=True)
        if work:p.add_argument('--work',required=True)
        if session:p.add_argument('--session-sha256',required=True)
        if intent:
            p.add_argument('--intent-sha256',required=True)
            p.add_argument('--previous-owner-stopped',action='store_true')
        return p
    p=command('init');p.add_argument('--pilots',type=Path,required=True)
    p=command('plan');p.add_argument('--request',type=Path,required=True);p.add_argument('--plan',type=Path,required=True)
    p=command('prepare');p.add_argument('--request',type=Path,required=True,help='Native request without chats');p.add_argument('--plan',type=Path,required=True,help='New plan path; reuse it to recover an interrupted preparation')
    p=command('delegate');source=p.add_mutually_exclusive_group(required=True)
    source.add_argument('--profile',type=Path,help='Reusable project scope without purpose or chats')
    source.add_argument('--repository',help='Discover scope from a public owner/repository')
    p.add_argument('--auth-file',type=Path,help='Configured CWA auth file for repository discovery')
    execution=p.add_mutually_exclusive_group()
    execution.add_argument('--native-chat',action='store_true',help='Delegate one natural development request to a chat with its own GitHub connector')
    p.add_argument('--github-login',help='Explicit connector login for native-chat; must match the local observation account')
    follow=p.add_mutually_exclusive_group()
    follow.add_argument('--follow-through-ci',action='store_true',help='Model-directed continuation using GitHub CI only; no fixed iteration count')
    follow.add_argument('--follow-through-image',help='Optional local-runner research mode, not needed for GitHub CI')
    execution.add_argument('--remote',action='store_true',help='Develop and publish an exact draft without local code execution; observe repository CI')
    execution.add_argument('--runner-image',help='Use autonomous workspace and exact draft publication with optional local tests in a trusted image')
    p.add_argument('goal',help='Work goal in your own words');p.add_argument('--attempt',default='default',help='Explicit label for intentionally distinct identical work')
    command('resume',work=True)
    p=command('continue-project',work=True);p.add_argument('--direction',required=True,help='Project direction; Codexia chooses the next useful task')
    p=command('own-project')
    p.add_argument('--recover-chat',help='Verify a pending initial dispatch by exact conversation UUID without resending')
    target=p.add_mutually_exclusive_group(required=True)
    target.add_argument('--work',help='Existing canonical Work')
    target.add_argument('--repository',help='Start or resume responsibility by repository')
    p.add_argument('--auth-file',type=Path);p.add_argument('--github-login')
    p.add_argument('--direction',required=True,help='Foreground project responsibility for reviewable drafts; no merge')
    p=command('accept-native',work=True);p.add_argument('--head',required=True);p.add_argument('--reason',required=True,help='Why the exact draft satisfies this Work objective')
    p=command('link-native');p.add_argument('--repository',required=True,help='Record the current native activity in canonical Work history without execution authority')
    command('research-native',work=True)
    p=command('verify-native',work=True);witness=p.add_mutually_exclusive_group(required=True)
    witness.add_argument('--witness',type=Path,help='Independent unittest source file selected by the owner')
    witness.add_argument('--proposed',action='store_true',help='Use the exact saved research proposal witness')
    p.add_argument('--runner-image',required=True,help='Trusted Python image ID on execution host')
    remote=p.add_mutually_exclusive_group()
    remote.add_argument('--remote-export',action='store_true',help='Prepare portable request, no execution')
    remote.add_argument('--remote-result',type=Path,help='Import receipt from a separately trusted worker')
    remote.add_argument('--ssh-profile',type=Path,help='Explicit trusted SSH witness worker profile')
    p=command('review',work=True);p.add_argument('--verification',type=Path,required=True,help='Owner-selected exact verifier/target descriptor; optionally discover run and job IDs')
    p=command('advance');p.add_argument('--repository',required=True,help='Continue the current native project activity when new evidence exists')
    p.add_argument('--evidence',default='',help='Additional operator observations; requires exact evidence HEAD')
    p.add_argument('--evidence-head',help='Commit SHA to which the additional evidence applies')
    p.add_argument('--observe-only',action='store_true',help='Observe the need for feedback without sending or creating a round')
    p=command('feedback');p.add_argument('--activity',type=Path,required=True,help='Existing native delegation activity returned by delegate')
    p.add_argument('--round',type=int,default=1,help='Explicit continuation round; repeat it to observe, not resend')
    p.add_argument('--evidence',default='',help='Additional operator observations, not new authority')
    p=command('workspace');p.add_argument('--repository',required=True);p.add_argument('--auth-file',type=Path,required=True)
    p.add_argument('goal');p.add_argument('--attempt',default='workspace',help='Stable candidate activity label')
    p.add_argument('--runner-image',help='Optional trusted local Linux Python image ID (sha256:...) for isolated tests')
    p=command('submit');p.add_argument('--plan',type=Path,required=True);p.add_argument('--plan-sha256',required=True)
    p=command('register',session=True);p.add_argument('--root',type=Path,required=True)
    command('list');command('status',work=True);command('timeline',work=True)
    command('host-status');command('arm',work=True,session=True);command('revoke',work=True,session=True)
    command('reconcile',work=True,intent=True);command('observe',work=True,intent=True)
    for name in ('tick','sweep','serve'):
        p=command(name,work=name=='tick');p.add_argument('--steps',type=int,default=8)
        if name=='serve':
            p.add_argument('--sweeps',type=int,default=120);p.add_argument('--poll-seconds',type=int,default=5)
            p.add_argument('--native-observation-only',action='store_true',help='Only observe linked native Works; no managed ticks or model sends; poll at least every 30 seconds')
    return parser


def emit(value):
    print(json.dumps(value,ensure_ascii=False),flush=True)


def confirm(challenge):
    print('Type '+challenge+': ',end='',file=sys.stderr,flush=True)
    j.require(input().strip()==challenge,challenge.split()[0]+'_DECLINED')


def dispatch(x,service):
    action=x.runtime_action
    if action=='catalog':return a.catalog()
    if action=='init':return dict(registry=str(r.init(x.registry,x.pilots)))
    if action=='delegate':
        j.require((x.follow_through_image is None and not x.follow_through_ci) or (x.repository is not None and x.native_chat),'PRODUCT_FOLLOW_THROUGH_NATIVE_ONLY')
        if x.repository is not None:
            from codexia_manual_agent.standalone_host.project_discovery import delegate_repository
            j.require(x.auth_file is not None,'DISCOVERY_AUTH_FILE_REQUIRED')
            if x.native_chat:
                from codexia_manual_agent.standalone_host.product_service import delegate_native
                j.require(x.github_login is not None,'NATIVE_GITHUB_LOGIN_REQUIRED')
                return delegate_native(x.registry,x.repository,x.goal,str(x.auth_file.absolute()),attempt=x.attempt,
                                   login=x.github_login,approve=lambda:confirm('START WORK' if x.follow_through_ci or x.follow_through_image else 'START NATIVE'),
                                   follow_through_image=x.follow_through_image,follow_through_ci=x.follow_through_ci,
                                   progress=lambda msg:print(msg,file=sys.stderr,flush=True))
            j.require(x.github_login is None,'NATIVE_GITHUB_LOGIN_ONLY')
            if x.remote or x.runner_image is not None:
                from codexia_manual_agent.standalone_host import autonomous_publication as pub
                return pub.delegate(x.registry,x.repository,x.goal,str(x.auth_file.absolute()),attempt=x.attempt,
                                    runner_image=x.runner_image,launch=service.launch,approve=lambda:confirm('START'),
                                    progress=lambda msg:print(msg,file=sys.stderr,flush=True))
            return delegate_repository(x.registry,x.repository,x.goal,str(x.auth_file.absolute()),service=service,
                                       approve=lambda:confirm('START'),attempt=x.attempt,
                                       progress=lambda msg:print(msg,file=sys.stderr,flush=True))
        j.require(x.auth_file is None and x.runner_image is None and not x.remote and not x.native_chat and x.github_login is None,'DELEGATE_PROFILE_OWNS_TRANSPORT')
        from codexia_manual_agent.standalone_host.effortless_delegation import delegate
        return delegate(x.registry,rt.read_json(x.profile),x.goal,service=service,
                        approve=lambda:confirm('START'),attempt=x.attempt,
                        progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='own-project':
        from codexia_manual_agent.standalone_host.product_service import own_project
        options={}
        j.require(x.recover_chat is None or x.repository is not None,"PROJECT_RECOVERY_REPOSITORY_REQUIRED")
        if x.repository is not None:
            j.require(x.auth_file is not None and x.github_login is not None,'PROJECT_ENTRY_IDENTITY_REQUIRED')
            options=dict(repository=x.repository,auth_file=str(x.auth_file.absolute()),login=x.github_login,recover_chat=x.recover_chat)
        else:
            j.require(x.auth_file is None and x.github_login is None,'PROJECT_ENTRY_IDENTITY_ONLY')
        return own_project(x.registry,x.work,x.direction,approve=lambda:confirm('START PROJECT RESPONSIBILITY'),
                           progress=lambda msg:print(msg,file=sys.stderr,flush=True),**options)
    if action=='continue-project':
        from codexia_manual_agent.standalone_host.product_service import continue_project
        return continue_project(x.registry,x.work,x.direction,approve=lambda:confirm('START PROJECT WORK'),
                                progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='accept-native':
        from codexia_manual_agent.standalone_host import native_completion as nc
        return nc.accept_result(x.registry,x.work,x.head,x.reason,approve=lambda:confirm('ACCEPT WORK'),
                                progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='resume':
        from codexia_manual_agent.standalone_host.product_service import resume_native
        return resume_native(x.registry,x.work,approve=lambda:confirm('RESUME WORK'),
                             progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='link-native':
        from codexia_manual_agent.standalone_host import native_work as nw
        return nw.link_project(x.registry,x.repository)
    if action=='research-native':
        from codexia_manual_agent.standalone_host import native_research as ns
        return ns.propose(x.registry,x.work,approve=lambda:confirm('RESEARCH NATIVE'),
                          progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='verify-native':
        from codexia_manual_agent.standalone_host import native_verification as nv
        witness=None
        if not x.proposed:
            with r.safe_path(x.witness).open('rb') as source:
                witness=source.read(nv.MAX_WITNESS_BYTES+1)
        from codexia_manual_agent.standalone_host import native_remote_witness as rw
        remote_receipt=None if x.remote_result is None else rw.read_receipt(x.remote_result)
        ssh=None
        if x.ssh_profile is not None:
            from codexia_manual_agent.standalone_host import native_ssh_witness as sw
            ssh=sw.Transport(sw.Profile(rt.read_json(r.safe_path(x.ssh_profile))))
        return nv.verify_native(x.registry,x.work,x.runner_image,witness,
                                approve=lambda:confirm('VERIFY NATIVE'),
                                progress=lambda msg:print(msg,file=sys.stderr,flush=True),
                                remote=x.remote_export or x.remote_result is not None or ssh is not None,
                                remote_receipt=remote_receipt,ssh=ssh,
                                import_approve=lambda:confirm('IMPORT REMOTE'))
    if action=='review':
        from codexia_manual_agent.standalone_host import native_review as nr
        return nr.record_review(x.registry,x.work,rt.read_json(x.verification),
                                approve=lambda:confirm('READY FOR REVIEW'),
                                progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='advance':
        from codexia_manual_agent.standalone_host import native_feedback as nf
        return nf.advance_project(x.registry,x.repository,evidence=x.evidence,evidence_head=x.evidence_head,
                                  observe_only=x.observe_only,
                                  approve=lambda:confirm('START FEEDBACK'),
                                  progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='feedback':
        from codexia_manual_agent.standalone_host import native_feedback as nf
        return nf.continue_activity(x.registry,x.activity,round=x.round,evidence=x.evidence,
                                    approve=lambda:confirm('START FEEDBACK'),
                                    progress=lambda msg:print(msg,file=sys.stderr,flush=True))
    if action=='workspace':
        from codexia_manual_agent.standalone_host import semantic_discovery as sd, project_discovery as d
        auth=str(x.auth_file.absolute())
        result=sd.discover(x.registry,x.repository,x.goal,auth,attempt=x.attempt,
                           read=d.GhDiscovery(x.repository),launch=service.launch,workspace=True,runner_image=x.runner_image,
                           progress=lambda msg:print(msg,file=sys.stderr,flush=True))
        registry,_=r.base(x.registry)
        identity=dict(registry=str(registry),repository=x.repository,goal=x.goal,auth_file=str(r.safe_path(auth)),attempt=x.attempt)
        if x.runner_image is not None:identity['runner_image']=x.runner_image
        path=r.safe_path(sd._location(registry,identity)/'result.json')
        candidate=result['candidate']
        return {**{k:v for k,v in result.items() if k!='candidate'},'candidate_sha256':candidate['candidate_sha256'],
                'candidate_file':str(path),'changed_paths':[f['path'] for f in candidate['files']]}
    if action=='prepare':
        from codexia_manual_agent.standalone_host import chat_provisioning as cp
        request=rt.read_json(x.request)
        plan=cp.prepare(x.registry,request,x.plan,launch=service.launch,
                        **a.adapters(cp.request_for_admission(request),launch=service.launch),
                        progress=lambda msg:print(msg,file=sys.stderr,flush=True))
        return dict(plan=str(x.plan.absolute()),plan_sha256=plan['plan_sha256'],expires=plan['expires'],
                    execution_authorized=False,bootstrap_turns_verified=2,github_writes=0)
    if action=='plan':
        j.require(not x.plan.exists() and not x.plan.is_symlink(),'ADMISSION_PLAN_OPTIONS')
        request=rt.read_json(x.request)
        plan=a.make_plan(x.registry,request,**a.adapters(request,launch=service.launch))
        rt.write_new(x.plan,plan)
        return dict(plan=str(x.plan.absolute()),plan_sha256=plan['plan_sha256'],
                    expires=plan['expires'],execution_authorized=False,model_sends=0,github_writes=0)
    if action=='submit':
        plan=rt.read_json(x.plan)
        j.require(x.plan_sha256==plan.get('plan_sha256')==j.digest({k:v for k,v in plan.items() if k!='plan_sha256'}),'ADMISSION_EXACT_PLAN_REQUIRED')
        return a.submit(x.registry,plan,x.plan_sha256,**a.adapters(plan['request'],launch=service.launch))
    if action=='register':return r.register(x.registry,x.root,x.session_sha256)
    if action=='list':
        out=[]
        for wid in r.ids(x.registry):
            try:out.append(r.status(x.registry,wid))
            except Exception:out.append(dict(work_id=wid,observed_phase='inspection_blocked'))
        return out
    if action in ('status','timeline'):return r.status(x.registry,x.work,timeline=action=='timeline')
    if action=='host-status':return service.host.inspect(x.registry)
    if action=='arm':
        rec,s=service.native_session(x.registry,x.work)
        j.require(x.session_sha256==rec['session_sha256'],'HOST_EXACT_FRESH_APPROVAL')
        print(json.dumps(s,ensure_ascii=False,indent=2),file=sys.stderr,flush=True)
        print('WARNING: review the exact scope and budget. Candidate code may run in CI; isolated public repository and draft only. Research uses the pinned bounded remote deployment.',file=sys.stderr,flush=True)
        confirm('START '+x.session_sha256)
        return service.arm(x.registry,x.work,x.session_sha256)
    if action=='revoke':
        rec,_=service.native_session(x.registry,x.work)
        j.require(x.session_sha256==rec['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
        confirm('REVOKE '+x.session_sha256)
        return service.revoke(x.registry,x.work,x.session_sha256)
    if action=='observe':return service.observe(x.registry,x.work,x.intent_sha256,previous_owner_stopped=x.previous_owner_stopped)
    if action=='reconcile':return service.host.reconcile(x.registry,x.work,x.intent_sha256,previous_owner_stopped=x.previous_owner_stopped)
    if action=='tick':return service.host.tick(x.registry,x.work,steps=x.steps)
    if action=='sweep':return service.host.sweep(x.registry,steps=x.steps)
    j.require(action=='serve','PRODUCT_CLI_ACTION')
    service.host.serve(x.registry,sweeps=x.sweeps,poll_seconds=x.poll_seconds,steps=x.steps,emit=emit,
                       native_observation_only=x.native_observation_only)
    return None


def run(args):
    try:
        out=dispatch(args,ProductService(launch=launch))
        if out is not None:emit(out)
        return 0
    except (j.Blocked,rt.DriverStop) as exc:
        print('codexia runtime: '+str(exc),file=sys.stderr)
        if args.runtime_action in ('prepare','delegate','workspace'):
            if str(exc)=='NATIVE_OUTCOME_UNKNOWN':
                print('Native chat may have acted. Repeat the exact command for read-only observation, not a resend. Preserve the activity.',file=sys.stderr)
            elif str(exc)=='BOOTSTRAP_OUTCOME_UNKNOWN':
                print('A chat may have been created without a returned identity. No automatic resend. Preserve this preparation for inspection.',file=sys.stderr)
            elif str(exc)=='UNIFIED_CHILD_STOPPED_NO_REPLAY':
                print('Chat preparation interrupted. Reuse the same request and plan path to recover a known identity without resending.',file=sys.stderr)
            elif str(exc)=='DELEGATE_REGISTRATION_INTERRUPTED':
                print('The existing Work was saved but registration is incomplete. Inspect that session before proceeding; no replacement was created.',file=sys.stderr)
            elif str(exc)=='DELEGATE_ARM_INTERRUPTED':
                print('The prior start was interrupted. Inspect host status; no new authority was granted.',file=sys.stderr)
            elif str(exc)=='WORKSPACE_PUBLICATION_INTERRUPTED':
                print('A draft publication was interrupted. Inspect the saved publication journal and remote effects; no writes were repeated.',file=sys.stderr)
            elif str(exc)=='WORKSPACE_EXECUTION_UNKNOWN':
                print('A prior isolated test may have run. Preserve its journal and inspect the container; no automatic retry.',file=sys.stderr)
            elif str(exc)=='AUTONOMOUS_RESEARCH_YIELDED':
                print('Current resource slice ended. Repeat the same command to continue the saved conversation; no new work or approval is required.',file=sys.stderr)
            elif str(exc)=='PROJECT_RESEARCH_PENDING':
                print('An earlier investigation for this project is unresolved. Continue that original goal before starting another research turn; no replacement chat was created.',file=sys.stderr)
            elif str(exc)=='SEMANTIC_OUTCOME_UNKNOWN':
                print('Project discovery was interrupted before a conversation identity was saved. No automatic resend.',file=sys.stderr)
            elif str(exc) in ('SEMANTIC_RESEARCH_BUDGET','SEMANTIC_RESEARCH_CONTEXT_LIMIT'):
                print('Research needs more evidence than the current execution envelope supports. The conversation is preserved; no implementation was started.',file=sys.stderr)
            elif str(exc) in ('SEMANTIC_NO_SUPPORTED_TASK','SEMANTIC_NO_BOUNDED_CANDIDATES'):
                print('No supported first improvement was established within the current development capabilities. No Work was started.',file=sys.stderr)
            elif str(exc).startswith('SEMANTIC_'):
                print('Project discovery could not establish a verified preparation record. No replacement Work was created.',file=sys.stderr)
            elif str(exc)=='DISCOVERY_TARGET_UNCLEAR':
                print('No identifiable supported target was selected.',file=sys.stderr)
            elif str(exc)=='DISCOVERY_TEST_CONTEXT_MISSING':
                print('No matching independent test file was identified. Use an explicit reviewed project profile instead.',file=sys.stderr)
            elif str(exc)=='DISCOVERY_CI_UNPROVEN':
                print('Could not establish one applicable current workflow from historical successful pull-request CI. No work was started.',file=sys.stderr)
            elif str(exc)=='DISCOVERY_BASIS_CHANGED':
                print('The discovered source or verification basis changed. Existing work was not replaced.',file=sys.stderr)
            elif str(exc)=='ADMISSION_PLAN_EXPIRED':
                print('The prepared scope expired. A fresh validated plan is required; no new effects were authorized.',file=sys.stderr)
        return 1
    except Exception as exc:
        # Do not expose provider diagnostics or credential data.
        print('codexia runtime: '+type(exc).__name__,file=sys.stderr)
        return 1

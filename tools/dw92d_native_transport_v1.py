"""CWA Unified transport for new reviewed-draft sessions; no external Supervisor.
Trusted local host/process boundary, not an OS sandbox. One durable dispatch
claim per reserved request. No generation replay; incomplete observations block.
Explicit remote observation is GET-only and never admits new authority.
"""
from dataclasses import asdict
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from codexia_manual_agent.role_core import CognitionPortRequest, RoleRunState, project_role_runs, project_cognition_handoff
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority as Ledger, VerifiedTurn, render_prompt
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt
from tools import dw92d_cwa_preflight_v1 as preflight

MODE = 'cwa-unified-live'
SCHEMA = 'codexia.dw92d.native-transport.v1'
ROOT = Path(__file__).resolve().parents[1]
MAX_TEXT = 180000
SEND_SECONDS = 600
READ_SECONDS = 75


def settings(auth_file):
    from tools import dw92c_registry_v1 as registry
    path = registry.safe_path(auth_file)
    j.require(path.is_file(), 'UNIFIED_AUTH_FILE_MISSING')
    return dict(auth_file=str(path), cwa_version=preflight.VERSION, cwa_commit=preflight.COMMIT)


def validate_settings(value):
    j.require(type(value) is dict and set(value) == {'auth_file','cwa_version','cwa_commit'}
              and type(value['auth_file']) is str and Path(value['auth_file']).is_absolute()
              and value['cwa_version'] == preflight.VERSION and value['cwa_commit'] == preflight.COMMIT,
              'UNIFIED_TRANSPORT_SCOPE')


def check_settings(value):
    validate_settings(value)
    j.require(settings(value['auth_file']) == value, 'UNIFIED_SETTINGS_CHANGED')
    preflight.inspect_distribution()


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def seal(body):
    return dict(body, sha256=j.digest(body))


def read_sealed(path):
    row = rt.read_json(path)
    j.require(type(row) is dict and row.get('sha256') == j.digest({k:v for k,v in row.items() if k!='sha256'}), 'UNIFIED_RECORD_DIGEST')
    return row


def directory(store, request_id):
    return store.path.resolve(strict=True).parent / ('cwa-unified-' + sha(request_id))


def record_path(store, request_id):
    from tools import dw92c_registry_v1 as registry
    return registry.safe_path(directory(store,request_id))


def request_binding(root, request_id, *, active):
    # Rebuild the existing canonical request/parent grant through the same host
    # policy. Recovery-only construction has no external transport at all.
    from tools import dw92c_host_v1 as persistent
    host = persistent.runtime(root,recovery_only=True)
    session=rt.read_json(Path(root)/'session.json');store=host.store
    j.require(session['scope']['mode']==MODE and session['effect_mode'] in ('github-live','local-project-live'), 'UNIFIED_SESSION_SCOPE')
    ev = host.store.events(host.wid)
    roles = [r for r in project_role_runs(ev) if r.request_id==request_id and r.state is RoleRunState.REQUESTED]
    j.require(len(roles)==1,'UNIFIED_REQUEST_FRONTIER')
    req,grant,_ = host.exact_grant(roles[0],ev)
    pending = CognitionPortRequest(project_cognition_handoff(ev,request_id),req)
    ledger = Ledger(Ledger.ledger_path(store,request_id),store)
    host.check_reservation(grant,req,active=active)
    if active: ledger.assert_reserved(pending,grant)
    else: j.require(ledger.read_reserved_grant(pending)==grant,'UNIFIED_RESERVATION_CHANGED')
    intent=seal(dict(schema=SCHEMA,session_sha256=session['session_sha256'],grant_sha256=grant.digest,
                     handoff_sha256=pending.handoff.handoff_digest,request_id=request_id,prompt_sha256=grant.prompt_sha256))
    return session,store,pending,grant,ledger,intent


def identity_fields(value,grant):
    j.require(type(value) is dict and set(value)=={'conversation_id','user_message_id','parent_message_id','temporary'}
              and value['conversation_id']==grant.conversation_id and value['parent_message_id']==grant.parent_message_id
              and value['temporary'] is False and type(value['user_message_id']) is str
              and value['user_message_id'].strip()==value['user_message_id'] and value['user_message_id']
              and value['user_message_id']!=grant.parent_message_id,'UNIFIED_DISPATCH_IDENTITY')
    return dict(value)


def check_prepared(event,identity,prompt):
    payload=event.get('payload')
    j.require(type(payload) is dict and payload.get('conversation_id')==identity['conversation_id']
              and payload.get('parent_message_id')==identity['parent_message_id'],'UNIFIED_PREPARED_EDGE')
    messages=payload.get('messages')
    j.require(type(messages) is list and len(messages)==1 and type(messages[0]) is dict,'UNIFIED_PREPARED_MESSAGE')
    msg=messages[0]
    j.require(msg.get('id')==identity['user_message_id'] and msg.get('author',{}).get('role')=='user'
              and msg.get('content',{}).get('parts')==[prompt],'UNIFIED_PREPARED_PROMPT')


def canonical_observation(client,identity,grant,prompt,confirm):
    payload=client._get_conversation_payload(grant.conversation_id)
    # CWA proves exact dispatched edge and current finality. Codexia separately
    # checks exact user prompt bytes and unambiguous identity on that branch.
    answer=confirm(payload,conversation_id=identity['conversation_id'],user_message_id=identity['user_message_id'],parent_message_id=identity['parent_message_id'])
    nodes=payload['mapping'];current=payload['current_node'];seen=set();user=None
    while isinstance(current,str) and current not in seen:
        seen.add(current);node=nodes.get(current)
        j.require(type(node) is dict,'UNIFIED_CANONICAL_BRANCH')
        msg=node.get('message')
        if isinstance(msg,dict) and msg.get('author',{}).get('role')=='user':
            user=msg;break
        current=node.get('parent')
    j.require(user is not None and user.get('id')==identity['user_message_id']
              and user.get('content',{}).get('parts')==[prompt],'UNIFIED_CANONICAL_PROMPT')
    text=answer.text
    j.require(type(text) is str and text.strip() and len(text.encode('utf-8'))<=MAX_TEXT,'UNIFIED_RESPONSE_SIZE')
    turn=VerifiedTurn(grant.conversation_id,grant.parent_message_id,identity['user_message_id'],answer.message_id,
                      grant.prompt_sha256,sha(text),text,'stop');turn.validate(grant)
    return turn


def perform(client,grant,prompt,path,intent,*,guard,confirm):
    """One transport call; callback fsync is the child-owned durable ACK.
    Guard is rechecked immediately before releasing the prepared request.
    A failed send can only be reconciled through canonical reads of that edge.
    """
    j.require(sha(prompt)==grant.prompt_sha256,'UNIFIED_PROMPT_CHANGED')
    # Exclusive claim makes even direct re-invocation of the same child fail.
    rt.write_new(path/'claimed.json',seal(dict(intent=intent['sha256'],kind='one-send-claim')))
    identity=None;prepared=False;invalid=False
    def conflict():
        # No raw provider errors or prompts in failure diagnostics.
        nonlocal invalid
        invalid=True
        if not (path/'conflict.json').exists():
            rt.write_new(path/'conflict.json',seal(dict(intent=intent['sha256'],kind='transport-contract-conflict')))
    def save(value):
        nonlocal identity,invalid
        try:
            j.require(identity is None,'UNIFIED_DUPLICATE_DISPATCH')
            guard();identity=identity_fields(value,grant)
            rt.write_new(path/'dispatch.json',seal(dict(intent=intent['sha256'],identity=identity)))
        except BaseException:
            conflict();raise
    def on_event(event):
        nonlocal prepared,invalid
        try:
            if event.get('type')=='request_payload_prepared':
                j.require(identity is not None and not prepared,'UNIFIED_PREPARED_WITHOUT_ACK')
                check_prepared(event,identity,prompt);guard()
                rt.write_new(path/'prepared.json',seal(dict(intent=intent['sha256'],dispatch=read_sealed(path/'dispatch.json')['sha256'],prompt_sha256=grant.prompt_sha256)))
                prepared=True
            if event.get('type')=='stream_started':
                j.require(identity is not None and prepared,'UNIFIED_STREAM_WITHOUT_ACK')
        except BaseException:
            conflict();raise
    guard();response=None;failed=False
    try:
        response=client.send(prompt,conversation=grant.conversation_id,model=grant.model,
                             reasoning_effort=grant.reasoning_effort,temporary=False,
                             on_dispatch_identity=save,on_event=on_event,verify_final_text=True,
                             reconcile_stalled_stream=True)
    except Exception:
        failed=True
    j.require(identity is not None and prepared and not invalid,'UNIFIED_DISPATCH_UNCONFIRMED_NO_REPLAY')
    turn=canonical_observation(client,identity,grant,prompt,confirm)
    if not failed:
        try:
            ref=response.conversation
            j.require(ref.conversation_id==turn.conversation_id and ref.message_id==turn.assistant_message_id
                      and response.submitted_user_message_id==turn.user_message_id and response.text==turn.response_text,
                      'UNIFIED_RETURN_READBACK_MISMATCH')
        except BaseException:
            conflict();raise
    write_receipt(path,intent,turn,method='readback-after-error' if failed else 'verified-send-readback')
    return turn


def write_receipt(path,intent,turn,*,method):
    receipt=seal(dict(intent=intent['sha256'],dispatch=read_sealed(path/'dispatch.json')['sha256'],method=method,turn=asdict(turn)))
    j.require(len(j.canonical(receipt).encode('utf-8'))<262144,'UNIFIED_RECEIPT_SIZE')
    rt.write_new(path/'receipt.json',receipt)


def saved_dispatch(path,intent,grant):
    j.require(not (path/'conflict.json').exists() and not (path/'conflict.json').is_symlink(),'UNIFIED_TRANSPORT_CONFLICT')
    j.require(read_sealed(path/'intent.json')==intent,'UNIFIED_INTENT_CHANGED')
    j.require(read_sealed(path/'claimed.json')==seal(dict(intent=intent['sha256'],kind='one-send-claim')),'UNIFIED_CLAIM_CHANGED')
    dispatch=read_sealed(path/'dispatch.json')
    j.require(set(dispatch)=={'intent','identity','sha256'} and dispatch['intent']==intent['sha256'],'UNIFIED_DISPATCH_CHANGED')
    identity=identity_fields(dispatch['identity'],grant)
    j.require(read_sealed(path/'prepared.json')==seal(dict(intent=intent['sha256'],dispatch=dispatch['sha256'],prompt_sha256=grant.prompt_sha256)), 'UNIFIED_PREPARED_CHANGED')
    return dispatch,identity


def observe(client,grant,prompt,path,intent,*,confirm):
    """One read-only observation of the exact prior dispatched turn. No send API."""
    j.require(not (path/'receipt.json').exists() and not (path/'receipt.json').is_symlink(),'UNIFIED_USE_SAVED_RECEIPT')
    _,identity=saved_dispatch(path,intent,grant)
    j.require(sha(prompt)==grant.prompt_sha256,'UNIFIED_PROMPT_CHANGED')
    turn=canonical_observation(client,identity,grant,prompt,confirm)
    write_receipt(path,intent,turn,method='readback-after-restart')
    return turn


def saved_turn(path,intent,grant):
    dispatch,identity=saved_dispatch(path,intent,grant)
    receipt=read_sealed(path/'receipt.json')
    j.require(set(receipt)=={'intent','dispatch','method','turn','sha256'} and receipt['intent']==intent['sha256']
              and receipt['dispatch']==dispatch['sha256'] and receipt['method'] in ('verified-send-readback','readback-after-error','readback-after-restart'),'UNIFIED_RECEIPT_CHANGED')
    turn=VerifiedTurn(**receipt['turn']);turn.validate(grant)
    j.require(turn.user_message_id==identity['user_message_id'] and turn.response_text.strip()
              and len(turn.response_text.encode('utf-8'))<=MAX_TEXT,'UNIFIED_RECEIPT_IDENTITY')
    return turn


def recover_saved(store,request,grant):
    """Offline recovery only, including after expiry/revoke. Never launches a child."""
    path=directory(store,grant.request_id)
    if not (path/'receipt.json').is_file():return None
    session,_,pending,exact,_,intent=request_binding(store.path.parent,grant.request_id,active=False)
    j.require(pending==request and exact==grant,'UNIFIED_RECOVERY_BINDING')
    return saved_turn(record_path(store,grant.request_id),intent,grant)


def run_child(args,timeout,*,capture=False):
    env=dict(os.environ,PYTHONPATH=os.pathsep.join((str(ROOT),str(ROOT/'src'))),PYTHONOPTIMIZE='0',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
    opts={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
    process=subprocess.Popen([sys.executable,'-B','-m','tools.dw92d_native_transport_v1',*args],cwd=ROOT,env=env,
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,stderr=subprocess.DEVNULL,**opts)
    try:
        data,_=process.communicate(timeout=timeout)
    except BaseException:
        # Kill local process tree where possible. This never cancels/replays a
        # possibly committed remote generation. The durable intent stays fenced.
        try:
            if process.poll() is None:
                if os.name=='nt':subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
                else:os.killpg(process.pid,signal.SIGKILL)
            if process.poll() is None:process.kill()
            process.wait(timeout=5)
        except (OSError,subprocess.TimeoutExpired):pass
        raise
    j.require(process.returncode==0,'UNIFIED_CHILD_STOPPED_NO_REPLAY')
    return data


def client_for(value,*,timeout=30):
    check_settings(value)
    from chatgpt_web_adapter import BrowserlessHTTPClient
    return BrowserlessHTTPClient(auth_file=value['auth_file'],timeout=timeout)


def latest_from_payload(payload,cid,canonical):
    nodes=payload['mapping'];current=payload['current_node'];node=nodes[current];mid=node['message']['id'];seen=set()
    while isinstance(current,str) and current not in seen:
        seen.add(current);node=nodes[current];msg=node.get('message')
        if isinstance(msg,dict) and msg.get('author',{}).get('role')=='user':
            text=canonical(payload,conversation_id=cid,user_id=msg['id'],message_id=mid)
            j.require(type(text) is str and text.strip() and len(text.encode('utf-8'))<=MAX_TEXT,'UNIFIED_ANCHOR_SIZE')
            return dict(conversation_id=cid,parent_message_id=mid,response_sha256=sha(text)),text
        current=node.get('parent')
    raise j.Blocked('UNIFIED_ANCHOR_NOT_CURRENT')


def latest(value,cid):
    validate_settings(value)
    raw=run_child(['latest','--auth-file',value['auth_file'],'--chat',cid],READ_SECONDS,capture=True)
    j.require(type(raw) is bytes and len(raw)<=262144,'UNIFIED_LATEST_SIZE')
    data=j.strict(raw.decode('utf-8'),limit=262144)
    j.require(set(data)=={'anchor','text'} and data['anchor']==dict(conversation_id=cid,parent_message_id=data['anchor']['parent_message_id'],response_sha256=sha(data['text'])),'UNIFIED_LATEST_BINDING')
    return data['anchor'],data['text']


class Transport:
    def __init__(self,store,value):self.store,self.settings=store,value
    def send_once(self,grant,prompt):
        session,store,pending,exact,ledger,intent=request_binding(self.store.path.parent,grant.request_id,active=True)
        j.require(store.path==self.store.path and exact==grant and session['scope']['transport']==self.settings
                  and render_prompt(pending.request)==prompt,'UNIFIED_SEND_BINDING')
        check_settings(self.settings)
        path=directory(store,grant.request_id);path.mkdir(exist_ok=False)
        rt.write_new(path/'intent.json',intent)
        # A crash after intent is ambiguous; no new launch for this request.
        run_child(['send','--root',str(store.path.parent),'--request',grant.request_id],SEND_SECONDS)
        return saved_turn(record_path(store,grant.request_id),intent,grant)


def observe_remote(registry,wid,approval,*,previous_owner_stopped=False):
    from tools import dw92c_registry_v1 as r, dw92c_host_v1 as h
    j.require(previous_owner_stopped,'UNIFIED_CONFIRM_PREVIOUS_OWNER_STOPPED')
    registry,_=r.base(registry)
    with rt.owner(registry):
        entry,host_path,arm=h.load_arm(registry,wid);root=Path(entry['root'])
        with rt.owner(root):
            _,_,_,_,pending_slice=h.history(host_path,arm)
            j.require(pending_slice is not None and approval==pending_slice['sha256'],'UNIFIED_EXACT_INTERRUPTED_SLICE')
            view=r.inspect(root)
            j.require(view['observed_phase']=='recovery_required' and len(view['role_handoffs_unresolved'])==1
                      and not view['capability_handoffs_unresolved'] and not view['pending_intents'] and not view['pending_post_intents'], 'UNIFIED_RECOVERY_FRONTIER')
            session,store,_,_,_=r.load_session(root)
            events=store.events(wid);before=pending_slice['before']
            roles=[x for x in project_role_runs(events) if x.run.role_run_id==view['role_handoffs_unresolved'][0] and x.state is RoleRunState.REQUESTED]
            j.require(len(roles)==1,'UNIFIED_RECOVERY_ROLE');request_id=roles[0].request_id
            j.require(view['revision']>=before['revision']>0 and events[before['revision']-1].event_digest==before['head_digest'],'UNIFIED_RECOVERY_PREFIX_CHANGED')
            session,store,pending,grant,ledger,intent=request_binding(root,request_id,active=False)
            j.require(ledger.read_outcome(pending) is None,'UNIFIED_USE_LOCAL_RECONCILE')
            path=record_path(store,request_id);saved_dispatch(path,intent,grant)
            j.require(not (path/'receipt.json').exists(),'UNIFIED_USE_LOCAL_RECONCILE')
            check_settings(session['scope']['transport'])
            run_child(['_observe','--root',str(root),'--request',request_id],READ_SECONDS)
            turn=saved_turn(path,intent,grant)
            return dict(work_id=wid,request_id=request_id,response_sha256=turn.response_sha256,observed=True,model_sends=0,github_writes=0,requires_local_reconcile=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    for action in ('send','_observe'):
        p=sub.add_parser(action);p.add_argument('--root',type=Path,required=True);p.add_argument('--request',required=True)
    p=sub.add_parser('latest');p.add_argument('--auth-file',required=True);p.add_argument('--chat',required=True)
    p=sub.add_parser('observe');p.add_argument('--registry',type=Path,required=True);p.add_argument('--work',required=True);p.add_argument('--intent-sha256',required=True);p.add_argument('--previous-owner-stopped',action='store_true')
    a=parser.parse_args(argv)
    if a.action=='observe':
        print(j.canonical(observe_remote(a.registry,a.work,a.intent_sha256,previous_owner_stopped=a.previous_owner_stopped)));return
    if a.action=='latest':
        from chatgpt_web_adapter.response_integrity import canonical_turn_text
        value=settings(a.auth_file);client=client_for(value);anchor,text=latest_from_payload(client._get_conversation_payload(a.chat),a.chat,canonical_turn_text)
        print(j.canonical(dict(anchor=anchor,text=text)),flush=True);return
    s,store,pending,grant,ledger,intent=request_binding(a.root,a.request,active=a.action=='send')
    path=record_path(store,a.request);j.require(read_sealed(path/'intent.json')==intent,'UNIFIED_INTENT_CHANGED')
    client=client_for(s['scope']['transport'],timeout=120 if a.action=='send' else 30)
    from chatgpt_web_adapter.direct_stream_reconciliation import confirmed_answer
    if a.action=='_observe':
        j.require(ledger.read_outcome(pending) is None,'UNIFIED_USE_LOCAL_RECONCILE')
        observe(client,grant,render_prompt(pending.request),path,intent,confirm=confirmed_answer);return
    def guard():
        _,_,current,exact,_,bound=request_binding(a.root,a.request,active=True)
        j.require(current==pending and exact==grant and bound==intent,'UNIFIED_FRONTIER_CHANGED')
    perform(client,grant,render_prompt(pending.request),path,intent,guard=guard,confirm=confirmed_answer)


if __name__=='__main__':main()

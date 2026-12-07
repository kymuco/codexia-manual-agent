"""DW89 one integrated live package: publish, review, admit, run and inspect.
No automatic merge. No external effect on status. New session once only;
ambiguous external actions require manual reconciliation, not automatic replay.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import time

from tools import dw89_program_v1 as k
from tools import dw89_historical_basis_v1 as historical
from tools import dw89_deployment_v1 as d
from tools import dw89_live_ports_v1 as ports
from tools import dw87e_campaign_runtime_v1 as old
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_live_smoke_cli_v1 as live

SCHEMA='codexia.dw89.live-session.v1'
BASIS='6f88e036d817d5af9f04c427e72835347087403e6324db0da070ad119b0760de'
BUDGET=k.Budget(sends=10,dispatches=2,steps=98304,cycles=2,repairs=2)
require=k.require


def source_basis(args):
    v=historical.local_accept(args.recovery,args.prior,args.archive,historical.reference(args.reference))
    require(k.digest(v)==BASIS,'HISTORICAL_BASIS_CHANGED');return v


def settings():
    x=dict(auth_file=str(Path(r'W:\dev\chatgpt-web-adapter\auth_data.json').resolve(strict=True)),supervisor_file=str(Path(r'W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py').resolve(strict=True)),supervisor_sha256=live.SUP)
    rt.check_live_settings(x);return x


def anchors(client,ids):
    require(set(ids)==set(ports.MARKERS),'CHAT_KEYS');out={}
    for role,marker in ports.MARKERS.items():
        a,text=live.latest(client,live.chat_id(ids[role]));require(text.strip()==marker,'READY_MARKER_CHANGED');out[role]=a
    require(len({v['conversation_id'] for v in out.values()})==2,'CHAT_COLLISION');return out


def prepare(root,basis,profile,initial,transport,now=None):
    root=Path(root).resolve();require(not root.exists() and k.digest(basis)==BASIS,'NEW_ROOT_OR_BASIS')
    now=int(time.time()) if now is None else now
    cfg=dict(schema='codexia.dw89.program.v1',objective=ports.OBJECTIVE,basis_sha256=k.digest(basis),registry=[asdict(ports.spec(profile))],budget=asdict(BUDGET),created=now,expires=now+10800)
    body=dict(schema=SCHEMA,root=str(root),basis=basis,profile=profile,config=cfg,program_sha256=k.digest(cfg),anchors=initial,transport=transport,execution_authorized=False)
    session=dict(body,session_sha256=k.digest(body));root.mkdir(parents=True,exist_ok=False);rt.write_new(root/'session.json',session);return session


def check_session(root,session):
    require(session['schema']==SCHEMA and session['root']==str(root.resolve()) and session['session_sha256']==k.digest({a:b for a,b in session.items() if a!='session_sha256'}) and session['program_sha256']==k.digest(session['config']) and session['config']['basis_sha256']==k.digest(session['basis'])==BASIS,'SESSION_CHANGED')
    require(session['config']['budget']==asdict(BUDGET) and session['config']['registry']==[asdict(ports.spec(session['profile']))] and session['config']['expires']-session['config']['created']==10800 and session['config']['objective']==ports.OBJECTIVE and session['execution_authorized'] is False,'SESSION_SCOPE')
    return session


def safe_error(exc):
    # Print only bounded uppercase diagnostic codes, never exception bodies from network/models.
    msg=str(exc);return msg if type(exc) is k.Blocked and re.fullmatch('[A-Z_]{1,80}',msg) else type(exc).__name__


def run(root,session,pub,api,history,approved,*,transport_factory=live.LiveTransport,remote_factory=ports.RemotePort):
    root=Path(root);check_session(root,session);require(approved==session['session_sha256'] and rt.read_json(root/'session.json')==session and not (root/'approval.json').exists(),'EXACT_SESSION_APPROVAL')
    require(d.deployed(api,pub)==session['profile'],'DEPLOYMENT_CHANGED');require(anchors(history.get(),{r:a['conversation_id'] for r,a in session['anchors'].items()})==session['anchors'],'ANCHOR_CHANGED')
    rt.write_new(root/'approval.json',dict(session_sha256=approved,program_sha256=session['program_sha256']));journal=k.Journal(root/'program.sqlite3',session['config'],approval=session['program_sha256']);error=None
    try:
        model=ports.NativePort(journal,root,session['anchors'],session['transport'],history,transport_factory=transport_factory)
        remote=remote_factory(journal,session['profile'],pub,api,root)
        registry=k.Registry([(ports.spec(session['profile']),remote)])
        ports.LiveProgram(journal,registry,model).run(session['basis'])
    except Exception as exc:
        error=safe_error(exc);journal.stop('BLOCKED')
    events=journal.events();require(events[-1]['kind']=='stop','NO_STOP')
    reviewed=[e['data']['value'] for e in events if e['kind']=='checkpoint']
    native=[]
    for folder in sorted((root/'native').glob('*'),key=lambda x:int(x.name)):
        if (folder/'native-stop.json').is_file():native.append(dict(turn=int(folder.name),status=rt.read_json(folder/'native-stop.json')))
        else:native.append(dict(turn=int(folder.name),status=None))
    require(all(x['status'] is None or x['status']['revoked'] is True for x in native),'NATIVE_NOT_REVOKED')
    body=dict(schema='codexia.dw89.live-stop.v1',session_sha256=approved,program_sha256=journal.id,reason=events[-1]['data']['reason'],error=error,used=journal.usage(),reviewed_cycles=reviewed,native=native,journal_sha256=events[-1]['hash'],pending_intents=sorted({e['data']['key'] for e in events if e['kind']=='intent'}-{e['data']['key'] for e in events if e['kind']=='receipt'}),revoked=True,all_native_revoked=all(x['status'] is not None and x['status']['revoked'] is True for x in native),replay_allowed=False,execution_authorized=False,publication_authorized=False,scientific_validity_verified=False)
    stop=dict(body,stop_sha256=k.digest(body));rt.write_new(root/'program-stop.json',stop);return stop


def status(root):
    session=check_session(root,rt.read_json(root/'session.json'));path=root/'program.sqlite3';events=[] if not path.exists() else k.Journal(path,session['config']).events();stop=rt.read_json(root/'program-stop.json') if (root/'program-stop.json').exists() else None
    if stop is not None:require(stop['stop_sha256']==k.digest({a:b for a,b in stop.items() if a!='stop_sha256'}) and events[-1]['hash']==stop['journal_sha256'],'STOP_CHANGED')
    return dict(session_sha256=session['session_sha256'],events=[dict(seq=e['seq'],kind=e['kind'],key=e['data'].get('key'),hash=e['hash']) for e in events],stop=stop,replay_allowed=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('publish','review-pr','preflight','launch','status'));parser.add_argument('--deployment',type=Path);parser.add_argument('--root',type=Path);parser.add_argument('--ruff',type=Path);parser.add_argument('--prior',type=Path);parser.add_argument('--recovery',type=Path);parser.add_argument('--archive',type=Path);parser.add_argument('--reference',type=Path);args=parser.parse_args()
    if args.action=='status':
        require(args.root is not None,'ROOT_REQUIRED');print(json.dumps(status(args.root.resolve()),indent=2,ensure_ascii=False));return
    require(args.deployment is not None,'DEPLOYMENT_REQUIRED');api=d.API(old.token_from_gh())
    if args.action=='publish':
        require(args.ruff is not None,'RUFF_REQUIRED');print(json.dumps(d.publish(api,args.deployment,args.ruff),indent=2));print('DW89_PR_PUBLISHED; NO_MERGE; NO_DISPATCH');return
    pub=rt.read_json(args.deployment/'publication.json')
    if args.action=='review-pr':print(json.dumps(d.review_pr(api,pub),indent=2));print('DW89_PR_AUDIT_ACCEPTED; READY_FOR_HUMAN_MERGE; NO_AUTHORITY');return
    profile=d.deployed(api,pub)
    if args.action=='preflight':print(json.dumps(profile,indent=2));print('DW89_DEPLOYMENT_AUDIT_ACCEPTED; NO_AUTHORITY');return
    require(args.root is not None and all(x is not None for x in (args.prior,args.recovery,args.archive,args.reference)),'HISTORICAL_INPUTS_REQUIRED');basis=source_basis(args);transport=settings();history=rt.LazyHistory(transport['auth_file']);initial=anchors(history.get(),{role:input('Chat URL for '+marker+': ') for role,marker in ports.MARKERS.items()});root=args.root.resolve();session=prepare(root,basis,profile,initial,transport)
    with rt.owner(root):
        print(json.dumps(session,indent=2,ensure_ascii=False));token='RUN DW89 '+session['session_sha256'];require(input('Type '+token+': ')==token,'SESSION_NOT_APPROVED');require(source_basis(args)==basis,'HISTORICAL_CHANGED');rt.check_live_settings(transport)
        stop=run(root,session,pub,api,history,session['session_sha256']);print(json.dumps(stop,indent=2,ensure_ascii=False));print('DW89_PROGRAM_STOP; NO_REPLAY; NO_EXECUTION_AUTHORITY')


if __name__=='__main__':main()

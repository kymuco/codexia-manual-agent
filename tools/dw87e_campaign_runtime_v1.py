"""AR-DIAG-01 bounded campaign effect runtime.
Trusted in-process composition, NOT a sandbox or proof of model identity.
The cognition port must be supplied by the next native cognition integration.
CLI provides read-only preflight only; it never admits or runs a campaign.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha1
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import Request
from uuid import UUID, uuid4

from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from tools import dw85_standalone_driver_v1 as rt

require = c.require
PROFILE_SHA = '52ca4c0dbad58a1c72cf2bd7a124f0727a61209a133c37913eb0c05e8baf2a1c'
BASIS_SHA = '4f62d318fb46707c5e290b0b4e90597c36de87c7f2ab7a3466ba0c6d9c8aad4a'
HEAD = '2d138f631e6f777afd2abc15dc5b3e62292b4a0d'
WORKFLOW_ID = 439665871
WF_SHA = '6ea337886c7e14ff66b8e35cddea23c1f306425795d1c1137eb16faa43e228ba'
SCHEMA = 'codexia.ar-diag-01.campaign-runtime.v1'
FILES = (
    ('dw87e_regime_campaign_v1.py', '4646414ee87ff413a47f38e2be2d7bfc41a8472f36f2d3586baacc264c7184b6', '577f462624bc397126034806fb95a26ef31f257a', 18409),
    ('dw87e_regime_trace_runner_v1.py', '9abfe3df9c180ef05fbb9307b897d29c94fe7c29ea55ac041bce337d18a71d39', 'b574699e46735d0da7e05253ed5aec42170479ec', 7511),
    ('dw87e_regime_workflow_v1.py', 'e0aec51f20020453a0321e4f7965f543579a1ff27167b40a2a2c003c7c97b1c7', 'a14ea2c7c9b715507bccfa47efbf25dd9d316464', 19425),
)


def profile():
    files = [dict(path=w.HELPER_ROOT+'/'+n, sha256=s, git_blob=b, size=z) for n,s,b,z in FILES]
    files.append(dict(path=w.WORKFLOW, sha256=WF_SHA, git_blob='1a2da742afc7f6cf94d48c78141a47f1a5d05c89', size=4264))
    result = dict(schema='codexia.ar-diag-01.deployed-profile.v1', repository=w.REPO, repository_id=w.REPO_ID, actor=w.ACTOR, head_sha=HEAD, workflow_path=w.WORKFLOW, workflow_sha256=WF_SHA, workflow_id=WORKFLOW_ID, protocol_sha256=w.PROTOCOL, files=files, timeout_minutes=30, max_dispatches=2, max_compute_minutes=60, authority='none; read-only observation, not a lock', execution_authorized=False)
    require(c.digest(result)==PROFILE_SHA and c.protocol_sha()==w.PROTOCOL,'PROFILE_OR_PROTOCOL_CHANGED')
    return result


def git_blob(raw):
    return sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()


def verify_profile(api):
    """Read twice around exact bytes; not an atomic lock on main."""
    p=profile(); r=api.repository()
    require(r.get('id')==w.REPO_ID and r.get('full_name')==w.REPO and r.get('default_branch')=='main' and r.get('archived') is False,'REPO_CHANGED')
    require(api.actor()==w.ACTOR and api.head()==HEAD,'ACTOR_OR_HEAD_CHANGED')
    wf=api.workflow()
    require(wf.get('id')==WORKFLOW_ID and wf.get('path')==w.WORKFLOW and wf.get('state')=='active','WORKFLOW_CHANGED')
    for f in p['files']:
        raw=api.blob(f['path'])
        require(type(raw) is bytes and len(raw)==f['size'] and w.sha(raw)==f['sha256'] and git_blob(raw)==f['git_blob'],'DEPLOYED_BYTES_CHANGED:'+f['path'])
    require(api.head()==HEAD,'HEAD_CHANGED_DURING_PREFLIGHT')
    return PROFILE_SHA


class GitHubPort(w.ReadAPI):
    """Pinned GitHub endpoints. Token is never printed or put in arguments.
    POST is invoked only by the trusted runtime, not by the CLI below.
    """
    def _json(self, suffix):
        return c.strict_json(self._read(self._request(suffix), 1_000_000))

    def repository(self): return self._json('')
    def head(self): return self._json('/git/ref/heads/main')['object']['sha']
    def workflow(self): return self._json('/actions/workflows/'+str(WORKFLOW_ID))
    def actor(self):
        r=self._open('https://api.github.com/user',{'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','User-Agent':'codexia-ar-diag-01'})
        return c.strict_json(self._read(r,100_000))['login']
    def blob(self,path):
        require(path in {x['path'] for x in profile()['files']},'BLOB_PATH')
        r=self._json('/contents/'+path+'?ref='+HEAD)
        require(r.get('type')=='file' and r.get('encoding')=='base64' and r.get('path')==path,'BLOB_METADATA')
        b=base64.b64decode(''.join(r['content'].split()),validate=True)
        require(r.get('size')==len(b) and r.get('sha')==git_blob(b),'BLOB_API_MISMATCH')
        return b
    def runs(self, created):
        query=urlencode(dict(event='workflow_dispatch',branch='main',head_sha=HEAD,created='>='+created,per_page=100))
        d=self._json('/actions/workflows/'+str(WORKFLOW_ID)+'/runs?'+query)
        require(type(d.get('total_count')) is int and 0<=d['total_count']<=100 and len(d.get('workflow_runs',[]))==d['total_count'],'RUN_LIST_INCOMPLETE')
        return d['workflow_runs']
    def dispatch_once(self, inputs):
        # Validate the exact seven fields locally; no model-selected endpoint.
        require(set(inputs)=={'campaign_id','phase','candidate','prior_run_id','prior_artifact_sha256','prior_result_sha256','confirmation'},'DISPATCH_FIELDS')
        w.inputs(dict(AR_CAMPAIGN=inputs['campaign_id'],AR_PHASE=inputs['phase'],AR_CANDIDATE=inputs['candidate'],AR_PRIOR_RUN=inputs['prior_run_id'],AR_PRIOR_ZIP=inputs['prior_artifact_sha256'],AR_PRIOR_RESULT=inputs['prior_result_sha256'],AR_CONFIRM=inputs['confirmation']))
        request=Request('https://api.github.com/repos/'+w.REPO+'/actions/workflows/'+str(WORKFLOW_ID)+'/dispatches',data=c.canonical(dict(ref='main',inputs=inputs)),headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-ar-diag-01'},method='POST')
        # No retry, even on a timeout. A possible accepted effect remains uncertain.
        with self.opener.open(request,timeout=45) as r:
            code=r.status; raw=r.read(100_001)
        require(code in (200,201,204) and len(raw)<=100_000,'DISPATCH_RESPONSE')
        if code==204:
            require(not raw,'UNEXPECTED_DISPATCH_BODY'); return None
        data=c.strict_json(raw)
        rid=data.get('workflow_run_id',data.get('id'))
        require(w.positive_int(rid),'DISPATCH_RUN_ID')
        return rid


@dataclass(frozen=True)
class Grant:
    session_id: str
    root: str
    created_unix: int
    expires_unix: int
    profile_sha256: str=PROFILE_SHA
    basis_sha256: str=BASIS_SHA
    max_dispatches: int=2
    max_reviews: int=3
    max_polls: int=360
    poll_seconds: int=15
    def __post_init__(self):
        require(str(UUID(self.session_id))==self.session_id and Path(self.root).is_absolute() and str(Path(self.root).resolve())==self.root,'GRANT_IDENTITY')
        require(type(self.created_unix) is int and type(self.expires_unix) is int and 0<self.expires_unix-self.created_unix<=7200,'GRANT_EXPIRY')
        require(self.profile_sha256==PROFILE_SHA and self.basis_sha256==BASIS_SHA and type(self.max_dispatches) is int and self.max_dispatches==2 and type(self.max_reviews) is int and self.max_reviews==3,'GRANT_SCOPE')
        require(type(self.max_polls) is int and 1<=self.max_polls<=360 and type(self.poll_seconds) is int and 1<=self.poll_seconds<=30,'GRANT_POLL_BUDGET')
    @property
    def digest(self): return c.digest(dict(schema=SCHEMA,protocol=w.PROTOCOL,**asdict(self)))
    @property
    def campaign_id(self): return c.digest(dict(grant=self.digest,purpose='AR-DIAG-01'))


def new_grant(root, ttl=7200):
    now=int(time.time()); return Grant(str(uuid4()),str(Path(root).resolve()),now,now+ttl)


def _iso(t): return datetime.fromtimestamp(t,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _file(root,name,raw):
    with (root/name).open('xb') as f:
        f.write(raw); f.flush(); os.fsync(f.fileno())
    require((root/name).read_bytes()==raw,'ARTIFACT_LOCAL_READBACK')


class Journal:
    """Single owner journal. No resume or grant reuse after any crash.
    A local adversary with file write access is outside this trust model.
    """
    def __init__(self,grant,approved_digest):
        require(type(grant) is Grant and approved_digest==grant.digest,'EXACT_GRANT_REQUIRED')
        require(grant.created_unix<=time.time()<grant.expires_unix,'GRANT_EXPIRED')
        self.grant=grant; self.root=Path(grant.root)
        self.root.mkdir(exist_ok=False) # exclusive even after an interrupted admission
        self.path=self.root/'campaign.sqlite3'
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK(id=1), grant BLOB NOT NULL, state TEXT NOT NULL)')
            db.execute('CREATE TABLE events (seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, body BLOB NOT NULL, digest TEXT NOT NULL)')
            db.execute('INSERT INTO meta VALUES(1,?,?)',(c.canonical(asdict(grant)),'active'))
        self.event('admitted',dict(grant_sha256=grant.digest,campaign_id=grant.campaign_id))
    def _db(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30); db.execute('PRAGMA synchronous=FULL'); return db
    def event(self,kind,body,*,terminal=False):
        with closing(self._db()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT grant,state FROM meta WHERE id=1').fetchone()
            require(row==(c.canonical(asdict(self.grant)),'active'),'CAMPAIGN_NOT_ACTIVE')
            if not terminal: require(time.time()<self.grant.expires_unix,'GRANT_EXPIRED')
            limits={'dispatch_intent':self.grant.max_dispatches,'review_intent':self.grant.max_reviews,'poll_intent':self.grant.max_polls}
            if kind in limits:
                count=db.execute('SELECT COUNT(*) FROM events WHERE kind=?',(kind,)).fetchone()[0]
                require(count<limits[kind],'BUDGET_EXHAUSTED:'+kind)
            # Cross-check phase admissions against durable prior evidence/reviews.
            if kind=='review_intent':
                slots=[c.strict_json(x[0])['request']['slot'] for x in db.execute("SELECT body FROM events WHERE kind='review_intent' ORDER BY seq")]
                require(slots==list(('select','diagnostic','policy')[:len(slots)]) and body['request']['slot']==('select','diagnostic','policy')[len(slots)],'REVIEW_ORDER')
            if kind=='dispatch_intent':
                phases=[c.strict_json(x[0])['phase'] for x in db.execute("SELECT body FROM events WHERE kind='dispatch_intent' ORDER BY seq")]
                phase=body['phase']; require(phases==([] if phase=='diagnostic' else ['diagnostic']) and phase in w.PHASES,'DISPATCH_ORDER')
                reviews=[c.strict_json(x[0]) for x in db.execute("SELECT body FROM events WHERE kind='review_receipt' ORDER BY seq")]
                require(len(reviews)==(1 if phase=='diagnostic' else 2) and reviews[0]['decision']==body['inputs']['candidate'],'DISPATCH_REVIEW_GATE')
                if phase=='policy':
                    evidence=[c.strict_json(x[0]) for x in db.execute("SELECT body FROM events WHERE kind='verified_evidence' ORDER BY seq")]
                    require(len(evidence)==1 and evidence[0]['identity']['phase']=='diagnostic' and evidence[0]['result']['result']=='diagnostic_pass' and reviews[1]['decision']=='continue','DURABLE_DIAGNOSTIC_GATE')
                    e=evidence[0]; i=body['inputs']; require(i['prior_run_id']==str(e['identity']['run_id']) and i['prior_artifact_sha256']==e['archive_sha256'] and i['prior_result_sha256']==e['result']['result_sha256'],'DURABLE_PRIOR_MISMATCH')
            last=db.execute('SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1').fetchone(); seq,prev=(0,None) if last is None else last
            payload=dict(seq=seq+1,kind=kind,prior=prev,body=body); digest=c.digest(payload)
            db.execute('INSERT INTO events VALUES(?,?,?,?)',(seq+1,kind,c.canonical(body),digest))
            if terminal: db.execute("UPDATE meta SET state='revoked' WHERE id=1")
        return digest
    def stop(self,reason,results):
        value=dict(schema=SCHEMA,grant_sha256=self.grant.digest,campaign_id=self.grant.campaign_id,reason=reason,results=results,execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False,revoked=True)
        value['stop_sha256']=c.digest(value)
        self.event('stop',value,terminal=True)
        _file(self.root,'campaign-stop.json',c.canonical(value)+b'\n')
        return value


def status(root):
    path=Path(root)/'campaign.sqlite3'; require(path.is_file() and not path.is_symlink(),'CAMPAIGN_LEDGER_MISSING')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        material,state=db.execute('SELECT grant,state FROM meta WHERE id=1').fetchone(); grant=Grant(**c.strict_json(material)); require(grant.root==str(Path(root).resolve()),'GRANT_ROOT')
        events=[]; prev=None
        for seq,kind,body,digest in db.execute('SELECT seq,kind,body,digest FROM events ORDER BY seq'):
            payload=dict(seq=seq,kind=kind,prior=prev,body=c.strict_json(body)); require(seq==len(events)+1 and c.digest(payload)==digest,'JOURNAL_CHAIN')
            events.append(dict(**payload,digest=digest)); prev=digest
        require(bool(events) and events[0]['kind']=='admitted' and events[0]['body']['grant_sha256']==grant.digest,'ADMISSION_MISSING')
        require(state in ('active','revoked') and (state=='revoked')==(events[-1]['kind']=='stop'),'JOURNAL_TERMINAL_STATE')
        if state=='revoked':
            stop=events[-1]['body']; require(stop['stop_sha256']==c.digest({k:v for k,v in stop.items() if k!='stop_sha256'}),'STOP_DIGEST')
            export=Path(root)/'campaign-stop.json'
            if export.exists(): require(not export.is_symlink() and export.read_bytes()==c.canonical(stop)+b'\n','STOP_EXPORT_CHANGED')
        return dict(grant_sha256=grant.digest,state=state,replay_allowed=False,events=events,execution_authorized=False)


def seal(root,approved_digest,*,previous_owner_stopped=False):
    root=Path(root).resolve(strict=True)
    require(previous_owner_stopped is True,'PREVIOUS_OWNER_STOP_REQUIRED')
    with rt.owner(root):
        state=status(root); require(approved_digest==state['grant_sha256'],'EXACT_SEAL_REQUIRED')
        if state['state']=='revoked':
            stop=state['events'][-1]['body']
            if not (root/'campaign-stop.json').exists(): _file(root,'campaign-stop.json',c.canonical(stop)+b'\n')
            return stop
        with closing(sqlite3.connect((root/'campaign.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
            grant=Grant(**c.strict_json(db.execute('SELECT grant FROM meta WHERE id=1').fetchone()[0]))
        journal=object.__new__(Journal); journal.root=root; journal.path=root/'campaign.sqlite3'; journal.grant=grant
        return journal.stop('operator_sealed_no_replay',{})


class Runtime:
    """Bounded trusted Host orchestration; review port is NOT a model verifier.
    Review port must ultimately be native verified cognition. Here its contract
    is exercised with synthetic ports; do not use an untrusted model callback.
    """
    def __init__(self,grant,api,review_port,*,research_stop,mixed_stop):
        self.grant=grant; self.api=api; self.review_port=review_port
        self.research_stop=Path(research_stop); self.mixed_stop=Path(mixed_stop)
    def _review(self,slot,context):
        request=dict(slot=slot,grant_sha256=self.grant.digest,campaign_id=self.grant.campaign_id,context=context)
        digest=c.digest(request); self.journal.event('review_intent',dict(request=request,request_sha256=digest))
        receipt=self.review_port.review(request)
        require(type(receipt) is dict and set(receipt)=={'request_sha256','decision','receipt_sha256'} and receipt['request_sha256']==digest and w.hexstr(receipt['receipt_sha256'],64),'REVIEW_RECEIPT_SCOPE')
        allowed={'select':{'magnitude','joint','stop'},'diagnostic':{'continue','stop'},'policy':{'stop'}}[slot]
        require(type(receipt['decision']) is str and receipt['decision'] in allowed,'REVIEW_DECISION_SCOPE')
        self.journal.event('review_receipt',receipt); return receipt['decision']
    def _inputs(self,phase,candidate,prior):
        rid,z,s=('none','none','none') if prior is None else (str(prior['identity']['run_id']),prior['archive_sha256'],prior['result']['result_sha256'])
        return dict(campaign_id=self.grant.campaign_id,phase=phase,candidate=candidate,prior_run_id=rid,prior_artifact_sha256=z,prior_result_sha256=s,confirmation=w.confirmation(self.grant.campaign_id,phase,candidate,s))
    def _matching(self,phase):
        runs=self.api.runs(_iso(self.grant.created_unix-5))
        require(type(runs) is list and len(runs)<=100,'RUN_LIST')
        title='AR-DIAG-01 '+self.grant.campaign_id+' '+phase
        matches=[x for x in runs if x.get('display_title')==title]
        require(len(matches)<=1,'AMBIGUOUS_RUN')
        return matches
    def _effect(self,phase,candidate,prior=None,prior_raw=None):
        if phase=='policy':
            require(prior is not None and prior_raw is not None,'PRIOR_REQUIRED')
            pi=w.Identity(**prior['identity']); fresh=w.verify_archive(prior_raw,pi,prior['archive_sha256'])
            require(fresh['result']==prior['result'] and fresh['result']['result']=='diagnostic_pass' and pi.campaign_id==self.grant.campaign_id and pi.candidate==candidate,'DIAGNOSTIC_GATE_CLOSED')
        verify_profile(self.api); require(not self._matching(phase),'PREEXISTING_CAMPAIGN_RUN')
        inputs=self._inputs(phase,candidate,prior)
        self.journal.event('dispatch_intent',dict(phase=phase,inputs=inputs,profile_sha256=PROFILE_SHA))
        returned=self.api.dispatch_once(inputs) # uncertain failure: never retry
        require(returned is None or w.positive_int(returned),'DISPATCH_RUN_ID')
        self.journal.event('dispatch_response',dict(phase=phase,run_id=returned))
        bound=None
        while True:
            self.journal.event('poll_intent',dict(phase=phase))
            matching=self._matching(phase)
            if matching:
                run=matching[0]; rid=run.get('id'); require(w.positive_int(rid) and (returned is None or returned==rid),'DISPATCH_RUN_MISMATCH')
                i=w.Identity(self.grant.campaign_id,phase,candidate,HEAD,WF_SHA,WORKFLOW_ID,rid)
                w.verify_run(run,i,complete=False)
                if bound is None:
                    bound=rid; self.journal.event('run_bound',asdict(i))
                require(bound==rid,'RUN_CHANGED')
                if run.get('status')=='completed':
                    w.verify_run(run,i)
                    break
                require(run.get('status') in ('queued','in_progress','waiting','requested','pending'),'RUN_STATUS')
            elif bound is not None: require(False,'BOUND_RUN_DISAPPEARED')
            time.sleep(min(self.grant.poll_seconds,max(0,self.grant.expires_unix-time.time())))
        args={} if prior is None else dict(prior_raw=prior_raw,prior_identity=w.Identity(**prior['identity']),prior_zip_sha=prior['archive_sha256'],prior_result_sha=prior['result']['result_sha256'])
        raw,value=w.fetch_verified(self.api,i,**args)
        require([x.get('id') for x in self._matching(phase)]==[i.run_id],'RUN_CHANGED_AFTER_ARTIFACT')
        verify_profile(self.api)
        _file(self.journal.root,phase+'.zip',raw)
        result={k:v for k,v in value.items() if k!='trace'}
        self.journal.event('verified_evidence',result)
        return raw,result
    def run(self,approved_digest):
        # Single new root per grant; no re-admission even after an uncertain POST.
        require(type(self.grant) is Grant and approved_digest==self.grant.digest,'EXACT_GRANT_REQUIRED')
        basis=c.basis(self.research_stop,self.mixed_stop); require(basis['basis_sha256']==BASIS_SHA,'BASIS_CHANGED')
        self.journal=Journal(self.grant,approved_digest); results={}
        with rt.owner(self.journal.root):
            try:
                verify_profile(self.api)
                candidate=self._review('select',dict(protocol=c.contract(),basis=basis,allowed_candidates=list(c.CANDIDATES)))
                if candidate=='stop': return self.journal.stop('selection_stopped',results)
                raw,d=self._effect('diagnostic',candidate); results['diagnostic']=d
                decision=self._review('diagnostic',d)
                if d['result']['result']!='diagnostic_pass': return self.journal.stop('diagnostic_gate_closed',results)
                if decision!='continue': return self.journal.stop('diagnostic_review_stopped',results)
                raw2,p=self._effect('policy',candidate,d,raw); results['policy']=p
                self._review('policy',p)
                return self.journal.stop('policy_reviewed',results)
            except (Exception,KeyboardInterrupt) as exc:
                # If the durable stop already exists, never append a second stop.
                saved=status(self.journal.root)
                if saved['state']=='revoked': raise
                # Do not leak tokens, signed artifact URLs or arbitrary model text.
                code=str(exc) if isinstance(exc,c.ContractError) else ''
                code=code if re.fullmatch(r'[A-Z0-9_:.\-/]{1,200}',code) else type(exc).__name__
                return self.journal.stop('blocked:'+code,results)


def token_from_gh():
    p=subprocess.run(['gh','auth','token','--hostname','github.com'],capture_output=True,timeout=30,check=False)
    require(p.returncode==0 and 0<len(p.stdout)<=4096,'GH_AUTH_REQUIRED')
    return p.stdout.decode().strip()


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('preflight'); a.add_argument('--research-stop',required=True,type=Path); a.add_argument('--mixed-stop',required=True,type=Path)
    s=sub.add_parser('status'); s.add_argument('--root',required=True,type=Path)
    z=sub.add_parser('seal'); z.add_argument('--root',required=True,type=Path); z.add_argument('--previous-owner-stopped',action='store_true')
    args=p.parse_args()
    if args.action=='status': print(json.dumps(status(args.root),indent=2)); return
    if args.action=='seal':
        require(args.previous_owner_stopped,'PREVIOUS_OWNER_STOP_REQUIRED')
        digest=status(args.root)['grant_sha256']; expected='SEAL '+digest
        require(input('Type '+expected+': ')==expected,'EXACT_SEAL_REQUIRED')
        print(json.dumps(seal(args.root,digest,previous_owner_stopped=True),indent=2)); return
    b=c.basis(args.research_stop,args.mixed_stop); require(b['basis_sha256']==BASIS_SHA,'BASIS_CHANGED')
    verify_profile(GitHubPort(token_from_gh()))
    print(json.dumps(dict(profile=profile(),profile_sha256=PROFILE_SHA,basis_sha256=BASIS_SHA,execution_authorized=False),indent=2))
    print('DW87E_CAMPAIGN_RUNTIME_PREFLIGHT_PASS; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; EXECUTION_AUTHORIZED=NO')

if __name__=='__main__': main()

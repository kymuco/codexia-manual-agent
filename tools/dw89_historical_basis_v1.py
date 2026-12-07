"""Accept exact DW8.8 historical exports, not current execution permission."""
import argparse
from contextlib import closing
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import zipfile
from tools import dw89_program_v1 as k
from tools import dw88_research_remote_v1 as remote
from tools import dw88_research_contract_v1 as contract
from tools import dw87e_regime_campaign_v1 as c

STOP='1cf5b52f6c292b51fc6b0a6cdd5fc11debc368d5cb565b5c708a634b4d370967'
SESSION='0a8462423c50d2f46b0ce2b41f4d75dc3f42c4367858487775f2f3c4a64a3db6'
REPAIR='0fd53729d0fbacf035cbb471a21604c6b73f4a52c2f0195db3ce04490d6a9a66'
PROGRAM='166f2e63bdb92119cb1e0eba0e36aa85965c441c4f6d65330a56fd61dca3d8df'
EXPORT='2e0ee83d2bb991a8376782b6082838e2b95b61b7554f0ed22ccdd833ee92c8b5'
RECOVERY_SOURCE='c21569967bf20b6c09621c1587257c65c3f8187598a10bb69c0e0087412b4972'
RAW_CONTROLLER='e063267733de5586145cdbb49c2e6be0cd7e6d955104a92ba1421aabd9ab29c8'
RESULT='91f8d38e51633b584edd32981a86d73afe9765ce567ad1de1e51f83c1ce23f51'

def exact(v,key,value):
    k.require(v[key]==value==k.digest({a:b for a,b in v.items() if a!=key}), 'HISTORICAL_DIGEST:'+key)

def reference(path):
    p=Path(path).resolve(strict=True);k.require(hashlib.sha256(p.read_bytes()).hexdigest()==RECOVERY_SOURCE,'RECOVERY_REFERENCE_CHANGED')
    spec=importlib.util.spec_from_file_location('dw89_pinned_recovery_reference',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def accepted(stop,archive,ref):
    exact(stop,'stop_sha256',STOP);k.require(stop['session_sha256']==SESSION and stop['program_sha256']==PROGRAM and stop['reason']=='research_reviewed' and stop['error'] is None and stop['revoked'] is True and stop['replay_allowed'] is False and stop['max_dispatches']==0,'RECOVERY_STOP_SCOPE')
    for key in ('execution_authorized','publication_authorized','scientific_validity_verified','work_completion'):k.require(stop[key] is False,'HISTORICAL_AUTHORITY')
    r=stop['result'];x=r['repair'];exact(x,'repair_sha256',REPAIR);k.require(stop['repair_sha256']==REPAIR and r['decision']=='propose_next' and r['admitted_for_execution'] is False,'NEXT_PROPOSAL_SCOPE')
    s,verified,files=ref.verify_export(archive);k.require(x==verified,'HISTORICAL_EXPORT_BINDING')
    req=x['request'];result=req['result'];exact(result,'result_sha256',RESULT)
    turn=r['receipt']['turn'];k.require(k.sha(turn['response_text'])==turn['response_sha256']==RAW_CONTROLLER and k.strict(turn['response_text'])==r['review'] and turn['finish_reason']=='stop','CONTROLLER_RECEIPT')
    k.require(r['review']==ref.Provider(x).review(turn['response_text']) and r['review']['decision']=='approve','CONTROLLER_APPROVAL')
    native=stop['native'];k.require(native['program_digest']==PROGRAM and native['revoked'] is True and native['send_admissions']==native['allocated_sends']==1 and native['capability_authorized'] is False,'RECOVERY_NATIVE_SCOPE')
    body=dict(schema='codexia.dw89.historical-basis.v1',reviewed_stop_sha256=STOP,prior_archive_sha256=req['archive_sha256'],prior_result_sha256=RESULT,prior_protocol_sha256=req['protocol']['protocol_sha256'],assessment=result['result'],next_hypothesis=x['proposal']['next_hypothesis'],controller_rationale=r['review']['rationale'],source_tree_sha256=req['manifest']['source_tree_sha256'],prior_model_steps=req['manifest']['model_steps'],authority='none; historical reviewed evidence only')
    return body

def local_accept(root,prior,archive,ref):
    root=Path(root).resolve(strict=True);prior=Path(prior).resolve(strict=True);stop=json.loads((root/'review-recovery-stop.json').read_bytes());basis=accepted(stop,archive,ref)
    s=json.loads((root/'session.json').read_bytes());exact(s,'session_sha256',SESSION);k.require(s['root']==str(root) and s['prior']==str(prior) and s['program_sha256']==PROGRAM and s['repair_sha256']==REPAIR,'RECOVERY_SESSION_SCOPE')
    k.require(ref.source(prior)[1]==stop['result']['repair'],'PRIOR_LOCAL_EVIDENCE_CHANGED')
    k.require(json.loads((root/'approval.json').read_bytes())==dict(session_sha256=SESSION,program_sha256=PROGRAM),'RECOVERY_APPROVAL_CHANGED')
    receipt=stop['result']['receipt'];rid=receipt['request_id'];grant=receipt['grant_digest']
    with closing(ref.ro(root/('work.sqlite3.program-cognition-v1-'+k.sha(s['parent'])+'.sqlite3'))) as db:
        k.require(db.execute('SELECT digest,revoked FROM program WHERE id=1').fetchone()==(PROGRAM,1) and db.execute('SELECT request_id,grant_digest,send_admitted FROM turn').fetchall()==[(rid,grant,1)],'RECOVERY_LEDGER_SCOPE')
    with closing(ref.ro(root/('work.sqlite3.dw8-'+k.sha(rid)+'.sqlite3'))) as db:
        g,_,data,digest=ref.m.Ledger._load(db)
    k.require(g.digest==grant and k.sha(data)==digest and json.loads(data)['turn']==receipt['turn'],'RECOVERY_LEDGER_RECEIPT')
    ref.m.VerifiedTurn(**receipt['turn']).validate(g)
    exported=json.loads((root/'controller-receipt.json').read_bytes());k.require(exported==dict(receipt=json.loads(data),receipt_sha256=digest),'RECOVERY_RECEIPT_EXPORT')
    return basis

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,required=True);p.add_argument('--prior',type=Path,required=True);p.add_argument('--archive',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);a=p.parse_args()
    basis=local_accept(a.root,a.prior,a.archive,reference(a.reference));print(json.dumps(dict(basis=basis,basis_sha256=k.digest(basis)),ensure_ascii=False,indent=2));print('DW89_HISTORICAL_BASIS_ACCEPTED; NO_SENDS; NO_DISPATCH; NO_AUTHORITY')
if __name__=='__main__':main()

import json
from pathlib import Path
from unittest.mock import patch
import pytest
from tools import dw85_external_reconciliation_v1 as ext
from test_dw85_receipt_recovery import setup, reopen, interrupt, counts, Interrupted
from test_dw83a_supervisor_cognition import FakeSupervisor
from tools import dw6_supervised_send_v1 as supervised
from tools.dw83a_supervisor_cognition_v1 import SupervisorCognitionTransport
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority
u=ext.u

@pytest.mark.parametrize('kind,operation,suffix',[
    ('draft-publication',ext.pub.OPERATION,'github-draft-publication-v1'),
    ('ci-repair',ext.rep.OPERATION,'github-ci-repair-v1'),
    ('workflow-dispatch',ext.d.OPERATION,'github-workflow-dispatch-v1')])
def test_acknowledged_readback(setup,kind,operation,suffix):
    s=setup; s.mode.first='failure' if kind=='ci-repair' else 'success'; auth=s.admit(); interrupt(s,auth,kind)
    directory=Path(str(s.store.path)+'.'+suffix)
    path,=directory.glob('*.outcome.json'); path.unlink()
    if kind=='ci-repair':
        receipt,=directory.glob('ci_repair/receipts/*.json'); data=json.loads(receipt.read_bytes()); receipt.write_text(json.dumps({k:v for k,v in data.items() if k in ('phase','plan_sha256','writes')}|{'phase':'blocked_ambiguous'})); raw=receipt.read_bytes()
    remote={'draft-publication':s.remotes[0], 'ci-repair':s.repairs[0] if s.repairs else None,'workflow-dispatch':s.dispatches[0] if s.dispatches else None}[kind]
    reads=[]
    class Read:
        def call(self,method,endpoint,body=None,**kw):
            assert method=='GET' and body is None; reads.append(endpoint); return remote.call(method,endpoint,body,**kw)
    before=counts(s); rev=s.store.snapshot(s.wid).revision
    auth=reopen(s); auth.revoke(); reserved=auth.status()
    driver=ext.ReconcilingDriver(auth,transports={},apis={},read_apis={operation:lambda child:Read()})
    result=driver.drive(max_steps=64)
    assert result['reason']=='authority_inactive' and result['recovery']['revision']==rev+1
    assert 0<len(reads)<=16 and counts(s)==before and auth.status()==reserved and path.is_file()
    if kind=='ci-repair': assert receipt.read_bytes()==raw
    n=len(reads); assert driver.drive(max_steps=64)['reason']=='authority_inactive'; assert len(reads)==n and s.store.snapshot(s.wid).revision==rev+1

def test_missing_ack_blocks_before_remote(setup):
    s=setup;s.mode.first='success';auth=s.admit();interrupt(s,auth,'workflow-dispatch')
    directory=Path(str(s.store.path)+'.github-workflow-dispatch-v1')
    for suffix in ('*.outcome.json','*.ack.json'):
        path,=directory.glob(suffix); path.unlink()
    before=counts(s); revision=s.store.snapshot(s.wid).revision; reserved=auth.status()
    with pytest.raises(ext.d.gate.GateStop,match='UNACKNOWLEDGED'):
        ext.ExternalRecovery(reopen(s),read_apis={ext.d.OPERATION:lambda _:pytest.fail('unexpected factory')}).recover()
    assert counts(s)==before and s.store.snapshot(s.wid).revision==revision and auth.status()==reserved

@pytest.mark.parametrize('fault',[None,'wrong_readback','missing_journal'])
def test_supervisor_readback(setup,monkeypatch,tmp_path,fault):
    s=setup; auth=s.admit(); fake=[]
    monkeypatch.delenv('CODEXIA_OWNED_ATTEMPT_TEMP',raising=False)
    file=tmp_path/'dummy-auth.json'; file.write_text('{}')
    class Transport:
        def send_once(self,child,prompt):
            request=u.RoleCognitionMaterializationService(store=s.store,instructions=s.provider,context=u.UnifiedContext(s.store,s.wid,s.provider)).rematerialize_request(work_id=s.wid,role_run_id=child.role_run_id).request
            ledger=SingleTurnCognitionAuthority(SingleTurnCognitionAuthority.ledger_path(s.store,child.request_id),s.store)
            f=FakeSupervisor(child); fake.append(f); orig=f.preflight
            f.preflight=lambda args:dict(orig(args),model=args.model,effort=args.effort)
            monkeypatch.setattr(supervised,'_supervisor_from_file',lambda _:f)
            return SupervisorCognitionTransport(store=s.store,request=request,authority=ledger,client=f,supervisor_file='unused',auth_file=file).send_once(child,prompt)
    with patch.object(SingleTurnCognitionAuthority,'record_verified',side_effect=Interrupted):
        with pytest.raises(Interrupted): u.UnifiedDriver(auth,transports={u.p.WORKER:Transport()},apis={}).drive(max_steps=64)
    f,=fake; journal,=tmp_path.glob('dw6_supervised_journals/gen2_cognition/*.jsonl'); raw=journal.read_bytes()
    if fault=='missing_journal': journal.unlink()
    else: f.fault=fault
    rev=s.store.snapshot(s.wid).revision; reserved=auth.status()
    monkeypatch.setattr(supervised,'_supervisor_from_file',lambda _:pytest.fail('unexpected Supervisor load'))
    recovery=ext.ExternalRecovery(reopen(s),read_apis={},history_client=f)
    if fault:
        with pytest.raises(RuntimeError): recovery.recover()
        assert s.store.snapshot(s.wid).revision==rev
        assert f.reads==(1 if fault=='missing_journal' else 2)
    else:
        assert recovery.recover()['revision']==rev+1
        assert recovery.recover()['reason']=='no_handoff' and f.reads==2 and journal.read_bytes()==raw
    assert f.spawns==1 and auth.status()==reserved

def test_read_fences():
    calls=[]
    class Api:
        def call(self,*args,**kwargs): calls.append(args); return {}
    r=ext.BoundedGitHubRead('a/b',Api)
    for m,e,b in [('POST','repos/a/b/pulls',None),('GET','repos/a/c/pulls',None),('GET','repos/a/b/pulls',{})]:
        with pytest.raises(ext.RecoveryStop,match='SCOPE'): r.call(m,e,b)
    assert not calls
    for i in range(16): r.call('GET','repos/a/b/pulls/1')
    with pytest.raises(ext.RecoveryStop,match='BUDGET'): r.call('GET','repos/a/b/pulls/1')
    assert len(calls)==16
    class Client:
        def get_messages(self,*args,**kw): calls.append(args); return []
    h=ext.BoundedHistoryRead('c',Client())
    with pytest.raises(ext.RecoveryStop,match='SCOPE'): h.get_messages('other',limit=10,roles=('user','assistant'),include_empty=False)
    for n in (10,40,80): h.get_messages('c',limit=n,roles=('user','assistant'),include_empty=False)
    with pytest.raises(ext.RecoveryStop,match='BUDGET'): h.get_messages('c',limit=10,roles=('user','assistant'),include_empty=False)

def test_incomplete_publication_blocks_before_read(setup):
    s=setup; auth=s.admit(); interrupt(s,auth,'draft-publication')
    directory=Path(str(s.store.path)+'.github-draft-publication-v1')
    path,=directory.glob('*.outcome.json'); path.unlink()
    receipt,=auth.directory.glob('receipts/*.json'); data=json.loads(receipt.read_bytes()); data['remote_writes'].pop(); receipt.write_text(json.dumps(data))
    rev=s.store.snapshot(s.wid).revision; reserved=auth.status()
    with pytest.raises(ext.pub.gate.GateStop,match='PUBLICATION_RECEIPT_LOG_INVALID'):
        ext.ExternalRecovery(reopen(s),read_apis={ext.pub.OPERATION:lambda _:pytest.fail('unexpected factory')}).recover()
    assert s.store.snapshot(s.wid).revision==rev and auth.status()==reserved

def test_dispatch_wrong_identity(setup):
    s=setup;s.mode.first='success';auth=s.admit();interrupt(s,auth,'workflow-dispatch')
    path,=Path(str(s.store.path)+'.github-workflow-dispatch-v1').glob('*.outcome.json');path.unlink()
    class Bad:
        def call(self,method,endpoint,body=None):
            assert method=='GET'; return {**s.dispatches[0].run,'run_attempt':2}
    rev=s.store.snapshot(s.wid).revision; reserved=auth.status(); before=counts(s)
    with pytest.raises(ext.d.gate.GateStop,match='DISPATCH_RUN_IDENTITY_CHANGED'):
        ext.ExternalRecovery(reopen(s),read_apis={ext.d.OPERATION:lambda _:Bad()}).recover()
    assert s.store.snapshot(s.wid).revision==rev and auth.status()==reserved and counts(s)==before and not path.exists()

def test_complete_receipt_needs_no_factory(setup):
    s=setup;auth=s.admit();interrupt(s,auth,'draft-publication');rev=s.store.snapshot(s.wid).revision
    assert ext.ExternalRecovery(reopen(s),read_apis={ext.pub.OPERATION:lambda _:pytest.fail('unexpected factory')}).recover()['revision']==rev+1

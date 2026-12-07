from unittest.mock import patch
import pytest
from tools import dw85_receipt_recovery_v1 as rec
from test_dw84_unified_research import setup
from codexia_manual_agent.capability_core import CapabilityHostBridge
from codexia_manual_agent.role_core import CognitionTransportBridge
from codexia_manual_agent.work_core import SqliteWorkStore
u=rec.u
class Interrupted(BaseException): pass

def reopen(s): return u.UnifiedAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)

def interrupt(s,auth,target):
    original=CapabilityHostBridge.record_outcome
    def cut(self,outcome,**kw):
        if outcome.observation.get('kind')==target: raise Interrupted()
        return original(self,outcome,**kw)
    with patch.object(CapabilityHostBridge,'record_outcome',cut):
        with pytest.raises(Interrupted): s.drive(auth)

def counts(s):
    return (len(s.sends),len(s.remotes),len(s.repairs),len(s.dispatches),sum(x.posts for x in s.dispatches),sum(len(x.writes) for x in s.repairs))

@pytest.mark.parametrize('kind',['draft-publication','ci-observation','workflow-dispatch','workflow-run-observation','workflow-artifact-evidence','ci-repair'])
def test_capability_receipt_restart(setup,kind):
    s=setup; s.mode.first='failure' if kind=='ci-repair' else 'success'; auth=s.admit(); interrupt(s,auth,kind)
    before=counts(s); revision=s.store.snapshot(s.wid).revision; reserved=auth.status()
    auth=reopen(s); out=rec.ReceiptRecovery(auth).recover()
    assert out['reason']=='recovered' and out['revision']==revision+1
    assert auth.status()==reserved and counts(s)==before
    assert rec.ReceiptRecovery(auth).recover()['reason']=='no_handoff'
    assert s.store.snapshot(s.wid).revision==revision+1

def test_cognition_receipt_restart(setup):
    s=setup; auth=s.admit()
    with patch.object(CognitionTransportBridge,'record_outcome',side_effect=Interrupted):
        with pytest.raises(Interrupted): s.drive(auth)
    assert len(s.sends)==1
    reserved=auth.status(); revision=s.store.snapshot(s.wid).revision
    auth=reopen(s); out=rec.ReceiptRecovery(auth).recover()
    assert out['reason']=='recovered' and out['revision']==revision+1 and len(s.sends)==1 and reserved==auth.status()
    assert rec.ReceiptRecovery(auth).recover()['reason']=='no_handoff'

def test_revoked_recovery_no_progress(setup):
    s=setup; auth=s.admit(); interrupt(s,auth,'draft-publication'); auth.revoke()
    before=counts(s); reserved=auth.status(); revision=s.store.snapshot(s.wid).revision
    out=rec.RecoveringDriver(reopen(s),transports={},apis={}).drive(max_steps=64)
    assert out['reason']=='authority_inactive' and out['steps_used']==1
    assert s.store.snapshot(s.wid).revision==revision+1 and before==counts(s) and reserved==auth.status()

def test_missing_dispatch_receipt_no_remote(setup):
    s=setup;s.mode.first='success';auth=s.admit();interrupt(s,auth,'workflow-dispatch')
    path=next(s.store.path.parent.glob('work.sqlite.github-workflow-dispatch-v1/*.outcome.json')); path.unlink()
    before=counts(s); revision=s.store.snapshot(s.wid).revision; reserved=auth.status()
    with pytest.raises(rec.RecoveryStop,match='REMOTE_CALL_DENIED'): rec.ReceiptRecovery(reopen(s)).recover()
    assert counts(s)==before and auth.status()==reserved and s.store.snapshot(s.wid).revision==revision

def test_reservation_digest_mismatch(setup):
    s=setup;auth=s.admit();interrupt(s,auth,'draft-publication')
    with auth._transaction() as db: db.execute("UPDATE reservations SET child_digest=? WHERE kind='publish'",('0'*64,))
    revision=s.store.snapshot(s.wid).revision
    with pytest.raises(rec.RecoveryStop,match='EXACT_EXISTING_RESERVATION'): rec.ReceiptRecovery(reopen(s)).recover()
    assert s.store.snapshot(s.wid).revision==revision

def test_unsupported_local_handoff_blocks(setup):
    s=setup;auth=s.admit();interrupt(s,auth,'development-plan')
    revision=s.store.snapshot(s.wid).revision
    with pytest.raises(rec.RecoveryStop,match='NO_RECEIPT_RECOVERY_ROUTE'): rec.ReceiptRecovery(reopen(s)).recover()
    assert s.store.snapshot(s.wid).revision==revision

def test_recover_then_continue_same_work(setup):
    s=setup;s.mode.first='success';s.mode.choices=[0,None];auth=s.admit();interrupt(s,auth,'workflow-artifact-evidence')
    before=counts(s); revision=s.store.snapshot(s.wid).revision
    auth=reopen(s)
    out=rec.RecoveringDriver(auth,transports={},apis={}).drive(max_steps=1)
    assert out['reason']=='bound_exhausted' and out['steps_used']==1 and counts(s)==before
    assert s.store.snapshot(s.wid).revision==revision+1
    assert s.drive(auth)['reason']=='quiescent'
    assert len(s.dispatches)==1 and s.dispatches[0].posts==1
    from codexia_manual_agent.artifact_core import project_artifact_refs
    assert len(project_artifact_refs(s.store.events(s.wid)))==1

def test_artifact_bytes_tampered_blocks(setup):
    s=setup;s.mode.first='success';auth=s.admit();interrupt(s,auth,'workflow-artifact-evidence')
    archive=next(s.store.path.parent.glob('work.sqlite.github-artifact-evidence-v1/*.zip')); archive.write_bytes(b'corrupt')
    before=counts(s); revision=s.store.snapshot(s.wid).revision
    with pytest.raises(u.a.gate.GateStop,match='ARTIFACT_BYTES_MISMATCH'): rec.ReceiptRecovery(reopen(s)).recover()
    assert counts(s)==before and s.store.snapshot(s.wid).revision==revision

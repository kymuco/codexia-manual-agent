"""Regression for the live post-PUT PR readback failure; no live effects."""
import json
import pytest
from codexia_manual_agent.capability_core import CapabilityHostBridge, CapabilityHostPortError, CapabilityNeedState
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw83b_github_repair_v1 as r, dw6_github_pr_gate_v1 as gate, dw6_ci_repair_v1 as legacy
from test_dw83b_github_repair import setup, request_for, HEAD, NEW


def interrupt_after_ack(setup, monkeypatch):
    store,pending,port,api=setup
    original=api.call
    def stale(method,endpoint,body=None,**kwargs):
        result=original(method,endpoint,body,**kwargs)
        if method=='GET' and endpoint.endswith('/pulls/58') and api.writes:
            result['head']['sha']=HEAD
        return result
    monkeypatch.setattr(api,'call',stale)
    with pytest.raises(CapabilityHostPortError) as exc:
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert isinstance(exc.value.__cause__,legacy.RepairStop)
    assert str(exc.value.__cause__)=='GITHUB_REPAIR_MUTATION_AMBIGUOUS_DO_NOT_RETRY'
    assert str(exc.value.__cause__.__cause__)=='EXACT_OPEN_DRAFT_PR_IDENTITY_CHANGED'
    receipt=port._legacy_paths()[1]
    raw=receipt.read_bytes(); obj=json.loads(raw)
    assert obj['phase']=='blocked_ambiguous' and len(obj['writes'])==1
    assert obj['writes'][0]['commit']==NEW
    monkeypatch.setattr(api,'call',original)
    return store,pending,port,api,receipt,raw


def test_full_ledger_recovers_after_expiry(setup,monkeypatch):
    store,pending,port,api,receipt,raw=interrupt_after_ack(setup,monkeypatch)
    port.store=SqliteWorkStore(store.path)
    monkeypatch.setattr(r.time,'time',lambda:port.grant.expires_unix+1)
    req=request_for(port.store,pending)
    rev=port.store.snapshot(pending.need.work_id).revision
    count=len(api.calls)
    result=port.recover(req)
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert result.outcome.observation['head_sha']==NEW
    assert result.outcome.observation['repair_receipt_phase']=='blocked_ambiguous'
    assert result.outcome.observation['reconciliation']=='complete_acknowledged_ledger_verified_by_readback'
    assert result.outcome.observation['ci_verified'] is False
    assert receipt.read_bytes()==raw and len(api.writes)==1
    assert all(x[0]=='GET' for x in api.calls[count:])
    assert port.store.snapshot(pending.need.work_id).revision==rev+1
    count=len(api.calls)
    assert port.recover(req)==result and len(api.calls)==count
    assert port.store.snapshot(pending.need.work_id).revision==rev+1


@pytest.mark.parametrize('field,value',[('bad_compare',True),('bad_parent',True),('draft',False),('base','c'*40),('head','c'*40)])
def test_full_ledger_requires_exact_readback(setup,monkeypatch,field,value):
    store,pending,port,api,receipt,raw=interrupt_after_ack(setup,monkeypatch)
    setattr(api,field,value)
    rev=store.snapshot(pending.need.work_id).revision
    with pytest.raises((gate.GateStop,legacy.RepairStop)):
        port.recover(request_for(store,pending))
    assert store.snapshot(pending.need.work_id).revision==rev
    assert receipt.read_bytes()==raw and len(api.writes)==1


def test_incomplete_ledger_stays_blocked(setup,monkeypatch):
    store,pending,port,api,receipt,raw=interrupt_after_ack(setup,monkeypatch)
    obj=json.loads(raw); obj['writes']=[]; receipt.write_text(json.dumps(obj))
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='REPAIR_RECEIPT_NOT_FINAL'):
        port.recover(request_for(store,pending))
    assert len(api.calls)==count and len(api.writes)==1

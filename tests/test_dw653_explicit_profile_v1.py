"""Windows-only integration regression: real preparation/store, no runner launch."""
import os
import subprocess
from pathlib import Path

import pytest

from tools import dw653_plan_durable_bridge_v1 as bridge
from codexia_manual_agent.capability_core import CapabilityHostRequest
from codexia_manual_agent.standalone_host import DurableStandaloneProcessCapabilityPort
from codexia_manual_agent.standalone_host import process_attempt_capability as host_module
from codexia_manual_agent.workflow_runtime.standalone_process_v2 import (
    standalone_process_v2_capability_binding,
)


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell profile")
def test_exact_profile_reaches_durable_attempt_without_launch(tmp_path, monkeypatch):
    workspace = Path(__file__).resolve().parents[1]
    journal = tmp_path / "isolated"
    data = bridge.prepare(journal, workspace)
    wid = data["work_id"]
    plan = data["plan_sha256"]
    monkeypatch.setattr("builtins.input", lambda _: "REVIEW " + plan[:12])
    bridge.authorize_review(journal, workspace, wid)

    simulated_dispatches = []

    class NoProcessRunner:
        def wait(self, timeout):
            raise subprocess.TimeoutExpired("simulated-no-process", timeout)

    def fake_launch(**kwargs):
        simulated_dispatches.append(kwargs)
        return NoProcessRunner()

    monkeypatch.setattr(host_module, "launch_process_attempt_runner", fake_launch)
    monkeypatch.setattr("builtins.input", lambda _: f"EXECUTE {plan[:12]} STEP 1")
    status = bridge.drive_one(journal, workspace, wid)
    assert status["handoffs"] == 1
    assert len(simulated_dispatches) == 1
    store = bridge._store(journal)
    _, caps, handoffs = bridge._validated_frontier(store, wid, workspace, reviewed=True)
    request = CapabilityHostRequest(handoff=handoffs[0], need=caps[0])
    attempts = bridge._attempt_store(journal)
    attempt = attempts.recover_for_handoff(handoffs[0].handoff_id)
    assert attempt is not None
    assert not attempt.authority_consumed
    assert attempt.proposal.to_dict()["parameters"]["shell_profile"] == (
        "powershell-explicit-noninteractive-v1"
    )

    # Same exact request without explicit scope must still be denied.
    default = DurableStandaloneProcessCapabilityPort(
        workspace=workspace, binding=standalone_process_v2_capability_binding(),
        approved=True, attempt_store=attempts,
    )
    with pytest.raises(Exception, match="Shell interpreters are not admitted"):
        default.submit(request)

    # Scope for step 2 cannot authorize the exact request for step 1.
    with pytest.raises(Exception, match="Explicit shell request scope mismatch"):
        bridge._port(workspace, journal, True, wid, plan, 2).submit(request)
    with pytest.raises(Exception, match="Explicit shell request scope mismatch"):
        bridge._port(workspace, journal, True, "different-work", plan, 1).submit(request)
    with pytest.raises(ValueError, match="HANDOFF_PRESENT_RECONCILE"):
        bridge.drive_one(journal, workspace, wid)
    assert len(simulated_dispatches) == 1

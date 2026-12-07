"""DW6.5.2 additive, one-shot Gen2 Host smoke, never a shell executor.

The only operation is the existing pinned standalone-process workflow's
fixed `python -V`.  The approved, once-only Work and process attempts are
stored in a private journal namespace, NOT DW6.5's epoch or project state.

No GitHub calls, no chat sends, no source modifications. `inspect` is read-only;
`run` requires an exact operator challenge and refuses an existing journal.
After an uncertain run, use `status`, not `run` again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

SOURCE_STATE_SHA = "7430c0a8f5f1ad9d2c12018645fd3055f09165b6da92a276af4b0d24773a4983"
SOURCE_HEAD = "7d2cce7891e7ddb202ff25ce3b17304e6e67b0f6"
SOURCE_GRANT_SHA = "63c1417251084385d218d313f81b6e179a2586a81b93423c811a238fcda8dac7"
PROVIDER_REF = "codexia:dw65-host-smoke@1.0.0"
SUBDIR = "dw65_gen2_host_smoke_v1"
EXPECTED_PHASE = "blocked"
EXPECTED_REASON = "DRAFT_BUDGET_REACHED_AFTER_CI_PASS"


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _read_source_epoch(state_dir: Path) -> dict:
    # Inherits Codexia's own seal and grant verification; no duplicate parser.
    from tools.dw65_scoped_runtime_v1 import _read
    s = _read(state_dir)
    if (s.get("state_sha256") != SOURCE_STATE_SHA
            or s.get("grant_sha256") != SOURCE_GRANT_SHA
            or s.get("active_pr_number") != 66
            or s.get("active_head_sha") != SOURCE_HEAD
            or s.get("phase") != EXPECTED_PHASE
            or s.get("reason") != EXPECTED_REASON
            or s.get("worker_turns") != 0
            or s.get("drafts_created") != 1):
        raise RuntimeError("SOURCE_DW65_EPOCH_CHANGED_NO_EFFECT")
    return s


def _journal_dir(state_dir: Path) -> Path:
    return state_dir / "local_host" / SUBDIR


def _journal_exists(state_dir: Path) -> bool:
    root = _journal_dir(state_dir)
    return root.exists()  # any existing directory means refuse re-execution


def _plan(state_dir: Path, workspace: Path) -> dict:
    _read_source_epoch(state_dir)
    if not workspace.is_dir():
        raise RuntimeError("WORKSPACE_NOT_DIRECTORY")
    if not (workspace / "src" / "codexia_manual_agent").is_dir():
        raise RuntimeError("WORKSPACE_IS_NOT_CODEXIA_SOURCE")
    if shutil.which("python") is None:
        raise RuntimeError("PYTHON_NOT_AVAILABLE")
    if not (state_dir / "goal_continuity" / "dw65_scoped" / "state.json").is_file():
        raise RuntimeError("SOURCE_EPOCH_FILE_MISSING")
    request = {
        "schema": "codexia.dw65.gen2-host-smoke.v1",
        "epoch_state_sha256": SOURCE_STATE_SHA,
        "epoch_grant_sha256": SOURCE_GRANT_SHA,
        "scope": "isolated-gen2-work",
        "workspace": str(workspace.resolve()),
        "command": ["python", "-V"],
        "process_profile": "codexia:standalone-process@2.0.0",
        "model_sends": 0,
        "github_writes": 0,
        "source_repo_writes": 0,
    }
    return {**request, "proof_sha256": _sha(request)}


class _PinnedProvider:
    """Smoke-only exact local provider of the same frozen SV2 semantics.

    This implements the public service.get(exact_ref) boundary. It is NOT an
    Invariant installation and must not be used for arbitrary agent actions.
    """

    @staticmethod
    def _bindings():
        from codexia_manual_agent.workflow_runtime import (
            standalone_process_v2_workflow_binding,
            standalone_process_v2_capability_binding,
            standalone_process_v2_pack_binding,
        )
        return (standalone_process_v2_workflow_binding(),
                standalone_process_v2_capability_binding(),
                standalone_process_v2_pack_binding())

    def codexia_pack_distribution(self) -> dict:
        workflow, capability, pack = self._bindings()
        return {
            "schema_version": 1,
            "pack": pack.to_dict(),
            "workflows": [workflow.to_dict()],
            "roles": [],
            "capabilities": [capability.to_dict()],
        }

    def codexia_workflow_implementation(self, workflow_binding: dict):
        from codexia_manual_agent.workflow_runtime import StandaloneProcessWorkflowImplementationV2
        expected, _, _ = self._bindings()
        if workflow_binding != expected.to_dict():
            raise RuntimeError("WORKFLOW_BINDING_CHANGED")
        return StandaloneProcessWorkflowImplementationV2()

    def codexia_completion_criterion(self, workflow_binding: dict):
        from codexia_manual_agent.workflow_runtime import StandaloneProcessCompletionCriterionV2
        expected, _, _ = self._bindings()
        if workflow_binding != expected.to_dict():
            raise RuntimeError("CRITERION_BINDING_CHANGED")
        return StandaloneProcessCompletionCriterionV2()


class _PinnedPluginService:
    def get(self, provider_ref: str):
        if provider_ref != PROVIDER_REF:
            raise RuntimeError("NONPINNED_PROVIDER_REF")
        return _PinnedProvider()


def _record_checkpoint(cp) -> dict:
    state = cp.state.value if hasattr(cp.state, "value") else str(cp.state)
    return {
        "state": state,
        "work_id": cp.work_id,
        "handoff_id": cp.handoff.handoff_id if cp.handoff else None,
        "capability_outcome_recorded": bool(cp.capability and cp.capability.outcome),
        "evidence_recorded": cp.evidence is not None,
        "work_completed": cp.completion is not None,
    }


def _execute_once(state_dir: Path, workspace: Path, proof: str) -> dict:
    from codexia_manual_agent.standalone_host import (
        SqliteStandaloneProcessAttemptStore,
        StandaloneProcessWorkRecoveryService,
    )
    from codexia_manual_agent.work_core import SqliteWorkStore

    # No modification of the source DW6.5 epoch; only new journal in a separate tree.
    root = _journal_dir(state_dir)
    root.parent.mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=False, exist_ok=False)
    marker = root / "scope.json"
    with marker.open("x", encoding="utf-8", newline="\n") as f:
        json.dump({"proof_sha256": proof, "command": ["python", "-V"],
                   "workspace": str(workspace.resolve()), "approved": True}, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())

    service = StandaloneProcessWorkRecoveryService(
        store=SqliteWorkStore(root / "work.sqlite3"),
        plugin_service=_PinnedPluginService(),
        provider_ref=PROVIDER_REF,
        workspace=workspace,
        process_attempt_store=SqliteStandaloneProcessAttemptStore(root / "attempts.sqlite3"),
    )
    kwargs = {
        "objective": "DW6.5.2 one approved Gen2 host smoke: python -V only.",
        "source_namespace": "codexia.dw65.host.smoke",
        "source_id": proof,
        "payload_digest": proof,
        "approved": True,
        "actor": "local-human-exact-confirmation",
        "reason": "one fixed-effect Gen2 host smoke; no project execution",
    }
    checkpoints = []
    for _ in range(12):
        cp = service.advance_once(**kwargs)
        checkpoints.append(_record_checkpoint(cp))
        if checkpoints[-1]["state"] in {
            "completed", "cancelled", "capability_failed", "capability_outcome_unknown",
            "awaiting_outcome_reconciliation",
        }:
            break
    last = checkpoints[-1]
    return {
        "status": ("GEN2_SMOKE_COMPLETED" if last["state"] == "completed" else
                   "GEN2_SMOKE_STOPPED_NO_RETRY"),
        "proof_sha256": proof,
        "last": last,
        "checkpoints": checkpoints,
        "model_sends": 0,
        "github_writes": 0,
    }


def inspect(state_dir: Path, workspace: Path) -> dict:
    p = _plan(state_dir, workspace)
    return {
        "status": "DW65_GEN2_SMOKE_READY_NO_EFFECT" if not _journal_exists(state_dir)
                  else "DW65_GEN2_SMOKE_JOURNAL_PRESENT_NO_RETRY",
        **p,
        "journal_dir": str(_journal_dir(state_dir)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect", "run", "status"])
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args(argv)
    state_dir, workspace = args.state_dir.resolve(), args.workspace.resolve()

    if args.action == "status":
        # Read only: never open a second Work and never revive an uncertain attempt.
        root = _journal_dir(state_dir)
        print(json.dumps({"status": "JOURNAL_PRESENT_DO_NOT_RETRY" if root.exists()
                          else "NO_SMOKE_JOURNAL", "journal_dir": str(root),
                          "files": sorted(p.name for p in root.iterdir()) if root.is_dir() else []},
                         indent=2))
        return 0

    p = inspect(state_dir, workspace)
    print(json.dumps(p, ensure_ascii=False, indent=2))
    if args.action == "inspect":
        return 0
    if p["status"] != "DW65_GEN2_SMOKE_READY_NO_EFFECT":
        raise RuntimeError("EXISTING_JOURNAL_REQUIRES_RECONCILIATION_NO_RETRY")
    proof = p["proof_sha256"]
    challenge = "RUN GEN2 SMOKE " + proof[:12]
    print("ACTION=RUN_ONE_FIXED_PYTHON_VERSION_PROCESS; EXTERNAL_EFFECTS=ONE_LOCAL_PROCESS")
    if input("Type " + challenge + ": ") != challenge:
        print("NOT_AUTHORIZED_NO_EFFECT")
        return 2
    # Recheck immediately before opening the Work journal.
    if inspect(state_dir, workspace) != p:
        raise RuntimeError("INSPECT_CHANGED_DO_NOT_RUN")
    print(json.dumps(_execute_once(state_dir, workspace, proof), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"DW65_GEN2_HOST_STOP ({type(exc).__name__}): {exc}", file=sys.stderr)
        sys.exit(1)

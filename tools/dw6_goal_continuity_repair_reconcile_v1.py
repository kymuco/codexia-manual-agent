"""Read-only proof and one-time local reconciliation of exact PR #64 repair.

No model sends, GitHub writes, shell in target repository, or grant resets.
This tool acknowledges an already committed GitHub mutation. It is not a
retry or a new authority. All remote operations are GET-only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools import dw6_goal_continuity_v1 as u
from tools import dw6_ci_repair_v1 as repair

GRANT = "f5df4368463129bf5f6afd8b956f9f3c7b34db05ffea5875eb335a746b77f234"
STATE = "017f456fb8bf6cb33a1f467653eb17b0b04351f8307a5fdbadcecd13938e3fe6"
PLAN = "6ad5890759ba9324fbd8c9b385bfb4cfb67196fd30b41bc0949ba329ef501eaf"
REPO = "kymuco/adaptive-reservoir"
PROJECT = "adaptive-reservoir"
PR = 64
BRANCH = "codexia/adaptive-reservoir-a293d0b332f5"
BASE_BRANCH = "codexia/adaptive-reservoir-3f48a5bd5215"
OLD_HEAD = "711fa11583757b5ca384d85ddd24b0fdf6bb4a24"
NEW_HEAD = "3f79d7a4928f7429f577f981aa1a6c2066c63745"
WORKER = "b2e08734-f16e-4b94-bd42-350d511a6b94"
CONTROLLER = "0f25f8f4-3c71-4a10-a2ec-8f5c578a2762"
FILE = "tests/benchmarks/test_tdnr_experiment.py"
BEFORE_BLOB = "15ce4c6fff757d110645007a9da5cf1770b1bca3"
AFTER_BLOB = "8fb5ca54db1facae8d79938998328796ccc76915"
AFTER_SHA256 = "3951ad872449f21abbc01533adcbbac76a0ace72b22d5169eb14790508d43934"
CI_RUN = 45006106133


def _proof(*, directory: Path, api=None) -> tuple[dict, str, dict]:
    s = u._read(directory)  # Verify grant digest and full persistent state digest.
    g = s["grant"]
    if (s["state_sha256"] != STATE or s["grant_sha256"] != GRANT
            or s["phase"] != "repair_publish_admitted"
            or s.get("reason") is not None or s.get("mode") != "repair"
            or s["active_pr_number"] != PR or s["active_head_sha"] != OLD_HEAD
            or s["active_branch"] != BRANCH or s["base_branch"] != BASE_BRANCH
            or s["pending_plan_sha256"] != PLAN
            or s.get("worker_turns") != 3 or s.get("drafts_created") != 1
            or s.get("repairs_on_pr") != 0
            or s.get("last_worker_id") != WORKER
            or s.get("expected_controller_id") != CONTROLLER
            or len(s["history"]) != 2
            or s["history"][-1].get("kind") != "new_draft"
            or s["history"][-1].get("pr_number") != PR
            or s["history"][-1].get("head_sha") != OLD_HEAD
            or g.get("repo") != REPO or g.get("project") != PROJECT
            or g.get("max_drafts", 0) < 1
            or g.get("max_repairs_per_pr", 0) < 1
            or s.get("ci_evidence", {}).get("status") != "CI_FAILED"
            or s["ci_evidence"].get("head_sha") != OLD_HEAD):
        raise u.UnifiedStop("EXACT_ADMITTED_REPAIR_FRONTIER_CHANGED_NO_RECONCILE")

    # The source/new-draft plan stays immutable. The repair is confined to its files.
    source = u._source_plan(s, directory)
    expected_paths = {entry["path"] for entry in source["files"]}
    if (FILE not in expected_paths or len(expected_paths) != len(source["files"])
            or any(not any(p.startswith(prefix) for prefix in g["allowed_prefixes"])
                   for p in expected_paths)):
        raise u.UnifiedStop("SOURCE_PR_FILE_SCOPE_CHANGED")

    isolated = directory / "goal_continuity" / "effects"
    plan = repair._read_plan(isolated, PLAN)  # Verify signed plan digest, no mutation.
    if (plan.get("plan_sha256") != PLAN or plan.get("grant_sha256") != GRANT
            or plan.get("repo") != REPO or plan.get("pr_number") != PR
            or plan.get("branch") != BRANCH or plan.get("base_branch") != BASE_BRANCH
            or plan.get("head_sha") != OLD_HEAD
            or plan.get("worker_message_id") != WORKER
            or plan.get("controller_message_id") != CONTROLLER
            or type(plan.get("files")) is not list or len(plan["files"]) != 1):
        raise u.UnifiedStop("REPAIR_PLAN_IDENTITY_CHANGED")
    f = plan["files"][0]
    if (f.get("path") != FILE or f.get("before_blob_sha") != BEFORE_BLOB
            or f.get("after_sha256") != AFTER_SHA256
            or type(f.get("after_content")) is not str
            or u.a._sha(f["after_content"]) != AFTER_SHA256
            or repair._sha_blob(f["after_content"].encode("utf-8")) != AFTER_BLOB):
        raise u.UnifiedStop("REPAIR_EXPECTED_BYTES_CHANGED")

    receipt_path = isolated / "ci_repair" / "receipts" / (PLAN + ".json")
    lock_path = isolated / "ci_repair" / "receipts" / (PLAN + ".lock")
    try:
        receipt = json.loads(receipt_path.read_text("utf-8"))
        lock = json.loads(lock_path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise u.UnifiedStop("REPAIR_RECEIPT_OR_LOCK_MISSING") from exc
    write = {"path": FILE, "commit": NEW_HEAD, "blob": AFTER_BLOB}
    if (receipt.get("plan_sha256") != PLAN
            or receipt.get("phase") != "blocked_ambiguous"
            or receipt.get("writes") != [write]
            or receipt.get("head_sha") is not None
            or lock != {"phase": "admitted", "plan_sha256": PLAN}):
        raise u.UnifiedStop("REPAIR_RECEIPT_CONTENT_CHANGED")

    if api is None:
        api = u.gate.GhApi()
    # Exact PR identity, branch tip and PR file set.
    repair._pr(api, REPO, PR, BRANCH, BASE_BRANCH, NEW_HEAD)
    repair._verify_exact_pr_file_set(api, REPO, PR, BRANCH,
                                     BASE_BRANCH, expected_paths)
    content, blob = repair._get_file(api, REPO, BRANCH, FILE)
    if (blob != AFTER_BLOB or u.a._sha(content) != AFTER_SHA256
            or content != f["after_content"]):
        raise u.UnifiedStop("REMOTE_FILE_DOES_NOT_EQUAL_AUTHORIZED_REPAIR")

    commit = api.call("GET", u.gate._endpoint(REPO, "commits/" + NEW_HEAD))
    if (type(commit) is not dict
            or len(commit.get("parents", [])) != 1
            or commit["parents"][0].get("sha") != OLD_HEAD
            or type(commit.get("files")) is not list
            or len(commit["files"]) != 1
            or commit["files"][0].get("filename") != FILE
            or commit["files"][0].get("sha") != AFTER_BLOB
            or commit["files"][0].get("status") != "modified"):
        raise u.UnifiedStop("REMOTE_REPAIR_COMMIT_NOT_EXACT_ONE_FILE_DESCENDANT")
    # CI read-only from the already published draft PR receipt, NOT the stale
    # continuity state's old head. Must be success for the exact new head.
    ci = u.gate.check(state_dir=directory,
                      plan_sha256=s["active_plan_sha256"], api=api)
    if (ci.get("status") != "CI_PASSED" or ci.get("pr_number") != PR
            or ci.get("head_sha") != NEW_HEAD
            or not any(r.get("id") == CI_RUN and r.get("status") == "completed"
                       and r.get("conclusion") == "success"
                       for r in ci.get("workflow_runs", []))):
        raise u.UnifiedStop("EXACT_REPAIRED_CI_NOT_PASSED")
    proof = u.a._sha(u.a._canonical({
        "schema": "codexia.dw6.goal-continuity.repair-reconcile.v1",
        "state_sha256": STATE, "grant_sha256": GRANT, "plan_sha256": PLAN,
        "receipt_sha256": u.a._sha(u.a._canonical(receipt)),
        "lock_sha256": u.a._sha(u.a._canonical(lock)),
        "worker_id": WORKER, "controller_id": CONTROLLER,
        "old_head": OLD_HEAD, "new_head": NEW_HEAD,
        "blob": blob, "after_sha256": u.a._sha(content),
        "ci_sha256": u.a._sha(u.a._canonical(ci)),
    }))
    return s, proof, ci


def inspect(*, directory: Path, api=None) -> dict:
    s, digest, ci = _proof(directory=directory, api=api)
    return {"status": "EXACT_PR64_REPAIR_RECONCILABLE_NO_SEND",
            "proof_sha256": digest, "from_phase": s["phase"],
            "next_phase": "check_ci", "pr_number": PR,
            "repaired_head_sha": NEW_HEAD, "ci_status": ci["status"],
            "grant_expired": u.time.time() >= s["grant"]["expires_unix"],
            "model_sends": 0, "github_writes": 0, "state_writes": 0}


def recover(*, directory: Path, api=None, confirm=input) -> dict:
    with u.a._lock(directory):
        s, digest, _ = _proof(directory=directory, api=api)
        print(u.a._canonical({
            "action": "RECONCILE_EXACT_PR64_COMMITTED_REPAIR",
            "proof_sha256": digest,
            "scope": {"from_state_sha256": STATE, "grant_sha256": GRANT,
                      "plan_sha256": PLAN, "pr_number": PR,
                      "old_head_sha": OLD_HEAD, "new_head_sha": NEW_HEAD,
                      "to_phase": "check_ci", "model_sends": 0,
                      "github_writes": 0, "local_state_writes": 1}}), flush=True)
        if confirm(f"Type RECONCILE {digest[:12]}: ").strip() != f"RECONCILE {digest[:12]}":
            raise u.UnifiedStop("RECONCILIATION_DECLINED_NO_WRITE")
        s2, proof2, _ = _proof(directory=directory, api=api)
        if proof2 != digest or s2["state_sha256"] != s["state_sha256"]:
            raise u.UnifiedStop("RECONCILIATION_PROOF_CHANGED_NO_WRITE")
        history = s["history"] + [{
            "kind": "same_draft_repair", "plan_sha256": PLAN,
            "head_sha": NEW_HEAD, "pr_number": PR,
            "recovered_from_state_sha256": STATE,
            "reconciliation_proof_sha256": digest,
            "remote_commit_previously_completed": True,
        }]
        u._set(directory, s, "check_ci", active_head_sha=NEW_HEAD,
               repairs_on_pr=s["repairs_on_pr"] + 1,
               expected_worker_id=s["last_worker_id"], history=history,
               pending_plan_sha256=None, ci_evidence=None,
               mode=None, reason=None)
        return {"status": "EXACT_PR64_REPAIR_RECONCILED_NO_SEND",
                "next_phase": "check_ci", "pr_number": PR,
                "head_sha": NEW_HEAD, "proof_sha256": digest,
                "model_sends": 0, "github_writes": 0}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("inspect", "recover"))
    p.add_argument("--state-dir", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        result = (inspect(directory=args.state_dir) if args.action == "inspect"
                  else recover(directory=args.state_dir))
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError):
        print("RECONCILIATION_INTERRUPTED; INSPECT_STATE_BEFORE_RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"PR64 RECONCILIATION STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

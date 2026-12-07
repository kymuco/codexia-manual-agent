"""DW6.3.1: scoped same-draft CI repair for exhausted DW6.3 pilots.

New explicit, one-time repair grant; does not edit/rearm DW6.3's signed grant.
The Worker proposes bounded unique-string replacements. The Controller reviews
its reply. GitHub remote existing-file SHA and PR head are compare-and-checked
before the first write. Any uncertain send or mutation is fail-closed.

No project checkout, local project commands, main branch writes or PR merges.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote
from uuid import uuid4

from tools import dw6_autochat_v1 as a
from tools import dw6_github_pr_gate_v1 as gate

SCHEMA = "codexia.dw6.ci-repair.v1"
MAX_REPAIRS = 2
MAX_EDITS = 4
MAX_REPLACEMENT = 600


class RepairStop(RuntimeError):
    """A boundary needs new human review or exact read-only reconciliation."""


def _state_file(directory: Path) -> Path:
    return directory / "ci_repair" / "state.json"


def _read(directory: Path) -> dict:
    try:
        value = json.loads(_state_file(directory).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RepairStop("REPAIR_STATE_MISSING_OR_INVALID") from exc
    if (type(value) is not dict or value.get("schema") != SCHEMA
            or type(value.get("grant")) is not dict
            or value.get("grant_sha256") != a._sha(a._canonical(value["grant"]))
            or value.get("phase") not in {"resume", "worker_send_admitted", "interpret",
                "controller_send_admitted", "prepare", "prepare_admitted", "publish",
                "publish_admitted", "check_ci", "complete", "blocked"}):
        raise RepairStop("REPAIR_STATE_INVALID_OR_TAMPERED")
    return value


def _write(directory: Path, state: dict) -> dict:
    a._atomic_update(_state_file(directory), state)
    return state


def _phase(directory: Path, state: dict, phase: str, **changes: Any) -> dict:
    return _write(directory, {**state, **changes, "phase": phase})


def _stop(directory: Path, state: dict, reason: str, phase: str = "blocked") -> dict:
    _phase(directory, state, phase, reason=reason)
    return {"status": phase.upper(), "reason": reason}


def _sha_blob(content: bytes) -> str:
    return hashlib.sha1(f"blob {len(content)}\0".encode("ascii") + content).hexdigest()


def _pr(api, repo: str, pr_number: int, expected_branch: str, expected_base: str,
        expected_head: str) -> dict:
    value = api.call("GET", gate._endpoint(repo, f"pulls/{pr_number}"))
    if (type(value) is not dict or value.get("draft") is not True
            or value.get("state") != "open" or value.get("merged_at") is not None
            or value.get("head", {}).get("ref") != expected_branch
            or value.get("head", {}).get("sha") != expected_head
            or value.get("base", {}).get("ref") != expected_base):
        raise RepairStop("EXACT_OPEN_DRAFT_PR_IDENTITY_CHANGED")
    if gate._get_head(api, repo, expected_branch) != expected_head:
        raise RepairStop("PR_BRANCH_HEAD_CHANGED")
    return value


def _get_file(api, repo: str, branch: str, path: str) -> tuple[str, str]:
    name = gate._safe_path(path)
    endpoint = gate._endpoint(repo, "contents/" + quote(name, safe="/")
                              + "?ref=" + quote(branch, safe=""))
    obj = api.call("GET", endpoint)
    if (type(obj) is not dict or obj.get("encoding") != "base64"
            or type(obj.get("content")) is not str):
        raise RepairStop("REMOTE_FILE_NOT_BASE64")
    try:
        encoded = "".join(obj["content"].split())
        raw = base64.b64decode(encoded, validate=True)
        text = raw.decode("utf-8", errors="strict")
    except (UnicodeError, binascii.Error, ValueError) as exc:
        raise RepairStop("REMOTE_FILE_UNDECODABLE") from exc
    if not raw or len(raw) > gate.MAX_FILE_BYTES:
        raise RepairStop("REMOTE_FILE_SIZE_INVALID")
    if obj.get("sha") != _sha_blob(raw):
        raise RepairStop("REMOTE_BLOB_SHA_MISMATCH")
    return text, obj["sha"]


def _verify_exact_pr_file_set(api, repo: str, pr_number: int, branch: str,
                              base_branch: str, expected: set[str]) -> None:
    """Prove the bounded PR has exactly the expected *new* files.

    The existing GhApi only decodes JSON objects, so avoid the paginated
    /pulls/N/files array endpoint. Two independent facts suffice: the PR's
    total changed_files count equals the expected number, and every expected
    path exists on head but not base (hence is a changed addition).
    """
    pr = api.call("GET", gate._endpoint(repo, f"pulls/{pr_number}"))
    if (type(pr) is not dict or type(pr.get("changed_files")) is not int
            or pr["changed_files"] != len(expected)
            or not 1 <= len(expected) <= gate.MAX_FILES):
        raise RepairStop("PR_CHANGED_FILE_COUNT_OR_SCOPE_MISMATCH")
    for name in expected:
        gate._safe_path(name)
        if gate._file_exists(api, repo, base_branch, name):
            raise RepairStop("REPAIR_SOURCE_FILE_NOT_NEW_IN_PR")
        _get_file(api, repo, branch, name)


def _lint_diagnostics(*, repo: str, run_ids: list[int], executor=None) -> str:
    """Condense verified GitHub CI failure logs, supporting Ruff and pytest.

    The former Ruff-only collector failed after a successful lint repair because
    the next GitHub run reached pytest and contained no SIM codes. All log
    reads are GET-only through a fixed gh CLI command. This routine never
    assigns success or authorizes a retry when diagnostics cannot be extracted.
    """
    if executor is None:
        executor = subprocess.run
    if not run_ids or any(type(x) is not int or x < 1 for x in run_ids):
        raise RepairStop("INVALID_FAILED_RUN_IDS")

    lint = []
    pytest_items = []
    fallback = []
    for run in run_ids[:2]:
        cmd = ["gh", "run", "view", str(run), "--repo", repo, "--log-failed"]
        try:
            p = executor(cmd, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=45, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RepairStop("FAILED_CI_LOG_UNAVAILABLE") from exc
        if p.returncode:
            raise RepairStop("FAILED_CI_LOG_UNAVAILABLE")
        # GitHub often repeats errors for three Python jobs, with timestamps
        # and ANSI coloring. Preserve only bounded, de-duplicated specifics.
        lines = [re.sub(r"\x1b\[[0-9;]*m", "", line)
                 for line in p.stdout.splitlines()]
        for index, line in enumerate(lines):
            # Ruff includes F401, I001, RUF100, SIM105, etc. Require the
            # following bounded, concrete Python source location as evidence.
            match = re.search(r"\b([A-Z]{1,5}\d{3,4})\b", line)
            if match:
                location = None
                for next_line in lines[index + 1:index + 8]:
                    found = re.search(r"-->\s+([^\s]+\.py:\d+(?::\d+)?)", next_line)
                    if found:
                        location = found.group(1).replace("\\", "/").rsplit("/", 1)[-1]
                        break
                if location is not None:
                    item = f"{match.group(1)} {location}"
                    if item not in lint:
                        lint.append(item)

            # pytest --short-summary format, optionally following the job prefix.
            match = re.search(
                r"\b(FAILED|ERROR)\s+((?:tests|src)/[A-Za-z0-9_./\-]+\.py"
                r"(?:::[^\s]+)?)(?:\s+-\s+([^\r\n]+))?", line
            )
            if match:
                label = match.group(2).replace("\\", "/")
                # Omit the directory prefix, retaining the test identity.
                short = label.rsplit("/", 1)[-1]
                details = (match.group(3) or "").strip()
                item = f"{match.group(1)} {short}"
                if details:
                    item += f" {details[:65]}"
                if item not in pytest_items:
                    pytest_items.append(item)
                continue

            # pytest collection errors include `ERROR collecting tests/x.py`.
            match = re.search(r"\bERROR collecting\s+([^\s]+\.py)", line)
            if match:
                item = "ERROR collecting " + match.group(1).rsplit("/", 1)[-1]
                if item not in pytest_items:
                    pytest_items.append(item)

            # If pytest gave no short summary, preserve only explicit
            # exception details from a failing `Run tests` job.
            if "Run tests" in line:
                match = re.search(
                    r"\bE\s{2,}((?:AssertionError|AttributeError|"
                    r"ImportError|ModuleNotFoundError|TypeError|ValueError|"
                    r"IndexError|KeyError|RuntimeError|NameError)"
                    r"(?::[^\r\n]{0,110})?)", line
                )
                if match:
                    item = match.group(1).strip()
                    if item not in fallback:
                        fallback.append(item)

    # Prefer explicit pytest failure identities over generic `E` lines.
    diagnoses = pytest_items or lint or fallback
    if not diagnoses:
        raise RepairStop("NO_SPECIFIC_CI_DIAGNOSTICS_IN_CI_LOG")
    return "; ".join(diagnoses[:4])[:190]

def _ci(state: dict, directory: Path, api) -> dict:
    grant = state["grant"]
    _pr(api, grant["repo"], grant["pr_number"], grant["branch"],
        grant["base_branch"], state["active_head_sha"])
    observed = gate.check(state_dir=directory, plan_sha256=grant["source_plan_sha256"], api=api)
    if (observed.get("head_sha") != state["active_head_sha"]
            or observed.get("pr_number") != grant["pr_number"]
            or observed.get("url") != f"https://github.com/{grant['repo']}/pull/{grant['pr_number']}"):
        raise RepairStop("CI_PR_IDENTITY_CHANGED")
    runs = observed.get("workflow_runs")
    if type(runs) is not list:
        raise RepairStop("CI_RUNS_MISSING")
    if observed.get("status") in a.TERMINAL_CI:
        if not runs or any(type(r.get("id")) is not int or r.get("status") != "completed"
                           or not isinstance(r.get("conclusion"), str) for r in runs):
            raise RepairStop("CI_TERMINAL_RUN_UNVERIFIED")
    elif observed.get("status") not in a.PENDING_CI:
        raise RepairStop("CI_UNSUPPORTED_STATUS")
    return observed


def authorize(*, directory: Path, registry_path: Path, store_path: Path,
              auth_file: Path, max_repairs: int = 2, hours: int = 12,
              api=None, confirm: Callable[[str], str] = input) -> dict:
    if _state_file(directory).exists():
        raise RepairStop("REPAIR_GRANT_ALREADY_EXISTS_NO_OVERWRITE")
    if (type(max_repairs) is not int or not 1 <= max_repairs <= MAX_REPAIRS
            or type(hours) is not int or not 1 <= hours <= 24):
        raise RepairStop("REPAIR_BUDGET_OUT_OF_RANGE")
    old = a._read_state(directory)
    if old.get("phase") != "blocked" or old.get("reason") != "DRAFT_PR_BUDGET_EXHAUSTED":
        raise RepairStop("PARENT_NOT_BLOCKED_ON_EXPECTED_BUDGET")
    if (old.get("drafts_created") != old["grant"].get("max_drafts")
            or old.get("worker_turns") != old["grant"].get("max_worker_turns")):
        raise RepairStop("PARENT_BUDGET_EVIDENCE_MISMATCH")
    source_plan = gate._read_plan(directory, old["active_plan_sha256"])
    repo, branch, base = source_plan["repo"], source_plan["branch"], source_plan["base_branch"]
    if (repo != old["grant"]["repo"] or old["active_pr_number"] < 1
            or old["active_plan_sha256"] == old["grant"]["initial_plan_sha256"]):
        raise RepairStop("PARENT_OR_PLAN_SCOPE_INVALID")
    if api is None:
        api = gate.GhApi()
    live = _ci({"grant": {"repo": repo, "pr_number": old["active_pr_number"],
                           "branch": branch, "base_branch": base,
                           "source_plan_sha256": old["active_plan_sha256"]},
                "active_head_sha": old["active_head_sha"]}, directory, api)
    if live["status"] != "CI_FAILED":
        raise RepairStop("REPAIR_REQUIRES_FAILED_CI")
    names = {f["path"] for f in source_plan["files"]}
    _verify_exact_pr_file_set(api, repo, old["active_pr_number"], branch, base, names)
    for entry in source_plan["files"]:
        source, _ = _get_file(api, repo, branch, entry["path"])
        if a._sha(source) != entry["sha256"]:
            raise RepairStop("REMOTE_FILE_DIFFERS_FROM_ORIGINAL_PLAN")
    runtime, client, probe = a._load_runtime(registry_path, auth_file)
    current = probe(project=old["grant"]["project"], registry=runtime,
                    client=client, store_path=str(store_path))
    if (current.get("next_action") != "idle" or current.get("work_id") is not None
            or current.get("controller_phase") != "ready"
            or current.get("worker_message_id") != old.get("last_worker_id")
            or current.get("controller_message_id") != old.get("expected_controller_message_id")):
        raise RepairStop("WORKER_CONTROLLER_FRONTIER_CHANGED")
    binding = runtime.require_ready(old["grant"]["project"])
    if binding.repo != repo or binding.worker_conversation != old["grant"]["worker_conversation"]:
        raise RepairStop("PROJECT_BINDING_CHANGED")
    now = int(time.time())
    grant = {
        "schema": SCHEMA, "project": old["grant"]["project"], "repo": repo,
        "worker_conversation": old["grant"]["worker_conversation"],
        "source_plan_sha256": old["active_plan_sha256"],
        "pr_number": old["active_pr_number"], "branch": branch,
        "base_branch": base, "initial_head_sha": old["active_head_sha"],
        "source_grant_sha256": old["grant_sha256"],
        "worker_message_id": current["worker_message_id"],
        "controller_message_id": current["controller_message_id"],
        "allowed_paths": sorted(names), "max_repairs": max_repairs,
        "created_unix": now, "expires_unix": now + hours * 3600,
        "policy": "same-draft-existing-files-only;ci-only;no-shell;no-merge;no-new-pr",
    }
    digest = a._sha(a._canonical(grant))
    print(a._canonical({"action": "DELEGATE_CI_REPAIR", "sha256": digest,
                        "scope": grant}), flush=True)
    if confirm(f"Type REPAIR {digest[:12]}: ").strip() != f"REPAIR {digest[:12]}":
        raise RepairStop("REPAIR_GRANT_DECLINED")
    state = {"schema": SCHEMA, "grant": grant, "grant_sha256": digest,
             "phase": "resume", "active_head_sha": old["active_head_sha"],
             "ci_evidence": live, "expected_worker_id": current["worker_message_id"],
             "expected_controller_id": current["controller_message_id"],
             "worker_turns": 0, "repairs_used": 0, "history": []}
    a._atomic_new(_state_file(directory), state)
    return {"status": "CI_REPAIR_DELEGATED_NOT_RUNNING", "pr_number": grant["pr_number"],
            "max_repairs": max_repairs, "github_writes": 0, "model_sends": 0}


def _task(state: dict, diagnostics: str) -> str:
    g = state["grant"]
    files = ",".join(Path(p).name for p in g["allowed_paths"])
    fixed = (
        f"Codexia CI repair PR #{g['pr_number']} head {state['active_head_sha']}. "
        f"CI failures: "
    )
    tail = (
        f". Repair ONLY existing files ({files}), not a new stage. "
        f"Reply JSON: {{\"base_sha\":\"{state['active_head_sha']}\","
        '\"edits\":[{\"path\":\"...\",\"old\":\"unique exact text\",'
        '\"new\":\"replacement\"}],\"summary\":\"...\"}. '
        "No new files, shell, merges or publication."
    )
    # DW6.1's actual grant contract is <=500 characters. Preserve the exact
    # commit and JSON shape even when GitHub emits verbose error messages.
    cap = 500 - len(fixed) - len(tail)
    if cap < 25:
        raise RepairStop("CI_TASK_FORMAT_EXCEEDS_DW6_GRANT_BOUND")
    message = fixed + diagnostics[:cap] + tail
    from tools.dw6_worker_continuation_v1 import _goal
    return _goal(message)


def _edit_plan(*, state: dict, directory: Path, worker_text: str,
               worker_id: str, controller_id: str, api) -> dict:
    grant = state["grant"]
    proposal = gate._message_json(worker_text)
    if type(proposal) is not dict or set(proposal) != {"base_sha", "edits", "summary"}:
        raise RepairStop("WORKER_REPAIR_JSON_SCHEMA_INVALID")
    if proposal["base_sha"] != state["active_head_sha"]:
        raise RepairStop("REPAIR_BASE_HEAD_MISMATCH")
    if type(proposal["summary"]) is not str or len(proposal["summary"]) > 1000:
        raise RepairStop("REPAIR_SUMMARY_INVALID")
    edits = proposal["edits"]
    if type(edits) is not list or not 1 <= len(edits) <= MAX_EDITS:
        raise RepairStop("REPAIR_EDIT_COUNT_INVALID")
    _pr(api, grant["repo"], grant["pr_number"], grant["branch"],
        grant["base_branch"], state["active_head_sha"])
    expected_files = set(grant["allowed_paths"])
    _verify_exact_pr_file_set(api, grant["repo"], grant["pr_number"],
                              grant["branch"], grant["base_branch"], expected_files)
    grouped: dict[str, list] = {}
    for e in edits:
        if (type(e) is not dict or set(e) != {"path", "old", "new"}
                or e["path"] not in expected_files
                or type(e["old"]) is not str or not e["old"]
                or type(e["new"]) is not str
                or len(e["old"]) > MAX_REPLACEMENT
                or len(e["new"]) > MAX_REPLACEMENT or e["old"] == e["new"]):
            raise RepairStop("REPAIR_EDIT_OUTSIDE_BOUND")
        grouped.setdefault(e["path"], []).append(e)
    files = []
    for path, replacements in sorted(grouped.items()):
        before, blob = _get_file(api, grant["repo"], grant["branch"], path)
        current = before
        for item in replacements:
            if current.count(item["old"]) != 1:
                raise RepairStop("REPAIR_OLD_TEXT_NOT_UNIQUE")
            current = current.replace(item["old"], item["new"], 1)
        if len(current.encode("utf-8")) > gate.MAX_FILE_BYTES:
            raise RepairStop("REPAIR_FILE_EXCEEDS_BUDGET")
        files.append({"path": path, "before_blob_sha": blob,
                      "before_sha256": a._sha(before), "after_sha256": a._sha(current),
                      "after_content": current})
    body = {"schema": SCHEMA + ".plan", "grant_sha256": state["grant_sha256"],
            "repo": grant["repo"], "pr_number": grant["pr_number"],
            "branch": grant["branch"], "base_branch": grant["base_branch"],
            "head_sha": state["active_head_sha"], "worker_message_id": worker_id,
            "worker_sha256": a._sha(worker_text), "controller_message_id": controller_id,
            "files": files}
    digest = a._sha(a._canonical(body))
    return {**body, "plan_sha256": digest}


def _plan_path(directory: Path, digest: str) -> Path:
    gate._valid(digest, gate.SHA256_RE, "repair_plan_digest")
    return directory / "ci_repair" / "plans" / (digest + ".json")


def _read_plan(directory: Path, digest: str) -> dict:
    try:
        obj = json.loads(_plan_path(directory, digest).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RepairStop("REPAIR_PLAN_NOT_FOUND") from exc
    if (type(obj) is not dict or obj.get("plan_sha256") != digest
            or a._sha(a._canonical({k: v for k, v in obj.items()
                                    if k != "plan_sha256"})) != digest):
        raise RepairStop("REPAIR_PLAN_TAMPERED")
    return obj


def _publish(*, state: dict, directory: Path, api) -> dict:
    digest = state["pending_plan_sha256"]
    receipt_dir = directory / "ci_repair" / "receipts"
    admitted = receipt_dir / (digest + ".json")
    lock = receipt_dir / (digest + ".lock")
    if lock.exists() or admitted.exists():
        raise RepairStop("REPAIR_PUBLICATION_ALREADY_ADMITTED_DO_NOT_RETRY")
    plan = _read_plan(directory, digest)
    grant = state["grant"]
    if (plan["grant_sha256"] != state["grant_sha256"]
            or plan["head_sha"] != state["active_head_sha"]
            or plan["repo"] != grant["repo"] or plan["branch"] != grant["branch"]
            or plan["pr_number"] != grant["pr_number"]
            or plan["worker_message_id"] != state.get("last_worker_id")
            or plan["controller_message_id"] != state.get("expected_controller_id")
            or not plan["files"] or len(plan["files"]) > MAX_EDITS
            or any(f["path"] not in grant["allowed_paths"] for f in plan["files"])):
        raise RepairStop("REPAIR_PLAN_BINDING_INVALID")
    _verify_exact_pr_file_set(api, grant["repo"], grant["pr_number"],
                              grant["branch"], grant["base_branch"],
                              set(grant["allowed_paths"]))
    _pr(api, grant["repo"], grant["pr_number"], grant["branch"],
        grant["base_branch"], plan["head_sha"])
    for f in plan["files"]:
        current, blob = _get_file(api, grant["repo"], grant["branch"], f["path"])
        if (blob != f["before_blob_sha"] or a._sha(current) != f["before_sha256"]
                or a._sha(f["after_content"]) != f["after_sha256"]):
            raise RepairStop("EXISTING_FILE_CHANGED_BEFORE_MUTATION")
    # Journal before any remote write. Lock remains even after success.
    a._atomic_new(lock, {"phase": "admitted", "plan_sha256": digest})
    a._atomic_new(admitted, {"phase": "admitted", "plan_sha256": digest, "writes": []})
    writes = []
    head = plan["head_sha"]
    try:
        for f in plan["files"]:
            if gate._get_head(api, grant["repo"], grant["branch"]) != head:
                raise RepairStop("PR_BRANCH_MOVED_DURING_REPAIR")
            body = {"message": f"fix: CI validation for {f['path']} [Codexia]",
                    "branch": grant["branch"], "sha": f["before_blob_sha"],
                    "content": base64.b64encode(f["after_content"].encode("utf-8")).decode("ascii")}
            remote = api.call("PUT", gate._endpoint(
                grant["repo"], "contents/" + quote(f["path"], safe="/")), body)
            if type(remote) is not dict:
                raise RepairStop("GITHUB_REPAIR_RESPONSE_NOT_OBJECT")
            commit = gate._valid(remote.get("commit", {}).get("sha"),
                                 gate.SHA_RE, "repair_commit_sha")
            expected_blob = _sha_blob(f["after_content"].encode("utf-8"))
            if remote.get("content", {}).get("sha") != expected_blob:
                raise RepairStop("REPAIRED_BLOB_SHA_MISMATCH")
            # The Contents API CAS binds the blob but not the branch tip.
            # Verify each resulting commit directly descends from the tip we
            # pinned, ruling out concurrent unrelated commits during PUT.
            commit_data = api.call("GET", gate._endpoint(
                grant["repo"], "git/commits/" + commit))
            parents = commit_data.get("parents") if type(commit_data) is dict else None
            if (type(parents) is not list or len(parents) != 1
                    or parents[0].get("sha") != head):
                raise RepairStop("REPAIR_COMMIT_PARENT_CHANGED")
            head = commit
            writes.append({"path": f["path"], "commit": commit,
                           "blob": expected_blob})
            _write_receipt(admitted, {"phase": "file_updated", "plan_sha256": digest,
                                      "writes": writes})
        _pr(api, grant["repo"], grant["pr_number"], grant["branch"],
            grant["base_branch"], head)
        outcome = {"phase": "completed", "plan_sha256": digest,
                   "head_sha": head, "writes": writes, "pr_number": grant["pr_number"]}
        _write_receipt(admitted, outcome)
        return outcome
    except Exception as exc:
        try:
            _write_receipt(admitted, {"phase": "blocked_ambiguous",
                                      "plan_sha256": digest, "writes": writes})
        except Exception:
            pass
        raise RepairStop("GITHUB_REPAIR_MUTATION_AMBIGUOUS_DO_NOT_RETRY") from exc


def _write_receipt(path: Path, obj: dict) -> None:
    temp = path.with_name(path.name + "." + uuid4().hex + ".pending")
    try:
        a._atomic_new(temp, obj)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def step(*, directory: Path, registry_path: Path, store_path: Path, auth_file: Path,
         supervisor_file: Path, model: str = "gpt-6", effort: str = "high",
         api=None, runtime_factory=None, diagnostics: str | None = None) -> dict:
    state = _read(directory)
    if state["phase"] in {"complete", "blocked"}:
        return {"status": state["phase"].upper(), "reason": state.get("reason")}
    if time.time() >= state["grant"]["expires_unix"]:
        return _stop(directory, state, "REPAIR_GRANT_EXPIRED")
    if state["phase"] in {"worker_send_admitted", "controller_send_admitted",
                          "prepare_admitted", "publish_admitted"}:
        raise RepairStop("ADMITTED_EFFECT_REQUIRES_RECONCILIATION_NO_RETRY")
    if api is None:
        api = gate.GhApi()
    phase = state["phase"]
    g = state["grant"]
    if phase in {"resume", "check_ci"}:
        observed = _ci(state, directory, api)
        if phase == "check_ci":
            if observed["status"] in a.PENDING_CI:
                return {"status": observed["status"], "pr_number": g["pr_number"]}
            if observed["status"] == "CI_PASSED":
                return _stop(directory, state, "REPAIRED_PR_CI_PASSED", phase="complete")
            if state["repairs_used"] >= g["max_repairs"]:
                return _stop(directory, state, "REPAIR_ATTEMPT_BUDGET_EXHAUSTED")
            _phase(directory, state, "resume", ci_evidence=observed)
            return {"status": "CI_FAILED_REPAIR_REQUIRED", "pr_number": g["pr_number"]}
        if observed["status"] != "CI_FAILED":
            return _stop(directory, state, "EXPECTED_FAILED_CI_FOR_REPAIR")
        # Change in CI evidence invalidates previously reviewed pending work.
        if a._canonical(observed) != a._canonical(state["ci_evidence"]):
            return _stop(directory, state, "CI_CHANGED_BEFORE_WORKER_RESUME")
        if state["repairs_used"] >= g["max_repairs"] or state["worker_turns"] >= g["max_repairs"]:
            return _stop(directory, state, "REPAIR_ATTEMPT_BUDGET_EXHAUSTED")
        if diagnostics is None:
            failed_ids = [r["id"] for r in observed["workflow_runs"]
                          if r.get("conclusion") == "failure"]
            diagnostics = _lint_diagnostics(repo=g["repo"], run_ids=failed_ids)
        if not diagnostics or len(diagnostics) > 190:
            raise RepairStop("INVALID_CI_DIAGNOSTICS")
    if runtime_factory is None:
        runtime_factory = a._load_runtime
    registry, client, probe = runtime_factory(registry_path, auth_file)
    frontier = probe(project=g["project"], registry=registry, client=client,
                     store_path=str(store_path))
    if phase == "resume":
        if (frontier.get("next_action") != "idle" or frontier.get("work_id") is not None
                or frontier.get("worker_message_id") != state["expected_worker_id"]
                or frontier.get("controller_message_id") != state["expected_controller_id"]):
            return _stop(directory, state, "REPAIR_WORKER_OR_CONTROLLER_FRONTIER_CHANGED")
        from tools.dw_codexia_controller_command_v1 import _latest
        from tools.dw6_governed_work_loop_v1 import advance
        from tools.dw6_worker_continuation_v1 import WorkerContinuationStore, _frontier
        binding = registry.require_ready(g["project"])
        worker = _latest(client, binding.worker_conversation)
        controller = _latest(client, binding.controller_conversation)
        if worker.message_id != state["expected_worker_id"] or controller.message_id != state["expected_controller_id"]:
            return _stop(directory, state, "REPAIR_LIVE_FRONTIER_CHANGED")
        _frontier(state=frontier, registry=registry, client=client, store_path=str(store_path))
        WorkerContinuationStore(registry).arm(
            project=binding.project, controller_message_id=controller.message_id,
            controller_sha256=a._sha(controller.text), worker_message_id=worker.message_id,
            worker_sha256=a._sha(worker.text), task=_task(state, diagnostics))
        _phase(directory, state, "worker_send_admitted")
        armed = probe(project=g["project"], registry=registry, client=client,
                      store_path=str(store_path))
        if armed.get("next_action") != "continue_worker":
            raise RepairStop("WORKER_ARM_NOT_VISIBLE_NO_RETRY")
        result = advance(state=armed, registry=registry, client=client,
                         store_path=str(store_path), requested="continue_worker",
                         model=model, reasoning_effort=effort, reason=None,
                         supervisor_file=str(supervisor_file), auth_file=str(auth_file))
        if result.get("status") != "WORKER_CONTINUED_READBACK_VERIFIED":
            raise RepairStop("WORKER_RESPONSE_UNVERIFIED_NO_RETRY")
        _phase(directory, state, "interpret", worker_turns=state["worker_turns"] + 1,
               last_worker_id=result["worker_message_id"])
        return {"status": "REPAIR_WORKER_VERIFIED", "worker_message_id": result["worker_message_id"]}
    if phase == "interpret":
        if frontier.get("next_action") != "interpret" or frontier.get("worker_message_id") != state.get("last_worker_id"):
            return _stop(directory, state, "REPAIR_INTERPRET_FRONTIER_CHANGED")
        from tools.dw6_governed_work_loop_v1 import advance
        _phase(directory, state, "controller_send_admitted")
        result = advance(state=frontier, registry=registry, client=client,
                         store_path=str(store_path), requested="interpret", model=model,
                         reasoning_effort=effort, reason="CI-only same-draft edit review, no commands",
                         supervisor_file=str(supervisor_file), auth_file=str(auth_file))
        if result.get("decision") != "no_commands" or result.get("steps") != 0:
            raise RepairStop("CONTROLLER_REQUIRES_HUMAN_REVIEW")
        _phase(directory, state, "prepare", expected_controller_id=result["controller_message_id"])
        return {"status": "REPAIR_CONTROLLER_VERIFIED"}
    if phase == "prepare":
        if (frontier.get("next_action") != "idle" or frontier.get("worker_message_id") != state.get("last_worker_id")
                or frontier.get("controller_message_id") != state["expected_controller_id"]):
            return _stop(directory, state, "REPAIR_PREPARE_FRONTIER_CHANGED")
        from tools.dw_codexia_controller_command_v1 import _latest
        binding = registry.require_ready(g["project"])
        worker = _latest(client, binding.worker_conversation)
        if worker.message_id != state.get("last_worker_id"):
            return _stop(directory, state, "REPAIR_WORKER_MOVED")
        _phase(directory, state, "prepare_admitted")
        plan = _edit_plan(state=state, directory=directory, worker_text=worker.text,
                          worker_id=worker.message_id,
                          controller_id=state["expected_controller_id"], api=api)
        a._atomic_new(_plan_path(directory, plan["plan_sha256"]), plan)
        _phase(directory, state, "publish", pending_plan_sha256=plan["plan_sha256"])
        return {"status": "SAME_DRAFT_REPAIR_PREPARED", "plan_sha256": plan["plan_sha256"]}
    if phase == "publish":
        if (frontier.get("next_action") != "idle"
                or frontier.get("worker_message_id") != state.get("last_worker_id")
                or frontier.get("controller_message_id") != state.get("expected_controller_id")):
            return _stop(directory, state, "REPAIR_PUBLISH_FRONTIER_CHANGED")
        _phase(directory, state, "publish_admitted")
        outcome = _publish(state=state, directory=directory, api=api)
        _phase(directory, state, "check_ci", active_head_sha=outcome["head_sha"],
               pending_plan_sha256=None, repairs_used=state["repairs_used"] + 1,
               expected_worker_id=state["last_worker_id"],
               history=state["history"] + [{"plan_sha256": outcome["plan_sha256"],
                                           "head_sha": outcome["head_sha"]}])
        return {"status": "SAME_DRAFT_REPAIRED", "pr_number": g["pr_number"],
                "head_sha": outcome["head_sha"]}
    raise RepairStop("UNEXPECTED_REPAIR_PHASE")


def drive(*, directory: Path, registry_path: Path, store_path: Path, auth_file: Path,
          supervisor_file: Path, model: str, effort: str, steps: int = 32,
          poll_seconds: int = 30, api=None, runtime_factory=None,
          sleep: Callable[[float], None] = time.sleep) -> dict:
    if type(steps) is not int or not 1 <= steps <= 128:
        raise RepairStop("REPAIR_STEP_BUDGET_INVALID")
    if type(poll_seconds) is not int or not 0 <= poll_seconds <= 600:
        raise RepairStop("REPAIR_POLL_INVALID")
    outputs = []
    with a._lock(directory):
        for index in range(steps):
            item = step(directory=directory, registry_path=registry_path,
                        store_path=store_path, auth_file=auth_file,
                        supervisor_file=supervisor_file, model=model, effort=effort,
                        api=api, runtime_factory=runtime_factory)
            outputs.append(item)
            if item["status"] in {"COMPLETE", "BLOCKED"}:
                break
            if item["status"] in a.PENDING_CI:
                if poll_seconds == 0 or index + 1 == steps:
                    break
                sleep(poll_seconds)
        return {"status": "REPAIR_DRIVE_STOPPED_OR_BUDGETED", "steps": len(outputs),
                "last": outputs[-1], "phase": _read(directory)["phase"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("authorize", "drive", "status"))
    ap.add_argument("--state-dir", type=Path, required=True)
    ap.add_argument("--registry", type=Path)
    ap.add_argument("--store", type=Path)
    ap.add_argument("--auth-file", type=Path)
    ap.add_argument("--supervisor-file", type=Path)
    ap.add_argument("--max-repairs", type=int, default=2)
    ap.add_argument("--expires-hours", type=int, default=12)
    ap.add_argument("--steps", type=int, default=64)
    ap.add_argument("--poll-seconds", type=int, default=30)
    ap.add_argument("--model", default="gpt-6")
    ap.add_argument("--reasoning-effort", default="high")
    args = ap.parse_args(argv)
    try:
        if args.action == "status":
            result = _read(args.state_dir)
        elif args.action == "authorize":
            if not all((args.registry, args.store, args.auth_file)):
                ap.error("authorize requires registry, store, auth-file")
            result = authorize(directory=args.state_dir, registry_path=args.registry,
                               store_path=args.store, auth_file=args.auth_file,
                               max_repairs=args.max_repairs, hours=args.expires_hours)
        else:
            if not all((args.registry, args.store, args.auth_file, args.supervisor_file)):
                ap.error("drive requires registry, store, auth-file, supervisor-file")
            result = drive(directory=args.state_dir, registry_path=args.registry,
                           store_path=args.store, auth_file=args.auth_file,
                           supervisor_file=args.supervisor_file, model=args.model,
                           effort=args.reasoning_effort, steps=args.steps,
                           poll_seconds=args.poll_seconds)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError) as exc:
        print(f"DW6.3.1 INTERRUPTED: {type(exc).__name__}; NO BLIND RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.3.1 STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

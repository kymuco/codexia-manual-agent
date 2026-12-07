"""DW6.2 GitHub PR gate: bounded, human-authorized, no-shell publication.

This is an *opt-in* separate capability. It neither changes the DW6 frontier nor
executes Worker-suggested commands. A proposal is canonically bound to the exact
CWA Worker messages and a specific GitHub base commit. Local 'gh' credentials
are never read, printed, or included in receipts.

Design constraints: new UTF-8 files only; explicit path prefixes; new isolated
codexia/ branch only; draft PR only; durable journal before first remote mutation;
no blind retry after an ambiguous write; never merge or touch base branch.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.parse import quote

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PROJECT_RE = re.compile(r"^[a-z][a-z0-9-]{1,49}$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,120}$")
MAX_FILES = 8
MAX_FILE_BYTES = 100_000
MAX_TOTAL_BYTES = 300_000
SCHEMA = "codexia.github-pr-gate.v1"


class GateStop(RuntimeError):
    """Explicit fail-closed boundary; never automatically retry mutations."""


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _valid(value: object, pattern: re.Pattern[str], label: str) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise GateStop(f"INVALID_{label.upper()}")
    return value


def _prefix(value: str) -> str:
    if not isinstance(value, str) or not value.endswith("/"):
        raise GateStop("PREFIX_MUST_BE_A_DIRECTORY")
    path = _safe_path(value[:-1])
    if len(path.split("/")) < 2:
        raise GateStop("PREFIX_TOO_BROAD")
    if path.startswith((".github/", ".git/")):
        raise GateStop("PROTECTED_PREFIX")
    return path + "/"


def _safe_path(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 240:
        raise GateStop("INVALID_PATH")
    if "\\" in value or "\x00" in value or ":" in value or any(ord(x) < 32 for x in value):
        raise GateStop("UNSAFE_PATH")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or value.startswith("./")
        or str(path) != value
        or any(part in {".", "..", ""} for part in value.split("/"))
        or any(part.startswith(".") for part in value.split("/"))
    ):
        raise GateStop("UNSAFE_PATH")
    if value.endswith("/") or value.startswith(".github/") or value.startswith(".git/"):
        raise GateStop("PROTECTED_PATH")
    return value


def _require_codexia_frontier(
    *, registry: Path, project: str, repo: str,
    worker_conversation: str, latest_worker_id: str,
) -> None:
    """Read-only exact DW5/DW6 project binding and ready Controller frontier.

    Never creates SQLite files or infers approval from free-form Controller text.
    The latest interpreted Worker identity must match this publication candidate.
    """
    _valid(project, PROJECT_RE, "project")
    _valid(repo, REPO_RE, "repository")
    _valid(worker_conversation, UUID_RE, "worker_conversation")
    _valid(latest_worker_id, UUID_RE, "latest_worker_id")
    if not registry.is_file():
        raise GateStop("CODEXIA_REGISTRY_MISSING")
    try:
        with sqlite3.connect(registry.resolve().as_uri() + "?mode=ro", uri=True) as db:
            binding = db.execute(
                "SELECT repo,worker_conversation,phase FROM dw5_project_binding_v1 "
                "WHERE project=?", (project,)
            ).fetchone()
            turn = db.execute(
                "SELECT worker_message_id,phase FROM dw5_controller_turn_v1 "
                "WHERE project=? ORDER BY rowid DESC LIMIT 1", (project,)
            ).fetchone()
    except sqlite3.Error as exc:
        raise GateStop("CODEXIA_REGISTRY_UNREADABLE") from exc
    if binding != (repo, worker_conversation, "ready"):
        raise GateStop("CODEXIA_PROJECT_BINDING_MISMATCH")
    if turn != (latest_worker_id, "ready"):
        raise GateStop("CODEXIA_CONTROLLER_HAS_NOT_INTERPRETED_CANDIDATE")


def _message_json(value: str) -> dict[str, Any]:
    source = value.strip()
    # ChatGPT may return JSON inside a rendered CodeBlock rather than plain text.
    # Permit only the exact observed JSON wrapper, never arbitrary XML/HTML.
    wrapper = '<CodeBlock language="json" editable={false}>'
    if source.startswith(wrapper) and source.endswith("</CodeBlock>"):
        source = source[len(wrapper) : -len("</CodeBlock>")].strip()
    if source.startswith("<escape>") and source.endswith("</escape>"):
        source = source[len("<escape>") : -len("</escape>")].strip()
    if source.startswith("```json\n") and source.endswith("```"):
        source = source[8:-3].strip()
    try:
        obj = json.loads(source)
    except (TypeError, ValueError) as exc:
        raise GateStop("SOURCE_NOT_JSON") from exc
    if type(obj) is not dict:
        raise GateStop("SOURCE_NOT_JSON_OBJECT")
    return obj


def _bounded_files(
    proposal: dict[str, Any],
    correction: dict[str, Any] | None,
    allowed_prefixes: tuple[str, ...],
) -> list[dict[str, str]]:
    raw = proposal.get("files")
    if type(raw) is not list or not 1 <= len(raw) <= MAX_FILES:
        raise GateStop("INVALID_FILE_COUNT")
    prefixes = tuple(_prefix(p) for p in allowed_prefixes)
    if not prefixes:
        raise GateStop("NO_PATH_ALLOWLIST")
    files: dict[str, str] = {}
    total = 0
    for f in raw:
        if type(f) is not dict or set(f) != {"path", "content"}:
            raise GateStop("FILE_FIELDS_INVALID")
        name = _safe_path(f["path"])
        if not any(name.startswith(p) for p in prefixes):
            raise GateStop("PATH_OUTSIDE_ALLOWLIST")
        if name in files:
            raise GateStop("DUPLICATE_FILE")
        content = f["content"]
        if type(content) is not str or not content or "\x00" in content:
            raise GateStop("INVALID_FILE_CONTENT")
        count = len(content.encode("utf-8"))
        total += count
        if count > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise GateStop("FILE_BUDGET_EXCEEDED")
        files[name] = content
    if correction is not None:
        edits = correction.get("edits")
        if type(edits) is not list or not 1 <= len(edits) <= MAX_FILES:
            raise GateStop("INVALID_EDIT_COUNT")
        seen: set[str] = set()
        for edit in edits:
            if type(edit) is not dict or set(edit) != {"path", "old", "new"}:
                raise GateStop("EDIT_FIELDS_INVALID")
            name = _safe_path(edit["path"])
            old, new = edit["old"], edit["new"]
            if name in seen or name not in files:
                raise GateStop("EDIT_PATH_INVALID")
            if type(old) is not str or not old or type(new) is not str:
                raise GateStop("EDIT_CONTENT_INVALID")
            if files[name].count(old) != 1:
                raise GateStop("EDIT_NOT_UNIQUE")
            files[name] = files[name].replace(old, new, 1)
            if len(files[name].encode("utf-8")) > MAX_FILE_BYTES:
                raise GateStop("EDIT_EXCEEDS_FILE_BUDGET")
            seen.add(name)
    if sum(len(text.encode("utf-8")) for text in files.values()) > MAX_TOTAL_BYTES:
        raise GateStop("EDIT_EXCEEDS_TOTAL_BUDGET")
    return [{"path": p, "content": files[p], "sha256": _sha256(files[p])} for p in sorted(files)]


def _read_verified_worker(
    *,
    auth_file: str,
    conversation: str,
    identities: dict[str, str],
    client_factory: Callable[..., Any] | None = None,
) -> dict[str, str]:
    _valid(conversation, UUID_RE, "conversation_id")
    for message_id, digest in identities.items():
        _valid(message_id, UUID_RE, "worker_message_id")
        _valid(digest, SHA256_RE, "worker_message_digest")
    if client_factory is None:
        try:
            from chatgpt_web_adapter.browserless_http import BrowserlessHTTPClient
        except ImportError as exc:
            raise GateStop("CWA_NOT_AVAILABLE_IN_PYTHONPATH") from exc
        client_factory = BrowserlessHTTPClient
    client = client_factory(auth_file=auth_file, timeout=180)
    messages = client.get_messages(conversation, limit=100)
    found: dict[str, str] = {}
    for msg in messages:
        if msg.message_id not in identities:
            continue
        if msg.role != "assistant" or msg.message_id in found:
            raise GateStop("WORKER_IDENTITY_AMBIGUOUS")
        if _sha256(msg.text) != identities[msg.message_id]:
            raise GateStop("WORKER_CANONICAL_SHA_MISMATCH")
        found[msg.message_id] = msg.text
    if set(found) != set(identities):
        raise GateStop("WORKER_MESSAGE_NOT_IN_CANONICAL_HISTORY")
    return found


class GhApi:
    """Fixed gh api calls only: no shell, custom command, or arbitrary endpoint input."""

    def __init__(self, *, executable: str = "gh") -> None:
        self.executable = executable

    def call(self, method: str, endpoint: str, body: dict | None = None, *, not_found: bool = False) -> dict | None:
        if method not in {"GET", "POST", "PUT"} or not endpoint.startswith("repos/"):
            raise GateStop("GITHUB_ENDPOINT_NOT_ALLOWED")
        argv = [self.executable, "api", endpoint, "--method", method]
        payload = None if body is None else _json(body)
        if payload is not None:
            argv += ["--input", "-"]
        try:
            p = subprocess.run(argv, input=payload, capture_output=True, text=True,
                               timeout=45, check=False, encoding="utf-8")
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
            raise GateStop("GITHUB_API_EXECUTION_UNCONFIRMED") from exc
        if p.returncode != 0:
            if not_found and re.search(r"\bHTTP 404\b", p.stderr):
                return None
            raise GateStop("GITHUB_API_FAILED_OR_UNCONFIRMED")
        try:
            result = json.loads(p.stdout)
        except ValueError as exc:
            raise GateStop("GITHUB_RESPONSE_NOT_JSON") from exc
        if not isinstance(result, dict):
            raise GateStop("GITHUB_RESPONSE_NOT_OBJECT")
        return result


def _endpoint(repo: str, suffix: str) -> str:
    _valid(repo, REPO_RE, "repository")
    if repo.startswith(".") or "/." in repo or ".." in repo:
        raise GateStop("INVALID_REPOSITORY")
    return f"repos/{repo}/{suffix}"


def _get_head(api: GhApi, repo: str, branch: str) -> str:
    _valid(branch, BRANCH_RE, "branch")
    data = api.call("GET", _endpoint(repo, "git/ref/heads/" + branch))
    if not isinstance(data, dict):
        raise GateStop("MISSING_GITHUB_BRANCH")
    try:
        return _valid(data["object"]["sha"], SHA_RE, "remote_head")
    except (KeyError, TypeError) as exc:
        raise GateStop("INVALID_GITHUB_HEAD") from exc


def _file_exists(api: GhApi, repo: str, branch: str, path: str) -> bool:
    endpoint = _endpoint(repo, "contents/" + quote(path, safe="/") + "?ref=" + quote(branch, safe=""))
    return api.call("GET", endpoint, not_found=True) is not None


def _branch_exists(api: GhApi, repo: str, branch: str) -> bool:
    endpoint = _endpoint(repo, "git/ref/heads/" + branch)
    return api.call("GET", endpoint, not_found=True) is not None


def _check_remote_preconditions(api: GhApi, plan: dict) -> None:
    repo, base, branch = plan["repo"], plan["base_branch"], plan["branch"]
    if _get_head(api, repo, base) != plan["base_sha"]:
        raise GateStop("BASE_HEAD_MOVED")
    if _branch_exists(api, repo, branch):
        raise GateStop("TARGET_BRANCH_ALREADY_EXISTS")
    for f in plan["files"]:
        if _file_exists(api, repo, base, f["path"]):
            raise GateStop("TARGET_FILE_EXISTS")


def _make_plan(*, proposal_text: str, proposal_id: str, proposal_sha256: str,
               correction_text: str | None, correction_id: str | None,
               correction_sha256: str | None, worker_conversation: str,
               project: str, repo: str, base_branch: str,
               title: str, allowed_prefixes: tuple[str, ...]) -> dict:
    _valid(project, PROJECT_RE, "project")
    _valid(repo, REPO_RE, "repository")
    _valid(base_branch, BRANCH_RE, "base_branch")
    _valid(proposal_id, UUID_RE, "proposal_message_id")
    _valid(proposal_sha256, SHA256_RE, "proposal_digest")
    _valid(worker_conversation, UUID_RE, "worker_conversation")
    if not title or len(title) > 120 or "\n" in title or "\x00" in title:
        raise GateStop("INVALID_PR_TITLE")
    if _sha256(proposal_text) != proposal_sha256:
        raise GateStop("PROPOSAL_DIGEST_MISMATCH")
    if correction_text is not None:
        _valid(correction_id, UUID_RE, "correction_message_id")
        _valid(correction_sha256, SHA256_RE, "correction_digest")
        if proposal_id == correction_id or _sha256(correction_text) != correction_sha256:
            raise GateStop("CORRECTION_DIGEST_MISMATCH")
    elif correction_id is not None or correction_sha256 is not None:
        raise GateStop("INCOMPLETE_CORRECTION_IDENTITY")
    proposal = _message_json(proposal_text)
    base_sha = _valid(proposal.get("base_sha"), SHA_RE, "base_sha")
    files = _bounded_files(
        proposal,
        _message_json(correction_text) if correction_text is not None else None,
        allowed_prefixes,
    )
    # Content remains in a local reviewed artifact; no command execution is inferred.
    body = ("Bounded Codexia GitHub PR gate v1. Human-authorized publication, not "
            "authorization to merge.\n\n"
            f"Worker chat: {worker_conversation}\nProposal: {proposal_id} / {proposal_sha256}\n"
            f"Correction: {correction_id or 'none'} / {correction_sha256 or 'none'}\n"
            f"Base commit: {base_sha}\n\n"
            "This PR is a draft. Verify CI and review before merge.")
    body_obj = {
        "schema": SCHEMA, "project": project, "repo": repo,
        "base_branch": base_branch, "base_sha": base_sha,
        "worker_conversation": worker_conversation,
        "proposal_message_id": proposal_id,
        "proposal_sha256": proposal_sha256,
        "correction_message_id": correction_id,
        "correction_sha256": correction_sha256,
        "allowed_prefixes": sorted({_prefix(p) for p in allowed_prefixes}),
        "files": files, "title": title, "body": body,
    }
    digest = _sha256(_json(body_obj))
    return {**body_obj, "plan_sha256": digest, "branch": f"codexia/{project}-{digest[:12]}"}


def _state_paths(state_dir: Path, digest: str) -> tuple[Path, Path, Path]:
    _valid(digest, SHA256_RE, "plan_digest")
    root = state_dir.resolve()
    return root / "plans" / f"{digest}.json", root / "receipts" / f"{digest}.json", root / "locks" / f"{digest}.lock"


def _write_new(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(_json(value))
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise GateStop("STATE_ALREADY_EXISTS_OR_AMBIGUOUS") from exc


def _update_receipt(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".pending")
    _write_new(temporary, value)
    os.replace(temporary, path)


def _read_plan(state_dir: Path, digest: str) -> dict:
    path, _, _ = _state_paths(state_dir, digest)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateStop("PLAN_NOT_FOUND_OR_CORRUPT") from exc
    if type(value) is not dict or value.get("plan_sha256") != digest:
        raise GateStop("PLAN_IDENTITY_MISMATCH")
    unsigned = {k: v for k, v in value.items() if k not in {"plan_sha256", "branch"}}
    if _sha256(_json(unsigned)) != digest:
        raise GateStop("PLAN_CONTENT_TAMPERED")
    project = _valid(value.get("project"), PROJECT_RE, "project")
    if value.get("branch") != f"codexia/{project}-{digest[:12]}":
        raise GateStop("PLAN_BRANCH_TAMPERED")
    _valid(value.get("base_sha"), SHA_RE, "base_sha")
    _valid(value.get("repo"), REPO_RE, "repository")
    _valid(value.get("base_branch"), BRANCH_RE, "base_branch")
    if not isinstance(value.get("files"), list) or not value["files"]:
        raise GateStop("PLAN_FILES_MISSING")
    paths = set()
    prefixes = tuple(_prefix(p) for p in value["allowed_prefixes"])
    for f in value["files"]:
        if type(f) is not dict or set(f) != {"path", "content", "sha256"}:
            raise GateStop("PLAN_FILE_TAMPERED")
        path = _safe_path(f["path"])
        if path in paths or not any(path.startswith(p) for p in prefixes):
            raise GateStop("PLAN_FILE_ALLOWLIST_MISMATCH")
        paths.add(path)
        if type(f["content"]) is not str or _sha256(f["content"]) != f["sha256"]:
            raise GateStop("PLAN_FILE_SHA_MISMATCH")
    return value


def prepare(*, state_dir: Path, registry: Path, api: GhApi,
            reader: Callable[..., dict[str, str]],
            auth_file: str, worker_conversation: str, proposal_id: str,
            proposal_sha256: str, correction_id: str | None,
            correction_sha256: str | None, project: str, repo: str,
            base_branch: str, title: str, allowed_prefixes: tuple[str, ...]) -> dict:
    _require_codexia_frontier(
        registry=registry, project=project, repo=repo,
        worker_conversation=worker_conversation,
        latest_worker_id=correction_id or proposal_id,
    )
    ids = {proposal_id: proposal_sha256}
    if correction_id is not None:
        if correction_sha256 is None:
            raise GateStop("CORRECTION_SHA_REQUIRED")
        ids[correction_id] = correction_sha256
    texts = reader(auth_file=auth_file, conversation=worker_conversation, identities=ids)
    plan = _make_plan(
        proposal_text=texts[proposal_id], proposal_id=proposal_id,
        proposal_sha256=proposal_sha256,
        correction_text=texts[correction_id] if correction_id else None,
        correction_id=correction_id, correction_sha256=correction_sha256,
        worker_conversation=worker_conversation, project=project, repo=repo,
        base_branch=base_branch, title=title, allowed_prefixes=allowed_prefixes,
    )
    _check_remote_preconditions(api, plan)
    path, receipt, lock = _state_paths(state_dir, plan["plan_sha256"])
    if receipt.exists() or lock.exists():
        raise GateStop("PUBLICATION_ALREADY_ADMITTED_OR_AMBIGUOUS")
    _write_new(path, plan)
    return {"status": "REVIEW_REQUIRED_NO_GITHUB_WRITES", "plan_sha256": plan["plan_sha256"],
            "repo": repo, "base_sha": plan["base_sha"], "branch": plan["branch"],
            "paths": [{"path": f["path"], "sha256": f["sha256"]} for f in plan["files"]],
            "title": title}


def publish(*, state_dir: Path, plan_sha256: str, api: GhApi,
            authorization: str) -> dict:
    plan = _read_plan(state_dir, plan_sha256)
    path, receipt, lock = _state_paths(state_dir, plan_sha256)
    if receipt.exists() or lock.exists():
        raise GateStop("PUBLISH_ALREADY_ADMITTED_DO_NOT_RETRY")
    if authorization != f"PUBLISH {plan_sha256[:12]}":
        raise GateStop("HUMAN_CONFIRMATION_MISMATCH")
    _check_remote_preconditions(api, plan)
    # Lock remains after process death to block accidental duplicate writes.
    _write_new(lock, {"plan_sha256": plan_sha256, "status": "admitted"})
    _write_new(receipt, {"plan_sha256": plan_sha256, "phase": "admitted", "remote_writes": []})
    log: list[dict] = []
    repo, branch = plan["repo"], plan["branch"]
    try:
        created = api.call("POST", _endpoint(repo, "git/refs"),
                           {"ref": "refs/heads/" + branch, "sha": plan["base_sha"]})
        if not isinstance(created, dict) or created.get("ref") != "refs/heads/" + branch:
            raise GateStop("BRANCH_CREATE_RESPONSE_UNVERIFIED")
        log.append({"kind": "branch", "name": branch})
        _update_receipt(receipt, {"plan_sha256": plan_sha256, "phase": "branch_created", "remote_writes": log})
        for f in plan["files"]:
            data = {"message": f"feat: add {f['path']} [Codexia]",
                    "branch": branch,
                    "content": base64.b64encode(f["content"].encode("utf-8")).decode("ascii")}
            outcome = api.call("PUT", _endpoint(repo, "contents/" + quote(f["path"], safe="/")), data)
            try:
                newsha = _valid(outcome["commit"]["sha"], SHA_RE, "commit_sha")
                blob_bytes = f["content"].encode("utf-8")
                blob_header = f"blob {len(blob_bytes)}\0".encode("ascii")
                expected_blob = hashlib.sha1(blob_header + blob_bytes).hexdigest()
                if outcome["content"]["sha"] != expected_blob:
                    raise GateStop("GITHUB_BLOB_CONTENT_MISMATCH")
            except (KeyError, TypeError) as exc:
                raise GateStop("CONTENT_WRITE_RESPONSE_UNVERIFIED") from exc
            log.append({"kind": "file", "path": f["path"],
                        "commit": newsha, "blob": expected_blob})
            _update_receipt(receipt, {"plan_sha256": plan_sha256,
                                      "phase": "file_created", "remote_writes": log})
        pr = api.call("POST", _endpoint(repo, "pulls"),
                      {"title": plan["title"], "body": plan["body"],
                       "head": branch, "base": plan["base_branch"], "draft": True})
        try:
            number = pr["number"]
            if type(number) is not int or number < 1 or pr["draft"] is not True:
                raise GateStop("PR_CREATE_RESPONSE_UNVERIFIED")
            if pr.get("head", {}).get("ref") != branch:
                raise GateStop("PR_HEAD_RESPONSE_UNVERIFIED")
        except (KeyError, TypeError, AttributeError) as exc:
            raise GateStop("PR_CREATE_RESPONSE_UNVERIFIED") from exc
        log.append({"kind": "draft_pr", "number": number})
        final = {"plan_sha256": plan_sha256, "phase": "draft_pr_created",
                 "remote_writes": log, "pr_number": number,
                 "url": f"https://github.com/{repo}/pull/{number}"}
        _update_receipt(receipt, final)
        return {"status": "DRAFT_PR_CREATED", "branch": branch,
                "pr_number": number, "url": final["url"], "plan_sha256": plan_sha256}
    except Exception as exc:
        # A returned error may mean Github performed the write before the reply failed.
        # Do not replay that write, even if no successful response was observed.
        failed = {"plan_sha256": plan_sha256, "phase": "blocked_ambiguous",
                  "remote_writes": log, "reason": type(exc).__name__}
        try:
            _update_receipt(receipt, failed)
        except (OSError, GateStop):
            pass  # The durable admitted receipt + lock still block retries.
        raise GateStop("REMOTE_WRITE_AMBIGUOUS_DO_NOT_RETRY") from exc


def check(*, state_dir: Path, plan_sha256: str, api: GhApi) -> dict:
    plan = _read_plan(state_dir, plan_sha256)
    _, receipt, _ = _state_paths(state_dir, plan_sha256)
    try:
        state = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateStop("NO_PUBLICATION_RECEIPT") from exc
    if state.get("plan_sha256") != plan_sha256:
        raise GateStop("RECEIPT_IDENTITY_MISMATCH")
    if state.get("phase") != "draft_pr_created":
        return {"status": "BLOCKED_WRITE_REQUIRES_HUMAN_RECONCILIATION", "phase": state.get("phase")}
    repo, number = plan["repo"], state["pr_number"]
    pr = api.call("GET", _endpoint(repo, f"pulls/{number}"))
    if pr["head"]["ref"] != plan["branch"] or pr["base"]["ref"] != plan["base_branch"] or not pr["draft"]:
        raise GateStop("PR_REMOTE_IDENTITY_CHANGED")
    head_sha = _valid(pr["head"]["sha"], SHA_RE, "pr_head_sha")
    runs = api.call("GET", _endpoint(repo, "actions/runs?head_sha=" + head_sha + "&per_page=100"))
    matching = [r for r in runs.get("workflow_runs", [])
                if r.get("head_sha") == head_sha and r.get("event") == "pull_request"]
    summary = [{"id": r.get("id"), "status": r.get("status"),
                "conclusion": r.get("conclusion")}
               for r in matching]
    if not summary:
        status = "CI_NOT_OBSERVED"
    elif any(r["conclusion"] in {"failure", "cancelled", "timed_out", "action_required"} for r in summary):
        status = "CI_FAILED"
    elif any(r["status"] != "completed" for r in summary):
        status = "CI_PENDING"
    elif all(r["conclusion"] == "success" for r in summary):
        status = "CI_PASSED"
    else:
        status = "CI_UNKNOWN"
    failed_steps = []
    for run in matching:
        if run.get("conclusion") != "failure":
            continue
        run_id = run.get("id")
        if type(run_id) is not int:
            raise GateStop("UNVERIFIED_FAILED_RUN_ID")
        details = api.call("GET", _endpoint(repo, f"actions/runs/{run_id}/jobs?per_page=100"))
        if not isinstance(details, dict) or not isinstance(details.get("jobs"), list):
            raise GateStop("UNVERIFIED_FAILED_JOBS")
        for job in details["jobs"]:
            for step in job.get("steps", []):
                if step.get("conclusion") == "failure":
                    failed_steps.append({"run_id": run_id,
                                         "job": str(job.get("name", ""))[:100],
                                         "step": str(step.get("name", ""))[:100]})
    return {"status": status, "pr_number": number,
            "url": state["url"], "head_sha": head_sha,
            "workflow_runs": summary, "failed_steps": failed_steps[:40]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--repo", help="Exact repo owner/name; prepare only")
    sub = parser.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--registry", type=Path, required=True)
    prep.add_argument("--project", required=True)
    prep.add_argument("--worker-conversation", required=True)
    prep.add_argument("--proposal-message-id", required=True)
    prep.add_argument("--proposal-sha256", required=True)
    prep.add_argument("--correction-message-id")
    prep.add_argument("--correction-sha256")
    prep.add_argument("--auth-file", required=True)
    prep.add_argument("--base-branch", default="main")
    prep.add_argument("--title", required=True)
    prep.add_argument("--allow-prefix", action="append", required=True)
    pub = sub.add_parser("publish")
    pub.add_argument("--plan-sha256", required=True)
    chk = sub.add_parser("check")
    chk.add_argument("--plan-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        api = GhApi()
        if args.action == "prepare":
            if not args.repo:
                raise GateStop("REPO_REQUIRED")
            result = prepare(state_dir=args.state_dir, registry=args.registry,
                             api=api, reader=_read_verified_worker,
                             auth_file=args.auth_file, worker_conversation=args.worker_conversation,
                             proposal_id=args.proposal_message_id,
                             proposal_sha256=args.proposal_sha256,
                             correction_id=args.correction_message_id,
                             correction_sha256=args.correction_sha256,
                             project=args.project, repo=args.repo,
                             base_branch=args.base_branch, title=args.title,
                             allowed_prefixes=tuple(args.allow_prefix))
        elif args.action == "publish":
            plan = _read_plan(args.state_dir, args.plan_sha256)
            print(_json({"action": "PUBLISH_DRAFT_PR", "repo": plan["repo"],
                         "base_sha": plan["base_sha"], "branch": plan["branch"],
                         "paths": [{"path": f["path"], "sha256": f["sha256"]}
                                   for f in plan["files"]]}), flush=True)
            authorization = input(f"Type PUBLISH {args.plan_sha256[:12]}: ")
            result = publish(state_dir=args.state_dir, plan_sha256=args.plan_sha256,
                             api=api, authorization=authorization)
        else:
            result = check(state_dir=args.state_dir,
                           plan_sha256=args.plan_sha256, api=api)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (GateStop, OSError, ValueError) as exc:
        print(f"GITHUB_GATE_STOPPED: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

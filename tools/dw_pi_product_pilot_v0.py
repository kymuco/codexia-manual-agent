"""Product Pilot 1: one bounded PI worktree edit with an external Codex CLI worker.

This is an EXPERIMENT, not the Gen2 Worker executor. It never reuses a DW6
conversation, retries an ambiguous send, commits, pushes, or merges.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MODEL = "gpt-6.1-terra"
REASONING_EFFORT = "low"
BASE_BRANCH = "feat/genshin-real-talent-cost-preview"
ALLOWED = frozenset({
    "apps/web/components/workspace-editor.tsx",
    "apps/web/components/pilot-decision-preview.tsx",
    "apps/web/components/account-dashboard.tsx",
    "apps/web/lib/types.ts",
    "src/player_intelligence/games/genshin/resource_cost_feasibility.py",
    "tests/test_genshin_resource_cost_feasibility.py",
    "tests/test_genshin_live_account_decision_portfolio_v2.py",
    "tests/test_genshin_decision_cycle_pilot_api.py",
    "tests/test_genshin_player_current_account_view.py",
})
TESTS = (
    "tests/test_genshin_resource_cost_feasibility.py",
    "tests/test_genshin_live_account_decision_portfolio_v2.py",
    "tests/test_genshin_decision_cycle_pilot_api.py",
    "tests/test_genshin_player_current_account_view.py",
)
GOAL = (
    "Player Intelligence: fix unknown versus zero for resource amounts in the Web UI. "
    "Unknown/unobserved inventory must not display as 0, and explicitly recorded "
    "zero must remain 0. Preserve existing API contracts, labels and UI behavior "
    "outside this bug. Inspect existing tests, make the smallest change, add or "
    "adjust regression assertions inside the allowed files, and run focused tests."
)


def run_cmd(argv: list[str], *, cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, check=False)


def git(repo: Path, *args: str) -> str:
    p = run_cmd(["git", "-C", str(repo), *args], cwd=repo)
    if p.returncode:
        raise RuntimeError(f"git {args[0]} failed: {p.stderr[:1200]}")
    return p.stdout.strip()


def save_state(path: Path, state: dict) -> None:
    terminal = {"candidate_ready", "tests_failed", "test_timeout", "no_changes",
                "scope_violation", "diff_check_failed", "git_lineage_violation",
                "worker_failed_no_retry", "unknown_worker_timeout", "host_failed_no_retry"}
    if state.get("phase") in terminal and "finished_unix" not in state:
        state["finished_unix"] = time.time()
        state["elapsed_seconds"] = round(state["finished_unix"] - state["started_unix"], 3)
    target = path / "state.json"
    tmp = path / "state.json.tmp"
    with tmp.open("w", encoding="utf-8", newline="\n") as fp:
        json.dump(state, fp, sort_keys=True, ensure_ascii=False, indent=2)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp, target)


def read_state(path: Path) -> dict:
    return json.loads((path / "state.json").read_text(encoding="utf-8"))


def changed_files(worktree: Path) -> list[dict]:
    # --no-renames ensures one NUL-terminated path per status entry.
    status = run_cmd(["git", "-C", str(worktree), "status", "--porcelain=v1", "--untracked-files=all", "--no-renames", "-z"], cwd=worktree)
    if status.returncode:
        raise RuntimeError("cannot inspect worktree status")
    raw = status.stdout
    entries = []
    for entry in raw.split("\x00"):
        if entry:
            if len(entry) < 4 or entry[2] != " ":
                raise RuntimeError(f"unexpected git status entry: {entry!r}")
            entries.append({"status": entry[:2], "path": entry[3:]})
    return entries


def scope_violations(entries: list[dict]) -> list[str]:
    bad = []
    for entry in entries:
        path, status = entry["path"], entry["status"]
        # For first pilot, only edits to existing, tracked files are allowed.
        if path not in ALLOWED or status[0] != " " or status == "??":
            bad.append(f"{status} {path}")
    return bad


def make_prompt(head: str) -> str:
    return (
        "You are the tool-backed Worker for a bounded Codexia product pilot. "
        "You are NOT continuing any prior ChatGPT/CWA send.\n"
        f"GOAL: {GOAL}\n"
        f"PINNED BASE COMMIT: {head}\n"
        "You are in a disposable Git worktree. Edit ONLY existing files in this allowlist:\n"
        + "\n".join("- " + p for p in sorted(ALLOWED)) + "\n"
        "Do not create new files, commit, change branches, push, fetch, install packages, "
        "read secrets, access the network, or invoke destructive commands. "
        "Do not edit outside the worktree. Use the smallest patch possible. "
        "You may inspect files and run existing local tests; the host will independently "
        "verify the allowed diff and run focused tests afterward. "
        "If the goal cannot be achieved within these constraints, stop and explain. "
        "Finish with a succinct summary of changed files and remaining uncertainty."
    )


def do_run(args, *, confirm=input, worker=subprocess.run) -> dict:
    repo = Path(args.repo).resolve()
    worktree = Path(args.worktree).resolve()
    run_dir = Path(args.run_dir).resolve()
    py = Path(args.python).resolve() if args.python else Path(sys.executable).resolve()
    if not repo.is_dir() or not repo.is_absolute():
        raise ValueError("PI repository must exist as an absolute directory")
    if not py.is_file():
        raise ValueError("test Python executable does not exist")
    if worktree.exists() or run_dir.exists():
        raise ValueError("worktree or run-dir already exists; inspect existing attempt, never overwrite")
    if worktree == repo or repo in worktree.parents or repo in run_dir.parents:
        raise ValueError("pilot paths must not modify the original PI repository")
    if run_dir == worktree or run_dir in worktree.parents or worktree in run_dir.parents:
        raise ValueError("run-dir and worktree must not overlap")
    if not shutil.which("git") or not shutil.which("codex"):
        raise RuntimeError("Git and Codex CLI must both be installed on PATH")
    codex_executable = shutil.which("codex")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("repo must point at the top of the PI checkout")
    if git(repo, "branch", "--show-current") != BASE_BRANCH:
        raise ValueError("wrong base branch: expected " + BASE_BRANCH)
    if git(repo, "status", "--porcelain"):
        raise ValueError("base PI checkout is dirty; inspect before attempting this pilot")
    head = git(repo, "rev-parse", "HEAD")
    if git(repo, "branch", "--list", args.branch):
        raise ValueError("pilot branch already exists")
    if not args.branch.startswith("feat/codexia-pilot-"):
        raise ValueError("pilot branch must start with feat/codexia-pilot-")
    prompt = make_prompt(head)
    digest = hashlib.sha256(json.dumps({"repo": str(repo), "worktree": str(worktree),
        "branch": args.branch, "head": head, "goal": GOAL,
        "model": MODEL, "reasoning_effort": REASONING_EFFORT}, sort_keys=True).encode()).hexdigest()
    print(json.dumps({"goal": GOAL, "repo": str(repo), "base_commit": head,
        "branch": args.branch, "worktree": str(worktree), "run_dir": str(run_dir),
        "allowed_files": sorted(ALLOWED), "grant_sha256": digest,
        "model": MODEL, "reasoning_effort": REASONING_EFFORT,
        "network_or_model_calls_so_far": 0}, ensure_ascii=False, indent=2))
    if confirm(f"Type RUN PI-PILOT {digest[:12]}: ").strip() != f"RUN PI-PILOT {digest[:12]}":
        return {"status": "CANCELLED_NO_EFFECT"}
    run_dir.mkdir(parents=True, exist_ok=False)
    state = {"version": 1, "phase": "preparing", "scope_sha256": digest,
             "repo": str(repo), "worktree": str(worktree), "run_dir": str(run_dir),
             "branch": args.branch, "base_commit": head, "started_unix": time.time(),
             "human_authorizations": 1,
             "model": MODEL, "reasoning_effort": REASONING_EFFORT}
    save_state(run_dir, state)
    try:
        git(repo, "worktree", "add", "-b", args.branch, str(worktree), head)
        if git(worktree, "rev-parse", "HEAD") != head or git(worktree, "branch", "--show-current") != args.branch:
            raise RuntimeError("worktree identity mismatch")
        if changed_files(worktree):
            raise RuntimeError("new worktree is unexpectedly dirty")
        # Durable no-replay fence BEFORE any external model process starts.
        state["phase"] = "send_admitted"
        save_state(run_dir, state)
        argv = [codex_executable, "exec", "--cd", str(worktree),
                "--sandbox", "workspace-write", "-c", "approval_policy=never",
                "--model", MODEL, "-c", f"model_reasoning_effort={REASONING_EFFORT}",
                "--ignore-user-config", "--ephemeral", "--json", "-"]
        # codex exec PROMPT='-' consumes stdin. Avoid passing multiline prompt
        # through the Windows CLI/shim command-line quoting boundary.
        with (run_dir / "worker.jsonl").open("w", encoding="utf-8") as out, \
             (run_dir / "worker.stderr.txt").open("w", encoding="utf-8") as err:
            try:
                outcome = worker(argv, cwd=str(worktree), stdout=out, stderr=err,
                                 input=prompt, text=True, encoding="utf-8",
                                 timeout=args.agent_timeout, check=False)
                state["worker_exit_code"] = outcome.returncode
            except subprocess.TimeoutExpired:
                state["phase"] = "unknown_worker_timeout"
                save_state(run_dir, state)
                return state
        if state["worker_exit_code"] != 0:
            state["phase"] = "worker_failed_no_retry"
            save_state(run_dir, state)
            return state
        if git(worktree, "rev-parse", "HEAD") != head or git(worktree, "branch", "--show-current") != args.branch:
            state["phase"] = "git_lineage_violation"
            save_state(run_dir, state)
            return state
        entries = changed_files(worktree)
        state["changed_files"] = entries
        state["scope_violations"] = scope_violations(entries)
        if state["scope_violations"] or not entries:
            state["phase"] = "scope_violation" if state["scope_violations"] else "no_changes"
            save_state(run_dir, state)
            return state
        diff = run_cmd(["git", "-C", str(worktree), "diff", "HEAD", "--no-ext-diff", "--"], cwd=worktree)
        if diff.returncode or len(diff.stdout.encode("utf-8")) > 500_000:
            raise RuntimeError("diff failed or exceeded 500 KB review bound")
        (run_dir / "review.diff").write_text(diff.stdout, encoding="utf-8")
        p = run_cmd(["git", "-C", str(worktree), "diff", "--check"], cwd=worktree)
        if p.returncode:
            state["phase"] = "diff_check_failed"
            save_state(run_dir, state)
            return state
        with (run_dir / "tests.txt").open("w", encoding="utf-8") as out:
            try:
                test_env = os.environ.copy()
                test_env["PYTHONPATH"] = str(worktree / "src") + os.pathsep + test_env.get("PYTHONPATH", "")
                result = subprocess.run([str(py), "-m", "pytest", "-q", *TESTS],
                                        cwd=str(worktree), env=test_env, stdout=out,
                                        stderr=subprocess.STDOUT, timeout=args.test_timeout, check=False)
                state["test_exit_code"] = result.returncode
                state["phase"] = "candidate_ready" if result.returncode == 0 else "tests_failed"
            except subprocess.TimeoutExpired:
                state["phase"] = "test_timeout"
        save_state(run_dir, state)
        return state
    except Exception as exc:
        state["phase"] = "host_failed_no_retry"
        state["error"] = f"{type(exc).__name__}: {exc}"
        save_state(run_dir, state)
        return state


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="one fresh, human-approved, sandboxed worker run")
    r.add_argument("--repo", required=True)
    r.add_argument("--worktree", required=True)
    r.add_argument("--run-dir", required=True)
    r.add_argument("--branch", required=True)
    r.add_argument("--python", help="PI Python interpreter with pytest/dependencies")
    r.add_argument("--agent-timeout", type=int, default=600)
    r.add_argument("--test-timeout", type=int, default=240)
    s = sub.add_parser("status", help="offline: inspect one attempt, never send or execute")
    s.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = read_state(Path(args.run_dir).resolve())
        else:
            if not 30 <= args.agent_timeout <= 1200 or not 30 <= args.test_timeout <= 600:
                raise ValueError("invalid finite time budgets")
            result = do_run(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("phase") == "candidate_ready" or result.get("status") == "CANCELLED_NO_EFFECT" or args.command == "status" else 2
    except (EOFError, KeyboardInterrupt):
        print("PILOT INTERRUPTED: inspect durable state; never rerun same attempt", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"PILOT STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

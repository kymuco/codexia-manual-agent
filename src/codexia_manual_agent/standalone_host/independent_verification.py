"""Differential test evidence; not independent semantic approval or publication.

The host selects exact bytes for each projection. The model selects the
verification target and runner, not the observed exits. Original target
bytes are immutable within the regression pair; candidate target bytes
are immutable within the witness pair. Other test helpers/configuration
may differ, so the report never claims comprehensive test independence.
"""
import base64

from codexia_manual_agent.standalone_host import (
    autonomous_cognition as ac, autonomous_execution as ae,
    chat_provisioning as cp, git_preparation as p, program_authority as j,
)

SCHEMA="codexia.semantic-discovery.v10"
INSTRUCTION=ae.INSTRUCTION+(
    "\nYou also have {decision:'verify',runner:'unittest' or 'pytest',target:string}. "
    "Use this when useful to compare original selected test bytes on baseline and "
    "candidate source, and changed/new selected test bytes on both versions. "
    "Choose an existing test directory or a test file, not the whole project '.'. "
    "The host returns exact snapshot and candidate digests, process exit transitions "
    "and bounded output. The original test target is restored in the regression "
    "projection. If the test target did not change there is no separate witness pair. "
    "Inspect the observed output and revise if needed. These comparisons do not prove "
    "test collection, independent semantic review, or correctness of the whole project. "
    "Test helpers outside the selected target can differ; omissions are reported. "
    "You can request verify at any point, not a mandated sequence."
)


def turn_context(material):
    data=dict(material,binding=j.digest(material))
    return INSTRUCTION+"\nRead project-context.json. Binding: "+data["binding"],[
        (j.canonical(data).encode("utf-8"),"project-context.json")]


def _within(path,target):
    return path==target or path.startswith(target+"/")


def _target_rows(snapshot,target):
    return [row for row in snapshot["files"] if _within(row["path"],target)]


def _target_digest(snapshot,target):
    return j.digest([dict(path=x["path"],sha256=x["sha256"]) for x in _target_rows(snapshot,target)])


def _projection(outside,inside,target,variant):
    files=sorted([x for x in outside["files"] if not _within(x["path"],target)]
                 +_target_rows(inside,target),key=lambda x:x["path"])
    omitted=sorted([x for x in outside["omitted"] if not _within(x["path"],target)]
                   +[x for x in inside["omitted"] if _within(x["path"],target)],
                   key=lambda x:x["path"])
    j.require(sum(len(base64.b64decode(x["content"],validate=True)) for x in files)
              <=ae.MAX_SNAPSHOT_BYTES,"WORKSPACE_TEST_SNAPSHOT_LIMIT")
    j.require(len({x["path"].casefold() for x in files})==len(files),"WORKSPACE_TEST_PATH_COLLISION")
    body={k:v for k,v in outside.items() if k not in ("files","omitted","variant","snapshot_sha256")}
    body.update(variant=variant,files=files,omitted=omitted)
    return dict(body,snapshot_sha256=j.digest(body))


def projections(view,target):
    ae.target_path(target)
    j.require(target!=".","VERIFY_TARGET_MUST_BE_TEST_SUBTREE")
    baseline=ae.bundle(view,"baseline")
    candidate=ae.bundle(view,"candidate")
    for snapshot in (baseline,candidate):
        j.require(bool(_target_rows(snapshot,target)),"VERIFY_TARGET_MISSING")
        j.require(not any(_within(x["path"],target) for x in snapshot["omitted"]),
                  "VERIFY_TARGET_INCOMPLETE")
    regression=_projection(candidate,baseline,target,"regression")
    witness=_projection(baseline,candidate,target,"witness_baseline")
    j.require(_target_digest(baseline,target)==_target_digest(regression,target)
              and _target_digest(witness,target)==_target_digest(candidate,target),
              "VERIFY_TEST_BYTES_CHANGED")
    return dict(baseline=baseline,regression=regression,witness_baseline=witness,candidate=candidate)


def _target_kind(snapshot,target,runner):
    paths=[x["path"] for x in _target_rows(snapshot,target)]
    return any(x.startswith(target+"/") for x in paths) or (runner=="pytest" and target in paths)


def _compact(row):
    text=row["output"]
    # Bound the returned observation independently of durable process output.
    # The complete bounded runner result remains in its own sealed receipt.
    return {**{k:row[k] for k in ("status","returncode","snapshot_sha256","omitted_count",
                                 "omitted_sha256","variant")},
            "output":text[:1200],"output_sha256":j.sha(text),
            "truncated":row["truncated"] or len(text)>1200}


def _pair(before,after,test_digest):
    if all(row["status"]=="completed" for row in (before,after)):
        transition=f"exit_{before['returncode']}_to_{after['returncode']}"
    else:transition="inconclusive"
    return dict(before=_compact(before),after=_compact(after),
                selected_test_bytes_sha256=test_digest,transition=transition)


def perform(path,image,action,view,*,run=None):
    if (set(action)-{"binding"}!={"decision","runner","target"}
            or action.get("decision")!="verify" or action.get("runner") not in ("pytest","unittest")):
        return ac.error("VERIFY_ARGUMENTS")
    try:
        target=ae.target_path(action["target"])
        snapshots=projections(view,target)
        j.require(all(_target_kind(s,target,action["runner"]) for s in snapshots.values()),
                  "VERIFY_TARGET_KIND")
    except j.Blocked as exc:return ac.error(str(exc))
    candidate=view.candidate()
    original_digest=_target_digest(snapshots["baseline"],target)
    changed_digest=_target_digest(snapshots["candidate"],target)
    variants=["baseline","regression"]
    if changed_digest!=original_digest:variants+=["witness_baseline","candidate"]
    results={}
    for variant in variants:
        # Each projection has its own claim; interruption does not repeat earlier
        # successful projections or dispatch a later one after an unknown effect.
        directory=cp._folder(path/("verify-"+variant))
        results[variant]=ae.perform_snapshot(directory,image,dict(action,variant=variant),
                                             candidate,snapshots[variant],run=run)
    witness=None
    if changed_digest!=original_digest:
        witness=_pair(results["witness_baseline"],results["candidate"],changed_digest)
    return dict(status="ok",candidate_sha256=candidate["candidate_sha256"],
                target=target,runner=action["runner"],
                regression=_pair(results["baseline"],results["regression"],original_digest),
                witness=witness,scope="selected_target_bytes_only",
                behavior_verified=False,independent_review=False,publication_authorized=False)


def latest(candidate,reports):
    matching=[report for report in reports if report.get("candidate_sha256")==candidate["candidate_sha256"]]
    return matching[-1] if matching else None

"""DW8.6.4C.1 local report materialization; no network or new Work events."""
import argparse, os
from pathlib import Path
from tools import dw86_synthesis_live_v1 as b, dw85_standalone_driver_v1 as rt
from tools import dw86_research_synthesis_v1 as s, dw86_research_report_v1 as report
from tools.dw86_research_evidence_v1 import require, digest, sha, canonical, strict_json
from codexia_manual_agent.role_core import project_role_runs, RoleRunState


def materialize(root, expected_file_sha, expected_result_sha):
    root=Path(root).resolve(strict=True)
    with rt.owner(root):
        sess,store,provider=b.load(root)
        b.check_approval(root,sess)
        require(rt.read_json(root/'revoked.json')==dict(session_digest=sess['session_digest']),'SYNTHESIS_NOT_REVOKED')
        wid=sess['work_id']; ev=store.events(wid); snap=store.snapshot(wid)
        roles=project_role_runs(ev)
        require(len(roles)==2 and all(x.state is RoleRunState.COMPLETED for x in roles),'SYNTHESIS_NOT_COMPLETE')
        proofs=[b.receipt(sess,store,provider,x,ev) for x in roles]
        result=s.reviewed_result(store,wid,provider)
        body=dict(schema='codexia.dw864b2.reviewed.v1',session_digest=sess['session_digest'],receipts=proofs,result=result)
        reviewed={**body,'result_sha256':digest(body)}
        file=root/'reviewed.json'
        require(file.is_file() and not file.is_symlink(),'REVIEWED_FILE_MISSING')
        with file.open('rb') as f: raw=f.read(262145)
        require(sha(raw)==expected_file_sha and reviewed['result_sha256']==expected_result_sha,'PINNED_REVIEW_CHANGED')
        require(strict_json(raw,262144)==reviewed,'REVIEW_NOT_CANONICAL')
        data=report.render(provider.scope,reviewed)
        require(store.events(wid)==ev and store.snapshot(wid)==snap,'SYNTHESIS_FRONTIER_CHANGED')
        v=provider.scope.value
        manifest=dict(schema='codexia.dw864c1.report-materialization.v1',source_work_id=v['source']['work_id'],source_revision=v['source']['revision'],synthesis_work_id=wid,synthesis_revision=snap.revision,evidence_sha256=v['evidence_sha256'],reviewed_file_sha256=sha(raw),reviewed_result_sha256=reviewed['result_sha256'],report_sha256=sha(data),report_bytes=len(data),repository_path='docs/reports/tdnr02a_exploratory_review.md',research_head=v['protocol']['source_sha'],publication_authorized=False,completion_authorized=False,scientific_validity_verified=False)
        return data,{**manifest,'manifest_sha256':digest(manifest)}


def export(root,output,expected_file_sha,expected_result_sha):
    root=Path(root).resolve(strict=True); output=Path(output).absolute()
    # Resolve session source before any output; never write into historical roots.
    session=rt.read_json(root/'session.json'); source=Path(session['source']).resolve(strict=True)
    dest=output.resolve()
    require(not output.exists() and not output.is_symlink() and not dest.is_relative_to(root) and not dest.is_relative_to(source) and dest.parent.is_dir(),'OUTPUT_MUST_BE_NEW_OUTSIDE_WORKS')
    data,manifest=materialize(root,expected_file_sha,expected_result_sha)
    dest.mkdir(exist_ok=False)
    with (dest/'tdnr02a_exploratory_review.md').open('xb') as f: f.write(data);f.flush();os.fsync(f.fileno())
    require((dest/'tdnr02a_exploratory_review.md').read_bytes()==data,'REPORT_READBACK')
    rt.write_new(dest/'manifest.json',manifest)
    return manifest


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--reviewed-file-sha256',required=True);ap.add_argument('--reviewed-result-sha256',required=True);a=ap.parse_args()
    m=export(a.root,a.output,a.reviewed_file_sha256,a.reviewed_result_sha256);print(canonical(m));print('DW864C1_REPORT_PREPARED; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; WORK_COMPLETION=NO')

if __name__=='__main__':main()

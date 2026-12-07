"""TDNR-02A synthesis adapter. Live source is re-audited, never just self-hashed."""
from pathlib import Path
from tools import dw86_tdnr02a_audit_v1 as audit, dw86_tdnr02a_evidence_v1 as t
from tools.dw86_research_evidence_v1 import require,sha,digest,canonical,strict_json
from tools.dw86_research_synthesis_v1 import SynthesisScope


def materialize(validated):
    """Trusted caller boundary: only from the validator, not Worker or external JSON."""
    require(validated['schema']=='codexia.dw864a.validated-source.v1' and validated['source_mutated'] is False and validated['completion_authorized'] is False and validated['source']['grant_revoked'] is True,'SOURCE_NOT_VALIDATED')
    require(validated['evidence_sha256']==digest({k:v for k,v in validated.items() if k!='evidence_sha256'}),'SOURCE_EVIDENCE_DIGEST')
    v=validated['validation']
    require(v['validation_sha256']==digest({k:x for k,x in v.items() if k!='validation_sha256'}) and v['validator_id']==t.VALIDATOR and v['structural_validation_passed'] is True and v['numerical_consistency_passed'] is True and v['scientific_validity_verified'] is False and v['exploratory_only'] is True and v['holdout_used_declared'] is False,'VALIDATION_IDENTITY')
    catalog={}; required=[]
    for r in v['summaries']:
        m,c,w,j,ref=(r[k] for k in ('mode','condition','window','metric','reference'))
        key='/'.join((m,c,w,j,ref)); require(key not in catalog,'DUPLICATE_COMPARISON')
        delta=r['mean_paired_delta']; direction='lower' if delta < -t.SCORE_ATOL else 'higher' if delta > t.SCORE_ATOL else 'equal'
        catalog[key]={**r,'mean_direction':direction}
        if (ref=='baseline' and w=='all_windows') or (ref=='ridge' and c=='target-0.8' and w in t.WINDOWS) or (ref=='baseline' and c in ('clean','input-0.8') and w=='early_post'):
            required.append(key)
    expected={'/'.join((m,c,w,j,ref)) for m in t.MODES for c in t.CONDITIONS for w in (*t.WINDOWS,'all_windows') for j in t.METRICS for ref in ('baseline','ridge','persistence')}
    require(set(catalog)==expected and len(required)==32,'TDNR_COMPARISON_COVERAGE')
    target=[catalog[f'{m}/target-0.8/all_windows/{j}/baseline']['mean_direction'] for m in t.MODES for j in t.METRICS]
    costs=[catalog[f'{m}/{c}/all_windows/{j}/baseline']['mean_direction'] for m in t.MODES for c in ('clean','input-0.8') for j in t.METRICS]
    assessment='tradeoff' if all(x=='lower' for x in target) and all(x=='higher' for x in costs) else 'mixed'
    protocol=dict(seeds=list(t.SEEDS),conditions=t.CONDITIONS,windows=list(t.WINDOWS),alphas=dict(baseline=.001,**t.MODES),reports=v['reports'],source_sha=v['source_sha'],frozen_scientific_sha=v['frozen_scientific_sha'],config_sha256=v['config_sha256'],exploratory_only=True,holdout_used_declared=False,scientific_validity_verified=False,tolerance=v['tolerance'])
    return SynthesisScope(canonical(dict(source=validated['source'],evidence_sha256=validated['evidence_sha256'],validator_id=v['validator_id'],comparisons=catalog,required_ids=sorted(required),expected_assessment=assessment,limitations=v['limitations'],aggregation=v['aggregation'],protocol=protocol)))


def load_source(root,evidence_path,expected_file_sha256,expected_evidence_sha256):
    """Local read-only preflight. A fresh source audit must equal the approved file."""
    raw=audit.read_bounded(Path(evidence_path),262144)
    require(sha(raw)==expected_file_sha256,'EVIDENCE_FILE_CHANGED')
    saved=strict_json(raw,262144)
    require(saved.get('evidence_sha256')==expected_evidence_sha256,'EVIDENCE_IDENTITY_CHANGED')
    fresh=audit.audit_session(root)
    require(canonical(fresh)==canonical(saved),'SOURCE_EVIDENCE_CHANGED')
    return materialize(fresh)


def main():
    import argparse
    from tools.dw86_research_synthesis_v1 import SynthesisProvider
    parser=argparse.ArgumentParser(); parser.add_argument('--root',type=Path,required=True); parser.add_argument('--evidence',type=Path,required=True); parser.add_argument('--file-sha256',required=True); parser.add_argument('--evidence-sha256',required=True); args=parser.parse_args()
    scope=load_source(args.root,args.evidence,args.file_sha256,args.evidence_sha256); provider=SynthesisProvider(scope); v=scope.value
    print('SOURCE_EVIDENCE_SHA256='+v['evidence_sha256'])
    print('SYNTHESIS_PACK_DIGEST='+provider.pack.binding_digest)
    print('CONTEXT_MATERIAL_SHA256='+sha(scope.material_json.encode('utf-8')))
    print('COMPARISONS='+str(len(v['comparisons']))+'; REQUIRED='+str(len(v['required_ids']))+'; ASSESSMENT='+v['expected_assessment'])
    print('DW864B1_SOURCE_PREFLIGHT_PASS; NEW_WORKS=0; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; WORK_COMPLETION=NO')

if __name__=='__main__': main()

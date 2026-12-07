"""Deterministic draft report rendering from a revalidated synthesis result.
Pure rendering; neither publication nor completion authority is created.
"""
from tools.dw86_research_evidence_v1 import require, digest, sha, canonical


def literal(value):
    # Model prose is quoted as data, never interpreted as Markdown or HTML.
    text=str(value)
    import re
    fence='`'*max(3,1+max((len(x) for x in re.findall(r'`+',text)),default=0))
    return fence+'text\n'+text+'\n'+fence


def number(x):
    return 'n/a' if x is None else format(x,'.10g')


def render(scope,reviewed):
    """Trusted caller must reconstruct reviewed from native events and receipts."""
    v=scope.value; r=reviewed['result']; p=r['proposal']; review=r['review']; protocol=v['protocol']
    require(reviewed['result_sha256']==digest({k:x for k,x in reviewed.items() if k!='result_sha256'}),'REVIEWED_DIGEST')
    require(r['synthesis_sha256']==digest({k:x for k,x in r.items() if k!='synthesis_sha256'}),'SYNTHESIS_DIGEST')
    require(r['review_approved'] is True and review['decision']=='approve' and r['publication_authorized'] is False and r['completion_authorized'] is False and r['scientific_validity_verified'] is False,'APPROVED_DRAFT_REQUIRED')
    require(r['evidence_sha256']==p['evidence_sha256']==review['evidence_sha256']==v['evidence_sha256'] and review['worker_sha256']==r['worker_sha256'],'EVIDENCE_BINDING')
    ids=[f['comparison_id'] for f in p['findings']]
    require(len(ids)==len(set(ids)) and set(v['required_ids']).issubset(ids) and p['assessment']==v['expected_assessment'],'FINDING_COVERAGE')
    require(all(f['comparison_id'] in v['comparisons'] and f['mean_direction']==v['comparisons'][f['comparison_id']]['mean_direction'] for f in p['findings']),'FINDING_DIRECTION')
    require(r['findings']==[dict(comparison_id=k,**v['comparisons'][k]) for k in ids],'FINDING_VALUES_CHANGED')
    lines=['# TDNR-02A — exploratory readout regularization review','',
      '**Status: reviewed research draft; not scientific sign-off.**','',
      '## Protocol and evidence','',
      'Paired evaluation of fixed readout ridge regularization on fresh exploratory seeds. No independent training replay or statistical inference is claimed. The protocol fields are report declarations, not proof of causal execution.','',
      '- Seeds: '+', '.join(map(str,protocol['seeds'])),
      '- Alphas: '+', '.join(f'{k}={val}' for k,val in sorted(protocol['alphas'].items())),
      '- Conditions (input noise, target noise): '+', '.join(f'{k}={tuple(val)}' for k,val in sorted(protocol['conditions'].items())),
      '- Windows: '+', '.join(protocol['windows']),
      '- Exploratory only; prior holdout use declared false.',
      '- Aggregation: '+v['aggregation'],
      '- Post-execution audit tolerance: `'+canonical(protocol['tolerance'])+'`.','',
      '## Results','', 'Assessment: **'+v['expected_assessment']+'**. Lower error is better. Percentage change is relative to the reference mean. Counts are paired observations, not independent replications.','',
      '| Mode | Condition | Window | Metric | Reference | Candidate mean | Reference mean | Change (%) | Lower / higher / tied | n |',
      '|---|---|---|---|---|---:|---:|---:|---:|---:|']
    for k in sorted(ids):
        f=v['comparisons'][k]
        lines.append('| '+' | '.join([f['mode'],f['condition'],f['window'],f['metric'],f['reference'],number(f['candidate_mean']),number(f['reference_mean']),number(f['relative_mean_change_pct']),f"{f['lower']} / {f['higher']} / {f['tied']}",str(f['n'])])+' |')
    lines+=['','## Worker interpretation','',literal(p['interpretation']),'','## Limitations','',literal(p['limitations']),'','Validator limitations:']
    lines+=['- '+x for x in v['limitations']]
    lines+=['','## Proposed next hypothesis (not authorized for execution)','',literal(p['next_hypothesis']),'','## Controller review','',literal(review['rationale']),'','## Provenance','',
        '- Source Work: `'+v['source']['work_id']+'`, revision '+str(v['source']['revision']),
        '- Synthesis Work: `'+r['work_id']+'`, revision '+str(r['revision']),
        '- Evidence SHA-256: `'+v['evidence_sha256']+'`',
        '- Frozen scientific source: `'+protocol['frozen_scientific_sha']+'`',
        '- Evaluated source: `'+protocol['source_sha']+'`',
        '- Config SHA-256: `'+protocol['config_sha256']+'`',
        '- Synthesis Pack: `'+r['pack_digest']+'`',
        '- Reviewed result SHA-256: `'+reviewed['result_sha256']+'`',
        '- Worker response SHA-256: `'+r['worker_sha256']+'`',
        '- Controller response SHA-256: `'+r['controller_sha256']+'`','']
    for x in protocol['reports']:
        lines.append(f"- {x['mode']}: run {x['run_id']}, attempt {x['run_attempt']}, report SHA-256 `{x['report_sha256']}`")
    lines+=['','Controller approval is a semantic review, not independent scientific verification, publication permission, or WorkCompletion.','']
    return '\n'.join(lines).encode('utf-8')

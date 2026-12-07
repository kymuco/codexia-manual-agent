"""TDNR-02A deterministic report validation; no training, tools, or authority."""
from dataclasses import dataclass
from math import fsum, isfinite
from tools.dw86_research_evidence_v1 import ReportInput, require, sha, digest, hexstr, strict_json

SCHEMA = 'tdnr-02a.exploratory.v1'
VALIDATOR = 'codexia:tdnr02a-evidence@1.0.0'
FROZEN = 'fc4823b96e3c8c065952485a5765a01a67ce3001'
FRONTIER = 'bb45fd76fac81fdcacc8f1bbf33301de9a97eed4'
CONFIG_PATH = 'docs/experiments/tdnr02a_config.md'
MODES = {'alpha-a': .01, 'alpha-b': .1}
SEEDS = (200, 201, 202)
CONDITIONS = {'clean': [0., 0.], 'input-0.8': [.8, 0.], 'target-0.8': [0., .8]}
WINDOWS = ('pre', 'early_post', 'late_post')
METRICS = ('mae', 'rmse')
LAYOUT = 'Each array: [pre MAE, pre RMSE, early_post MAE, early_post RMSE, late_post MAE, late_post RMSE].'
MODELS = ('baseline', 'candidate', 'ridge', 'persistence')
# Post-execution audit tolerances, NOT part of the preregistered experiment.
REPEAT_ATOL = 1e-10
SCORE_ATOL = 1e-12
FIELDS = {'schema','source_sha','frozen_scientific_sha','research_frontier','config_sha256','run_id','run_attempt','mode','baseline_alpha','candidate_alpha','seeds','conditions','windows','metric_order','layout','rows','python','numpy','exploratory_only','holdout_used'}


def config(raw):
    v = strict_json(raw, 4096)
    require(set(v) == {'schema','baseline_alpha','candidate_alphas','hypothesis'} and v['schema'] == SCHEMA, 'CONFIG_SCHEMA')
    require(type(v['baseline_alpha']) is float and v['baseline_alpha'] == .001, 'CONFIG_BASELINE')
    require(type(v['candidate_alphas']) is dict and set(v['candidate_alphas']) == set(MODES) and all(type(v['candidate_alphas'][k]) is float and v['candidate_alphas'][k] == val for k,val in MODES.items()), 'CONFIG_CANDIDATES')
    require(type(v['hypothesis']) is str and 20 <= len(v['hypothesis'].strip()) <= 800, 'CONFIG_HYPOTHESIS')
    return v


@dataclass(frozen=True)
class TDNRScope:
    source_sha: str
    config_raw: bytes
    def __post_init__(self):
        require(hexstr(self.source_sha, 40), 'SOURCE_SHA_INVALID')
        config(self.config_raw)


def score_array(v):
    require(type(v) is list and len(v) == 6, 'SCORE_SHAPE')
    # Finite, nonnegative and safely aggregable float range. Reject bool and huge ints.
    require(all(type(x) in (int,float) and 0 <= x <= 1e100 and isfinite(x) for x in v), 'SCORE_VALUE')
    require(all(v[i] <= v[i+1] + SCORE_ATOL for i in (0,2,4)), 'MAE_EXCEEDS_RMSE')
    return tuple(float(x) for x in v)


def decode(scope, report):
    v = strict_json(report.raw, 8192)
    require(set(v) == FIELDS and v['schema'] == SCHEMA, 'REPORT_SCHEMA')
    require(v['source_sha'] == scope.source_sha and v['frozen_scientific_sha'] == FROZEN and v['research_frontier'] == FRONTIER and v['config_sha256'] == sha(scope.config_raw), 'REPORT_PROVENANCE')
    require(v['mode'] == report.mode and report.mode in MODES and type(v['run_id']) is int and v['run_id'] == report.run_id and type(v['run_attempt']) is int and v['run_attempt'] == report.run_attempt == 1, 'REPORT_EXECUTION_IDENTITY')
    require(type(v['baseline_alpha']) is float and v['baseline_alpha'] == .001 and type(v['candidate_alpha']) is float and v['candidate_alpha'] == MODES[report.mode], 'REPORT_ALPHA')
    require(type(v['seeds']) is list and all(type(x) is int for x in v['seeds']) and v['seeds'] == list(SEEDS), 'REPORT_SEEDS')
    require(type(v['conditions']) is dict and set(v['conditions']) == set(CONDITIONS) and all(type(v['conditions'][k]) is list and len(v['conditions'][k]) == 2 and all(type(x) is float for x in v['conditions'][k]) and v['conditions'][k] == val for k,val in CONDITIONS.items()), 'REPORT_CONDITIONS')
    require(v['windows'] == list(WINDOWS) and v['metric_order'] == list(METRICS) and v['layout'] == LAYOUT, 'REPORT_LAYOUT')
    require(v['python'] == '3.11.9' and v['numpy'] == '1.26.4' and v['exploratory_only'] is True and v['holdout_used'] is False, 'REPORT_PROTOCOL')
    rows = v['rows']; require(type(rows) is list and len(rows) == 9, 'REPORT_ROW_COUNT')
    out = {}
    for r in rows:
        require(type(r) is dict and set(r) == {'condition','seed',*MODELS}, 'ROW_SCHEMA')
        require(type(r['condition']) is str and r['condition'] in CONDITIONS and type(r['seed']) is int and r['seed'] in SEEDS, 'ROW_IDENTITY')
        k = (r['condition'], r['seed']); require(k not in out, 'DUPLICATE_ROW')
        out[k] = {m: score_array(r[m]) for m in MODELS}
    require(set(out) == {(c,s) for c in CONDITIONS for s in SEEDS}, 'REPORT_COVERAGE')
    return out


def compare(rows, keys, indexes, reference):
    a = [rows[k]['candidate'][i] for k in keys for i in indexes]
    b = [rows[k][reference][i] for k in keys for i in indexes]
    n = len(a); am, bm = fsum(a)/n, fsum(b)/n
    delta = fsum(x-y for x,y in zip(a,b))/n
    wins = sum(x < y-SCORE_ATOL for x,y in zip(a,b))
    losses = sum(x > y+SCORE_ATOL for x,y in zip(a,b))
    return dict(n=n,candidate_mean=am,reference_mean=bm,mean_paired_delta=delta,
                relative_mean_change_pct=None if bm == 0 else (am/bm-1)*100,
                lower=wins,higher=losses,tied=n-wins-losses)


class TDNR02AValidator:
    validator_id = VALIDATOR
    def __init__(self, scope):
        require(type(scope) is TDNRScope, 'TDNR_SCOPE_REQUIRED'); self.scope = scope

    def validate(self, reports: tuple[ReportInput, ...]):
        require(type(reports) is tuple and len(reports) == 2 and all(type(x) is ReportInput for x in reports), 'TWO_REPORTS_REQUIRED')
        require({x.mode for x in reports} == set(MODES) and len({x.run_id for x in reports}) == 2, 'DISTINCT_RUNS_REQUIRED')
        by_mode = {r.mode: r for r in reports}
        rows = {m: decode(self.scope, by_mode[m]) for m in MODES}
        a,b = rows['alpha-a'],rows['alpha-b']
        repeated = {m: max(abs(a[k][m][i]-b[k][m][i]) for k in a for i in range(6)) for m in ('baseline','ridge','persistence')}
        require(all(x <= REPEAT_ATOL for x in repeated.values()), 'REPEATED_REFERENCE_DRIFT')
        summaries = []
        for mode in MODES:
            for condition in CONDITIONS:
                keys = [(condition,s) for s in SEEDS]
                for window_index,window in enumerate((*WINDOWS,'all_windows')):
                    for j,metric in enumerate(METRICS):
                        indexes = [2*window_index+j] if window_index < 3 else [j,j+2,j+4]
                        for reference in ('baseline','ridge','persistence'):
                            summaries.append(dict(mode=mode,condition=condition,window=window,metric=metric,reference=reference,**compare(rows[mode],keys,indexes,reference)))
        value = dict(schema='codexia.research-evidence-validation.v1',validator_id=self.validator_id,
                     report_schema=SCHEMA,source_sha=self.scope.source_sha,config_sha256=sha(self.scope.config_raw),
                     frozen_scientific_sha=FROZEN,research_frontier=FRONTIER,
                     reports=[dict(mode=m,run_id=by_mode[m].run_id,run_attempt=by_mode[m].run_attempt,report_sha256=by_mode[m].report_sha256) for m in MODES],
                     structural_validation_passed=True,numerical_consistency_passed=True,scientific_validity_verified=False,
                     completion_authorized=False,exploratory_only=True,holdout_used_declared=False,
                     repeated_reference_max_abs_delta=repeated,repeated_reference_values_checked=162,
                     tolerance=dict(repeat_abs=REPEAT_ATOL,score_abs=SCORE_ATOL,post_execution_audit=True),
                     aggregation='equal-weight mean of per-seed, per-window MAE or RMSE; not pooled RMSE; relative change of means; paired count uses absolute tolerance',
                     limitations=['three exploratory seeds; windows not independent replications','no statistical inference or causal generalization','no independent training replay; reported protocol fields are declarations','no oracle or domain sign-off'],
                     summaries=summaries)
        # Ratios can overflow if the reference is extremely tiny; fail closed rather than emit infinity.
        require(all(x['relative_mean_change_pct'] is None or isfinite(x['relative_mean_change_pct']) for x in summaries), 'NONFINITE_SUMMARY')
        return {**value,'validation_sha256':digest(value)}

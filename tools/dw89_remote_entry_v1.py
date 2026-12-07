"""CI-only short-episode fixture and exact-plan campaign. No host authority."""
import base64
import hashlib
import os
import re
import sys
import time
from pathlib import Path

from tools import dw87e_regime_campaign_v1 as c
from tools import dw88_mixed_runner_v1 as r
from tools import dw89_short_protocol_v1 as s
from tools import dw89_short_runner_v1 as runner
from tools.dw89_program_v1 import require

SOURCE_TREE = '7c9ff9b612393ac3d4c2cee751bae01d7bb296f140d86179c2bc2601c8707faa'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return c.canonical(value) + b'\n'


def fixture_plan():
    def rows(a, b):
        return [
            dict(mode='clean', samples=768),
            dict(mode=s.TARGET, samples=a),
            dict(mode='input-0.8', samples=1024),
            dict(mode=s.TARGET, samples=b),
            dict(mode='clean', samples=1664),
        ]
    return s.compile_proposal(
        dict(hypothesis='Implementation fixture only.', schedules=[rows(256, 384), rows(384, 256)]),
        predecessor='0' * 64,
        cycle=19,
    )


def scoring_fixture():
    """Independent known-output oracle, never actual selector performance."""
    plan = fixture_plan()
    data = []
    for i in range(2):
        for seed in plan['seeds']:
            samples = [[0., 0., 1., .5, 0.] for _ in range(4096)]
            samples[0][0] = float(i)
            data.append(dict(schedule=i, seed=seed, samples=samples))
    trace = dict(schema='codexia.dw89.short-trace.v1',
                 protocol_sha256=plan['protocol_sha256'], rows=data)
    original = c.policy_selection

    def select(samples, _):
        schedule = plan['schedules'][int(samples[0][0])]
        result = [False] * 4096
        for seg in schedule:
            if seg['mode'] == s.TARGET:
                result[seg['start'] + 192:seg['end']] = [True] * (
                    seg['end'] - seg['start'] - 192
                )
        return result

    try:
        c.policy_selection = select
        result = s.score(plan, trace)
    finally:
        c.policy_selection = original
    targets = {a['key']: a['mae']['adaptive'] for a in result['aggregates']
               if '/target/' in a['key']}
    require(len(targets) == 4, 'FIXTURE_TARGET_GROUPS')
    for key, value in targets.items():
        duration = int(key.split('/')[-1])
        require(value == (192 + .5 * (duration - 192)) / duration, 'FIXTURE_FULL_MAE')
        require(result['checks'][key + '/low'] == (duration == 384), 'FIXTURE_TARGET_GATE')
    require(result['assessment'] == 'hypothesis_fail', 'FIXTURE_ASSESSMENT')
    require(len(result['checks']) == 32, 'FIXTURE_GATE_COUNT')
    return dict(target_groups=4, full_mae_256=.875, full_mae_384=.75,
                gates=32, model_steps=0, assessment='hypothesis_fail')


def mask_fixture(config, generate, np):
    """Compare actual short generator composition with independent array masks."""
    plan = fixture_plan()
    for i, schedule in enumerate(plan['schedules']):
        seed = plan['seeds'][0]
        kw = dict(seed=seed, n_samples=4096, drift_at=2048, delay_before=3,
                  delay_after=12, scenario='stationary', signal_kind='sinusoidal')
        base, inp, target = [generate(config(**kw, input_noise=x, target_noise=y))
                             for x, y in ((0., 0.), (.8, 0.), (0., .8))]
        h = base.history_size
        x = base.observed_signal.copy()
        y = base.training_targets.copy()
        for seg in schedule:
            b, e = seg['start'], seg['end']
            if seg['mode'] == 'input-0.8':
                x[h+b:h+e] = inp.observed_signal[h+b:h+e]
            elif seg['mode'] == s.TARGET:
                y[b:e] = target.training_targets[b:e]
        expected = np.column_stack((x[h:], x[h:] - x[h-1:-1]))
        xs, ys, clean = runner.mixed_data(plan, i, seed, config, generate)
        require(np.array_equal(xs, expected) and np.array_equal(ys, y), 'MASK_FIXTURE')
        require(np.array_equal(clean, base.clean_targets), 'MASK_CLEAN')
    return dict(schedules=2, samples=8192, seed=plan['seeds'][0], model_steps=0)


def audit(root, pins, workflow_sha):
    root, tree = r.check_source(root)
    require(len(tree) == 53 and c.digest(tree) == SOURCE_TREE, 'SOURCE_TREE')
    facade, fixed, config, generate, split, np = r.frozen_api(root)
    generator = r.generator_audit(config, generate, np)
    mask = mask_fixture(config, generate, np)
    scorer = scoring_fixture()
    equivalence = r.facade_audit(facade, fixed, split, np)
    require(r.check_source(root)[1] == tree, 'SOURCE_CHANGED')
    body = dict(schema='codexia.dw89.implementation-audit.v1',
                frozen_source=c.FROZEN, source_tree_sha256=SOURCE_TREE,
                pins=pins, workflow_sha256=workflow_sha, generator=generator,
                mask=mask, scorer=scorer, facade=equivalence,
                python='.'.join(map(str, sys.version_info[:3])), numpy=np.__version__,
                campaign_model_steps=0, execution_authorized=False,
                scientific_validity_verified=False)
    return dict(body, audit_sha256=c.digest(body))


def manifest(plan, trace, online, identity, result=None):
    verification = runner.verify_online(plan, trace, online)
    if result is None:
        result = s.score(plan, trace)
    files = {'trace.json': encode(trace), 'online.json': encode(online),
             'result.json': encode(result)}
    body = dict(schema='codexia.dw89.short-evidence.v1', identity=identity,
                protocol_sha256=plan['protocol_sha256'], frozen_source=c.FROZEN,
                source_tree_sha256=SOURCE_TREE, verification=verification,
                model_steps=49152, python='3.11.9', numpy='1.26.4',
                files={key: sha(raw) for key, raw in files.items()},
                execution_authorized=False, publication_authorized=False,
                scientific_validity_verified=False)
    files['manifest.json'] = encode(body)
    return files


def decode_plan(encoded):
    require(type(encoded) is str and len(encoded) <= 20000, 'PLAN_INPUT_SIZE')
    raw = base64.b64decode(encoded, validate=True)
    plan = c.strict_json(raw)
    require(raw == c.canonical(plan), 'PLAN_NONCANONICAL')
    return s.check_plan(plan)


def confirmation(cid, head, expires, plan, audit_sha):
    return ':'.join(('RUN-DW89', cid, head, str(expires), plan['protocol_sha256'], audit_sha))


def campaign(root, identity, plan, expires):
    require(time.time() + 1800 <= expires <= time.time() + 10800, 'EXECUTION_TIME')
    require(plan['cycle'] in (0, 1), 'LIVE_CYCLE_LIMIT')
    root, tree = r.check_source(root)
    require(len(tree) == 53 and c.digest(tree) == SOURCE_TREE, 'SOURCE_TREE')
    _, fixed, config, generate, split, _ = r.frozen_api(root)
    trace, online, _ = runner.collect(plan, fixed, config, generate, split)
    require(r.check_source(root)[1] == tree and time.time() < expires, 'SOURCE_OR_EXPIRY')
    return manifest(plan, trace, online, identity)


def main():
    env = os.environ
    workspace = Path(env['GITHUB_WORKSPACE'])
    infra = workspace / 'infra'
    root = workspace / 'frozen'
    workflow_sha = sha((infra / '.github/workflows/dw89-short.yml').read_bytes())
    pins = c.strict_json(env['DW89_PINS'].encode())
    for path, digest in pins.items():
        require(sha((infra / path).read_bytes()) == digest, 'HELPER_PIN')
    require(env['GITHUB_RUN_ATTEMPT'] == '1', 'ATTEMPT')
    dest = Path(env['RUNNER_TEMP']) / 'dw89-short' / 'evidence'
    dest.mkdir()
    if env['GITHUB_EVENT_NAME'] == 'pull_request':
        files = {'audit.json': encode(audit(root, pins, workflow_sha))}
    else:
        require(env['GITHUB_EVENT_NAME'] == 'workflow_dispatch', 'EVENT')
        cid, head, expiry, audit_sha = (env[k] for k in ('CID', 'HEAD', 'EXPIRES', 'AUDIT'))
        require(re.fullmatch('[0-9a-f]{64}', cid) and re.fullmatch('[0-9a-f]{64}', audit_sha),
                'DIGEST')
        require(re.fullmatch('[0-9a-f]{40}', head) and re.fullmatch('[0-9]{10}', expiry),
                'IDENTITY')
        require(env['GITHUB_SHA'] == head and env['GITHUB_REF'] == 'refs/heads/main', 'REF')
        plan = decode_plan(env['PLAN'])
        require(env['CONFIRMATION'] == confirmation(cid, head, expiry, plan, audit_sha),
                'CONFIRMATION')
        identity = dict(campaign_id=cid, head=head, run_id=int(env['GITHUB_RUN_ID']),
                        attempt=1, audit_sha256=audit_sha, workflow_sha256=workflow_sha)
        files = campaign(root, identity, plan, int(expiry))
    for name, raw in files.items():
        with (dest / name).open('xb') as f:
            f.write(raw)
    print('DW89_REMOTE_EVIDENCE_WRITTEN')


if __name__ == '__main__':
    main()

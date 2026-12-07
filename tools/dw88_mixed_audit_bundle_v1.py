"""Offline builder of an audit-only PR candidate; never publishes or dispatches."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from tools import dw87e_regime_campaign_v1 as c
from tools import dw88_experiment_compiler_v1 as e

ROOT=Path(__file__).resolve().parent.parent
PREFIX='.github/dw88-mixed'
WORKFLOW='.github/workflows/dw88-mixed-audit.yml'
BASE='2d138f631e6f777afd2abc15dc5b3e62292b4a0d'
# Exact deployed helper bytes verified by the DW8.7E live profile.
PRIOR={
    '.github/ar-diag-01/tools/dw87e_regime_campaign_v1.py':'4646414ee87ff413a47f38e2be2d7bfc41a8472f36f2d3586baacc264c7184b6',
    '.github/ar-diag-01/tools/dw87e_regime_trace_runner_v1.py':'9abfe3df9c180ef05fbb9307b897d29c94fe7c29ea55ac041bce337d18a71d39',
}
NAMES=('dw88_mixed_science_v1.py','dw88_mixed_runner_v1.py')


def sha(b):return sha256(b).hexdigest()


def candidate(reviewed_stop,root=ROOT):
    plan=e.accepted(reviewed_stop)
    files={f'{PREFIX}/tools/{name}':(root/'tools'/name).read_bytes() for name in NAMES}
    files[f'{PREFIX}/plan.json']=c.canonical(plan)+b'\n'
    c.require(files[f'{PREFIX}/plan.json']==(root/'tests/fixtures/dw88_mixed/plan.json').read_bytes(),'PLAN_FIXTURE_CHANGED')
    pins={**PRIOR,**{k:sha(v) for k,v in files.items()}}
    lines='\n'.join(f'          {h}  infra/{p}' for p,h in sorted(pins.items()))
    # A pull request triggers only the small implementation audit. No campaign
    # dispatch input or collection call is present in this workflow.
    workflow='''name: DW88 mixed implementation audit
on:
  pull_request:
    branches: [main]
    paths:
      - '.github/dw88-mixed/**'
      - '.github/workflows/dw88-mixed-audit.yml'
permissions:
  contents: read
jobs:
  implementation-audit:
    if: github.repository == 'kymuco/adaptive-reservoir' && github.event.pull_request.head.repo.full_name == github.repository && github.actor == 'kymuco' && github.run_attempt == '1'
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    env:
      PYTHONDONTWRITEBYTECODE: '1'
      PYTHONOPTIMIZE: '0'
      OPENBLAS_NUM_THREADS: '1'
      OMP_NUM_THREADS: '1'
      MKL_NUM_THREADS: '1'
      NUMEXPR_NUM_THREADS: '1'
    steps:
      - name: Checkout exact PR head
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          path: infra
          persist-credentials: false
      - name: Checkout frozen scientific source
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: fc4823b96e3c8c065952485a5765a01a67ce3001
          path: frozen
          persist-credentials: false
      - name: Set up pinned Python
        uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065
        with:
          python-version: '3.11.9'
      - name: Install pinned NumPy
        run: |
          python -m pip install --only-binary=:all: --no-deps numpy==1.26.4
      - name: Verify exact helper and protocol bytes
        shell: bash
        run: |
          set -euo pipefail
          sha256sum --check <<'HASHES'
@PINS@
          HASHES
      - name: Run implementation fixture only
        shell: bash
        run: |
          set -euo pipefail
          mkdir "$RUNNER_TEMP/dw88-audit"
          mkdir "$RUNNER_TEMP/dw88-audit/tools"
          cp infra/.github/ar-diag-01/tools/dw87e_regime_campaign_v1.py "$RUNNER_TEMP/dw88-audit/tools/"
          cp infra/.github/ar-diag-01/tools/dw87e_regime_trace_runner_v1.py "$RUNNER_TEMP/dw88-audit/tools/"
          cp infra/.github/dw88-mixed/tools/*.py "$RUNNER_TEMP/dw88-audit/tools/"
          python -I -B - <<'PYTHON' | tee "$RUNNER_TEMP/dw88-audit/report.txt"
          import os, sys
          from pathlib import Path
          workspace = Path(os.environ['GITHUB_WORKSPACE'])
          sys.path.insert(0, str(Path(os.environ['RUNNER_TEMP']) / 'dw88-audit'))
          from tools.dw88_mixed_runner_v1 import main
          sys.argv = ['runner', 'audit', '--source', str(workspace / 'frozen'), '--plan', str(workspace / 'infra/.github/dw88-mixed/plan.json')]
          main()
          PYTHON
      - name: Upload implementation audit report
        uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02
        with:
          name: dw88-implementation-audit
          path: ${{ runner.temp }}/dw88-audit/report.txt
          if-no-files-found: error
          retention-days: 30
'''.replace('@PINS@',lines)
    files[WORKFLOW]=workflow.encode('utf8')
    return files


def build(stop,dest,root=ROOT):
    dest=Path(dest).resolve()
    c.require(not dest.exists(),'AUDIT_CANDIDATE_EXISTS')
    files=candidate(stop,root)
    record=dict(schema='codexia.dw88.audit-candidate.v1',repository=c.REPO,
                expected_base=BASE,frozen_source=c.FROZEN,protocol_sha256=e.PROTOCOL,
                prior_helpers=PRIOR,files=[dict(path=k,size=len(v),sha256=sha(v)) for k,v in sorted(files.items())],
                review_required=True,github_writes=0,experiment_dispatches=0,campaign_model_steps=0,
                implementation_fixture_model_steps=640,execution_authorized=False)
    record['candidate_sha256']=c.digest(record)
    dest.mkdir(parents=True,exist_ok=False)
    for name,data in files.items():
        f=dest/name;f.parent.mkdir(parents=True,exist_ok=True)
        with f.open('xb') as h:h.write(data)
    with (dest/'candidate.json').open('xb') as h:h.write(c.canonical(record)+b'\n')
    return record


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('build',));p.add_argument('--reviewed-stop',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();print(json.dumps(build(c.load_json(a.reviewed_stop),a.output),indent=2))
    print('DW88_AUDIT_CANDIDATE_BUILT; NO_MODEL_SENDS; NO_GITHUB_WRITES; NO_CAMPAIGN_TRAINING; NO_AUTHORITY')


if __name__=='__main__':main()

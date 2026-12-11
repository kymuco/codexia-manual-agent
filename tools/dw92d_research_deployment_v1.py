"""Compatibility CLI for the installed exact PR76 deployment verifier."""
from pathlib import Path
from codexia_manual_agent.standalone_host import research_deployment as d
from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.research_deployment import (
    HEAD, MERGE, PLAN, TEMPLATE_SHA, AUDIT_ID, CI_ID, AUDIT_RUN, CI_RUN,
    AUDIT_META, REPO, require, publication, pins_for, validate, check_definition,
    check_exact_run, audit_evidence, verified, api_for,
)

FIXTURES=Path(__file__).resolve().parent/'fixtures'


def main():
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['preflight']);parser.parse_args()
    value=verified(api_for());print(json.dumps(dict(deployment=value,model_sends=0,github_writes=0,remote_dispatches=0),indent=2));print('DW92D_RESEARCH_READ_ONLY_PREFLIGHT_PASS')


if __name__=='__main__':main()

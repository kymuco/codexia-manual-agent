"""Fail-closed narrow DW6 static check for cross-step PowerShell dependencies.

This is NOT a PowerShell parser, sandbox or comprehensive side-effect verifier.
It catches functions and explicitly assigned variables from earlier steps used
without being redefined in a later isolated process.
"""
from __future__ import annotations

import argparse
import json
import re

FUNC = re.compile(r'(?im)^\s*function\s+([a-z][\w-]*)\b')
ASSIGN = re.compile(r'(?im)(?<![\w])\$([a-z][\w]*)\s*=')


def lint_plan(plan):
    steps = plan.steps if hasattr(plan, 'steps') else plan['steps']
    seen_funcs = set()
    seen_vars = set()
    issues = []
    for index, step in enumerate(steps, 1):
        shell = step.shell if hasattr(step, 'shell') else step['shell']
        code = step.command if hasattr(step, 'command') else step['command']
        if shell != 'powershell':
            continue
        own_funcs = {x.casefold() for x in FUNC.findall(code)}
        own_vars = {x.casefold() for x in ASSIGN.findall(code)}
        for name in sorted(seen_funcs - own_funcs):
            if re.search(r'(?im)^\s*'+re.escape(name)+r'(?=\s|$)', code):
                issues.append(f'step {index}: function {name} defined only in an earlier process')
        for name in sorted(seen_vars - own_vars):
            # Prevent cross-process variable capture. `$env:NAME` is not matched.
            if re.search(r'(?i)(?<![\w])\$'+re.escape(name)+r'\b', code):
                issues.append(f'step {index}: variable ${name} assigned only in an earlier process')
        seen_funcs |= own_funcs
        seen_vars |= own_vars
    return issues


def require_step_isolation(plan):
    issues = lint_plan(plan)
    if issues:
        raise ValueError('PowerShell steps are not process-independent: ' + '; '.join(issues))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('inspect',))
    parser.add_argument('work_id')
    parser.add_argument('--store', default='.codexia/controller-shell-work.sqlite3')
    args = parser.parse_args(argv)
    try:
        from codexia_manual_agent.work_core import SqliteWorkStore
        from tools.dw_codexia_shell_plan_v1 import _decision
        plan = _decision(SqliteWorkStore(args.store), args.work_id).plan
        issues = lint_plan(plan)
        print(json.dumps({'work_id':args.work_id,'static_step_scope':'PASS' if not issues else 'FAIL',
                          'issues':issues,'effects':'NONE','model_sends':0},ensure_ascii=False,indent=2))
        return 0 if not issues else 2
    except Exception as e:
        print(json.dumps({'status':'INSPECTION_FAILED','error':str(e),'effects':'NONE'},ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

"""Separate benefit evidence from a measured freshness limitation."""
import json
import sys
from pathlib import Path
base,candidate=(json.loads(Path(p).read_text()) for p in sys.argv[1:])
a,b=base["recommendations"],candidate["recommendations"]
assert a["first"]==b["first"] and a["second"]==b["second"]
assert (a["first_gets"],a["second_gets"])==(12,12)
assert (b["first_gets"],b["second_gets"])==(2,2)
assert base["failure"]["retried_first"] and candidate["failure"]["retried_first"]
print(json.dumps(dict(baseline_gets=[a["first_gets"],a["second_gets"]],
                      candidate_gets=[b["first_gets"],b["second_gets"]],
                      exact_payload_match=True,request_isolation=True,
                      failure_retry=True,baseline_boundary=base["boundary"],
                      candidate_boundary=candidate["boundary"]),sort_keys=True))
print("PR24_BENEFIT_WITNESS_PASS")
# This is an explicit observation, not a successful freshness guarantee.
if candidate["boundary"]["reused"] and candidate["boundary"]["age_at_assembly_seconds"]>30:
    print("PR24_FRESHNESS_AT_ASSEMBLY_COUNTEREXAMPLE")
else:
    print("PR24_FRESHNESS_COUNTEREXAMPLE_NOT_REPRODUCED")

"""Predeclared acceptance for the original witnessed defect, not all freshness."""
import json
import sys
from pathlib import Path
base,old,new=(json.loads(Path(p).read_text()) for p in sys.argv[1:])
assert base["boundary"]["age_at_assembly_seconds"]==5
assert old["boundary"]["age_at_assembly_seconds"]==34 and old["boundary"]["reused"]
assert old["boundary"]["gets"]==2
assert new["boundary"]["age_at_assembly_seconds"]==0
assert new["boundary"]["reused"] is False and new["boundary"]["gets"]==3
assert new["boundary"]["observed_at"]==new["boundary"]["acquired_at"]
assert old["recommendations"]==new["recommendations"]
assert base["recommendations"]["first"]==new["recommendations"]["first"]
assert base["recommendations"]["second"]==new["recommendations"]["second"]
assert new["failure"]["retried_first"] and new["failure"]["gets"]==3
print(json.dumps(dict(baseline=base["boundary"],original=old["boundary"],
                      corrected=new["boundary"],unchanged_benefit=True,
                      failed_batch_retry=True),sort_keys=True))
print("PR24_ORIGINAL_COUNTEREXAMPLE_CORRECTED")

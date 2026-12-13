"""Independent fixed expectations for the request-local cache hypothesis."""
import json
import sys
from pathlib import Path

base,managed,native=(json.loads(Path(p).read_text()) for p in sys.argv[1:])
print(json.dumps(dict(baseline=base,managed=managed,native=native),sort_keys=True))
expected={
    "second_viable":((2,2,None),(12,2,60),(4,2,60)),
    "covered":((0,0,0),(10,2,0),(0,0,0)),
    "all_failed":((2,2,None),(12,2,None),(12,2,None)),
    "later_cheaper":((2,2,90),(12,2,60),(2,2,90)),
}
for row in (base,managed,native):
    assert row["request_boundary_price_change"] is True
    assert row["failed_http_not_reused"] is True
    assert set(row["scenarios"])==set(expected)
for case,values in expected.items():
    for row,(direct,reused,cost) in zip((base,managed,native),values,strict=True):
        actual=row["scenarios"][case]
        assert (actual["direct_gets"],actual["reused_gets"])==(direct,reused)
        assert actual["cost"]==(None if cost is None else {"amount":str(cost),"currency":"KGS"})
print("REQUEST_LOCAL_REUSE_HYPOTHESIS_PASS: 4 scenarios, 3 revisions; fixed synthetic pages")

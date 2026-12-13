"""Evaluate exact deterministic acquisition counts and price tradeoff."""
import json
import sys
from pathlib import Path

base,managed,native=(json.loads(Path(p).read_text()) for p in sys.argv[1:])
print(json.dumps(dict(baseline=base,managed=managed,native=native),sort_keys=True))
assert set(base)==set(managed)==set(native)=={"second_viable","covered","all_failed","later_cheaper"}
expected={
    "second_viable":((1,0,None),(6,1,60),(2,1,60)),
    "covered":((0,0,0),(5,0,0),(0,0,0)),
    "all_failed":((1,0,None),(6,0,None),(6,0,None)),
    "later_cheaper":((1,0,90),(6,1,60),(1,0,90)),
}
for case,rows in expected.items():
    for actual,(calls,index,cost) in zip((base[case],managed[case],native[case]),rows,strict=True):
        assert actual["planner_calls"]==calls
        assert actual["transport_gets"]==calls*2
        assert actual["unique_urls"]==(2 if calls else 0)
        assert actual["sum_per_get_timeout_seconds"]==calls*20
        assert actual["recipe_id"]==f"recipe-{index}"
        assert actual["cost"]==(None if cost is None else {"amount":str(cost),"currency":"KGS"})
        assert actual["verdict"]==("not_feasible" if cost is None else "on_hand" if cost==0 else "within_budget")
print("NATIVE_PROVIDER_WITNESS_PASS: 4 scenarios, 3 revisions; offline transport counts only")

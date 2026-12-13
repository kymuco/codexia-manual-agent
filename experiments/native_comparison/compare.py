"""Check explicit known behavior for all three immutable revisions."""
import json
import sys
from pathlib import Path


def main():
    base,managed,native=(json.loads(Path(p).read_text()) for p in sys.argv[1:])
    print(json.dumps(dict(baseline=base,managed=managed,native=native),sort_keys=True))
    assert set(base)==set(managed)==set(native)=={
        "unavailable","infeasible","covered_plus_sixth","covered_only","all_failed"}
    feasible=dict(recipe_id="recipe-1",verdict="within_budget",cost={"amount":"60","currency":"KGS"})
    for case,prior in (("unavailable","market_unavailable"),("infeasible","not_feasible")):
        assert base[case]==dict(rows=[dict(recipe_id="recipe-0",verdict=prior,cost=None)],quotes=1)
        assert managed[case]==dict(rows=[feasible],quotes=6)
        assert native[case]==dict(rows=[feasible],quotes=2)
    covered=dict(recipe_id="recipe-0",verdict="on_hand",cost={"amount":"0","currency":"KGS"})
    assert base["covered_only"]==native["covered_only"]==dict(rows=[covered],quotes=0)
    assert managed["covered_only"]==dict(rows=[covered],quotes=5)
    for v in (base,managed):
        assert v["covered_plus_sixth"]["rows"][0]==covered
        assert v["covered_plus_sixth"]["quotes"]==5
        assert not any(r["verdict"]=="within_budget" for r in v["covered_plus_sixth"]["rows"])
    assert native["covered_plus_sixth"]["rows"][:2]==[covered,dict(feasible,recipe_id="recipe-6")]
    assert native["covered_plus_sixth"]["quotes"]==6
    for v,quotes in ((base,1),(managed,6),(native,6)):
        assert v["all_failed"]==dict(rows=[dict(recipe_id="recipe-0",verdict="not_feasible",cost=None)],quotes=quotes)
    print("NATIVE_DIFFERENTIAL_WITNESS_PASS: 5 scenarios, 3 immutable revisions")


if __name__=="__main__":
    main()

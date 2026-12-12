"""Validate exact expected behavioral counterexamples, not generic test failure."""
import json
import sys
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    baseline, candidate = map(read, sys.argv[1:])
    print(json.dumps(dict(baseline=baseline, candidate=candidate), sort_keys=True))
    assert set(baseline) == set(candidate) == {"unavailable", "infeasible"}
    for case, prior in (("unavailable", "market_unavailable"),
                        ("infeasible", "not_feasible")):
        assert baseline[case] == dict(
            recipe_id="recipe-0", verdict=prior, estimated_purchase_cost=None,
            quotes=["witness-item-0"])
        assert candidate[case] == dict(
            recipe_id="recipe-1", verdict="within_budget",
            estimated_purchase_cost={"amount": "60", "currency": "KGS"},
            quotes=[f"witness-item-{i}" for i in range(6)])
    print("DIFFERENTIAL_WITNESS_PASS: 2/2 known baseline counterexamples resolved")


if __name__ == "__main__":
    main()

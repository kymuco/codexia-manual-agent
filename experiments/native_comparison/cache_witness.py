"""A falsifiable request-local acquisition reuse hypothesis, not production cache code.

Run the exact same probe against the three immutable HSP revisions. Fixed
clock and synthetic HTML isolate duplicate transport calls and ranking.
A fresh transport wrapper per recommendation invocation prevents cross-request
reuse in this fixture. It does not prove freshness in a changing live market.
"""
import json
from dataclasses import dataclass

from provider_witness import (
    NOW, BUDGET, ITEM, LISTINGS, SKUS, CATALOG, InstrumentedTransport, page,
    DemandScopedPlanApplicationService, CuratedRecipe, recommend_recipes,
    Recipe, RecipeIngredient, Quantity, HouseholdEventId,
    HouseholdLearningService, InMemoryHouseholdEventRepository,
    InventoryCorrection, GlobusCatalogProviderFactory, HttpTextResponse,
)


class RequestLocalProbe:
    """Experimental raw response reuse. Not an admitted observation cache."""
    def __init__(self, upstream):
        self.upstream = upstream
        self.cache = {}
        self.calls = []

    def get(self, url, *, timeout_seconds):
        self.calls.append((url, timeout_seconds))
        key = (url, timeout_seconds)
        if key not in self.cache:
            response = self.upstream.get(url, timeout_seconds=timeout_seconds)
            if response.status != 200:
                return response
            self.cache[key] = response
        return self.cache[key]


def observe(amounts, *, on_hand=0, reuse=False, price=60, upstream=None):
    household = HouseholdLearningService(InMemoryHouseholdEventRepository())
    household.record(InventoryCorrection(
        event_id=HouseholdEventId("cache-probe-inventory"), item=ITEM,
        quantity_on_hand=Quantity(on_hand,"g"), occurred_at=NOW,
        recorded_at=NOW, reason="offline fixture",
    ))
    recipes = tuple(CuratedRecipe(
        Recipe(f"recipe-{i}",f"Recipe {i}",1,
               (RecipeIngredient(ITEM,Quantity(amount,"g")),)),
        "meal","fixture",("Prepare.",)) for i,amount in enumerate(amounts))
    upstream = InstrumentedTransport() if upstream is None else upstream
    url = LISTINGS[0].url
    upstream.pages[url] = HttpTextResponse(200,url,page(SKUS[0].name,price))
    before_calls = len(upstream.calls)
    transport = RequestLocalProbe(upstream) if reuse else upstream
    factory = GlobusCatalogProviderFactory(CATALOG,LISTINGS,transport=transport,
                                           clock=lambda:NOW,timeout_seconds=10)
    demands = []
    def acquire(ids):
        demands.append(tuple(sorted(ids)))
        return factory(ids)
    planner = DemandScopedPlanApplicationService(CATALOG,acquire,clock=lambda:NOW)
    before = household.history()
    result = recommend_recipes(recipes=recipes,household=household,planner=planner,
                               budget=BUDGET,category="all",limit=1,clock=lambda:NOW)
    assert household.history()==before
    assert len(result.recommendations)==1
    assert all(x==("rice",) for x in demands) and len(demands)<=6
    row = result.recommendations[0]
    assert not row["checkout_confirmed"] and not row["plan_saved"]
    actual = upstream.calls[before_calls:]
    return dict(recommendation=row, planner_calls=len(demands),
                upstream_gets=len(actual), unique_urls=len({u for u,_ in actual}),
                logical_gets=len(transport.calls) if reuse else len(actual))


def main():
    cases={
        "second_viable":([400,100,400,400,400,400,400,400],0),
        "covered":([100,400,400,400,400,400,400,400],100),
        "all_failed":([400]*8,0),
        "later_cheaper":([200,100,400,400,400,400,400,400],0),
    }
    out={}
    for name,(amounts,on_hand) in cases.items():
        direct=observe(amounts,on_hand=on_hand)
        reused=observe(amounts,on_hand=on_hand,reuse=True)
        # Exact recommendation payload, not merely verdict or selected ID.
        assert reused["recommendation"]==direct["recommendation"]
        assert reused["planner_calls"]==direct["planner_calls"]
        assert direct["upstream_gets"]==direct["logical_gets"]==2*direct["planner_calls"]
        assert reused["logical_gets"]==direct["logical_gets"]
        assert reused["upstream_gets"]==direct["unique_urls"]
        assert reused["unique_urls"]==direct["unique_urls"]
        row=direct["recommendation"]
        out[name]=dict(recipe_id=row["recipe_id"],verdict=row["verdict"],
                       cost=row["estimated_purchase_cost"],planner_calls=direct["planner_calls"],
                       direct_gets=direct["upstream_gets"],reused_gets=reused["upstream_gets"])
    # Same underlying transport, two independent recommendation calls.
    # The second call must see changed page data, not a prior cached response.
    upstream=InstrumentedTransport()
    first=observe([100],reuse=True,price=60,upstream=upstream)
    second=observe([100],reuse=True,price=75,upstream=upstream)
    assert first["recommendation"]["estimated_purchase_cost"]=={"amount":"60","currency":"KGS"}
    assert second["recommendation"]["estimated_purchase_cost"]=={"amount":"75","currency":"KGS"}
    assert first["upstream_gets"]==second["upstream_gets"]==2
    # A failed HTTP response is not reused by the probe.
    class FailureThenSuccess:
        def __init__(self):self.calls=0
        def get(self,url,*,timeout_seconds):
            self.calls+=1
            return HttpTextResponse(503 if self.calls==1 else 200,url,"fixture")
    source=FailureThenSuccess()
    probe=RequestLocalProbe(source)
    assert probe.get(LISTINGS[0].url,timeout_seconds=10).status==503
    assert probe.get(LISTINGS[0].url,timeout_seconds=10).status==200
    assert probe.get(LISTINGS[0].url,timeout_seconds=10).status==200
    assert source.calls==2
    print(json.dumps(dict(scenarios=out,request_boundary_price_change=True,
                          failed_http_not_reused=True),sort_keys=True))


if __name__=="__main__":
    main()

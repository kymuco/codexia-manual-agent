"""Independent differential witness for PR24, not its authored tests.

Two products, controlled clock and offline transport. Same probe on immutable
baseline and candidate. No injected cache in the recommendation path.
"""
from datetime import timedelta
import json
from provider_witness import (
    NOW, LISTINGS, page, HttpTextResponse, GlobusCatalogProviderFactory,
    DemandScopedPlanApplicationService, Item, SKU, Quantity, Money,
    CatalogBinding, CatalogSnapshot, ExternalListingKey, CuratedRecipe,
    Recipe, RecipeIngredient, HouseholdLearningService,
    InMemoryHouseholdEventRepository, HouseholdEventId, InventoryCorrection,
    recommend_recipes,
)

ITEMS=(Item("a","Ingredient A"),Item("b","Ingredient B"))
SKUS=tuple(SKU("sku-"+x.id,x,"Ingredient "+x.id,Quantity(100,"g")) for x in ITEMS)
CATALOG=CatalogSnapshot(SKUS,tuple(
    CatalogBinding(ExternalListingKey("globus-online-demo",listing.seller_id,
                                     listing.external_product_id),sku.id,listing.url)
    for sku,listing in zip(SKUS,LISTINGS,strict=True)))

class Clock:
    value=NOW
    def __call__(self):return self.value

class Transport:
    def __init__(self,clock):
        self.clock=clock
        self.calls=[]
        self.prices=[40,50]
        self.delay_second=0
        self.fail_second=False
    def get(self,url,*,timeout_seconds):
        assert url in [x.url for x in LISTINGS] and timeout_seconds==10
        index=[x.url for x in LISTINGS].index(url)
        self.calls.append(index)
        if index==1:
            self.clock.value+=timedelta(seconds=self.delay_second)
            if self.fail_second:return HttpTextResponse(503,url,"offline failure")
        return HttpTextResponse(200,url,page(SKUS[index].name,self.prices[index]))

def setup():
    clock=Clock()
    transport=Transport(clock)
    factory=GlobusCatalogProviderFactory(CATALOG,LISTINGS,transport=transport,clock=clock)
    return clock,transport,factory

def recommendations():
    clock,transport,factory=setup()
    household=HouseholdLearningService(InMemoryHouseholdEventRepository())
    for item in ITEMS:
        household.record(InventoryCorrection(
            event_id=HouseholdEventId("independent-"+item.id),item=item,
            quantity_on_hand=Quantity(0,"g"),occurred_at=NOW,recorded_at=NOW,reason="fixture"))
    recipes=tuple(CuratedRecipe(
        Recipe("r"+str(i),"Meal "+str(i),1,tuple(RecipeIngredient(x,Quantity(100,"g")) for x in ITEMS)),
        "meal","fixture",("Prepare.",)) for i in range(6))
    planner=DemandScopedPlanApplicationService(CATALOG,factory,clock=clock)
    before=household.history()
    def run():
        result=recommend_recipes(recipes=recipes,household=household,planner=planner,
                                 budget=Money(100,"KGS"),category="all",limit=6,clock=clock)
        assert household.history()==before
        assert len(result.recommendations)==6
        assert all(not r["checkout_confirmed"] and not r["plan_saved"] for r in result.recommendations)
        return result.recommendations
    first=run();first_calls=len(transport.calls)
    transport.prices[0]=45
    second=run();second_calls=len(transport.calls)-first_calls
    assert all(r["verdict"]=="within_budget" and r["estimated_purchase_cost"]=={"amount":"90","currency":"KGS"} for r in first)
    assert all(r["verdict"]=="within_budget" and r["estimated_purchase_cost"]=={"amount":"95","currency":"KGS"} for r in second)
    return dict(first=first,second=second,first_gets=first_calls,second_gets=second_calls)

def boundary():
    clock,transport,factory=setup()
    scoped=factory.for_recommendation_request(max_observation_age=None) if hasattr(factory,"for_recommendation_request") else factory
    first=scoped(frozenset(["a"]))[0].acquire().observations[0]
    clock.value=NOW+timedelta(seconds=29)
    transport.delay_second=5
    batch=scoped(frozenset(["a","b"]))[0].acquire()
    a=next(o for o in batch.observations if o.external_product_id==LISTINGS[0].external_product_id)
    assert a.source_ref==first.source_ref
    return dict(age_at_assembly_seconds=(batch.acquired_at-a.observed_at).total_seconds(),
                reused=a.id==first.id,gets=len(transport.calls),
                observed_at=a.observed_at.isoformat(),acquired_at=batch.acquired_at.isoformat())

def failure():
    clock,transport,factory=setup()
    scoped=factory.for_recommendation_request(max_observation_age=None) if hasattr(factory,"for_recommendation_request") else factory
    transport.fail_second=True
    try:scoped(frozenset(["a","b"]))[0].acquire()
    except Exception:pass
    else:raise AssertionError("expected provider failure")
    transport.fail_second=False
    scoped(frozenset(["a"]))[0].acquire()
    return dict(gets=len(transport.calls),retried_first=transport.calls==[0,1,0])

if __name__=="__main__":
    print(json.dumps(dict(recommendations=recommendations(),boundary=boundary(),failure=failure()),sort_keys=True))

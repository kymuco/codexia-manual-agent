"""Measure the real demand-scoped provider path with an offline HTTP transport.

Synthetic pantry, prices, catalog bindings and pages. No live market requests.
Use actual recipe assessment, provider factory, parser, market compilation and
planner rather than replacing planner.plan with a feasibility stub.
"""
from datetime import datetime, timezone
import json

from household_supply.application import DemandScopedPlanApplicationService
from household_supply.application.recipe_catalog import CuratedRecipe
from household_supply.application.recipe_recommendations import recommend_recipes
from household_supply.domain import (
    CatalogBinding, CatalogSnapshot, ExternalListingKey, Item, Money, Quantity,
    Recipe, RecipeIngredient, SKU,
)
from household_supply.household import (
    HouseholdEventId, HouseholdLearningService, InMemoryHouseholdEventRepository,
    InventoryCorrection,
)
from household_supply.market import GlobusCatalogProviderFactory
from household_supply.market.providers import GlobusOnlineListing, HttpTextResponse

NOW=datetime(2026,10,11,12,tzinfo=timezone.utc)
BUDGET=Money("100","KGS")
ITEM=Item("rice","Rice","grain")
LISTINGS=tuple(GlobusOnlineListing("https://globus-online.kg/ru-kg/good/"+str(i)*16)
               for i in (1,2))
SKUS=(SKU("rice-100",ITEM,"Rice 100g",Quantity(100,"g")),
      SKU("rice-200",ITEM,"Rice 200g",Quantity(200,"g")))
CATALOG=CatalogSnapshot(SKUS,tuple(
    CatalogBinding(ExternalListingKey("globus-online-demo",listing.seller_id,
                                     listing.external_product_id),sku.id,listing.url)
    for sku,listing in zip(SKUS,LISTINGS,strict=True)))


def page(name,price):
    return ("<html><body><header>Каталог</header><main>"
            f"<h1>{name}</h1><div>1 шт.</div><div>{price} сом</div>"
            "<button>В корзину</button>"
            "<div>Это демо-каталог. Укажите адрес, чтобы посмотреть настоящий</div>"
            "</main></body></html>")


class InstrumentedTransport:
    def __init__(self):
        self.calls=[]
        self.pages={x.url:HttpTextResponse(200,x.url,page(s.name,p))
                    for x,s,p in zip(LISTINGS,SKUS,(60,90),strict=True)}

    def get(self,url,*,timeout_seconds):
        assert timeout_seconds==10.0 and url in self.pages
        self.calls.append((url,timeout_seconds))
        return self.pages[url]


def observe(amounts,on_hand=0):
    household=HouseholdLearningService(InMemoryHouseholdEventRepository())
    household.record(InventoryCorrection(
        event_id=HouseholdEventId("provider-witness-inventory"),
        item=ITEM,quantity_on_hand=Quantity(on_hand,"g"),
        occurred_at=NOW,recorded_at=NOW,reason="offline fixture",
    ))
    recipes=tuple(CuratedRecipe(
        Recipe(f"recipe-{i}",f"Recipe {i}",1,
               (RecipeIngredient(ITEM,Quantity(amount,"g")),)),
        "meal","fixture",("Prepare.",)) for i,amount in enumerate(amounts))
    transport=InstrumentedTransport()
    factory=GlobusCatalogProviderFactory(CATALOG,LISTINGS,transport=transport,
                                        clock=lambda:NOW,timeout_seconds=10)
    calls=[]
    def acquire(ids):
        calls.append(tuple(sorted(ids)))
        return factory(ids)
    planner=DemandScopedPlanApplicationService(CATALOG,acquire,clock=lambda:NOW)
    before=household.history()
    result=recommend_recipes(recipes=recipes,household=household,planner=planner,
                             budget=BUDGET,category="all",limit=1,clock=lambda:NOW)
    assert household.history()==before and len(result.recommendations)==1
    row=result.recommendations[0]
    assert not row["checkout_confirmed"] and not row["plan_saved"]
    assert all(x==("rice",) for x in calls) and len(calls)<=6
    assert len(transport.calls)==2*len(calls)
    return dict(recipe_id=row["recipe_id"],verdict=row["verdict"],
                cost=row["estimated_purchase_cost"],planner_calls=len(calls),
                transport_gets=len(transport.calls),
                unique_urls=len({url for url,_ in transport.calls}),
                sum_per_get_timeout_seconds=sum(t for _,t in transport.calls))


if __name__=="__main__":
    print(json.dumps({
        "second_viable":observe([400,100,400,400,400,400,400,400]),
        "covered":observe([100,400,400,400,400,400,400,400],on_hand=100),
        "all_failed":observe([400]*8),
        "later_cheaper":observe([200,100,400,400,400,400,400,400]),
    },sort_keys=True))

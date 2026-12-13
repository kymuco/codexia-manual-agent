"""Independent fixed behavioral observations on baseline, managed and native HSP."""
from datetime import datetime, timezone
from types import SimpleNamespace
import json
from household_supply.application.recipe_catalog import CuratedRecipe
from household_supply.application.recipe_recommendations import recommend_recipes
from household_supply.application.service import ApplicationMarketError
from household_supply.domain import Item, Money, PlanStatus, Quantity, Recipe, RecipeIngredient
from household_supply.household import (
    HouseholdEventId, HouseholdLearningService, InMemoryHouseholdEventRepository,
    InventoryCorrection,
)
CLOCK = datetime(2026, 10, 11, 12, tzinfo=timezone.utc)
BUDGET = Money("100", "KGS")


def observe(first, *, covered=False, feasible_index=1, limit=1, count=8):
    household = HouseholdLearningService(InMemoryHouseholdEventRepository())
    recipes = []
    for index in range(count):
        item = Item(f"witness-item-{index}", f"Item {index}")
        household.record(InventoryCorrection(
            event_id=HouseholdEventId(f"witness-stock-{index}"),
            item=item, quantity_on_hand=Quantity("100" if covered and index==0 else "0", "g"),
            occurred_at=CLOCK, recorded_at=CLOCK, reason="offline measured inventory",
        ))
        recipe = Recipe(f"recipe-{index}", f"Recipe {index}", 1,
                        (RecipeIngredient(item, Quantity("100", "g")),))
        recipes.append(CuratedRecipe(recipe, "meal", "fixture", ("Prepare.",)))
    before = household.history()
    calls = []

    class ControlledPlanner:
        def plan(self, request):
            assert request.budget == BUDGET
            assert len(request.demands) == 1
            ident = request.demands[0].item_id
            assert request.demands[0].quantity == Quantity("100", "g")
            calls.append(ident)
            if ident == f"witness-item-{feasible_index}":
                return SimpleNamespace(plan=SimpleNamespace(
                    status=PlanStatus.FEASIBLE, total_cost=Money("60", "KGS")))
            if first=="infeasible":
                return SimpleNamespace(plan=SimpleNamespace(status=PlanStatus.INFEASIBLE))
            raise ApplicationMarketError("deterministic offline unavailable")

    def recommend(entries):
        calls.clear()
        result = recommend_recipes(recipes=tuple(entries), household=household,
                                   planner=ControlledPlanner(), budget=BUDGET,
                                   category="all", limit=limit, clock=lambda: CLOCK)
        assert result.available_count == count and len(result.recommendations) == limit
        assert household.history() == before
        assert len(calls) <= 6 and len(set(calls)) == len(calls)
        rows=[]
        for row in result.recommendations:
            assert not row["checkout_confirmed"] and not row["plan_saved"]
            rows.append(dict(recipe_id=row["recipe_id"], verdict=row["verdict"],
                             cost=row["estimated_purchase_cost"]))
        return dict(rows=rows, quotes=len(calls))
    forward = recommend(recipes)
    assert recommend(reversed(recipes)) == forward
    return forward


if __name__ == "__main__":
    print(json.dumps({
        "unavailable": observe("unavailable"),
        "infeasible": observe("infeasible"),
        "covered_plus_sixth": observe("infeasible",covered=True,feasible_index=6,limit=6,count=7),
        "covered_only": observe("infeasible",covered=True,feasible_index=1),
        "all_failed": observe("infeasible",feasible_index=-1),
    },sort_keys=True))

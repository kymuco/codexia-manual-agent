"""Independent, offline behavioral witness for HSP PR #22.

Same bytes run on the immutable baseline and candidate. Only the market
planner is a deterministic test double; recipe assessment, inventory and
recommendation ranking are the target project's real implementation.
"""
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


def observe(first):
    household = HouseholdLearningService(InMemoryHouseholdEventRepository())
    recipes = []
    for index in range(8):
        item = Item(f"witness-item-{index}", f"Item {index}")
        household.record(InventoryCorrection(
            event_id=HouseholdEventId(f"witness-stock-{index}"),
            item=item, quantity_on_hand=Quantity("0", "g"),
            occurred_at=CLOCK, recorded_at=CLOCK, reason="offline measured empty",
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
            calls.append(ident)
            if ident == "witness-item-0" and first == "infeasible":
                return SimpleNamespace(plan=SimpleNamespace(status=PlanStatus.INFEASIBLE))
            if ident == "witness-item-1":
                return SimpleNamespace(plan=SimpleNamespace(
                    status=PlanStatus.FEASIBLE, total_cost=Money("60", "KGS")))
            raise ApplicationMarketError("deterministic offline unavailable")

    def recommend(entries):
        calls.clear()
        result = recommend_recipes(recipes=tuple(entries), household=household,
                                   planner=ControlledPlanner(), budget=BUDGET,
                                   category="all", limit=1, clock=lambda: CLOCK)
        assert result.available_count == 8 and len(result.recommendations) == 1
        row = result.recommendations[0]
        assert not row["checkout_confirmed"] and not row["plan_saved"]
        assert household.history() == before
        assert 1 <= len(calls) <= 6 and len(set(calls)) == len(calls)
        return dict(recipe_id=row["recipe_id"], verdict=row["verdict"],
                    estimated_purchase_cost=row["estimated_purchase_cost"],
                    quotes=list(calls))
    forward = recommend(recipes)
    assert recommend(reversed(recipes)) == forward
    return forward


if __name__ == "__main__":
    print(json.dumps({case: observe(case) for case in ("unavailable", "infeasible")},
                     ensure_ascii=True, sort_keys=True))

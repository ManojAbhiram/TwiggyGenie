"""Rejected edits must still enforce the customer's newly disclosed limits."""

import pytest

from app import seed
from app.errors import Problem
from app.services import commerce


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    commerce.load_catalogue(*seed.read_release())


@pytest.fixture
def state():
    return {
        "profile": {
            "city": "Bengaluru",
            "address": "Home",
            "lat": 12.968013,
            "lng": 77.587095,
            "diet": "veg",
            "allergens": [],
        }
    }


def edit(state, **args):
    return commerce.execute(
        state, "add_to_cart", {"expected_revision": state.get("revision", 0), **args}
    )


@pytest.mark.parametrize(
    ("change", "cap", "inclusive"),
    [
        ({"dish_id": "D0005"}, 500, True),
        ({"operation": "add_many", "items": [{"dish_id": "D0005"}]}, 629, False),
        ({"operation": "set", "dish_id": "D0001", "quantity": 2}, 686, False),
        ({"operation": "swap", "previous_dish_id": "D0001", "dish_id": "D0005"}, 250, True),
        ({"operation": "set_constraints"}, 343, False),
        ({"operation": "set_constraints"}, 300, True),
    ],
)
def test_tighter_budget_survives_rejection_and_retry(state, change, cap, inclusive):
    before = edit(state, dish_id="D0001")
    original = commerce.execute(state, "preview_order", {})
    with pytest.raises(Problem) as failure:
        edit(state, **change, constraints={"max_total": cap, "inclusive": inclusive})
    assert failure.value.code == "BUDGET_EXCEEDED"
    cart = commerce.execute(state, "view_cart", {})
    assert cart["revision"] == before["revision"] + 1 == failure.value.details["revision"]
    assert cart["budget"] == cap and cart["constraints"]["inclusive"] is inclusive
    assert cart["total"] == before["total"] and not cart["preview"]
    with pytest.raises(Problem) as stale:
        commerce.execute(state, "place_order", {"confirmation_id": original["confirmation_id"]})
    assert stale.value.code == "STALE_PREVIEW"
    with pytest.raises(Problem) as retry:
        if change.get("operation") == "set_constraints":
            commerce.execute(state, "preview_order", {})
        else:
            edit(state, **change)
    assert retry.value.code == "BUDGET_EXCEEDED"
    assert state["lines"] == {"D0001": 1}
    assert not state.get("orders")


def test_denied_increase_does_not_turn_profile_budget_into_a_meal_cap(state):
    state["profile"]["budget"] = 500
    before = edit(state, dish_id="D0001")
    with pytest.raises(Problem) as failure:
        edit(state, operation="set_constraints", constraints={"max_total": 700})
    assert failure.value.code == "BUDGET_EXCEEDED"
    assert not failure.value.details["cart_changed"]
    cart = commerce.execute(state, "view_cart", {})
    assert cart["budget"] == 500 and cart["revision"] == before["revision"]
    assert cart["proposal"]["amount"] == 700 and "max_total" not in state["constraints"]


@pytest.mark.parametrize(
    ("initial", "conflict", "expected"),
    [
        ({"min_spice": 1}, {"max_spice": 0}, "SPICE_CONFLICT"),
        ({"diet": "veg"}, {"diet": "nonveg"}, "DIET_CONFLICT"),
    ],
)
def test_conflicting_preferences_preserve_new_allergy_and_strict_cap(state, initial, conflict, expected):
    edit(state, dish_id="D0003", constraints={**initial, "exclude_allergens": ["peanut"]})
    review = commerce.execute(state, "preview_order", {})
    limits = {**conflict, "exclude_allergens": ["wheat"], "max_total": 686, "inclusive": False}
    with pytest.raises(Problem) as failure:
        edit(state, operation="set_constraints", constraints=limits)
    assert failure.value.code == expected
    assert failure.value.details["approval_retired"] and failure.value.details["cart_changed"]
    cart = commerce.execute(state, "view_cart", {})
    assert cart["constraints"]["exclude_allergens"] == ["gluten", "peanut"]
    assert cart["budget"] == 686 and not cart["constraints"]["inclusive"]
    assert cart["revision"] == review["revision"] + 1 and not cart["preview"]
    assert cart["warnings"] and not cart["lines"][0]["available"]
    with pytest.raises(Problem) as retry:
        edit(state, dish_id="D0003")
    assert retry.value.code in {"ALLERGEN_CONFLICT", "MEAL_DIET_CONFLICT"}
    with pytest.raises(Problem) as preview:
        commerce.execute(state, "preview_order", {})
    assert preview.value.code == retry.value.code
    assert state["lines"] == {"D0003": 1}
    removed = edit(state, operation="remove", dish_id="D0003")
    assert removed["constraints"] == cart["constraints"]
    assert not edit(state, operation="start_new_order")["constraints"]["exclude_allergens"]

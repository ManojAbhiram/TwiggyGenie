"""Exercise the shipping catalogue through the same service interface used by MCP."""

import asyncio
import json
from copy import deepcopy

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import db, seed
from app.errors import Problem
from app.operations import operate
from app.services import commerce
from app.services.rules import eta_minutes


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    restaurants, dishes = seed.read_release()
    commerce.load_catalogue(restaurants, dishes)
    return restaurants, dishes


def owner(**changes):
    profile = {
        "city": "Bengaluru",
        "address": "Home",
        "lat": 12.968013,
        "lng": 77.587095,
        "diet": "veg",
        "allergens": [],
        "budget": None,
    }
    return {"profile": {**profile, **changes}}


def call(state, tool, **params):
    result = commerce.execute(state, tool, params)
    commerce.OUTPUTS[tool].model_validate(result)
    assert json.loads(json.dumps(state)) == state
    return result


def reject(code, state, tool, **params):
    with pytest.raises(Problem) as info:
        call(state, tool, **params)
    assert info.value.code == code
    return info.value.details


def checkout(state):
    review = call(state, "preview_order")
    return call(state, "place_order", confirmation_id=review["confirmation_id"])


def batch(revision, *ids, **args):
    return {
        "operation": "add_many",
        "expected_revision": revision,
        "items": [{"dish_id": key} for key in ids],
        **args,
    }


def restrict(state, **limits):
    return call(
        state,
        "add_to_cart",
        operation="restrict",
        expected_revision=state.get("revision", 0),
        constraints=limits,
    )


def test_atomic_batch_merges_quantities_once_and_validates_whole_total():
    s = owner(budget=1000)
    call(s, "add_to_cart", dish_id="D0001")
    edit = batch(1, "D0001", "D0004", constraints={"exclude_allergens": ["peanuts"]})
    cart = call(s, "add_to_cart", **edit)
    assert cart["revision"] == 2 and cart["total"] == 972
    assert s["lines"] == {"D0001": 2, "D0004": 1}
    assert cart["constraints"]["exclude_allergens"] == ["peanut"]
    reject("STALE_CART", s, "add_to_cart", **edit)
    info = reject("BUDGET_EXCEEDED", s, "add_to_cart", **batch(2, "D0001", "D0004"))
    assert info["proposed_total"] == 1601 and not info["lines_changed"]
    assert call(s, "view_cart")["lines"] == cart["lines"]


@pytest.mark.parametrize(
    ("second", "reason"),
    [
        ("D0002", "DIET_CONFLICT"),
        ("D9999", "DISH_NOT_FOUND"),
        ("D2114", "RESTAURANT_CONFLICT"),
        ("D0010", "ALLERGEN_CONFLICT"),
    ],
)
def test_no_partial_batch_or_mixed_replacement_proposal(second, reason):
    s = owner()
    restrict(s, exclude_allergens=["peanut"])
    cart = call(s, "add_to_cart", dish_id="D0001")
    review = call(s, "preview_order")
    result = reject(reason, s, "add_to_cart", **batch(2, "D0005", second))
    assert result["approval_retired"] and not result["lines_changed"]
    assert call(s, "view_cart") == cart
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=review["confirmation_id"])


def test_batch_quantity_limit_counts_existing_lines_and_cannot_partially_add():
    s = owner()
    call(s, "add_to_cart", dish_id="D0001", quantity=100)
    reject("QUANTITY_EXCEEDED", s, "add_to_cart", **batch(1, "D0004", "D0001"))
    assert s["lines"] == {"D0001": 100} and s["revision"] == 1


def test_rejected_batch_keeps_strict_cap_and_pending_budget_cannot_authorize_a_replacement():
    s = owner(budget=900)
    call(s, "add_to_cart", dish_id="D0001")
    first = batch(1, "D0004", constraints={"max_total": 629, "inclusive": False})
    info = reject("BUDGET_EXCEEDED", s, "add_to_cart", **first)
    assert info["cart_changed"] and not info["lines_changed"]
    offer = call(s, "view_cart")["proposal"]
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        operation="replace_restaurant",
        lines=[{"dish_id": "D2114"}],
        decision_id=offer["decision_id"],
        expected_revision=2,
    )
    reject("BUDGET_EXCEEDED", s, "add_to_cart", **batch(2, "D0004"))
    assert s["lines"] == {"D0001": 1}


def test_hard_spice_limit_sticks_across_cart_edits_and_read_only_menu_calls(monkeypatch):
    s = owner()
    restrict(s, max_spice=2)
    reject("SPICE_CONFLICT", s, "add_to_cart", **batch(1, "D0001", constraints={"max_spice": 5}))
    call(s, "add_to_cart", dish_id="D0004")
    preview = call(s, "preview_order")
    monkeypatch.setattr(commerce, "time", lambda: preview["expires_at"] + 1)
    before = deepcopy(s)
    assert not call(s, "search_restaurants", query="D0001", max_spice=5)["restaurants"]
    menu = call(s, "get_menu", restaurant_id="R001", max_spice=5)
    assert menu["dishes"][0]["reason"] == "SPICE_CONFLICT"
    assert s == before
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=preview["confirmation_id"])
    reject(
        "SPICE_CONFLICT",
        s,
        "add_to_cart",
        expected_revision=2,
        operation="swap",
        previous_dish_id="D0004",
        dish_id="D0001",
        constraints={"max_spice": 5},
    )
    call(s, "add_to_cart", operation="start_new_order", expected_revision=2)
    assert call(s, "add_to_cart", dish_id="D0001")["total"] == 343


def test_batch_switch_requires_the_whole_proposal_and_rechecks_restrictions():
    s = owner()
    call(s, "add_to_cart", dish_id="D0001")
    edit = batch(1, "D2114", "D2101")
    edit["items"][1]["quantity"] = 2
    proposed = reject("RESTAURANT_CONFLICT", s, "add_to_cart", **edit)
    assert proposed["lines"] == [
        {"dish_id": "D2114", "quantity": 1},
        {"dish_id": "D2101", "quantity": 2},
    ]
    assert s["lines"] == {"D0001": 1}
    accept = {
        "operation": "replace_restaurant",
        "expected_revision": 1,
        "decision_id": proposed["decision_id"],
    }
    reject("STALE_DECISION", s, "add_to_cart", **accept, lines=proposed["lines"][:1])
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        operation="replace_restaurant",
        expected_revision=1,
        lines=proposed["lines"][:1],
    )
    current = restrict(s, max_total=600)
    assert not current["proposal"] and current["revision"] == 2
    accept["expected_revision"] = 2
    reject("STALE_DECISION", s, "add_to_cart", **accept, lines=proposed["lines"])
    del accept["decision_id"]
    reject("STALE_DECISION", s, "add_to_cart", **accept, lines=proposed["lines"])
    renewed = reject("RESTAURANT_CONFLICT", s, "add_to_cart", **{**edit, "expected_revision": 2})
    reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        **accept,
        lines=renewed["lines"],
        decision_id=renewed["decision_id"],
    )
    assert s["lines"] == {"D0001": 1}


def test_restrict_even_when_empty_then_reduce_multiple_ineligible_lines():
    from app.api.groups import active

    s = owner(allergens=["soy"])
    initial = restrict(s, exclude_allergens=["peanuts"], diet="veg", max_eta=55)
    assert not initial["lines"] and initial["revision"] == 1
    reject("ALLERGEN_CONFLICT", s, "add_to_cart", **batch(1, "D0001", "D0010"))
    assert not call(s, "view_cart")["lines"]
    edit = batch(1, "D0003", "D0004")
    edit["items"][1]["quantity"] = 2
    call(s, "add_to_cart", **edit)
    s["group"] = {"revision": 2, "expires_at": 10**11, "decision_version": 0}
    assert active(s)
    blocked = restrict(s, exclude_allergens=["wheat"], max_total=300, max_eta=60)
    assert not active(s)
    assert blocked["total"] == 915 and len(blocked["warnings"]) == 2
    assert blocked["constraints"]["exclude_allergens"] == ["gluten", "peanut", "soy"]
    assert blocked["constraints"]["max_eta"] == 55
    reject("ALLERGEN_CONFLICT", s, "preview_order")
    reduced = call(s, "add_to_cart", operation="set", expected_revision=3, dish_id="D0004", quantity=1)
    assert reduced["total"] == 629 and len(reduced["warnings"]) == 2
    reject(
        "ALLERGEN_CONFLICT",
        s,
        "add_to_cart",
        operation="set",
        expected_revision=4,
        dish_id="D0004",
        quantity=2,
    )
    for revision, dish_id in [(4, "D0003"), (5, "D0004")]:
        current = call(s, "add_to_cart", operation="remove", expected_revision=revision, dish_id=dish_id)
        assert current["constraints"] == blocked["constraints"]
    assert not current["lines"] and not current["warnings"]
    reject("ALLERGEN_CONFLICT", s, "add_to_cart", dish_id="D0003", constraints={"exclude_allergens": []})
    call(s, "add_to_cart", dish_id="D0005")
    assert checkout(s)["total"] == 286


def test_restrict_clamps_budget_without_creating_or_reviving_permission():
    s = owner(budget=350)
    call(s, "add_to_cart", dish_id="D0001")
    offer = reject("BUDGET_EXCEEDED", s, "add_to_cart", dish_id="D0001")
    lower = restrict(s, max_total=343, inclusive=False)
    assert lower["warnings"] and lower["proposal"] is None
    old = {"operation": "approve_budget", "amount": 686, "decision_id": offer["decision_id"]}
    reject("STALE_DECISION", s, "add_to_cart", **old, expected_revision=2)
    for cap in (343, 900):
        updated = restrict(s, max_total=cap, inclusive=True)
        assert updated["budget"] == 343 and not updated["constraints"]["inclusive"]
        assert updated["proposal"] is None
    reject("BUDGET_EXCEEDED", s, "preview_order")
    change = reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        operation="set_constraints",
        constraints={"max_total": 700, "inclusive": False},
        expected_revision=4,
    )
    approved = call(
        s,
        "add_to_cart",
        operation="approve_budget",
        expected_revision=4,
        amount=700,
        decision_id=change["decision_id"],
    )
    assert approved["budget"] == 700 and not approved["constraints"]["inclusive"]
    assert not approved["warnings"]
    assert restrict(s, max_total=300)["warnings"]
    assert restrict(s, max_total=700)["budget"] == 300
    reject("BUDGET_EXCEEDED", s, "preview_order")


def test_conflicting_restrictions_cannot_drop_safety_rules_or_revive_an_order():
    s = owner(diet="nonveg")
    call(s, "add_to_cart", dish_id="D0002", constraints={"diet": "nonveg", "min_spice": 4})
    preview = call(s, "preview_order")
    current = restrict(s, diet="veg", max_spice=2, max_total=250, exclude_allergens=["cashew"])
    limits = current["constraints"]
    assert limits["incompatible_diets"] == ["nonveg", "veg"]
    assert limits["max_spice"] == 2 and limits["min_spice"] == 4
    assert limits["exclude_allergens"] == ["tree_nut"] and limits["max_total"] == 250
    assert len(current["warnings"]) == 3 and not current["preview"]
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=preview["confirmation_id"])
    reject("MEAL_DIET_CONFLICT", s, "preview_order")
    reject("MEAL_DIET_CONFLICT", s, "add_to_cart", **batch(2, "D0001", "D0004"))
    assert call(s, "search_restaurants")["total"] == 0
    assert not any(d["available"] for d in call(s, "get_menu", restaurant_id="R001")["dishes"])


def test_unverified_exclusion_retires_second_approval_until_new_meal():
    s = owner()
    payload = batch(0, "D0001", "D0004")
    payload["items"][0]["quantity"] = 5
    call(s, "add_to_cart", **payload)
    preview = call(s, "preview_order")
    challenge = call(s, "place_order", confirmation_id=preview["confirmation_id"])
    assert challenge["status"] == "awaiting_second_approval"
    result = restrict(s, unverified_exclusion=True)
    assert result["warnings"] and not result["preview"] and not result["proposal"]
    reject(
        "STALE_PREVIEW",
        s,
        "place_order",
        confirmation_id=preview["confirmation_id"],
        challenge_id=challenge["challenge_id"],
    )
    assert call(s, "track_order", action_id=preview["action_id"])["status"] == "unplaced"
    for revision, dish_id in [(2, "D0001"), (3, "D0004")]:
        current = call(s, "add_to_cart", operation="remove", expected_revision=revision, dish_id=dish_id)
        assert current["warnings"]
    reject("UNVERIFIED_EXCLUSION", s, "preview_order")
    reject("UNVERIFIED_EXCLUSION", s, "add_to_cart", dish_id="D0001")
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        operation="replace_restaurant",
        expected_revision=4,
        lines=[{"dish_id": "D2114"}],
    )
    assert call(s, "search_restaurants")["total"] == 0
    reset = call(s, "add_to_cart", operation="start_new_order", expected_revision=4)
    assert not reset["warnings"] and not reset["constraints"].get("unverified_exclusion")
    call(s, "add_to_cart", dish_id="D0001")
    assert checkout(s)["total"] == 343


async def test_batch_and_restriction_idempotency_with_real_receipts(tmp_path, monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "cart.sqlite").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "sqlite", True)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(db.meta.create_all)
            await conn.execute(db.users.insert().values(id="owner", state=owner()))

        async def write(body):
            return await operate("owner", "add_to_cart", body)

        addition = batch(0, "D0001", "D0004", request_id="two-items")
        first, replay = await asyncio.gather(write(addition), write(addition))
        assert first == replay and first["total"] == 629 and first["revision"] == 1
        with pytest.raises(Problem) as conflict:
            await write(batch(1, "D0005", request_id="two-items"))
        assert conflict.value.code == "REQUEST_CONFLICT"
        limit = {
            "operation": "restrict",
            "expected_revision": 1,
            "constraints": {"exclude_allergens": ["gluten"]},
            "request_id": "new-limit",
        }
        restricted = await write(limit)
        assert restricted["revision"] == 2 and restricted["warnings"]
        assert await write(limit) == restricted
        for _ in range(2):
            with pytest.raises(Problem) as denied:
                await write(batch(2, "D0001", "D0005", request_id="blocked"))
            assert denied.value.code == "ALLERGEN_CONFLICT"
        assert await operate("owner", "view_cart", {}) == restricted
    finally:
        await engine.dispose()


def test_replacement_keeps_pending_meal_cap():
    state = owner()
    call(state, "add_to_cart", dish_id="D0001")
    offer = reject(
        "RESTAURANT_CONFLICT",
        state,
        "add_to_cart",
        dish_id="D2114",
        constraints={"max_total": 300, "inclusive": False},
    )
    pending = call(state, "view_cart")
    assert pending["total"] == 343 and pending["budget"] == 300 and pending["warnings"]
    assert pending["revision"] == offer["revision"] == 2
    new = call(
        state,
        "add_to_cart",
        operation="replace_restaurant",
        lines=offer["lines"],
        decision_id=offer["decision_id"],
        expected_revision=offer["revision"],
    )
    assert new["total"] == 272 and new["budget"] == 300
    reject(
        "BUDGET_EXCEEDED",
        state,
        "add_to_cart",
        operation="set",
        dish_id="D2114",
        quantity=2,
        expected_revision=new["revision"],
    )


def test_public_contract_and_fixture(catalogue):
    assert len(commerce.INPUTS) == 8 and commerce.INPUTS.keys() == commerce.OUTPUTS.keys()
    for schema in [*commerce.INPUTS.values(), *commerce.OUTPUTS.values()]:
        assert schema.model_json_schema()["type"] == "object"
    s = owner(budget=500)
    cart = call(s, "view_cart")
    assert not cart["lines"] and cart["budget"] == 500 and cart["revision"] == 0
    restaurant = call(s, "get_menu", restaurant_id="R001")
    assert "description" not in restaurant["restaurant"]
    assert len(restaurant["dishes"]) == 25
    dosa = restaurant["dishes"][0]
    assert (dosa["id"], dosa["price"], dosa["name"]) == ("D0001", 343, "Mysore Masala Dosa")
    cart = call(s, "add_to_cart", dish_id=dosa["id"])
    assert cart["total"] == 343 and cart["lines"][0]["quantity"] == 1
    reject("STALE_PREVIEW", s, "place_order", confirmation_id="invented")
    receipt = checkout(s)
    assert receipt["total"] == 343 and receipt["status"] == "PLACED"
    assert call(s, "track_order", order_id=receipt["order_id"]) == receipt
    assert call(s, "view_cart")["lines"] == []


@pytest.mark.parametrize(
    ("dish_id", "profile", "blocked"),
    [
        ("D0002", {}, "DIET_CONFLICT"),
        ("D0010", {"allergens": ["peanuts"]}, "ALLERGEN_CONFLICT"),
        ("D0003", {"diet": "jain", "allergens": ["gluten"]}, "ALLERGEN_CONFLICT"),
        ("D0005", {"diet": "jain", "allergens": ["gluten"]}, None),
        ("D0159", {"diet": "eggetarian"}, None),
        ("D0002", {"diet": "eggetarian"}, "DIET_CONFLICT"),
        ("D0305", {"diet": "nonveg"}, "RESTAURANT_CLOSED"),
        ("D0001", {"city": "Mumbai"}, "CITY_MISMATCH"),
        ("D9999", {}, "DISH_NOT_FOUND"),
    ],
)
def test_eligibility(dish_id, profile, blocked):
    s = owner(**profile)
    if blocked:
        reject(blocked, s, "add_to_cart", dish_id=dish_id)
        assert not call(s, "view_cart")["lines"]
    else:
        assert call(s, "add_to_cart", dish_id=dish_id)["lines"][0]["dish_id"] == dish_id


def test_menu_ids_allergen_zero_and_discovery(catalogue):
    s = owner(allergens=["tree nuts"])
    menu = call(s, "get_menu", restaurant_id="R001")["dishes"]
    assert menu[2]["name"] == menu[3]["name"] and menu[2]["id"] != menu[3]["id"]
    assert menu[3]["available"] is False and menu[3]["reason"] == "ALLERGEN_CONFLICT"
    mild = call(s, "search_restaurants", max_spice=0)
    assert mild["total"] > 0
    assert all(d["spice_level"] == 0 for r in mild["restaurants"] for d in r["dishes"])
    assert call(s, "search_restaurants", query="R001")["restaurants"][0]["id"] == "R001"
    assert call(s, "search_restaurants", query="D0001")["restaurants"][0]["dishes"][0]["id"] == "D0001"
    assert call(s, "search_restaurants", query="Chaat Hub 1")["restaurants"][0]["id"] == "R001"
    chicken = call(owner(diet="nonveg", city="Mumbai"), "search_restaurants", query="chicken biryani")
    assert chicken["total"] > 0
    assert all("Chicken Biryani" in d["name"] for r in chicken["restaurants"] for d in r["dishes"])
    first = call(s, "search_restaurants", limit=2)
    second = call(s, "search_restaurants", limit=2, offset=2)
    assert first["has_more"] and first["total"] == second["total"]
    assert {r["id"] for r in first["restaurants"]}.isdisjoint({r["id"] for r in second["restaurants"]})
    for r in catalogue[0]:
        current = owner(city=r["city"])
        returned = call(current, "get_menu", restaurant_id=r["id"])
        assert len(returned["dishes"]) == 25
        assert "description" not in returned["restaurant"]
        assert r["description"] not in json.dumps(returned)


def test_discovery_has_no_implicit_cart_effects():
    s = owner(allergens=["peanut"])
    before = deepcopy(s)
    result = call(
        s,
        "search_restaurants",
        max_price=299,
        max_eta=30,
        min_spice=3,
        quantity=1,
        exclude_allergens=["eggs"],
    )
    assert result["restaurants"]
    for restaurant in result["restaurants"]:
        for dish in restaurant["dishes"]:
            assert dish["spice_level"] >= 3 and dish["price"] < 300 and dish["eta_minutes"] <= 30
            assert dish["veg_type"] == "veg" and not {"egg", "peanut"} & set(dish["allergens"])
    assert s == before
    assert call(owner(allergens=["soy"]), "search_restaurants", cuisine="Chinese")["total"] == 0
    assert call(owner(city="Pune"), "search_restaurants", query="paneer biryani")["total"] == 0
    assert call(s, "search_restaurants", query="Spice House 7")["total"] == 0
    reject("RESTAURANT_NOT_FOUND", s, "get_menu", restaurant_id="R999")


def test_delivery_point_and_eta():
    assert eta_minutes(10, (0, 0), (0, 0)) == 10
    s = owner(lat=None, lng=None)
    assert call(s, "get_menu", restaurant_id="R001")["dishes"][0]["eta_minutes"] is None
    reject("LOCATION_REQUIRED", s, "add_to_cart", dish_id="D2114")
    s = owner()
    reject("ETA_EXCEEDED", s, "add_to_cart", dish_id="D2114", constraints={"max_eta": 16})
    assert call(s, "view_cart")["constraints"]["max_eta"] == 16


def test_unchanged_amount_after_swap_still_invalidates_review():
    s = owner()
    cart = call(
        s,
        "add_to_cart",
        dish_id="D2114",
        constraints={
            "min_spice": 4,
            "max_total": 300,
            "inclusive": False,
            "max_eta": 30,
            "exclude_allergens": ["peanuts"],
        },
    )
    assert cart["eta_minutes"] == 17
    old = call(s, "preview_order")
    updated = call(
        s,
        "add_to_cart",
        operation="swap",
        previous_dish_id="D2114",
        dish_id="D2101",
        constraints={"min_spice": 0, "max_spice": 2},
        expected_revision=cart["revision"],
    )
    assert updated["eta_minutes"] == 20
    assert updated["constraints"]["exclude_allergens"] == ["peanut"]
    assert updated["constraints"]["max_eta"] == 30
    assert not updated["constraints"]["inclusive"]
    assert updated["total"] == old["total"] == 272
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=old["confirmation_id"])
    assert call(s, "track_order", action_id=old["action_id"])["status"] == "unplaced"
    assert checkout(s)["lines"][0]["dish_id"] == "D2101"
    assert call(s, "view_cart")["budget"] is None


@pytest.mark.parametrize(
    "edit",
    [
        {"operation": "set", "dish_id": "D0001", "quantity": 1},
        {"dish_id": "D0001", "quantity": False},
        {"dish_id": "D0001", "quantity": 1.2},
        {"dish_id": "D0001", "quantity": 101},
        {"dish_id": "D0001", "quantity": 0},
        {"dish_id": "D0001", "user_id": 12},
        {"dish_id": "D0001", "total": 1},
        {"dish_id": "D0001", "constraints": {"max_total": None}},
        {"dish_id": "D0001", "constraints": {"exclude_allergens": ["invented"]}},
        {"operation": "set_constraints", "constraints": {}, "expected_revision": 1},
        {"operation": "restrict", "constraints": {"exclude_allergens": ["peanut"]}},
        {
            "operation": "restrict",
            "constraints": {"unverified_exclusion": False},
            "expected_revision": 1,
        },
        {"operation": "restrict", "constraints": {"unverified_exclusion": 1}, "expected_revision": 1},
        {"operation": "restrict", "expected_revision": 1},
        {"operation": "add_many", "items": [{"dish_id": "D0001"}]},
        batch(1),
        batch(1, "D0001", "D0001"),
        batch(1, "D0001", lines=[{"dish_id": "D0001"}]),
        batch(1, items=[{"dish_id": "D0001", "quantity": 0}]),
        batch(1, items=[{"dish_id": "D0001", "price": 1}]),
        {"operation": "remove", "dish_id": "D0001", "quantity": 1, "expected_revision": 1},
    ],
)
def test_malformed_does_not_retire_approval(edit):
    s = owner()
    call(s, "add_to_cart", dish_id="D0001")
    call(s, "preview_order")
    before = deepcopy(s)
    reject("INVALID_ARGUMENTS", s, "add_to_cart", **edit)
    reject("STALE_CART", s, "add_to_cart", dish_id="D0001", expected_revision=0)
    assert s == before


def test_failed_first_add_persists_cap_without_cart_lines():
    s = owner()
    details = reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        dish_id="D0001",
        constraints={"max_total": 300, "inclusive": False},
    )
    assert details["cart_changed"] and not details["lines_changed"]
    assert not call(s, "view_cart")["lines"]
    reject("BUDGET_EXCEEDED", s, "add_to_cart", dish_id="D0001")
    assert all(
        d["price"] < 300 for r in call(s, "search_restaurants")["restaurants"] for d in r["dishes"]
    )
    updated = call(s, "add_to_cart", operation="start_new_order", expected_revision=1)
    assert updated["budget"] is None


def test_higher_cap_keeps_first_add_restrictions_and_strict_boundary():
    s = owner(budget=200)
    info = reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        dish_id="D0010",
        constraints={"max_total": 343, "inclusive": False, "exclude_allergens": ["peanuts"]},
    )
    pending = call(s, "view_cart")
    assert pending["budget"] == 200 and pending["constraints"]["exclude_allergens"] == ["peanut"]
    assert info["cart_changed"] and not info["lines_changed"]
    assert info["revision"] == pending["proposal"]["revision"] == 1
    approved = call(
        s,
        "add_to_cart",
        operation="approve_budget",
        amount=343,
        expected_revision=info["revision"],
        decision_id=info["decision_id"],
    )
    assert not approved["constraints"]["inclusive"] and not approved["lines"]
    reject("ALLERGEN_CONFLICT", s, "add_to_cart", dish_id="D0010")
    reject("BUDGET_EXCEEDED", s, "add_to_cart", dish_id="D0001")


def test_higher_cap_cannot_authorize_an_existing_line_with_a_newly_excluded_allergen():
    s = owner(budget=300, diet="nonveg")
    call(s, "add_to_cart", dish_id="D0010")
    old = call(s, "preview_order")
    info = reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        dish_id="D0001",
        constraints={"max_total": 700, "diet": "veg", "exclude_allergens": ["peanut"]},
    )
    assert info["approval_retired"] and info["revision"] == old["revision"] + 1
    approved = call(
        s,
        "add_to_cart",
        operation="approve_budget",
        amount=700,
        expected_revision=info["revision"],
        decision_id=info["decision_id"],
    )
    assert approved["constraints"]["diet"] == "veg"
    assert approved["total"] == old["total"] and approved["warnings"]
    reject("ALLERGEN_CONFLICT", s, "preview_order")
    call(s, "add_to_cart", operation="remove", dish_id="D0010", expected_revision=approved["revision"])
    reject("DIET_CONFLICT", s, "add_to_cart", dish_id="D0002")
    assert call(s, "add_to_cart", dish_id="D0001")["total"] == 343


def test_rejected_edit_cannot_restore_approval_or_apply_higher_amount():
    s = owner(budget=300)
    call(s, "add_to_cart", dish_id="D2114")
    old = call(s, "preview_order")
    change = {
        "operation": "set",
        "dish_id": "D2114",
        "quantity": 2,
        "expected_revision": old["revision"],
    }
    info = reject("BUDGET_EXCEEDED", s, "add_to_cart", **change)
    assert info["approval_retired"] and info["proposed_total"] == 544 and not info["cart_changed"]
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=old["confirmation_id"])
    answer = {
        "operation": "approve_budget",
        "decision_id": info["decision_id"],
        "expected_revision": info["revision"],
    }
    reject("STALE_DECISION", s, "add_to_cart", **answer, amount=600)
    allowed = call(s, "add_to_cart", **answer, amount=544)
    assert allowed["total"] == 272 and allowed["budget"] == 544 and not allowed["preview"]
    assert not commerce.orders(s)
    change["expected_revision"] = allowed["revision"]
    assert call(s, "add_to_cart", **change)["total"] == 544
    assert checkout(s)["total"] == 544
    assert call(s, "view_cart")["budget"] == 300


def test_equal_strict_to_inclusive_needs_explicit_authority():
    s = owner()
    call(
        s,
        "add_to_cart",
        operation="set_constraints",
        expected_revision=0,
        constraints={"max_total": 343, "inclusive": False},
    )
    reject("BUDGET_EXCEEDED", s, "add_to_cart", dish_id="D0001")
    info = reject(
        "BUDGET_EXCEEDED",
        s,
        "add_to_cart",
        operation="set_constraints",
        expected_revision=1,
        constraints={"max_total": 343, "inclusive": True},
    )
    call(
        s,
        "add_to_cart",
        operation="approve_budget",
        amount=343,
        expected_revision=1,
        decision_id=info["decision_id"],
    )
    assert call(s, "add_to_cart", dish_id="D0001")["total"] == 343


@pytest.mark.parametrize("kind", ["replace_restaurant", "approve_budget"])
def test_proposal_requires_current_decision_even_at_same_revision(monkeypatch, kind):
    state = owner(budget=500)
    call(state, "add_to_cart", dish_id="D0001")
    if kind == "replace_restaurant":
        offer = reject("RESTAURANT_CONFLICT", state, "add_to_cart", dish_id="D2114")
        change = {"lines": offer["lines"]}
    else:
        offer = reject("BUDGET_EXCEEDED", state, "add_to_cart", dish_id="D0005")
        change = {"amount": offer["proposed_total"]}
    command = {"operation": kind, "expected_revision": offer["revision"], **change}
    pending = call(state, "view_cart")
    for extra in ({}, {"decision_id": "not-current"}):
        reject("STALE_DECISION", state, "add_to_cart", **command, **extra)
        assert call(state, "view_cart") == pending
    monkeypatch.setattr(commerce, "time", lambda: pending["proposal"]["expires_at"])
    for extra in ({}, {"decision_id": offer["decision_id"]}):
        reject("STALE_DECISION", state, "add_to_cart", **command, **extra)
        cart = call(state, "view_cart")
        assert cart["proposal"] is None
        assert cart["lines"] == pending["lines"] and cart["budget"] == 500


def test_switch_restaurant_all_or_nothing():
    s = owner()
    call(s, "add_to_cart", dish_id="D0001")
    call(s, "add_to_cart", dish_id="D0004")
    before = call(s, "preview_order")
    cmd = {"operation": "replace_restaurant", "expected_revision": 2}
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        **cmd,
        lines=[{"dish_id": "D2114"}, {"dish_id": "D0001"}],
    )
    assert call(s, "view_cart")["preview"] == before["preview"]
    reject("DISH_NOT_FOUND", s, "add_to_cart", dish_id="D9999")
    assert call(s, "view_cart")["lines"] == before["lines"]
    assert call(s, "view_cart")["preview"] is None
    ineligible = reject("RESTAURANT_CONFLICT", s, "add_to_cart", dish_id="D2121")
    reject(
        "DIET_CONFLICT",
        s,
        "add_to_cart",
        **cmd,
        lines=ineligible["lines"],
        decision_id=ineligible["decision_id"],
    )
    assert call(s, "view_cart")["lines"] == before["lines"]
    info = reject("RESTAURANT_CONFLICT", s, "add_to_cart", dish_id="D2114", quantity=2)
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        **cmd,
        lines=[{"dish_id": "D2101"}],
        decision_id=info["decision_id"],
    )
    switched = call(s, "add_to_cart", **cmd, lines=info["lines"], decision_id=info["decision_id"])
    assert switched["total"] == 544 and switched["restaurant"]["id"] == "R085"
    reject(
        "STALE_DECISION",
        s,
        "add_to_cart",
        operation="replace_restaurant",
        expected_revision=switched["revision"],
        lines=info["lines"],
        decision_id=info["decision_id"],
    )


def test_exactly_two_thousand():
    s = owner(city="Pune", diet="nonveg")
    call(s, "add_to_cart", dish_id="D0101", quantity=10)
    call(s, "add_to_cart", dish_id="D0106", quantity=5)
    order = checkout(s)
    assert order["total"] == 2000 and order["status"] == "PLACED"


def test_second_approval_distinct_even_between_identical_orders():
    s = owner()
    for _ in range(2):
        call(s, "add_to_cart", dish_id="D0001", quantity=5)
        call(s, "add_to_cart", dish_id="D0004")
        first = call(s, "preview_order")
        approve = {"confirmation_id": first["confirmation_id"]}
        assert first["total"] == 2001
        n = len(commerce.orders(s))
        second = call(s, "place_order", **approve, decision_id=first["decision_id"])
        assert second["status"] == "awaiting_second_approval"
        assert second["decision_id"] != first["decision_id"] and second["challenge_id"]
        reject("STALE_PREVIEW", s, "place_order", **approve)
        reject(
            "STALE_PREVIEW",
            s,
            "place_order",
            **approve,
            challenge_id=second["challenge_id"],
            decision_id=first["decision_id"],
        )
        reject("STALE_PREVIEW", s, "place_order", **approve, challenge_id="wrong")
        assert len(commerce.orders(s)) == n
        assert (
            call(s, "track_order", action_id=first["action_id"])["status"] == "awaiting_second_approval"
        )
        approve.update(challenge_id=second["challenge_id"], decision_id=second["decision_id"])
        order = call(s, "place_order", **approve)
        reject("STALE_PREVIEW", s, "place_order", **approve)
        assert call(s, "track_order", action_id=first["action_id"])["order_id"] == order["order_id"]
    assert len({item["order_id"] for item in commerce.orders(s)}) == 2


def test_expiry_decline_new_review_and_profile_changes(monkeypatch):
    s = owner()
    call(s, "add_to_cart", dish_id="D0001")
    call(s, "add_to_cart", dish_id="D0004")
    old = call(s, "preview_order")
    latest = call(s, "preview_order")
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=old["confirmation_id"])
    reject(
        "STALE_PREVIEW",
        s,
        "preview_order",
        action="decline",
        confirmation_id=latest["confirmation_id"],
        decision_id=old["decision_id"],
    )
    call(s, "preview_order", action="decline", confirmation_id=latest["confirmation_id"])
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=latest["confirmation_id"])
    expiring = call(s, "preview_order")
    monkeypatch.setattr(commerce, "time", lambda: expiring["expires_at"])
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=expiring["confirmation_id"])
    assert call(s, "track_order", action_id=expiring["action_id"])["reason"] == "expired"
    latest = call(s, "preview_order")
    s["profile"]["allergens"] = ["gluten", "tree_nut"]
    commerce.invalidate(s, profile_changed=True)
    reject("STALE_PREVIEW", s, "place_order", confirmation_id=latest["confirmation_id"])
    reject("ALLERGEN_CONFLICT", s, "preview_order")
    cart = call(s, "add_to_cart", operation="remove", dish_id="D0001", expected_revision=3)
    assert cart["warnings"]
    assert not call(s, "add_to_cart", operation="remove", dish_id="D0004", expected_revision=4)["lines"]


def test_tracking_and_cancellation_cutoff(monkeypatch):
    s, other = owner(), owner()
    monkeypatch.setenv("TWIGGY_MINUTE_SECONDS", "1")
    for _ in range(2):
        call(s, "add_to_cart", dish_id="D0001")
        checkout(s)
    first, second = commerce.orders(s)
    oid = first["order_id"]
    reject("ORDER_NOT_FOUND", other, "track_order", order_id=oid)
    reject("ORDER_NOT_FOUND", other, "cancel_order", order_id=oid)
    reject("ACTION_NOT_FOUND", other, "track_order", action_id=first["action_id"])
    cancelled = call(s, "cancel_order", order_id=second["order_id"])
    assert cancelled["status"] == "CANCELLED"
    for step in s["orders"][oid]["schedule"]:
        monkeypatch.setattr(commerce, "time", lambda timestamp=step["at"]: timestamp)
        status = call(s, "track_order", order_id=oid)
        assert status["status"] == step["status"]
        if step["at"] >= first["cancel_until"]:
            reject("TOO_LATE_TO_CANCEL", s, "cancel_order", order_id=oid)
    assert call(s, "track_order", order_id=second["order_id"])["status"] == "CANCELLED"

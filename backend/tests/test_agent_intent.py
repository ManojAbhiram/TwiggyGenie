"""Intent parsing is deterministic and independent of the catalogue, account and model."""

import pytest

from app.agent.intent import interpret


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("order D0001 and D0005", [("D0001", 1), ("D0005", 1)]),
        ("order two spicy dosas and three idlis", [("dosa", 2), ("idli", 3)]),
        ("add two D0001, D0005 ×3 and one D0006", [("D0001", 2), ("D0005", 3), ("D0006", 1)]),
        ("2xD0001 + D0005x3", [("D0001", 2), ("D0005", 3)]),
        ("D0001 x2 + D0005 x3", [("D0001", 2), ("D0005", 3)]),
        ("order D0001 and D0005, two each", [("D0001", 2), ("D0005", 2)]),
        (
            "order 2 plates of masala dosa and 3 portions of idli sambar",
            [("masala dosa", 2), ("idli sambar", 3)],
        ),
        ("I want a Mysore Masala Dosa and two idlis", [("mysore masala dosa", 1), ("idli", 2)]),
        ("add one D0001 with a medu vada", [("D0001", 1), ("medu vada", 1)]),
        ("do dosa aur teen idli order kar do", [("dosa", 2), ("idli", 3)]),
        ("Mujhe ek masala dosa aur do idli chahiye", [("masala dosa", 1), ("idli", 2)]),
        ("D0001 aur D0005 add karo", [("D0001", 1), ("D0005", 1)]),
    ],
)
def test_complete_item_list(message, expected):
    intent = interpret(message)
    assert intent.action == "order" and not intent.question
    assert [(item.dish_id or item.query, item.quantity) for item in intent.items] == expected
    assert not intent.dish_id and not intent.query
    assert all(item.action == "order" and not item.items for item in intent.items)


def test_order_wide_filters_and_restaurant_are_retained_on_every_item():
    intent = interpret("order two dosas and an idli from R001 under ₹1,000 without dairy or peanuts")
    assert not intent.question and intent.restaurant == "R001"
    assert intent.constraints == {
        "max_total": 1000,
        "inclusive": False,
        "exclude_allergens": ["dairy", "peanut"],
    }
    assert len(intent.items) == 2
    for item in intent.items:
        assert item.restaurant == "R001" and item.constraints == intent.constraints
        assert item.filters()["max_price"] == 999


@pytest.mark.parametrize(
    "message",
    [
        "order D0001 or D0005",
        "order dosa or idli without dairy",
        "D0001 ya D0005 order kar do",
        "order D0001 and something mysterious",
        "order D0001 and 2",
        "order D0001 and",
        "add the first and second one",
        "add two dosas and a fresh lime soda",
        "order D0001 from R001 and D0005 from R002",
        "order D0001 and 0 D0005",
        "order D0001 and 101 D0005",
        "order D0001 and -2 idlis",
        "order D0001 and 1.5 idlis",
        "order D0001 and 2 D0005 x 3",
        "order D0001 D0005",
        "order D0001 and D0005, no sesame",
        "order " + ", ".join(f"D{n:04}" for n in range(1, 27)),
    ],
)
def test_no_partial_list_on_ambiguous_or_unsupported_order(message):
    intent = interpret(message)
    assert intent.question.count("?") == 1 and not intent.items


@pytest.mark.parametrize(
    ("message", "constraints"),
    [
        ("I am allergic to gluten", {"exclude_allergens": ["gluten"]}),
        ("I have an allergy to wheat", {"exclude_allergens": ["gluten"]}),
        ("No dairy", {"exclude_allergens": ["dairy"]}),
        ("exclude peanuts from my meal", {"exclude_allergens": ["peanut"]}),
        ("I'm allergic to dairy and tree nuts", {"exclude_allergens": ["dairy", "tree_nut"]}),
        ("I can't tolerate shellfish", {"exclude_allergens": ["shellfish"]}),
        ("Mujhe doodh ki allergy hai", {"exclude_allergens": ["dairy"]}),
        ("Mujhe moongfali se allergy hai", {"exclude_allergens": ["peanut"]}),
        ("I am vegetarian", {"diet": "veg"}),
        ("No meat", {"diet": "veg"}),
        ("I don't eat meat", {"diet": "veg"}),
        ("Main Jain hoon", {"diet": "jain"}),
        ("budget under 300", {"max_total": 300, "inclusive": False}),
        ("change my budget to 500", {"max_total": 500, "inclusive": True}),
        ("Mera budget 300 hai", {"max_total": 300, "inclusive": True}),
    ],
)
def test_new_standalone_limit(message, constraints):
    intent = interpret(message)
    assert intent.restriction_only and intent.restriction_update and not intent.unverified_restriction
    assert intent.constraints == constraints and not intent.question


@pytest.mark.parametrize(
    "message",
    [
        "show me dosa under 300",
        "show veg dosa",
        "find a spicy lunch",
        "show dosa without peanuts",
        "show me D2114 under 300 without dairy",
        "Mujhe ₹300 se kam mein dosa dikhao",
    ],
)
def test_search_filters_do_not_rewrite_the_active_meal(message):
    intent = interpret(message)
    assert intent.action == "search" and intent.constraints
    assert not intent.restriction_update and not intent.restriction_only


@pytest.mark.parametrize(
    "message",
    [
        "I am allergic to gluten, show dosas",
        "show dosa, I'm vegetarian",
        "find idli, my budget is 350",
        "Mujhe doodh se allergy hai, idli dikhao",
    ],
)
def test_explicit_personal_disclosure_is_not_just_a_search_filter(message):
    intent = interpret(message)
    assert intent.restriction_update and not intent.restriction_only
    assert intent.constraints and not intent.question


@pytest.mark.parametrize(
    "message",
    [
        "I am allergic to sesame",
        "I can't have dairy and sesame",
        "no garlic",
        "I have a peanut and sesame allergy",
        "show me dosa, I am allergic to mustard",
        "Mujhe pyaz se allergy hai, dosa dikhao",
    ],
)
def test_unverified_personal_restrictions_are_distinct(message):
    intent = interpret(message)
    assert intent.unverified_restriction and intent.restriction_update and intent.question


@pytest.mark.parametrize("message", ["bina pyaz ke dosa chahiye", "order a dosa without garlic"])
def test_specific_unknown_ingredient_still_requires_clarification(message):
    intent = interpret(message)
    assert intent.question and not intent.unverified_restriction and not intent.restriction_update


@pytest.mark.parametrize(
    "message", ["D0001", "The dosa", "the first one", "idli please", "Mysore Masala Dosa (Special)"]
)
def test_bare_selection(message):
    intent = interpret(message)
    assert intent.bare_selection and intent.action == "search"


@pytest.mark.parametrize(
    "message",
    [
        "yes?",
        "haan?",
        "yes but wait",
        "yes only if it arrives in 15 minutes",
        "don't add D0001",
        "never remove D0001",
        "maybe order D0001",
        "show D0001",
        "D0001 order mat karo",
        "not yet",
    ],
)
def test_ambiguous_or_negative_is_never_approval_or_selection(message):
    intent = interpret(message)
    assert intent.action == "search" and not intent.bare_selection and not intent.items


@pytest.mark.parametrize("message", ["yes", "yes please", "haan", "haan ji", "haan, order place kar do"])
def test_exact_approval_preserved(message):
    assert interpret(message).action == "approve"


@pytest.mark.parametrize(
    ("text", "target", "quantity"),
    [
        ("change D0001 to two", "D0001", 2),
        ("make the dosa two", "dosa", 2),
        ("set quantity of D0001 to 3", "D0001", 3),
        ("change the quantity of my masala dosa to three plates", "masala dosa", 3),
        ("please increase D0005 to four", "D0005", 4),
        ("set D0001 quantity to 5", "D0001", 5),
        ("make the second one 3", 1, 3),
        ("set quantity to two", None, 2),
        ("D0001 ko do kar do", "D0001", 2),
    ],
)
def test_quantity_edit_with_explicit_line_or_ordinal(text, target, quantity):
    intent = interpret(text)
    assert intent.action == "set" and not intent.question
    assert (intent.dish_id or intent.query or intent.ordinal) == target
    assert intent.explicit_quantity and intent.quantity == quantity


@pytest.mark.parametrize(
    "text", ["remove the second one", "delete the second item", "dusra wala hata do"]
)
def test_remove_an_ordinal_item(text):
    intent = interpret(text)
    assert intent.action == "remove" and intent.ordinal == 1 and not intent.question


@pytest.mark.parametrize(
    "text",
    [
        "remove the first and second items",
        "change D0001 and D0005 to 2",
        "make D0001 101",
        "change D0001 to 0",
    ],
)
def test_no_partial_or_out_of_range_edit(text):
    intent = interpret(text)
    assert intent.question and not intent.items


@pytest.mark.parametrize(
    ("text", "excluded"),
    [
        ("Don't add anything with peanuts", ["peanut"]),
        ("don't include milk", ["dairy"]),
        ("do not add any dishes containing eggs or dairy", ["dairy", "egg"]),
        ("avoid dishes with gluten", ["gluten"]),
        ("I have a peanut allergy", ["peanut"]),
        ("I can't eat food made with shellfish", ["shellfish"]),
        ("avoid dishes that contain tree nuts", ["tree_nut"]),
    ],
)
def test_restriction_expressions(text, excluded):
    intent = interpret(text)
    assert intent.action == "search" and not intent.question
    assert intent.restriction_only and intent.restriction_update and not intent.unverified_restriction
    assert intent.constraints["exclude_allergens"] == excluded


@pytest.mark.parametrize(
    "text",
    [
        "Mujhe ₹300 se kam mein dosa dikhao",
        "order under 300 dosa",
        "show dosa under ₹300",
        "under ₹300 dosa 30 min mein chahiye",
    ],
)
def test_amount_before_dish_is_not_a_quantity(text):
    intent = interpret(text)
    assert not intent.question and intent.quantity == 1 and not intent.explicit_quantity
    assert intent.constraints["max_total"] == 300 and not intent.constraints["inclusive"]


def test_mixed_price_time_and_quantity():
    intent = interpret("order under ₹1200 two dosas and one idli in 30 minutes")
    assert not intent.question and [item.quantity for item in intent.items] == [2, 1]
    assert intent.constraints == {"max_total": 1200, "inclusive": False, "max_eta": 30}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Avoid peanuts in my food", {"exclude_allergens": ["peanut"]}),
        ("do not give me anything with peanuts", {"exclude_allergens": ["peanut"]}),
        ("only vegetarian food from now", {"diet": "veg"}),
        ("Only veg food and no chicken", {"diet": "veg"}),
    ],
)
def test_late_standalone_disclosures(text, expected):
    i = interpret(text)
    assert i.restriction_update and i.restriction_only and not i.unverified_restriction
    assert not i.question and i.constraints == expected


@pytest.mark.parametrize(
    "text,action,allergens",
    [
        ("cancel because I am allergic to gluten", "manage", ["gluten"]),
        ("track my order, I am allergic to peanuts", "track", ["peanut"]),
        ("Mera order kahan hai, mujhe doodh se allergy hai", "track", ["dairy"]),
    ],
)
def test_other_actions_preserve_disclosures(text, action, allergens):
    i = interpret(text)
    assert i.action == action and not i.restriction_only and i.restriction_update
    assert i.constraints == {"exclude_allergens": allergens}


@pytest.mark.parametrize(
    "text",
    [
        "I am allergic to sesame and I want a dosa",
        "track my order, I'm allergic to sesame",
        "cancel because I am allergic to mustard",
        "I'm vegetarian and allergic to chicken",
    ],
)
def test_personal_unknown_allergy_always_blocks(text):
    i = interpret(text)
    assert i.restriction_update and i.unverified_restriction and i.question


def test_mixed_allergy_keeps_all_known_exclusions():
    i = interpret("I have a peanut and sesame allergy")
    assert i.unverified_restriction and i.constraints["exclude_allergens"] == ["peanut"]


def test_negated_item_never_added():
    i = interpret("order D0001 and not D0002")
    assert i.question and not i.items


def test_prefix_and_spoken_multipliers():
    i = interpret("order 2 x D0001 and D0004 times 3")
    assert not i.question and [item.quantity for item in i.items] == [2, 3]


@pytest.mark.parametrize("time", ["under 1 min", "within 48 hours"])
def test_invalid_time_does_not_break_allergy_update(time):
    i = interpret(f"I'm allergic to peanuts, show dosa {time}")
    assert i.restriction_update and i.question and i.constraints == {"exclude_allergens": ["peanut"]}


@pytest.mark.parametrize(
    "text",
    [
        "order D0001 and hold the D0002",
        "order a dosa and hold the idli",
        "add D0001 but leave out D0002",
        "order D0001, omit D0005",
    ],
)
def test_withheld_items_require_clarification_before_any_add(text):
    intent = interpret(text)
    assert intent.question.count("?") == 1 and intent.question_hi and not intent.items


@pytest.mark.parametrize(
    "text",
    [
        "order one D0001 and half D0004",
        "order D0001 and a quarter of D0004",
        "order half a dosa and one idli",
        "order one and a half dosas",
        "order D0001 and ½ D0004",
        "order D0001 and .5 D0004",
        "ek dosa aur aadha idli order kar do",
    ],
)
def test_partial_portions_are_never_rounded_to_one(text):
    intent = interpret(text)
    assert intent.question.count("?") == 1 and intent.question_hi and not intent.items

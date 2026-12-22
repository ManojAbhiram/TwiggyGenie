"""Plan multi-dish requests with bounded MCP reads followed by a single cart edit."""

import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.services.rules import exceeds

from .intent import Intent

# Reserve calls for cart read, a restriction update or review retirement, the edit
# and checkout. An explicit ID list uses no search calls and is validated in commerce.
MAX_LOOKUPS = 4


@dataclass
class BasketPlan:
    items: list[dict] | None = None
    restaurants: list[str] | None = None
    problem: str = ""


def request_items(items: list[Intent]) -> list[dict]:
    return [
        {"dish_id": i.dish_id, "query": i.query, "quantity": i.quantity, "cuisine": i.cuisine}
        for i in items
    ]


def restaurant_reply(context: dict, reply: Intent) -> Intent | None:
    """Only resume an offered restaurant by ID, never a different free-form request."""
    draft = context.get("basket")
    if not draft or not re.fullmatch(r"(?:from )?r\d{3}(?: please)?", reply.text, re.IGNORECASE):
        return None
    if reply.restaurant not in draft["restaurants"]:
        return None
    return Intent(
        text=reply.text,
        action="order",
        restaurant=reply.restaurant,
        constraints=draft["constraints"],
        items=[
            Intent(text="", action="order", constraints=draft["constraints"], **row)
            for row in draft["items"]
        ],
    )


def combine(lines: list[tuple[str, int]]) -> BasketPlan:
    quantities = Counter()
    for dish_id, qty in lines:
        quantities[dish_id] += qty
    if any(not 1 <= quantity <= 100 for quantity in quantities.values()):
        return BasketPlan(problem="quantity")
    return BasketPlan(items=[{"dish_id": key, "quantity": qty} for key, qty in quantities.items()])


async def plan_basket(intent: Intent, cart: dict, tool: Callable[..., Awaitable[dict]]) -> BasketPlan:
    """Find a common restaurant and verify the entire request before editing."""
    items = intent.items
    if all(i.dish_id for i in items) and not intent.restaurant:
        return combine([(i.dish_id, i.quantity) for i in items])
    if len(items) > MAX_LOOKUPS:
        return BasketPlan(problem="lookup_limit")

    # A priced option for each requested dish at each possible restaurant.
    choices = []
    for item in items:
        filters = item.filters()
        filters["limit"] = 20
        result = await tool("search_restaurants", **filters)
        venues = {}
        for restaurant in result["restaurants"]:
            rid = restaurant["id"]
            target = item.restaurant or intent.restaurant
            if target and target.casefold() not in {rid.casefold(), restaurant["name"].casefold()}:
                continue
            candidates = [
                d
                for d in restaurant["dishes"]
                if d["available"]
                and (
                    d["id"] == item.dish_id
                    if item.dish_id
                    else item.query and item.query in d["name"].casefold()
                )
            ]
            if candidates:
                venues[rid] = min(
                    candidates,
                    key=lambda d: (
                        d["name"].casefold() != item.query,
                        d["price"],
                        -d["rating"],
                        d["id"],
                    ),
                )
        if not venues:
            return BasketPlan(problem="missing")
        choices.append(venues)

    common = set.intersection(*(set(options) for options in choices))
    if not common:
        return BasketPlan(problem="restaurant")
    current = (cart.get("restaurant") or {}).get("id")

    def cost(rid):
        return sum(row[rid]["price"] * item.quantity for row, item in zip(choices, items, strict=True))

    # An explicit ID, restaurant, or the active bag may already disambiguate.
    # When another choice is required, offer only complete eligible combinations.
    if current in common:
        selected = current
    elif len(common) == 1:
        selected = next(iter(common))
    else:
        eligible = [
            rid
            for rid in sorted(common, key=lambda rid: (cost(rid), rid))
            if not exceeds(cost(rid), cart["constraints"]) and not exceeds(cost(rid), intent.constraints)
        ]
        if not eligible:
            return BasketPlan(problem="budget")
        if len(eligible) > 1:
            return BasketPlan(restaurants=eligible[:4])
        selected = eligible[0]
    return combine(
        [(row[selected]["id"], item.quantity) for row, item in zip(choices, items, strict=True)]
    )

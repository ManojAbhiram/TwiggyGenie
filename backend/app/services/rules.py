"""Rules used by discovery, proposed edits and final checkout."""

import math
import re

from app.errors import Problem

_ALIASES = {
    "peanut": ("peanuts", "groundnut", "groundnuts"),
    "tree_nut": (
        "tree_nuts",
        "treenut",
        "treenuts",
        "cashew",
        "cashews",
        "almond",
        "almonds",
        "walnut",
        "walnuts",
    ),
    "soy": ("soya", "soybean", "soybeans"),
    "egg": ("eggs",),
    "dairy": ("milk", "lactose"),
    "gluten": ("wheat",),
    "shellfish": ("prawns", "prawn", "crab", "shrimp", "shrimps", "shell_fish"),
}
_ALLERGEN = {k: v for v, aliases in _ALIASES.items() for k in (v, *aliases)}


def normalize_allergen(s: str) -> str:
    key = re.sub(r"[\s_-]+", "_", s.strip().casefold())
    if key not in _ALLERGEN:
        raise ValueError("Unsupported allergen. Choose a listed allergen.")
    return _ALLERGEN[key]


def eta_minutes(prep_minutes: int, origin: tuple, destination: tuple) -> int | None:
    if None in destination:
        return None
    lat1, lon1 = map(math.radians, origin)
    lat2, lon2 = map(math.radians, destination)
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    distance = 2 * 6371 * math.asin(math.sqrt(min(1.0, a)))
    return prep_minutes + math.ceil(distance * 60 / 25)


def diet_allows(diet: str | None, dish: dict, *, profile: bool = False) -> bool:
    kind = dish["veg_type"]
    if not diet or (profile and diet == "nonveg"):
        return True
    if diet == "jain":
        return kind == "veg" and dish["jain_friendly"]
    if diet == "eggetarian":
        return kind in ("veg", "egg")
    return diet == kind


def effective(state: dict, meal: dict | None = None) -> dict:
    profile = state["profile"]
    meal = state.get("constraints", {}) if meal is None else meal
    allergens = sorted(
        {normalize_allergen(a) for a in profile.get("allergens", [])}
        | set(meal.get("exclude_allergens", []))
    )
    cap = state.get("budget_override", profile.get("budget"))
    explicit = meal.get("max_total")
    use_meal = explicit is not None and (cap is None or explicit <= cap)
    return {
        **meal,
        "profile_diet": profile["diet"],
        "exclude_allergens": allergens,
        "max_total": explicit if use_meal else cap,
        "inclusive": meal.get("inclusive", True) if use_meal else True,
    }


def exceeds(total: int, restrictions: dict) -> bool:
    cap = restrictions.get("max_total")
    return cap is not None and (
        total > cap or (total == cap and not restrictions.get("inclusive", True))
    )


def patch_restrictions(state: dict, patch: dict, *, tighten: bool = False) -> dict:
    """Merge meal restrictions independently of permission to raise the spending cap."""
    current = state.get("constraints", {})
    limits = {**current, **{k: v for k, v in patch.items() if k not in {"max_total", "inclusive"}}}
    if "exclude_allergens" in patch:
        limits["exclude_allergens"] = sorted(
            set(current.get("exclude_allergens", [])) | set(patch["exclude_allergens"])
        )
    if "max_eta" in current:
        limits["max_eta"] = min(limits["max_eta"], current["max_eta"])
    old, new = current.get("diet"), patch.get("diet")
    if old and new and old != new:
        narrower = {"jain": 0, "veg": 1, "eggetarian": 2}
        if old in narrower and new in narrower:
            limits["diet"] = min((new, old), key=narrower.get)
        elif {old, new} == {"egg", "eggetarian"}:
            limits["diet"] = "egg"
        elif tighten:
            # Both restrictions were given explicitly. Neither may silently win.
            limits["incompatible_diets"] = sorted({old, new})
        else:
            raise Problem(
                "DIET_CONFLICT", "This request conflicts with the meal diet. Choose a different dish."
            )
    # A swap may change a preference, but cannot undo a hard meal limit.
    conflicting = current.get("min_spice", 0) > current.get("max_spice", 5)
    bounds = current if tighten or conflicting else state.get("spice_limits", {})
    if "min_spice" in bounds:
        limits["min_spice"] = max(limits.get("min_spice", 0), bounds["min_spice"])
    if "max_spice" in bounds:
        limits["max_spice"] = min(limits.get("max_spice", 5), bounds["max_spice"])
    if not tighten and not conflicting and limits.get("min_spice", 0) > limits.get("max_spice", 5):
        raise Problem("SPICE_CONFLICT", "Set a minimum spice level no higher than the maximum.")
    return limits


def patch_budget(state: dict, limits: dict, patch: dict, *, clamp: bool = False) -> dict:
    if "max_total" in patch:
        cap = patch["max_total"]
        active = effective(state)
        inclusive = patch.get("inclusive", True)
        if active["max_total"] is not None and (cap, inclusive) > (
            active["max_total"],
            active["inclusive"],
        ):
            if clamp:
                # effective() already enforces the existing meal or profile cap.
                # A denied increase must not copy a profile default into the meal.
                return limits
            raise Problem(
                "BUDGET_EXCEEDED",
                "Approve a new limit before raising this meal's budget.",
                proposed_total=cap,
                proposed_inclusive=inclusive,
                budget=active["max_total"],
                inclusive=active["inclusive"],
            )
        return {**limits, "max_total": cap, "inclusive": inclusive}
    return limits


def patch_limits(state: dict, patch: dict, *, browsing: bool = False) -> dict:
    return patch_budget(state, patch_restrictions(state, patch), patch, clamp=browsing)


def rejected_edit_limits(state: dict, patch: dict, attempted: dict) -> dict:
    """Retain hard limits even when a conflicting preference stopped the original merge."""
    if not patch:
        return state.get("constraints", {})
    # A failed swap cannot change the spice of the entire bag. On the first
    # add keep a valid spice range if the original merge reached that point.
    spice = ("min_spice", "max_spice")
    hard = {k: v for k, v in patch.items() if k not in spice}
    if not state.get("lines"):
        hard.update({k: attempted[k] for k in spice if k in attempted})
    # Rebuild from the submitted exclusions even if the first merge failed.
    # Incompatible diets block checkout just as they do for an explicit restriction.
    retained = patch_restrictions(state, hard, tighten=True)
    return patch_budget(state, retained, hard, clamp=True)


MESSAGES = {
    "UNVERIFIED_EXCLUSION": "The menu cannot verify a requested exclusion. This meal cannot be ordered.",
    "MEAL_DIET_CONFLICT": "These meal diets do not overlap. Start a new order to choose a compatible diet.",
    "MEAL_SPICE_CONFLICT": "The spice limits do not overlap. Start a new order to choose a compatible range.",
    "RESTAURANT_CONFLICT": "Use one restaurant for each order.",
    "CITY_MISMATCH": "This restaurant is outside your delivery city. Choose a local restaurant.",
    "RESTAURANT_CLOSED": "This restaurant is closed. Choose an open restaurant.",
    "DIET_CONFLICT": "This dish conflicts with your diet. Choose an eligible dish.",
    "ALLERGEN_CONFLICT": "This dish lists an excluded allergen. Choose another dish.",
    "SPICE_CONFLICT": "This dish is outside the requested spice range. Choose a different dish.",
    "ETA_EXCEEDED": "This dish exceeds the delivery time limit. Try a faster dish.",
    "BUDGET_EXCEEDED": "This exceeds the meal limit. Choose a cheaper item or explicitly approve a higher limit.",
    "LOCATION_REQUIRED": "Confirm the delivery point to get an ETA and review your order.",
    "DISH_UNAVAILABLE": "The menu changed. Remove the unavailable dish.",
}


def meal_blocks(limits: dict) -> list[str]:
    """Failures that apply to every possible dish, including a future first add."""
    issues = []
    if limits.get("unverified_exclusion"):
        issues.append("UNVERIFIED_EXCLUSION")
    if limits.get("incompatible_diets"):
        issues.append("MEAL_DIET_CONFLICT")
    if limits.get("min_spice", 0) > limits.get("max_spice", 5):
        issues.append("MEAL_SPICE_CONFLICT")
    return issues


def evaluate(
    profile: dict,
    restrictions: dict,
    restaurant: dict,
    dish: dict,
    quantity: int = 1,
    *,
    allow_closed: bool = False,
) -> dict:
    eta = eta_minutes(
        dish["prep_minutes"],
        (restaurant["lat"], restaurant["lng"]),
        (profile.get("lat"), profile.get("lng")),
    )
    reason = None
    blocked = meal_blocks(restrictions)
    if blocked:
        reason = blocked[0]
    elif restaurant["city"] != profile["city"]:
        reason = "CITY_MISMATCH"
    elif not restaurant["is_open"] and not allow_closed:
        reason = "RESTAURANT_CLOSED"
    elif not diet_allows(profile["diet"], dish, profile=True) or not diet_allows(
        restrictions.get("diet"), dish
    ):
        reason = "DIET_CONFLICT"
    elif set(dish["allergens"]).intersection(restrictions["exclude_allergens"]):
        reason = "ALLERGEN_CONFLICT"
    elif not restrictions.get("min_spice", 0) <= dish["spice_level"] <= restrictions.get("max_spice", 5):
        reason = "SPICE_CONFLICT"
    elif eta is not None and "max_eta" in restrictions and eta > restrictions["max_eta"]:
        reason = "ETA_EXCEEDED"
    elif exceeds(dish["price"] * quantity, restrictions):
        reason = "BUDGET_EXCEEDED"
    elif not restaurant["is_open"]:
        reason = "RESTAURANT_CLOSED"
    elif eta is None:
        reason = "LOCATION_REQUIRED"
    return {
        **dish,
        "restaurant_name": restaurant["name"],
        "eta_minutes": eta,
        "available": reason is None,
        "reason": reason,
    }

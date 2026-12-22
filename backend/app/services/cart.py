"""Cart proposals are checked on a copy. A rejected edit can retire a decision
without changing the lines. Persist the owner state even on a domain rejection.
"""

from secrets import token_urlsafe

from app.errors import Problem

from . import orders
from .catalogue import Catalogue
from .rules import MESSAGES, effective, evaluate, exceeds, meal_blocks, patch_budget, patch_restrictions
from .schemas import Edit, Place, Preview

DECISION_TTL = 300
SECOND_APPROVAL_THRESHOLD = 2000


def _decision(state: dict, now: float) -> dict:
    state["decision_version"] = state.get("decision_version", 0) + 1
    return {
        "decision_id": token_urlsafe(24),
        "decision_version": state["decision_version"],
        "revision": state.get("revision", 0),
        "expires_at": now + DECISION_TTL,
    }


def invalidate(state: dict, profile_changed: bool = False, *, reason: str = "superseded") -> None:
    review = state.pop("preview", None)
    if review:
        state["actions"][review["action_id"]] = {"status": "unplaced", "reason": reason}
    state.pop("proposal", None)
    state.pop("proposal_constraints", None)
    state.pop("review_profile", None)
    if profile_changed:
        state["revision"] = state.get("revision", 0) + 1
        state.pop("budget_override", None)


def expire(state: dict, now: float) -> None:
    current = state.get("preview") or state.get("proposal")
    if current and current["expires_at"] <= now:
        invalidate(state, reason="expired")


def check_revision(state: dict, expected: int | None) -> None:
    revision = state.get("revision", 0)
    if expected is not None and expected != revision:
        raise Problem(
            "STALE_CART",
            "The cart changed. Read the current cart and review your edit.",
            revision=revision,
            cart_changed=False,
            approval_retired=False,
        )


def _summary(state: dict, catalogue: Catalogue) -> tuple[dict, list[str]]:
    profile = state["profile"]
    limits = effective(state)
    lines, issues = [], meal_blocks(limits)
    restaurant = None
    for dish_id, qty in sorted(state.get("lines", {}).items()):
        dish = catalogue.dishes.get(dish_id)
        if dish:
            r = catalogue.restaurants[dish["restaurant_id"]]
            if restaurant and restaurant["id"] != r["id"]:
                issues.append("RESTAURANT_CONFLICT")
            restaurant = r
            line = evaluate(profile, limits, r, dish, qty)
        else:
            # A catalogue upgrade may remove a line. Keep it visible and removable.
            line = {**state["line_snapshots"][dish_id], "available": False, "reason": "DISH_UNAVAILABLE"}
        if line["reason"]:
            issues.append(line["reason"])
        lines.append({**line, "dish_id": dish_id, "quantity": qty, "subtotal": line["price"] * qty})
    total = sum(item["subtotal"] for item in lines)
    if exceeds(total, limits) and lines:
        issues.append("BUDGET_EXCEEDED")
    eta = (
        max((line["eta_minutes"] for line in lines), default=None)
        if all(line["eta_minutes"] is not None for line in lines)
        else None
    )
    return {
        "lines": lines,
        "total": total,
        "restaurant": restaurant,
        "eta_minutes": eta,
        "address": profile.get("address") or "",
    }, list(dict.fromkeys(issues))


def view(state: dict, catalogue: Catalogue) -> dict:
    summary, issues = _summary(state, catalogue)
    limits = effective(state)
    return {
        **summary,
        "budget": limits["max_total"],
        "constraints": limits,
        "revision": state.get("revision", 0),
        "warnings": [MESSAGES[c] for c in issues],
        "preview": state.get("preview"),
        "proposal": state.get("proposal"),
    }


def _validate(state: dict, catalogue: Catalogue, *, checkout: bool = False) -> dict:
    summary, issues = _summary(state, catalogue)
    if checkout:
        if not summary["lines"] and not issues:
            raise Problem("CART_EMPTY", "Add a dish before reviewing the order.")
        if not summary["address"]:
            issues.append("LOCATION_REQUIRED")
    # Check for exclusions before offering a change of budget.
    issue = next((i for i in issues if i != "BUDGET_EXCEEDED"), None)
    if issue:
        raise Problem(issue, MESSAGES[issue])
    if issues:
        limits = effective(state)
        raise Problem(
            "BUDGET_EXCEEDED",
            MESSAGES["BUDGET_EXCEEDED"],
            proposed_total=summary["total"],
            budget=limits["max_total"],
            inclusive=limits["inclusive"],
        )
    return summary


def _commit(state: dict, summary: dict, quantities: dict, meal: dict) -> None:
    state.update(
        lines=quantities,
        constraints=meal,
        revision=state.get("revision", 0) + 1,
        line_snapshots={line["dish_id"]: line for line in summary["lines"]},
    )


def _reset(state: dict) -> None:
    state.pop("budget_override", None)
    state.pop("spice_limits", None)
    _commit(state, {"lines": []}, {}, {})


def _change_lines(state: dict, edit: Edit, catalogue: Catalogue) -> dict:
    lines = dict(state.get("lines", {}))
    if edit.operation == "replace_restaurant":
        for item in edit.lines:
            catalogue.dish(item.dish_id)
        return {item.dish_id: item.quantity for item in edit.lines}
    if edit.operation in {"set_constraints", "restrict"}:
        return lines
    did = edit.dish_id
    previous = edit.previous_dish_id or did
    if edit.operation in {"set", "remove", "swap"} and previous not in lines:
        raise Problem("LINE_NOT_FOUND", "This dish is no longer in the cart. Refresh your cart.", 404)
    if edit.operation == "remove":
        del lines[did]
        return lines

    if edit.operation == "add_many":
        additions = {item.dish_id: item.quantity for item in edit.items}
    else:
        default_quantity = lines[previous] if edit.operation == "swap" else 1
        additions = {did: edit.quantity or default_quantity}
    venues = {catalogue.dish(key)["restaurant_id"] for key in additions}
    if len(venues) != 1:
        raise Problem("RESTAURANT_CONFLICT", MESSAGES["RESTAURANT_CONFLICT"])
    if lines and catalogue.dish(next(iter(lines)))["restaurant_id"] not in venues:
        raise Problem(
            "RESTAURANT_CONFLICT",
            "Review the replacement before switching restaurants.",
            lines=[{"dish_id": key, "quantity": amount} for key, amount in additions.items()],
        )
    if edit.operation in {"set", "swap"}:
        del lines[previous]
    for key, amount in additions.items():
        lines[key] = lines.get(key, 0) + amount
        if lines[key] > 100:
            raise Problem("QUANTITY_EXCEEDED", "Use at most 100 portions per dish.")
    return lines


def _verify_proposal(state: dict, edit: Edit) -> None:
    proposal = state.get("proposal")
    if edit.decision_id and (not proposal or proposal["decision_id"] != edit.decision_id):
        raise Problem("STALE_DECISION", "This proposal changed or expired. Refresh the cart.")
    if edit.operation == "approve_budget" and (not proposal or proposal.get("amount") != edit.amount):
        raise Problem("STALE_DECISION", "Request the exact new budget before approving the change.")
    if (
        edit.operation == "replace_restaurant"
        and proposal
        and [line.model_dump() for line in edit.lines] != proposal.get("lines")
    ):
        raise Problem("STALE_DECISION", "Review the updated restaurant replacement.")


def edit_cart(state: dict, edit: Edit, catalogue: Catalogue, now: float) -> dict:
    _verify_proposal(state, edit)
    proposal_limits = state.get("proposal_constraints", {})
    replacement_limits = None
    if (
        edit.operation == "replace_restaurant"
        and state.get("proposal")
        and [line.model_dump() for line in edit.lines] == state["proposal"].get("lines")
    ):
        replacement_limits = state.get("proposal_constraints")
    retired = bool(state.get("preview"))
    invalidate(state, reason="edited")
    if edit.operation == "start_new_order":
        _reset(state)
        return view(state, catalogue)
    if edit.operation == "approve_budget":
        state["budget_override"] = edit.amount
        state.setdefault("constraints", {}).update(
            max_total=edit.amount, inclusive=proposal_limits.get("inclusive", True)
        )
        state["revision"] = state.get("revision", 0) + 1
        return view(state, catalogue)
    meal = replacement_limits if replacement_limits is not None else state.get("constraints", {})
    reducing = edit.operation == "set" and edit.quantity < state.get("lines", {}).get(edit.dish_id, 0)
    corrective = reducing or edit.operation in {"remove", "restrict"}
    try:
        if edit.constraints:
            patch = edit.constraints.model_dump(exclude_none=True)
            tighten = edit.operation == "restrict" or bool(patch.get("unverified_exclusion"))
            meal = patch_restrictions(state, patch, tighten=tighten)
            meal = patch_budget(state, meal, patch, clamp=tighten or bool(meal_blocks(meal)))
        blocked = meal_blocks(meal)
        if blocked and not corrective:
            raise Problem(blocked[0], MESSAGES[blocked[0]])
        proposed = _change_lines(state, edit, catalogue)
        trial = {**state, "lines": proposed, "constraints": meal}
        # A stricter limit, removal or quantity reduction can leave warnings.
        # Any increase, preview or placement still has to pass full validation.
        summary = _summary(trial, catalogue)[0] if corrective else _validate(trial, catalogue)
    except Problem as exc:
        # Keep safety limits even when another part of the edit needs permission.
        # Existing lines stay removable, and checkout rechecks them against these limits.
        retained = meal
        if state.get("lines"):
            retained = dict(state.get("constraints", {}))
            for key in (
                "exclude_allergens",
                "diet",
                "max_eta",
                "unverified_exclusion",
                "incompatible_diets",
            ):
                if key in meal:
                    retained[key] = meal[key]
            # A failed batch must not allow its next attempt to omit the
            # tighter spending cap and succeed without a new budget approval.
            if edit.operation == "add_many" and "max_total" in meal:
                retained.update(max_total=meal["max_total"], inclusive=meal.get("inclusive", True))
        changed = retained != state.get("constraints", {})
        if changed:
            state.update(constraints=retained, revision=state.get("revision", 0) + 1)
        if exc.code == "BUDGET_EXCEEDED" or (
            exc.code == "RESTAURANT_CONFLICT" and "lines" in exc.details
        ):
            payload = (
                {"operation": "approve_budget", "amount": exc.details["proposed_total"]}
                if exc.code == "BUDGET_EXCEEDED"
                else {"operation": "replace_restaurant", "lines": exc.details["lines"]}
            )
            proposal = state["proposal"] = {**_decision(state, now), **payload}
            if exc.code == "RESTAURANT_CONFLICT":
                state["proposal_constraints"] = meal
            else:
                state["proposal_constraints"] = {
                    "inclusive": exc.details.get("proposed_inclusive", True),
                }
            exc.details["decision_id"] = proposal["decision_id"]
        exc.details.update(
            revision=state.get("revision", 0),
            cart_changed=changed,
            lines_changed=False,
            approval_retired=retired,
        )
        raise
    if edit.operation == "restrict":
        for key in ("min_spice", "max_spice"):
            if key in edit.constraints.model_fields_set:
                state.setdefault("spice_limits", {})[key] = meal[key]
    _commit(state, summary, proposed, meal)
    return view(state, catalogue)


def _match_review(state: dict, command: Preview | Place) -> dict:
    review = state.get("preview")
    if (
        not review
        or command.confirmation_id != review["confirmation_id"]
        or command.decision_id
        and command.decision_id != review["decision_id"]
    ):
        raise Problem(
            "STALE_PREVIEW", "This review is no longer active. Review the latest cart before ordering."
        )
    return review


def preview(state: dict, command: Preview, catalogue: Catalogue, now: float) -> dict:
    if command.action == "decline":
        _match_review(state, command)
        invalidate(state, reason="declined")
        return {**view(state, catalogue), "status": "declined"}
    invalidate(state)
    summary = _validate(state, catalogue, checkout=True)
    review = state["preview"] = {
        **summary,
        **_decision(state, now),
        "confirmation_id": token_urlsafe(24),
        "action_id": token_urlsafe(18),
        "status": "pending",
        "challenge_id": None,
    }
    state["review_profile"] = dict(state["profile"])
    state.setdefault("actions", {})[review["action_id"]] = {"status": "pending"}
    return {**view(state, catalogue), **review}


def place(state: dict, command: Place, catalogue: Catalogue, now: float) -> dict:
    review = _match_review(state, command)
    if command.challenge_id != review["challenge_id"]:
        raise Problem(
            "STALE_PREVIEW", "Use the current approval stage. Check the cart and confirm again."
        )
    try:
        summary = _validate(state, catalogue, checkout=True)
    except Problem:
        invalidate(state, reason="invalid_cart")
        raise
    if (
        state["revision"] != review["revision"]
        or state["review_profile"] != state["profile"]
        or any(review[k] != v for k, v in summary.items())
    ):
        invalidate(state, reason="changed")
        raise Problem("STALE_PREVIEW", "The order changed. Review the new details before ordering.")
    action = state["actions"][review["action_id"]]
    if summary["total"] > SECOND_APPROVAL_THRESHOLD and not review["challenge_id"]:
        action["status"] = "awaiting_second_approval"
        state["preview"] = {
            **review,
            **_decision(state, now),
            "status": action["status"],
            "challenge_id": token_urlsafe(24),
        }
        return {**state["preview"], "code": "EXTRA_CONFIRMATION_REQUIRED"}
    receipt = orders.create(state, review, now)
    action.update(status="placed", order_id=receipt["order_id"])
    state.pop("preview")
    state.pop("review_profile")
    _reset(state)
    return receipt

"""Transaction boundary for browser controls, agent calls and external MCP clients.

The caller resolves the principal and acquires the owner lock *before* execute.
Return the updated state to storage on success and on a typed domain rejection.
Unknown faults must roll back the whole operation.
"""

from copy import deepcopy
from time import time

from pydantic import ValidationError

from app.errors import Problem

from . import cart
from . import orders as simulation
from .cart import invalidate
from .catalogue import Catalogue
from .rules import normalize_allergen
from .schemas import INPUTS, OUTPUTS

__all__ = [
    "INPUTS",
    "OUTPUTS",
    "execute",
    "invalidate",
    "load_catalogue",
    "normalize_allergen",
    "orders",
]

_catalogue = Catalogue([], [])


def load_catalogue(restaurants: list[dict], dishes: list[dict]) -> None:
    global _catalogue
    _catalogue = Catalogue(restaurants, dishes)


def orders(state: dict) -> list[dict]:
    now = time()
    history = sorted(state.get("orders", {}).values(), key=lambda x: x["created_at"], reverse=True)
    return [simulation.present(record, now) for record in history]


def execute(state: dict, name: str, args: dict) -> dict:
    if name not in INPUTS:
        raise Problem("UNKNOWN_TOOL", "Use a tool from the published commerce list.", 404)
    try:
        command = INPUTS[name].model_validate(args)
    except ValidationError as exc:
        fields = [".".join(map(str, e["loc"])) or "arguments" for e in exc.errors()[:8]]
        raise Problem(
            "INVALID_ARGUMENTS",
            f"Check {name} arguments against the current schema.",
            422,
            fields=fields,
            cart_changed=False,
            approval_retired=False,
        ) from None
    catalogue = _catalogue
    # Discovery must not consume a decision, even if it expired between calls.
    # Its owner checks expiration on the next cart read or write.
    if name == "search_restaurants":
        return catalogue.search(state, command)
    if name == "get_menu":
        return catalogue.menu(state, command)
    now = time()
    cart.check_revision(state, getattr(command, "expected_revision", None))
    cart.expire(state, now)
    match name:
        case "view_cart":
            result = cart.view(state, catalogue)
        case "add_to_cart":
            result = cart.edit_cart(state, command, catalogue, now)
        case "preview_order":
            result = cart.preview(state, command, catalogue, now)
        case "place_order":
            result = cart.place(state, command, catalogue, now)
        case "track_order":
            result = simulation.track(state, command.order_id, command.action_id, now)
        case "cancel_order":
            result = simulation.cancel(state, command.order_id, now)
    # A caller may retain an earlier result as a receipt or idempotency record.
    return deepcopy(result)

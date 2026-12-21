"""Run one bounded turn. Only explicit user actions are allowed to authorize writes."""

import asyncio
import re
from contextlib import suppress
from uuid import uuid4

from app.db import locked, snapshot
from app.dish_records import menu_key
from app.errors import Problem
from app.mcp_server.client import tools_for
from app.services.rules import patch_limits

from .intent import Intent, interpret
from .providers import Exchange
from .settings import Meter, resolve_route


def _request(text: str, profile: dict) -> str:
    """Send the current meal request only. Never serialize the complete user record."""
    address = (profile.get("address") or "").strip()
    if address:
        text = re.sub(re.escape(address), "[address]", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\b(?:deliver to|send to|my address|my location|my phone|my email)\b.*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"[\w.+-]+@[\w.-]+|[A-Za-z0-9_-]{20,}|\d{5,}|-?\d+\.\d{3,}", "[private]", text)
    return text[:1000]


def _score(i: Intent, dish: dict, current: str | None):
    name = dish["name"].lower()
    if i.light:
        relevance = 0 if "khichdi" in name else 1 if "salad" in name or "bowl" in name else 2
    elif i.meal and "snack" not in i.text:
        relevance = (
            0
            if any(k in name for k in ("thali", "rice", "biryani", "khichdi", "bowl", "dal", "dosa"))
            else 1
        )
    else:
        relevance = 0
    return (
        int(bool(current) and current != dish["restaurant_id"]),
        relevance,
        dish["price"] if i.cheapest else 0,
        dish["eta_minutes"] if i.speedy else 0,
        -dish["rating"],
        dish["eta_minutes"],
        dish["price"],
        dish["id"],
    )


def _line(i: Intent, cart: dict) -> dict | None:
    lines = cart["lines"]
    if len(lines) == 1:
        if i.action == "swap":
            return lines[0]
        if i.dish_id and lines[0]["id"] != i.dish_id:
            return None
        if i.query and i.query not in lines[0]["name"].lower():
            return None
        return lines[0]
    choices = []
    for line in lines:
        if line["id"].lower() in i.text or any(
            word in i.text.split() for word in line["name"].lower().split()
        ):
            choices.append(line)
    return choices[0] if len(choices) == 1 else None


def _summary(name: str, result: dict):
    if name == "search_restaurants":
        return f"{result['total']} matching restaurants"
    if name == "get_menu":
        return f"{len(result['dishes'])} menu items checked"
    if name in {"track_order", "place_order"}:
        return result["status"].replace("_", " ").title()
    if name == "preview_order" and result.get("status") == "declined":
        return "Previous approval retired"
    return f"{len(result['lines'])} cart lines · ₹{result['total']}"


class Turn:
    def __init__(self, state, meter, intent, action, decision_id, evaluation, emit):
        self.state, self.meter, self.i = state, meter, intent
        self.action = action or intent.action
        self.explicit = bool(action)
        self.decision_id, self.evaluation, self.emit = decision_id, evaluation, emit
        self.call_count = 0
        self.profile = state["profile"]
        self.context = state.get("agent", {})
        self.route = None
        self.next_context = {}
        self.settings = state.get("ai", {})
        self.style = self.settings.get("style", "balanced")
        self.hinglish = self.settings.get("language") == "hinglish"

    def send(self, kind, **data):
        self.emit({"type": kind, **data})

    async def tool(self, name, **args):
        if self.call_count >= 8:
            raise Problem(
                "TOOL_LIMIT", "This turn reached its limit. Refresh the cart before continuing."
            )
        self.call_count += 1
        if name in {"preview_order", "place_order", "add_to_cart"}:
            args["request_id"] = str(uuid4())
        self.send("ToolStarted", name=name)
        try:
            data = await self.call(name, **args)
        except Problem as exc:
            self.send("ToolFinished", name=name, summary=exc.code.replace("_", " ").title(), failed=True)
            raise
        self.send("ToolFinished", name=name, summary=_summary(name, data))
        return data

    async def preview(self, cart):
        if not cart["lines"]:
            return "clarify", "Your cart is empty. What would you like to add?"
        review = await self.tool("preview_order", expected_revision=cart["revision"])
        p = review["preview"]
        self.send("CartUpdated", cart=review)
        self.send("PreviewReady", preview=p)
        items = ", ".join(f"{line['quantity']} × {line['name']}" for line in p["lines"])
        more = ""
        if self.style == "detailed":
            more = (
                " " + " · ".join(f"{line['id']} at ₹{line['price']} each" for line in p["lines"]) + "."
            )
        if self.hinglish:
            ask = f"Total ₹{p['total']}. Order place karein?"
        elif p["total"] > 2000:
            ask = (
                f"Total ₹{p['total']}. Review this high-value order? A second confirmation is required."
            )
        else:
            ask = f"Place this order for ₹{p['total']}?"
        return (
            "preview",
            f"{items} from {p['restaurant']['name']} · about {p['eta_minutes']} min.{more} {ask}",
        )

    async def approve(self, cart):
        p = cart.get("preview")
        if not p or self.decision_id != p["decision_id"]:
            return (
                "clarify",
                "I need the current order review before I can do that. Review your cart and confirm the exact total.",
            )
        if self.action == "decline":
            latest = await self.tool(
                "preview_order",
                action="decline",
                confirmation_id=p["confirmation_id"],
                decision_id=self.decision_id,
                expected_revision=cart["revision"],
            )
            self.send("CartUpdated", cart=latest)
            return "declined", "No order placed. I kept the items in your cart."
        if not self.explicit and self.context.get("awaiting_choice"):
            return (
                "clarify",
                "Which dish would you like? Use the cart's review button to confirm an order.",
            )
        args = {"confirmation_id": p["confirmation_id"], "decision_id": self.decision_id}
        if p.get("challenge_id"):
            args["challenge_id"] = p["challenge_id"]
        order = await self.tool("place_order", **args)
        if order["status"] == "awaiting_second_approval":
            self.send("PreviewReady", preview=order)
            return (
                "challenge",
                f"No order placed yet. Final confirmation needed. Place the order for ₹{order['total']}?",
            )
        self.send("OrderUpdated", order=order)
        return (
            "placed",
            f"Order {order['order_id']} placed for ₹{order['total']}. Estimated delivery in {order['eta_minutes']} minutes.",
        )

    async def find(self, cart):
        i = self.i
        old = _line(i, cart) if self.action == "swap" else None
        if self.action == "swap" and not old:
            return "clarify", "Which item in your cart should I swap? Include its dish ID."
        if old:
            i.quantity = i.quantity if i.explicit_quantity else old["quantity"]
            if "mild" in i.text or "less spicy" in i.text:
                if old["spice_level"] == 0:
                    return (
                        "clarify",
                        "That item is already spice level 0. Would you like to try a different dish?",
                    )
                i.constraints.update(min_spice=0, max_spice=min(2, old["spice_level"] - 1))
        prior = self.context.get("options", [])
        if i.ordinal is not None:
            if i.ordinal >= len(prior):
                return "clarify", "Which dish do you mean? Use its menu ID or name."
            i.dish_id = prior[i.ordinal]
        elif self.action == "order" and not i.dish_id and i.query and not i.restaurant:
            named = self.context.get("names", {})
            matches = [key for key in prior if i.query in named.get(key, "")]
            exact = [key for key in matches if named[key] == i.query or named[key] in i.text]
            matches = exact or matches
            if len(matches) > 1:
                self.next_context = self.context
                return "clarify", "Several suggestions match that name. Which dish ID should I add?"
            if matches:
                i.dish_id = matches[0]
        if i.dish_id in prior and self.action == "order":
            if not i.explicit_quantity:
                i.quantity = self.context.get("quantity", 1)
            retained = self.context.get("constraints", {})
            if retained:
                i.constraints = patch_limits(
                    {**self.state, "constraints": retained}, i.constraints, browsing=True
                )

        self.route = resolve_route(self.state, self.evaluation)
        exchange = None
        candidates = []
        filters = i.filters()
        if self.route.provider != "builtin":
            exchange = Exchange(self.route)
            planned = await self.meter(exchange, exchange.propose(_request(i.text, self.profile)))
            # The model can suggest a query, never override explicit meal constraints.
            if not i.dish_id and not i.query and not i.restaurant and not old:
                if planned.query and planned.query.lower() in i.text:
                    filters["query"] = planned.query
                if not i.cuisine and planned.cuisine and planned.cuisine.lower() in i.text:
                    filters["cuisine"] = planned.cuisine
        if i.restaurant:
            filters["query"] = i.restaurant
        if old:
            filters.pop("dish_limit")
            result = await self.tool("get_menu", restaurant_id=old["restaurant_id"], **filters)
            candidates = [d for d in result["dishes"] if d["available"] and d["id"] != old["id"]]
        else:
            result = await self.tool("search_restaurants", **filters)
            for restaurant in result["restaurants"]:
                if i.restaurant and i.restaurant.casefold() not in {
                    restaurant["name"].casefold(),
                    restaurant["id"].casefold(),
                }:
                    continue
                for dish in restaurant["dishes"]:
                    if not dish["available"] or (i.dish_id and dish["id"] != i.dish_id):
                        continue
                    if i.query and not i.dish_id and i.query not in dish["name"].lower():
                        continue
                    candidates.append(dish)
        current = (cart.get("restaurant") or {}).get("id")
        candidates.sort(key=lambda d: _score(i, d, current))
        # Keep the best eligible option per menu item. Explicit ID queries already narrow the list.
        unique = {}
        for dish in candidates:
            unique.setdefault(menu_key(dish), dish)
        candidates = list(unique.values())
        if exchange:
            selected = await self.meter(exchange, exchange.stream_turn(candidates))
            if selected != "NONE":
                candidates.sort(key=lambda d: d["id"] != selected)
            elif candidates:
                return (
                    "clarify",
                    "Your model couldn't pick a close match. Would you like a different dish or cuisine?",
                )
        if not candidates:
            return self.no_match(cart)
        choices = candidates[:5]
        self.next_context = {
            "options": [d["id"] for d in choices],
            "names": {d["id"]: d["name"].casefold() for d in choices},
            "options_revision": cart["revision"],
            "quantity": i.quantity,
            "constraints": i.constraints,
        }
        best = choices[0]
        if self.action == "search":
            self.send("Results", dishes=choices, constraints=i.constraints or None, quantity=i.quantity)
            extra = ""
            if self.style != "concise":
                extra = f" · {best['eta_minutes']} min · spice {best['spice_level']}/5"
            if self.style == "detailed":
                extra += " · " + (
                    "Listed allergens " + ", ".join(best["allergens"])
                    if best["allergens"]
                    else "No allergens listed"
                )
            ask = "Kaunsa add karun?" if self.hinglish else "Which one should I add?"
            return (
                "results",
                f"{best['name']} at {best['restaurant_name']} is ₹{best['price']}{extra}. {ask}",
            )

        # Read the specific menu before treating the selected result as a proposal.
        if not old:
            menu = await self.tool(
                "get_menu", restaurant_id=best["restaurant_id"], query=best["id"], quantity=i.quantity
            )
            if not any(d["id"] == best["id"] and d["available"] for d in menu["dishes"]):
                return "clarify", "That item is no longer available. Shall I find another?"
        args = {"operation": "swap" if old else "add", "dish_id": best["id"], "quantity": i.quantity}
        if old:
            args["previous_dish_id"] = old["id"]
        return await self.edit(cart, args)

    def no_match(self, cart):
        i = self.i
        allergens = set(i.constraints.get("exclude_allergens", [])) | set(
            cart["constraints"].get("exclude_allergens", [])
        )
        target = i.restaurant or i.dish_id or i.query or i.cuisine or "meal"
        city = self.profile["city"]
        if self.action == "swap":
            return (
                "refuse",
                "I couldn't find a matching replacement at this restaurant. Keep your current meal or try another dish?",
            )
        if i.restaurant:
            return (
                "clarify",
                f"I couldn't find an eligible match for {target.title()} in {city}. Which restaurant should I check instead?",
            )
        if "soy" in allergens and i.cuisine == "chinese":
            return (
                "refuse",
                "The Chinese dishes here list soy, which you exclude. Would you like another cuisine without soy?",
            )
        conflict = {"prawn": "shellfish", "crab": "shellfish", "egg": "egg", "peanut": "peanut"}
        for word, allergen in conflict.items():
            if word in i.query and allergen in allergens:
                return (
                    "refuse",
                    f"I can't recommend {i.query} with your {allergen} exclusion. Would you like a different dish?",
                )
        budget = cart.get("budget")
        limit = f" within your ₹{budget} limit" if budget is not None else ""
        return (
            "refuse",
            f"I couldn't find a matching {target} in {city}{limit}. Would you like to try another local option?",
        )

    async def edit(self, cart, args):
        if self.i.constraints and args["operation"] != "remove":
            args["constraints"] = self.i.constraints
        try:
            updated = await self.tool("add_to_cart", expected_revision=cart["revision"], **args)
        except Problem as exc:
            if exc.code not in {
                "BUDGET_EXCEEDED",
                "RESTAURANT_CONFLICT",
                "ALLERGEN_CONFLICT",
                "DIET_CONFLICT",
                "ETA_EXCEEDED",
                "SPICE_CONFLICT",
            }:
                raise
            actual = await self.tool("view_cart")
            self.send("CartUpdated", cart=actual)
            proposal = actual.get("proposal") or {}
            if exc.code == "BUDGET_EXCEEDED" and proposal.get("amount"):
                return "clarify", (
                    f"Your cart is still ₹{actual['total']}. The proposed change needs a ₹{proposal['amount']} limit. "
                    "Use the cart to approve the new limit, then request the edit again, or choose a cheaper option."
                )
            return "refuse", f"{exc.message} I kept the original items."
        self.send("CartUpdated", cart=updated)
        if not updated["lines"] or updated["warnings"]:
            return "cart", "Your cart has been updated. Review it before ordering."
        return await self.preview(updated)

    async def respond(self):
        i = self.i
        cart = await self.tool("view_cart")
        # A reset or completed order advances the cart even when it was empty.
        # Never resurrect a retired selection or its meal limits in a new cart.
        if self.context.get("options_revision", cart["revision"]) != cart["revision"]:
            self.context = {}
        if self.action in {"approve", "decline"}:
            return await self.approve(cart)
        if self.action == "cart":
            self.send("CartUpdated", cart=cart)
            return "cart", f"Your cart contains {len(cart['lines'])} items totalling ₹{cart['total']}."
        if self.action == "preview":
            return await self.preview(cart)
        if self.action == "track":
            history = list(self.state.get("orders", {}).values())
            if not history:
                return (
                    "clarify",
                    "I couldn't find a previous order to track. Would you like to start one?",
                )
            latest = max(history, key=lambda order: order["created_at"])
            order = await self.tool("track_order", order_id=latest["order_id"])
            self.send("OrderUpdated", order=order)
            stage = order["status"].replace("_", " ").lower()
            return "tracking", f"Order {order['order_id']} is {stage}. Check Orders for its timeline."
        if self.action == "manage":
            return (
                "clarify",
                "Use Orders to confirm a cancellation or the cart to start a new order. Which would you like?",
            )
        if self.action not in {"search", "order", "swap", "set", "remove"}:
            raise Problem("UNKNOWN_ACTION", "Choose a supported chat action.", 422)
        # Even an edit that leads to clarification must retire prior consent.
        if self.action != "search" and (p := cart.get("preview")):
            cart = await self.tool(
                "preview_order",
                action="decline",
                confirmation_id=p["confirmation_id"],
                decision_id=p["decision_id"],
                expected_revision=cart["revision"],
            )
            self.send("CartUpdated", cart=cart)
        if i.question:
            return "clarify", i.question
        if self.action in {"set", "remove"}:
            line = _line(i, cart)
            if not line:
                return (
                    "clarify",
                    "Which dish do you mean? Tell me the name or ID of one item in the cart.",
                )
            args = {"operation": self.action, "dish_id": line["dish_id"]}
            if self.action == "set":
                args["quantity"] = i.quantity
            return await self.edit(cart, args)
        return await self.find(cart)


async def run_turn(
    uid: str,
    text: str,
    conversation_id: str,
    turn_id: str,
    *,
    action: str | None = None,
    decision_id: str | None = None,
    evaluation: bool = False,
):
    """A request-scoped queue keeps MCP context entry and exit in the same task."""
    state = await snapshot(uid)
    if state["conversation_id"] != conversation_id or state.get("turn_id") != turn_id:
        raise Problem("STALE_TURN", "This conversation changed. Refresh your current chat.")
    events = asyncio.Queue(maxsize=64)
    meter = Meter(uid, conversation_id=conversation_id, turn_id=turn_id)
    turn = Turn(state, meter, interpret(text or ""), action, decision_id, evaluation, events.put_nowait)

    async def produce():
        try:
            async with asyncio.timeout(30):
                # Capture domain errors before exiting the MCP transport task group.
                failure = None
                async with tools_for(uid, conversation_id=conversation_id, turn_id=turn_id) as call:
                    turn.call = call
                    try:
                        outcome, answer = await turn.respond()
                    except Problem as error:
                        failure = error
                if failure:
                    raise failure
                async with locked(uid) as latest:
                    if latest["conversation_id"] != conversation_id or latest.get("turn_id") != turn_id:
                        raise Problem(
                            "STALE_TURN", "This chat changed. Refresh the cart for the current result."
                        )
                    latest["agent"] = {
                        **turn.next_context,
                        "awaiting_choice": outcome in {"results", "clarify", "refuse"},
                    }
                for part in re.findall(r".{1,44}(?:\s+|$)|\S+\s*", answer):
                    turn.send("TextDelta", text=part)
                turn.send(
                    "Done",
                    outcome=outcome,
                    provider=turn.route.provider if turn.route else "builtin",
                    model=turn.route.model if turn.route else "Genie Local",
                    calls=meter.calls,
                    tokens=meter.tokens,
                )
        except TimeoutError:
            raise Problem(
                "TURN_TIMEOUT", "This request timed out. Check the cart or receipt before retrying.", 504
            ) from None
        finally:
            events.put_nowait(None)

    try:
        route = resolve_route(state, evaluation)
        yield {"type": "Started", "provider": route.provider, "model": route.model}
    except Problem:
        # A credential error must not block owner-controlled approval or tracking.
        yield {"type": "Started", "provider": "unavailable", "model": "Disconnected"}
    worker = asyncio.create_task(produce())
    try:
        while (event := await events.get()) is not None:
            yield event
        await worker
    finally:
        if not worker.done():
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

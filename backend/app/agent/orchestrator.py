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

from .basket import plan_basket, request_items, restaurant_reply
from .dialogue import conversation, pending_edit, restriction_text, resume_edit, selection_matches
from .history import prior_dishes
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
    source = i.source if i.action == "swap" else (i.dish_id or i.query)
    if i.ordinal is not None and i.action in {"remove", "set"}:
        if not 0 <= i.ordinal < len(lines):
            return None
        lines = [lines[i.ordinal]]
    if source:
        term = re.compile(rf"\b{re.escape(source.casefold())}(?!\w)")
        lines = [
            line
            for line in lines
            if source.upper() == line["id"] or term.search(line["name"].casefold())
        ]
    return lines[0] if len(lines) == 1 else None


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
        # A client button may supply an action without text. Conflicting text
        # must never turn an edit, allergy disclosure or refusal into consent.
        self.conflicting_action = bool(action and intent.text and action != intent.action)
        self.action = intent.action if self.conflicting_action else action or intent.action
        self.explicit = bool(action)
        self.decision_id, self.evaluation, self.emit = decision_id, evaluation, emit
        self.call_count = 0
        self.profile = state["profile"]
        self.context = state.get("agent", {})
        self.route = None
        self.next_context = {}
        self.refining = False
        self.settings = state.get("ai", {})
        self.style = self.settings.get("style", "balanced")
        self.hinglish = self.settings.get("language") == "hinglish" or intent.hinglish

    def say(self, english, hinglish):
        return hinglish if self.hinglish else english

    def progress(self, english, hinglish):
        self.send("ProgressDelta", text=self.say(english, hinglish))

    def write(self, answer):
        for part in re.findall(r".{1,44}(?:\s+|$)|\S+\s*", answer):
            self.send("TextDelta", text=part)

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
        if cart["warnings"]:
            return self.blocked(cart)
        if not cart["lines"]:
            self.next_context = self.context
            return "clarify", self.say(
                "Your cart is empty. What would you like to add?", "Cart khaali hai. Kya add karein?"
            )
        # Cart data already came from MCP. Show the confirmed lines while checkout
        # independently verifies this revision, without claiming an order was placed.
        items = ", ".join(f"{line['quantity']} × {line['name']}" for line in cart["lines"])
        self.write(self.say(f"{items} from ", f"{items}, "))
        self.progress(
            "Verifying the total and delivery time…", "Total aur delivery time check ho rahe hain…"
        )
        review = await self.tool("preview_order", expected_revision=cart["revision"])
        p = review["preview"]
        self.send("CartUpdated", cart=review)
        self.send("PreviewReady", preview=p)
        more = ""
        if self.style == "detailed":
            more = (
                " " + " · ".join(f"{line['id']} at ₹{line['price']} each" for line in p["lines"]) + "."
            )
        if p["total"] > 2000:
            ask = self.say(
                f"Total ₹{p['total']}. Review this high-value order? A second confirmation is required.",
                f"Total ₹{p['total']}. Is amount ke liye do baar confirm karna hoga. Pehle confirm karein?",
            )
        else:
            ask = self.say(
                f"Place this order for ₹{p['total']}?", f"Total ₹{p['total']}. Order place karein?"
            )
        eta = self.say(f"about {p['eta_minutes']} min", f"lagbhag {p['eta_minutes']} min mein delivery")
        return (
            "preview",
            f"{p['restaurant']['name']} · {eta}.{more} {ask}",
        )

    async def approve(self, cart):
        p = cart.get("preview")
        if not p or self.decision_id != p["decision_id"]:
            self.next_context = self.context
            return (
                "clarify",
                self.say(
                    "I need the current order review before I can do that. Review your cart and confirm the exact total.",
                    "Pehle abhi ka cart review karke total confirm karein. Abhi order place nahi hua.",
                ),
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
            return "declined", self.say(
                "No order placed. I kept the items in your cart.",
                "Order place nahi hua. Items cart mein hain.",
            )
        if not self.explicit and self.context.get("awaiting_choice"):
            self.next_context = self.context
            return (
                "clarify",
                self.say(
                    "Which dish would you like? Use the cart's review button to confirm an order.",
                    "Kaunsi dish chahiye? Order confirm karne ke liye cart mein Review dabayein.",
                ),
            )
        args = {"confirmation_id": p["confirmation_id"], "decision_id": self.decision_id}
        if p.get("challenge_id"):
            args["challenge_id"] = p["challenge_id"]
        order = await self.tool("place_order", **args)
        if order["status"] == "awaiting_second_approval":
            self.send("PreviewReady", preview=order)
            return (
                "challenge",
                self.say(
                    f"No order placed yet. Final confirmation needed. Place the order for ₹{order['total']}?",
                    f"Order abhi place nahi hua. Ek baar aur confirm karein. ₹{order['total']} ka order place karun?",
                ),
            )
        self.send("OrderUpdated", order=order)
        return (
            "placed",
            self.say(
                f"Order {order['order_id']} placed for ₹{order['total']}. Estimated delivery in {order['eta_minutes']} minutes.",
                f"₹{order['total']} ka order {order['order_id']} place ho gaya. Delivery lagbhag {order['eta_minutes']} minute mein hogi.",
            ),
        )

    async def find(self, cart):
        i = self.i
        old = _line(i, cart) if self.action == "swap" else None
        if self.action == "swap" and not old:
            if cart["lines"]:
                self.next_context = pending_edit(i, cart["revision"])
            return "clarify", self.say(
                "Which item in your cart should I swap? Include its dish ID.",
                "Cart mein kaunsi dish badalni hai? Uski dish ID batayein.",
            )
        if old:
            if i.restaurant and i.restaurant.casefold() not in {
                old["restaurant_id"].casefold(),
                old["restaurant_name"].casefold(),
            }:
                return "clarify", self.say(
                    "A swap must stay at the same restaurant. Which dish on this menu would you like?",
                    "Swap ke liye restaurant wahi rehna chahiye. Is menu se kaunsi dish chahiye?",
                )
            i.quantity = i.quantity if i.explicit_quantity else old["quantity"]
            if i.constraints.get("max_spice") in {0, 2}:
                if old["spice_level"] == 0:
                    return (
                        "clarify",
                        self.say(
                            "That item is already spice level 0. Would you like to try a different dish?",
                            "Is dish ka spice level pehle se 0 hai. Koi aur dish try karein?",
                        ),
                    )
                i.constraints["max_spice"] = min(i.constraints["max_spice"], old["spice_level"] - 1)
        remembered = {}
        if i.memory:
            self.progress("Checking previous orders…", "Pichhle orders check ho rahe hain…")
            remembered = {
                line["dish_id"]: line
                for line in prior_dishes(self.state, last=i.memory == "last")
                if (not i.dish_id or i.dish_id == line["dish_id"])
                and (not i.query or i.query in line["name"].casefold())
            }
            if not remembered:
                return "clarify", self.say(
                    "I couldn't find a matching past order. What would you like to try?",
                    "Pichhle orders mein aisi dish nahi mili. Aaj kya try karein?",
                )
            if len(remembered) > 5 or i.ordinal is not None:
                return "clarify", self.say(
                    "Several past dishes could match. Which dish name or ID should I look up?",
                    "Pichhle orders mein kayi dishes hain. Kaunsi dish chahiye? Naam ya ID batayein.",
                )
            if len(remembered) > 1:
                self.action = "search"
            else:
                i.dish_id, line = next(iter(remembered.items()))
                if not i.explicit_quantity:
                    i.quantity = line["quantity"]
        prior = self.context.get("options", [])
        if i.ordinal is not None:
            if i.ordinal >= len(prior):
                return "clarify", self.say(
                    "Which dish do you mean? Use its menu ID or name.",
                    "Kaunsi dish? Menu ID ya naam batayein.",
                )
            i.dish_id = prior[i.ordinal]
        elif self.action == "order" and not i.dish_id and i.query and not i.restaurant:
            named = self.context.get("names", {})
            matches = [key for key in prior if i.query in named.get(key, "")]
            exact = [key for key in matches if named[key] == i.query or named[key] in i.text]
            matches = exact or matches
            if len(matches) > 1:
                self.next_context = self.context
                return "clarify", self.say(
                    "Several suggestions match that name. Which dish ID should I add?",
                    "Is naam ki kayi dishes hain. Kaunsi dish ID add karun?",
                )
            if matches:
                i.dish_id = matches[0]
        if i.dish_id in prior and self.action == "order":
            # A failed selection must not discard its original exclusions or cap.
            self.next_context = self.context
            if not i.explicit_quantity and not remembered:
                i.quantity = self.context.get("quantity", 1)
            retained = self.context.get("constraints", {})
            if retained:
                i.constraints = patch_limits(
                    {**self.state, "constraints": retained}, i.constraints, browsing=True
                )

        if not self.refining:
            self.route = resolve_route(self.state, self.evaluation)
        exchange = None
        candidates = []
        filters = i.filters()
        refining = self.context["offers"] if self.refining else None
        if refining and i.cheapest:
            ceiling = refining[0]["price"] * i.quantity - 1
            filters["max_price"] = min(filters.get("max_price", ceiling), ceiling)
        if refining and i.speedy:
            ceiling = refining[0]["eta_minutes"] - 1
            filters["max_eta"] = min(filters.get("max_eta", ceiling), ceiling)
        if self.route and self.route.provider != "builtin":
            self.progress("Checking your meal request…", "Aapki meal request check ho rahi hai…")
            exchange = Exchange(self.route)
            planned = await self.meter(exchange, exchange.propose(_request(i.text, self.profile)))
            # The model can suggest a query, never override explicit meal constraints.
            if not i.dish_id and not i.query and not i.restaurant and not old and not remembered:
                if not i.meal and planned.query and planned.query.lower() in i.text:
                    filters["query"] = planned.query
                if (
                    not i.meal
                    and not i.cuisine
                    and planned.cuisine
                    and planned.cuisine.lower() in i.text
                ):
                    filters["cuisine"] = planned.cuisine
        if i.restaurant and not old and not remembered:
            filters["query"] = i.restaurant
        self.progress(
            "Checking open menus against your preferences…",
            "Aapki pasand ke hisaab se menus check ho rahe hain…",
        )
        if old:
            filters.pop("dish_limit")
            result = await self.tool("get_menu", restaurant_id=old["restaurant_id"], **filters)
            candidates = [
                d
                for d in result["dishes"]
                if d["available"]
                and d["id"] != old["id"]
                and (not i.dish_id or d["id"] == i.dish_id)
                and (not i.query or i.query in d["name"].casefold())
            ]
        else:
            for query in remembered or [filters["query"]]:
                result = await self.tool("search_restaurants", **{**filters, "query": query})
                for restaurant in result["restaurants"]:
                    if i.restaurant and i.restaurant.casefold() not in {
                        restaurant["name"].casefold(),
                        restaurant["id"].casefold(),
                    }:
                        continue
                    for dish in restaurant["dishes"]:
                        if not dish["available"] or (i.dish_id and dish["id"] != i.dish_id):
                            continue
                        if remembered and (
                            dish["id"] != query or menu_key(dish) != menu_key(remembered[query])
                        ):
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
            self.progress(
                f"Comparing {len(candidates)} eligible matches…",
                f"{len(candidates)} matching options compare ho rahe hain…",
            )
            selected = await self.meter(exchange, exchange.stream_turn(candidates))
            if selected != "NONE":
                if not (i.cheapest or i.speedy):
                    candidates.sort(key=lambda d: d["id"] != selected)
            elif candidates:
                return (
                    "clarify",
                    self.say(
                        "Your model couldn't pick a close match. Would you like a different dish or cuisine?",
                        "Model ko sahi match nahi mila. Doosri dish ya cuisine try karein?",
                    ),
                )
        if not candidates:
            if refining and (i.cheapest or i.speedy):
                metric = "cheaper" if i.cheapest else "faster"
                return "clarify", self.say(
                    f"I couldn't find anything {metric} than {refining[0]['name']} with those preferences. Want to try another dish?",
                    "In preferences ke saath aur options nahi mile. Doosri dish dekhein?",
                )
            return self.no_match(cart)
        choices = candidates[:5]
        options = {
            "options": [d["id"] for d in choices],
            "offers": [
                {k: d[k] for k in ("name", "price", "eta_minutes", "rating", "spice_level")}
                for d in choices
            ],
            "query": i.query,
            "cuisine": i.cuisine,
            "restaurant": i.restaurant,
            "names": {d["id"]: d["name"].casefold() for d in choices},
            "options_revision": cart["revision"],
            "quantity": i.quantity,
            "constraints": i.constraints,
        }
        best = choices[0]
        if len(remembered) > 1:
            self.write(
                self.say(
                    "Several dishes match your past orders. ",
                    "Pichhle orders mein kayi dishes mili hain. ",
                )
            )
        elif remembered:
            self.write(self.say("From your order history. ", "Pichhle order se mila. "))
        if self.action == "search":
            self.next_context = options
            extra = ""
            if self.style != "concise":
                extra = self.say(
                    f" and should arrive in about {best['eta_minutes']} minutes",
                    f" · {best['eta_minutes']} min",
                )
                if i.constraints.get("max_spice") is not None or self.style == "detailed":
                    extra += f" · spice {best['spice_level']}/5"
            if self.style == "detailed":
                extra += " · " + (
                    "Listed allergens " + ", ".join(best["allergens"])
                    if best["allergens"]
                    else "No allergens listed"
                )
            self.write(
                self.say(
                    f"I’d suggest {best['name']} from {best['restaurant_name']}. It costs ₹{best['price']}{extra}. ",
                    f"{best['restaurant_name']} mein {best['name']} ₹{best['price']} ka hai{extra}. ",
                )
            )
            self.send("Results", dishes=choices, constraints=i.constraints or None, quantity=i.quantity)
            return "results", self.say(
                "Want to compare the first two, or add one to your cart?"
                if len(choices) > 1
                else "Want it in your cart? Just say “add it”.",
                "Kaunsa add karun?"
                if len(choices) > 1
                else f"Cart mein chahiye? “{best['id']} add karo” likhein.",
            )

        # Read the specific menu before treating the selected result as a proposal.
        if not old:
            menu = await self.tool(
                "get_menu", restaurant_id=best["restaurant_id"], query=best["id"], quantity=i.quantity
            )
            if not any(d["id"] == best["id"] and d["available"] for d in menu["dishes"]):
                return "clarify", self.say(
                    "That item is no longer available. Shall I find another?",
                    "Yeh dish ab available nahi hai. Doosri dhoondhun?",
                )
        args = {"operation": "swap" if old else "add", "dish_id": best["id"], "quantity": i.quantity}
        if old:
            args["previous_dish_id"] = old["id"]
            if len(cart["lines"]) > 1:
                # The menu already verified the replacement's spice level. A
                # request for one milder dish does not apply to the other lines.
                # Any existing cart-wide limits still apply during the edit.
                i.constraints = {
                    k: v for k, v in i.constraints.items() if k not in {"min_spice", "max_spice"}
                }
        return await self.edit(cart, args)

    def no_match(self, cart):
        i = self.i
        allergens = set(i.constraints.get("exclude_allergens", [])) | set(
            cart["constraints"].get("exclude_allergens", [])
        )
        target = i.restaurant or i.dish_id or i.query or i.cuisine or "meal"
        city = self.profile["city"]
        if i.memory:
            return "refuse", self.say(
                "Your past dish isn't available with your current delivery and meal requirements. Would you like to browse alternatives?",
                "Abhi ki delivery aur meal preferences ke saath pichhli dish available nahi hai. Doosre options dikhaun?",
            )
        if self.action == "swap":
            return (
                "refuse",
                self.say(
                    "I couldn't find a matching replacement at this restaurant. Keep your current meal or try another dish?",
                    "Is restaurant mein sahi replacement nahi mila. Wahi dish rakhein ya kuch aur try karein?",
                ),
            )
        if i.restaurant:
            return (
                "clarify",
                self.say(
                    f"I couldn't find an eligible match for {target.title()} in {city}. Which restaurant should I check instead?",
                    f"{city} mein {target.title()} ka match nahi mila. Kaunsa restaurant check karun?",
                ),
            )
        if "soy" in allergens and i.cuisine == "chinese":
            return (
                "refuse",
                self.say(
                    "The Chinese dishes here list soy, which you exclude. Would you like another cuisine without soy?",
                    "Yahan Chinese dishes mein soy listed hai. Soy ke bina koi aur cuisine try karein?",
                ),
            )
        conflict = {"prawn": "shellfish", "crab": "shellfish", "egg": "egg", "peanut": "peanut"}
        for word, allergen in conflict.items():
            if word in i.query and allergen in allergens:
                return (
                    "refuse",
                    self.say(
                        f"I can't recommend {i.query} with your {allergen} exclusion. Would you like a different dish?",
                        f"Aapne {allergen} exclude kiya hai, isliye {i.query} suggest nahi kar sakta. Doosri dish dekhein?",
                    ),
                )
        budget = cart.get("budget")
        limit = f" within your ₹{budget} limit" if budget is not None else ""
        hindi_limit = f" ₹{budget} ke andar" if budget is not None else ""
        return (
            "refuse",
            self.say(
                f"I couldn't find a matching {target} in {city}{limit}. Would you like to try another local option?",
                f"{city} mein{hindi_limit} {target} ka match nahi mila. Koi doosra option dekhein?",
            ),
        )

    async def edit(self, cart, args):
        self.progress(
            "Checking the change against your cart limits…", "Cart ki limits check ho rahi hain…"
        )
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
                "MEAL_DIET_CONFLICT",
                "MEAL_SPICE_CONFLICT",
                "UNVERIFIED_EXCLUSION",
                "RESTAURANT_CLOSED",
                "DISH_NOT_FOUND",
                "CITY_MISMATCH",
                "QUANTITY_EXCEEDED",
                "DISH_UNAVAILABLE",
            }:
                raise
            actual = await self.tool("view_cart")
            self.send("CartUpdated", cart=actual)
            proposal = actual.get("proposal") or {}
            if exc.code == "RESTAURANT_CONFLICT" and proposal.get("lines"):
                return "clarify", self.say(
                    "Your bag is unchanged. Do you want to switch restaurants? Review the replacement in your bag.",
                    "Cart abhi wahi hai. Restaurant badalna hai? Cart mein nayi items review karein.",
                )
            if exc.code == "BUDGET_EXCEEDED" and proposal.get("amount"):
                return "clarify", self.say(
                    f"Your cart is still ₹{actual['total']}. The proposed change needs a ₹{proposal['amount']} limit. "
                    "Use the cart to approve the new limit, then request the edit again, or choose a cheaper option.",
                    f"Cart abhi bhi ₹{actual['total']} ka hai. Is change ke liye ₹{proposal['amount']} ki limit chahiye. "
                    "Cart mein nayi limit approve karke phir se boliye, ya koi sasti dish chuniye.",
                )
            return "refuse", self.say(
                f"{exc.message} I kept the original items.", f"{exc.message} Cart ke items wahi hain."
            )
        if updated["warnings"]:
            return self.blocked(updated)
        self.send("CartUpdated", cart=updated)
        if not updated["lines"]:
            return "cart", self.say(
                "Your bag is empty. Your meal limits still apply.",
                "Cart khaali hai. Meal limits abhi bhi laagu hain.",
            )
        return await self.preview(updated)

    def blocked(self, cart):
        """Report actionable conflicts without exposing new approval credentials."""
        self.send("CartUpdated", cart=cart)
        blocked = ", ".join(line["dish_id"] for line in cart["lines"] if not line["available"])
        details = " ".join(cart["warnings"])
        if blocked:
            details += self.say(f" Check {blocked}.", f" {blocked} check karein.")
        return "refuse", self.say(f"Checkout paused. {details}", f"Checkout ruka hua hai. {details}")

    async def restrict(self, cart):
        i = self.i
        patch = dict(i.constraints)
        # An invalid delivery time must never discard a valid allergy disclosure.
        if "max_eta" in patch and not 1 <= patch["max_eta"] <= 1440:
            patch.pop("max_eta")
        if not i.restriction_only:
            # A spice preference for one dish is never a new hard limit on
            # other lines. The item lookup and cart edit still check it.
            patch.pop("min_spice", None)
            patch.pop("max_spice", None)
        if i.unverified_restriction:
            patch["unverified_exclusion"] = True
        if not patch:
            return cart
        updated = await self.tool(
            "add_to_cart", operation="restrict", expected_revision=cart["revision"], constraints=patch
        )
        return updated

    async def add_multiple(self, cart):
        i = self.i
        if any(
            item.dish_id in self.context.get("options", [])
            or item.query
            and any(item.query in name for name in self.context.get("names", {}).values())
            for item in i.items
        ):
            self.next_context = self.context
            retained = self.context.get("constraints", {})
            if retained:
                i.constraints = patch_limits(
                    {**self.state, "constraints": retained}, i.constraints, browsing=True
                )
                for item in i.items:
                    item.constraints = i.constraints
        self.progress(
            "Checking all requested items together…", "Saari dishes ek saath check ho rahi hain…"
        )
        plan = await plan_basket(i, cart, self.tool)
        if plan.restaurants:
            self.next_context = {
                "options_revision": cart["revision"],
                "basket": {
                    "restaurants": plan.restaurants,
                    "items": request_items(i.items),
                    "constraints": i.constraints,
                },
            }
            choices = ", ".join(plan.restaurants)
            return "clarify", self.say(
                f"Which restaurant should supply the whole order? Reply with one ID from {choices}.",
                f"Poora order kis restaurant se chahiye? Ek ID bhejein — {choices}.",
            )
        if not plan.items:
            if plan.problem == "lookup_limit":
                return "clarify", self.say(
                    "Could you use menu IDs for orders with more than four named dishes?",
                    "Chaar se zyada dishes ke liye menu IDs bhej sakte hain?",
                )
            if plan.problem == "quantity":
                return "clarify", self.say(
                    "How many of each dish? Choose between 1 and 100 portions.",
                    "Har dish ki kitni plates chahiye? 1 se 100 tak chunein.",
                )
            return "refuse", self.say(
                "No items added. I couldn't match the whole request at one restaurant within your limits. Which item should I change?",
                "Koi item add nahi hui. Ek restaurant mein saari dishes aapki limits mein nahi mili. Kaunsi dish badlein?",
            )
        return await self.edit(cart, {"operation": "add_many", "items": plan.items})

    async def respond(self):
        i = self.i
        self.progress("Checking your current cart…", "Aapka cart check ho raha hai…")
        cart = await self.tool("view_cart")
        # A reset or completed order advances the cart even when it was empty.
        # Never resurrect a retired selection or its meal limits in a new cart.
        if self.context.get("options_revision", cart["revision"]) != cart["revision"]:
            self.context = {}
        if not self.explicit and self.action == "search":
            if answer := conversation(i.text, self.context, self.hinglish):
                self.next_context = self.context
                return "clarify", answer
            offers = self.context.get("offers")
            if offers and re.fullmatch(
                r"(?:(?:show me|can you find) )?(?:(?:something|anything|a bit|any|what about) )?"
                r"(?:cheaper|faster|cheaper options|faster options|under (?:₹|rs ?)?\d+(?: minutes?)?)(?: please)?",
                i.text,
            ):
                self.refining = True
                if not cart["lines"]:
                    i.restriction_only = i.restriction_update = False
                i.query = self.context.get("query", "")
                i.cuisine = self.context.get("cuisine", "")
                i.restaurant = self.context.get("restaurant", "")
                i.quantity = self.context["quantity"]
                if "cheaper" in i.text or "faster" in i.text:
                    i.question = ""
                    i.cheapest = "cheaper" in i.text
                    i.speedy = not i.cheapest
                i.constraints = patch_limits(
                    {**self.state, "constraints": self.context["constraints"]},
                    i.constraints,
                    browsing=True,
                )
                self.next_context = self.context
            elif i.text in {
                "i'm hungry",
                "i am hungry",
                "surprise me",
                "what should i eat",
                "what do you recommend",
                "suggest something",
            }:
                i.question = ""
                i.meal = True
        # Bind a pronoun only to a single offer in this cart revision. Never
        # reinterpret a negation or a query about the offer as an order.
        if self.context.get("options") and re.fullmatch(
            r"(?:please )?(?:add|order|take|get me) (?:it|this|that|this one|that one)(?: please)?",
            i.text,
        ):
            if len(self.context["options"]) != 1:
                self.next_context = self.context
                return "clarify", self.say(
                    "Which suggestion should I add? Reply with its ID or position.",
                    "Kaunsa option add karun? Uski ID ya number batayein.",
                )
            i.ordinal = 0
            i.question = ""
            self.action = i.action = "order"
        resumed = resume_edit(self.context, i, cart) or restaurant_reply(self.context, i)
        if resumed and not self.explicit:
            self.i = i = resumed
            self.action = i.action
            self.hinglish |= i.hinglish
        elif selection_matches(self.context, i) and not self.explicit:
            self.action = i.action = "order"
        if i.restriction_update or i.restriction_only or i.unverified_restriction:
            cart = await self.restrict(cart)
            if cart["warnings"] and self.action not in {"remove", "set", "swap"}:
                return self.blocked(cart)
            self.send("CartUpdated", cart=cart)
            if self.context.get("options"):
                # This specific revision change only tightened the existing
                # meal. Preserve prior choices and verify them again on use.
                self.context = {**self.context, "options_revision": cart["revision"]}
            if i.restriction_only and not i.question:
                self.next_context = self.context
                limits = restriction_text(cart["constraints"])
                return "cart", self.say(
                    f"Current meal limits · {limits}. Review your bag before checkout.",
                    f"Is meal ki limits · {limits}. Order se pehle cart review karein.",
                )
        if self.conflicting_action:
            self.next_context = self.context
            return "clarify", self.say(
                "Your message and the selected action disagree. Would you like to review your bag again?",
                "Message aur action alag hain. Cart dobara review karein?",
            )
        if self.action in {"approve", "decline"}:
            return await self.approve(cart)
        if self.action == "cart":
            self.next_context = self.context
            if cart["warnings"]:
                return self.blocked(cart)
            self.send("CartUpdated", cart=cart)
            count = sum(line["quantity"] for line in cart["lines"])
            return "cart", self.say(
                f"Your cart contains {count} items totalling ₹{cart['total']}.",
                f"Cart mein {count} items hain. Total ₹{cart['total']}.",
            )
        if self.action == "preview":
            return await self.preview(cart)
        if self.action == "track":
            self.next_context = self.context
            history = list(self.state.get("orders", {}).values())
            if not history:
                return (
                    "clarify",
                    self.say(
                        "I couldn't find a previous order to track. Would you like to start one?",
                        "Track karne ke liye koi order nahi mila. Naya order shuru karein?",
                    ),
                )
            latest = max(history, key=lambda order: order["created_at"])
            order = await self.tool("track_order", order_id=latest["order_id"])
            self.send("OrderUpdated", order=order)
            stage = order["status"].replace("_", " ").lower()
            return "tracking", self.say(
                f"Order {order['order_id']} is {stage}. Check Orders for its timeline.",
                f"Order {order['order_id']} ka status {stage} hai. Timeline ke liye Orders dekhein.",
            )
        if self.action == "manage":
            return (
                "clarify",
                self.say(
                    "Use Orders to confirm a cancellation or the cart to start a new order. Which would you like?",
                    "Cancel karne ke liye Orders kholiye. Naya order cart se shuru kar sakte hain. Kya karein?",
                ),
            )
        if self.action not in {"search", "order", "swap", "set", "remove"}:
            raise Problem("UNKNOWN_ACTION", "Choose a supported chat action.", 422)
        # Even an edit that leads to clarification must retire prior consent.
        if (self.action != "search" or i.question) and (p := cart.get("preview")):
            cart = await self.tool(
                "preview_order",
                action="decline",
                confirmation_id=p["confirmation_id"],
                decision_id=p["decision_id"],
                expected_revision=cart["revision"],
            )
            self.send("CartUpdated", cart=cart)
        if i.question:
            self.next_context = self.context
            return "clarify", self.say(i.question, i.question_hi)
        if i.items and self.action == "order":
            return await self.add_multiple(cart)
        if self.action in {"set", "remove"}:
            line = _line(i, cart)
            if not line:
                if cart["lines"]:
                    self.next_context = pending_edit(i, cart["revision"])
                return (
                    "clarify",
                    self.say(
                        "Which dish do you mean? Reply with a dish name or ID from your bag.",
                        "Cart mein kaunsi dish badalni hai? Ek item ka naam ya ID batayein.",
                    ),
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
                        "awaiting_choice": bool(turn.next_context.get("awaiting_choice"))
                        or outcome in {"results", "clarify", "refuse"},
                    }
                turn.write(answer)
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

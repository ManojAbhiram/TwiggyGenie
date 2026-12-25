"""Resolve short replies using only revision-bound, structured conversation state."""

import re

from .intent import Intent


def conversation(text: str, context: dict, hinglish: bool) -> str | None:
    """Answer social turns and questions about the last displayed options locally."""
    if re.fullmatch(
        r"(?:hi+|hey+|hello+|namaste|good (?:morning|afternoon|evening))(?: (?:there|genie|twiggy))?",
        text,
    ):
        if context.get("options"):
            return (
                "Wahi options dekhein ya kuch naya?"
                if hinglish
                else "Hi again! Want to compare those dishes or try something new?"
            )
        return (
            "Namaste! Aaj kya khane ka mann hai?"
            if hinglish or text == "namaste"
            else "Hi! What are you in the mood for today?"
        )
    if re.fullmatch(
        r"(?:thanks|thank you|thank you so much|thanks a lot|shukriya|dhanyavaad)(?: genie)?", text
    ):
        return "Kabhi bhi!" if hinglish else "You're welcome!"
    if text in {"how are you", "how are you doing", "how's it going"}:
        return (
            "Main badhiya hoon! Aap kaise hain?"
            if hinglish
            else "I'm doing well, thanks! How's your day going?"
        )
    if text in {"help", "what can you do", "who are you", "how does this work"}:
        return (
            "Main Genie hoon. Menu dekhna hai, dishes compare karni hain ya order track karna hai?"
            if hinglish
            else "I'm Genie. I can find food within your budget, compare dishes, or track an order. What would you like to do?"
        )
    offers = context.get("offers")
    if not offers:
        return None
    if text in {
        "compare",
        "compare them",
        "compare these",
        "what's the difference",
        "compare the first two",
    }:
        selected = offers[:2]
    elif re.fullmatch(
        r"which (?:one )?(?:is |arrives )?(?:the )?(?:cheapest|cheaper|fastest|quickest|mildest|least spicy|spiciest|best rated|highest rated)",
        text,
    ):
        key = (
            "price"
            if "cheap" in text
            else "eta_minutes"
            if "fast" in text or "quick" in text
            else "rating"
            if "rated" in text
            else "spice_level"
        )
        pick = max if "rated" in text or "spiciest" in text else min
        selected = [pick(offers, key=lambda d: d[key])]
    elif text in {
        "how much is it",
        "how spicy is it",
        "how long will it take",
        "why that one",
        "tell me more",
    }:
        selected = offers[:1]
    else:
        return None
    return " ".join(
        f"{d['name']} {('ka price' if hinglish else 'costs')} ₹{d['price']} "
        f"({d['eta_minutes']} min, spice {d['spice_level']}/5, {d['rating']} stars)."
        for d in selected
    )


def pending_edit(i: Intent, revision: int) -> dict:
    """Save the proposed action, never consent, customer text or a confirmation ID."""
    return {
        "options_revision": revision,
        "pending_edit": {
            "action": i.action,
            "quantity": i.quantity,
            "explicit_quantity": i.explicit_quantity,
            "constraints": i.constraints,
            "dish_id": i.dish_id if i.action == "swap" else "",
            "query": i.query if i.action == "swap" else "",
            "cuisine": i.cuisine,
            "restaurant": i.restaurant,
            "hinglish": i.hinglish,
        },
    }


def resume_edit(context: dict, reply: Intent, cart: dict) -> Intent | None:
    """A reply can identify the line. It cannot change the saved action."""
    saved = context.get("pending_edit")
    if not saved or not reply.bare_selection or reply.question or cart["preview"] or cart["proposal"]:
        return None
    if context.get("options_revision") != cart["revision"] or saved["action"] not in {
        "set",
        "remove",
        "swap",
    }:
        return None
    line = reply.dish_id or reply.query
    if reply.ordinal is not None:
        lines = cart["lines"]
        if not 0 <= reply.ordinal < len(lines):
            return None
        line = lines[reply.ordinal]["dish_id"]
    if not line:
        return None
    resumed = Intent(text=reply.text, **saved)
    if resumed.action == "swap":
        resumed.source = line
    elif line.startswith("D") and line[1:].isdigit():
        resumed.dish_id = line
    else:
        resumed.query = line
    return resumed


def selection_matches(context: dict, intent: Intent) -> bool:
    """A bare ID or name counts as a selection only after an actual offer."""
    if not intent.bare_selection or intent.question or not context.get("options"):
        return False
    if intent.ordinal is not None:
        return True
    if intent.dish_id:
        return intent.dish_id in context["options"]
    return bool(intent.query and any(intent.query in n for n in context.get("names", {}).values()))


def restriction_text(limits: dict) -> str:
    parts = []
    if diet := limits.get("diet"):
        parts.append(diet)
    if excluded := limits.get("exclude_allergens"):
        parts.append("exclude " + ", ".join(a.replace("_", " ") for a in excluded))
    if limits.get("max_total") is not None:
        parts.append(
            ("up to " if limits.get("inclusive", True) else "under ") + f"₹{limits['max_total']}"
        )
    if limits.get("max_eta"):
        parts.append(f"within {limits['max_eta']} min")
    if "min_spice" in limits or "max_spice" in limits:
        parts.append(f"spice {limits.get('min_spice', 0)}–{limits.get('max_spice', 5)}")
    return " · ".join(parts)

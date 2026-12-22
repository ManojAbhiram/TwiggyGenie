"""Recognise explicit item lists without treating a modifier or an alternative as an item."""

import re
from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .intent import Intent


_SEPARATOR = re.compile(
    r"\s*(?:,|;|&|\+|\b(?:and|plus|also|with|as well as|along with|followed by)\b)\s*"
)
_ALTERNATIVE = re.compile(r"\b(?:or(?! less\b)|either|instead of|versus|vs)\b|/")
_WITHHELD = re.compile(r"\b(?:not(?! spicy\b| hot\b)|never|skip|except|hold|omit|leave out)\b")
_FRACTION = re.compile(
    r"\b(?:half|halves|quarters?|one[ -]third|two[ -]thirds|a{1,2}dh[aei])\b"
    r"|[¼½¾⅐-⅞]|(?<!\w)\.\d+|\b\d+\s*/\s*\d+\b"
)
_MODIFIER = re.compile(
    r"(?:please|thanks?|thank you|order|add|bring|send me|get me|give me|i want|i'd like|"
    r"i'll take|buy|for me|for the office|to my cart|to the cart|to cart|at|from|"
    r"i am|i'm|i eat|i only eat|i|only|strictly|a|the|my|"
    r"veg(?:etarian)?|non[ -]?veg(?:etarian)?|eggetarian|jain|"
    r"spicy|hot|mild|quick|cheap|light|fast|"
    r"under|below|up to|upto|at most|within|in|my budget is|budget|total of|total|"
    r"₹?\d+(?:\s*(?:rs\.?|rupees?|min(?:ute)?s?|hrs?|hours?))?)(?=\s|$)"
)


def _modifier_only(part: str) -> bool:
    """Allow a few unambiguous phrases between clauses. Unknown additions require a question."""
    if part.isdigit():
        return False
    while part:
        match = _MODIFIER.match(part)
        if not match:
            return False
        part = part[match.end() :].strip(" .,")
    return True


class ItemParser:
    def __init__(self, foods: tuple[str, ...], numbers: dict[str, int]):
        self.numbers = numbers
        food = "|".join(re.escape(f) for f in sorted(foods, key=len, reverse=True))
        self.target = re.compile(
            rf"\b(?:(?P<id>d\d{{4}})|(?P<food>(?:{food})\b(?: \(coastal\))?(?: \((?:large|combo|regular|special)\))?))(?!\w)"
        )
        count = r"(\d+(?:\.\d+)?|" + "|".join(numbers) + r")"
        self.before = re.compile(
            rf"(?<![\w.])(-?){count}\s*(?:x|(?:plates?|portions?|servings?|pieces?)(?: of)?)?$"
        )
        self.after = re.compile(rf"^(?:x\s*|for\s+)(-?){count}\b(?!\s*(?:min|hour|hr|rupee|rs))")
        self.each = re.compile(rf"\b{count} each\b")

    @staticmethod
    def normalize(text: str) -> str:
        # Give compact forms such as "2xD0001" and "D0001×2" ordinary word boundaries.
        text = re.sub(r"\btimes (?=\w)", "x ", text)
        text = re.sub(r"\b(d\d{4})\s*[x×]\s*(?=\d)", r"\1 x ", text)
        return re.sub(r"\b(\d+)\s*[x×]\s*(?=[a-z])", r"\1 x ", text)

    def bare(self, text: str) -> bool:
        text = re.sub(r"^(?:please |the |that |dish |item )+", "", text)
        text = re.sub(r"(?:,? please| wala| wali| one)$", "", text)
        return bool(
            self.target.fullmatch(text) or text in {"first", "second", "third", "fourth", "fifth"}
        )

    def _quantity(self, prefix: str, suffix: str, each: str | None):
        prefix = re.sub(r"(?:\s+(?:spicy|mild|hot|veg|vegetarian|jain|crispy|plain))+$", "", prefix)
        before, after = self.before.search(prefix), self.after.search(suffix)
        match = before or after
        if match and (match[1] or each or (before and after)):
            return None
        word = match[2] if match else each
        if not word:
            return 1, False
        value = self.numbers.get(word) or (int(word) if word.isdigit() and len(word) <= 3 else 0)
        return (value, True) if 1 <= value <= 100 else None

    def parse(self, i: "Intent", text: str):
        """Build complete sub-requests, or a single question with no partial item list."""
        if i.action == "search":
            i.bare_selection = not (i.question or i.constraints or i.restaurant) and self.bare(text)
            return
        if i.question or i.action not in {"order", "set", "remove"}:
            return
        if _WITHHELD.search(text):
            i.ask(
                "Which dishes should I include? List only the ones you want.",
                "Kaunsi dishes chahiye? Sirf unke naam ya ID batayein.",
            )
            return
        # Check before splitting clauses or assigning a missing quantity its default of one.
        if _FRACTION.search(text):
            i.ask(
                "How many whole portions of each dish would you like?",
                "Har dish ki kitni poori plates chahiye?",
            )
            return
        if _ALTERNATIVE.search(text) or re.search(r"(?:\b(?:and|plus|aur)|[+&])$", i.text):
            i.ask(
                "Which one should I use? Please choose a single dish.",
                "Inmein se kaunsi dish chahiye? Ek option chuniye.",
            )
            return
        targets = list(self.target.finditer(text))
        if not targets:
            return
        parts = [part.strip(" .,") for part in _SEPARATOR.split(text)]
        if i.action != "order":
            if len(targets) > 1:
                i.ask("Which one cart item should I change?", "Cart mein kaunsa ek item badalun?")
            return
        if len(targets) > 25:
            i.ask("Which 25 or fewer dishes should I add?", "Kaunsi 25 ya usse kam dishes add karun?")
            return
        each_match = self.each.search(text)
        each = each_match[1] if each_match else None
        lines = []
        for part in parts:
            part = self.each.sub("", part).strip()
            matches = list(self.target.finditer(part))
            if not matches and _modifier_only(part):
                continue
            if len(matches) != 1:
                i.ask(
                    "Can you list each dish by name or ID, separated by “and”?",
                    "Har dish ka naam ya ID “aur” se alag karke batayenge?",
                )
                return
            target = matches[0]
            quantity = self._quantity(
                part[: target.start()].rstrip(), part[target.end() :].lstrip(), each
            )
            if not quantity:
                i.ask(
                    "How many portions of each dish? Choose 1 to 100 per dish.",
                    "Har dish ki kitni plates chahiye? 1 se 100 tak batayein.",
                )
                return
            count, explicit = quantity
            if len(targets) == 1:
                if explicit:
                    i.quantity, i.explicit_quantity = count, True
                continue
            lines.append(
                replace(
                    i,
                    text=part,
                    dish_id=(target["id"] or "").upper(),
                    query=target["food"] or "",
                    quantity=count,
                    explicit_quantity=explicit,
                    cuisine="",
                    items=[],
                    constraints=i.constraints.copy(),
                    restriction_update=False,
                )
            )
        if len(targets) == 1:
            return
        if i.ordinal is not None or i.memory or len(lines) != len(targets):
            i.ask(
                "Which dishes should I add together? Give me each name or ID.",
                "Kaunsi dishes saath add karun? Har dish ka naam ya ID batayein.",
            )
            return
        i.items = lines
        i.query = i.dish_id = ""
        i.quantity, i.explicit_quantity = 1, False

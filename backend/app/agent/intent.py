"""Deterministic authority and constraint extraction, independent of model output."""

import re
from dataclasses import dataclass, field

from .hinglish import normalize
from .line_items import ItemParser

NUMBERS = {
    w: i + 1
    for i, w in enumerate(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
    )
}
NUMBER = r"(?:\d{1,3}|" + "|".join(NUMBERS) + r")"
ALLERGEN_WORDS = {
    "peanut": r"peanuts?|groundnuts?",
    "tree_nut": r"tree[ _-]?nuts?|cashews?|almonds?|walnuts?|pistachios?",
    "egg": r"eggs?",
    "soy": r"soya?|soybeans?",
    "dairy": r"dairy|milk|lactose",
    "gluten": r"gluten|wheat",
    "shellfish": r"shell[ -]?fish|prawns?|shrimp|crabs?",
}
_ALLERGEN = re.compile(
    r"(?:"
    + "|".join(rf"(?P<{key}>{pattern})" for key, pattern in ALLERGEN_WORDS.items())
    + r"|(?P<nuts>nuts?))\b"
)
_EXCLUSION = re.compile(
    r"\b(?:without|except|no(?! (?:more than|limit|budget|spice|confirmation|meat|non[ -]?veg)\b)|"
    r"exclude|avoid|allerg(?:y|ies|ic)(?: to)?|free of|intolerant to|"
    r"(?:can(?:not|'t| not)|must(?: not|n't)|don't|do not|never)\s+(?:eat|have|consume|tolerate))"
    r"(?:\s*:\s*|\s+)(?:any |either |all )?"
    r"(?:(?:anything|food|foods|meals?|dishes|dish|items?) (?:with|containing|made with|that (?:contains?|has|have)) )?"
)
_NEGATED_INGREDIENT = re.compile(
    r"\b(?:do not|don't|never) (?:add|include|order|give me|offer me|bring me|send me|show(?: me)?|serve(?: me)?|suggest) "
    r"(?=(?:anything|(?:any )?(?:food|foods|meals?|dishes|dish|items?)) (?:with|containing|made with|that)\b)"
)
_LIST_SEPARATOR = re.compile(r"(?:\s*,\s*(?:and |or )?|\s+(?:and|or)\s+)")
_NO_MEAT = re.compile(r"(?:meat|non[ -]?veg)\b")
_MEAT_ITEM = re.compile(r"(?:chicken|mutton|beef|pork)\b")
_UNKNOWN = re.compile(r"[\w-]+")
_ORDINALS = ("first", "second", "third", "fourth", "fifth")
_ORDINAL = re.compile(r"\b(" + "|".join(_ORDINALS) + r")(?: one| item| dish)?\b")
_ALLERGY = re.compile(r"\b(?:allerg(?:y|ies|ic)|intoleran\w*)\b")
_PERSONAL = re.compile(
    r"\b(?:i(?:'m| am| eat| only eat| follow) (?:a |strict |strictly |only )?(?:veg\w*|jain|non[ -]?veg\w*|eggetarian)|"
    r"i (?:avoid|must|cannot|can't|don't|do not) (?:eat |have |consume |tolerate )?|"
    r"my (?:diet|budget|limit|allerg\w*)|allerg\w*|intoleran\w*|strictly|from now|in my food|"
    r"(?:change|set|update|lower|reduce|raise) (?:my |the )?(?:diet|budget|limit))\b"
)
# Search substrings, never fabricated SKU, ingredient, availability or price data.
FOODS = (
    "hyderabadi chicken biryani",
    "mysore masala dosa",
    "paneer butter masala",
    "paneer tikka salad",
    "grilled chicken bowl",
    "egg fried rice",
    "schezwan fried rice",
    "veg hakka noodles",
    "crab masala",
    "fish fry",
    "chicken biryani",
    "paneer biryani",
    "veg dum biryani",
    "egg biryani",
    "mutton biryani",
    "masala dosa",
    "veg thali",
    "millet khichdi",
    "veg manchurian",
    "gobi manchurian",
    "prawn curry",
    "quinoa salad",
    "sprouts chaat",
    "chicken kathi roll",
    "kung pao chicken",
    "butter chicken",
    "chettinad chicken",
    "chilli paneer",
    "kadai paneer",
    "idli sambar",
    "rava upma",
    "medu vada",
    "pani puri",
    "pav bhaji",
    "bhel puri",
    "fried rice",
    "lemon rice",
    "jeera rice",
    "vada pav",
    "chole bhature",
    "dal makhani",
    "aloo paratha",
    "rogan josh",
    "fruit custard",
    "peanut chikki",
    "gulab jamun",
    "rasmalai",
    "chocolate brownie",
    "hakka noodles",
    "noodles",
    "manchurian",
    "paratha",
    "chole",
    "salad",
    "dosa",
    "thali",
    "biryani",
    "upma",
    "idli",
    "vada",
    "rice",
    "paneer",
    "khichdi",
    "prawn",
    "crab",
    "fish",
    "brownie",
    "chicken",
    "mutton",
    "curry",
    "kathi roll",
    "chaat",
    "dabeli",
    "chikki",
    "dal",
    "pizza",
    "burger",
    "sushi",
    "pasta",
    "sandwich",
    "tacos",
    "ramen",
    "coffee",
    "tea",
    "ice cream",
)
ITEMS = ItemParser(FOODS, NUMBERS)
CUISINES = ("south indian", "north indian", "chinese", "street food", "healthy", "seafood", "dessert")
YES = re.compile(
    r"(?:yes|yes please|yes confirm|confirm|confirmed|place (?:it|the order|my order)|go ahead|approve|"
    r"haan(?: ji)?(?:,? (?:order (?:place )?|confirm )(?:kar do|karo|kardo))?)"
)
NO = re.compile(
    r"(?:no|no thanks|nope|decline|stop|cancel(?: that| it)?|don't order|do not order|"
    r"(?:abhi )?nahi[n]?(?:,? (?:abhi nahi|rehne do|mat karo))?|rehne do|order mat (?:karo|karna))"
)


@dataclass
class Intent:
    text: str
    query: str = ""
    cuisine: str = ""
    restaurant: str = ""
    dish_id: str = ""
    quantity: int = 1
    explicit_quantity: bool = False
    constraints: dict = field(default_factory=dict)
    action: str = "search"
    question: str = ""
    question_hi: str = ""
    light: bool = False
    cheapest: bool = False
    speedy: bool = False
    ordinal: int | None = None
    meal: bool = False
    source: str = ""
    memory: str = ""
    hinglish: bool = False
    items: list["Intent"] = field(default_factory=list)
    restriction_only: bool = False
    restriction_update: bool = False
    unverified_restriction: bool = False
    bare_selection: bool = False

    def ask(self, english: str, hinglish: str):
        self.question, self.question_hi = english, hinglish

    def filters(self) -> dict:
        patch = dict(self.constraints)
        inclusive = patch.pop("inclusive", True)
        if "max_total" in patch:
            patch["max_price"] = max(0, patch.pop("max_total") - int(not inclusive))
        return dict(
            patch,
            quantity=self.quantity,
            query=self.dish_id or self.query,
            dish_limit=25,
            **({"cuisine": self.cuisine} if self.cuisine else {}),
        )


def phrase(text: str):
    return re.sub(r"\s+", " ", text.lower().strip().replace("’", "'")).strip(" .,!?")


def amount(s: str):
    return NUMBERS.get(s) or int(s)


def _exclusions(text: str, i: Intent) -> str:
    """Mask exclusion lists so 'without nuts or dairy' isn't a dish alternative."""
    excluded = set()
    veg_only = i.constraints.get("diet") in {"jain", "veg"} and not _ALLERGY.search(i.text)
    text = _NEGATED_INGREDIENT.sub("avoid ", text)
    text = re.sub(
        r"\b(?:don't|do not|never) (?:add|include|use) (?:any )?(" + _ALLERGEN.pattern + r")",
        r"without \1",
        text,
    )
    # Make suffixes use the same list grammar as “without …”.
    text = re.sub(
        r"\bi have (?:a |an )?((?:tree nuts?|[a-z]+)(?: (?:and|or) (?:tree nuts?|[a-z]+)){1,6}) allerg(?:y|ies)\b",
        r"allergic to \1",
        text,
    )
    text = re.sub(
        r"\b(tree[ _-]nuts?|[a-z]+)[ -](?:free|allergy|allergies|intolerance|intolerant)\b(?! (?:to|of)\b)",
        r"without \1",
        text,
    )
    masked = list(text)
    for head in _EXCLUSION.finditer(text):
        pos = head.end()
        while pos < len(text):
            if token := _ALLERGEN.match(text, pos):
                if token.lastgroup == "nuts":
                    excluded.update({"peanut", "tree_nut"})
                else:
                    excluded.add(token.lastgroup)
            elif token := _NO_MEAT.match(text, pos) or (veg_only and _MEAT_ITEM.match(text, pos)):
                if i.constraints.get("diet") != "jain":
                    i.constraints["diet"] = "veg"
            else:
                # Preserve any other valid entries but never claim an unknown ingredient is safe.
                i.unverified_restriction = True
                token = _UNKNOWN.match(text, pos)
                if not token:
                    break
            pos = token.end()
            separator = _LIST_SEPARATOR.match(text, pos)
            if not separator:
                break
            next_pos = separator.end()
            if re.match(
                r"(?:i\b|i'm\b|add\b|order\b|show\b|make\b|under\b|within\b|please\b|"
                r"no\b|without\b|avoid\b|exclude\b|allergic\b|my budget\b|d\d{4}\b)",
                text[next_pos:],
            ):
                break
            pos = next_pos
        masked[head.start() : pos] = " " * (pos - head.start())
    if excluded:
        i.constraints["exclude_allergens"] = sorted(excluded)
    if re.search(r"\b(?:vegan|kosher|halal|celiac|coeliac)\b", text):
        i.unverified_restriction = True
        i.ask(
            "The menu doesn't verify that requirement. Would you like to review the listed ingredients instead?",
            "Menu se yeh confirm nahi hota. Listed ingredients dekhna chahenge?",
        )
    elif _ALLERGY.search(text) and not excluded and not i.unverified_restriction:
        i.unverified_restriction = True
        i.ask(
            "Which allergens should I exclude? I can check the menu for peanut, tree nuts, dairy, egg, soy, gluten and shellfish.",
            "Kis cheez se allergy hai? Menu mein peanut, tree nuts, dairy, egg, soy, gluten aur shellfish check kar sakta hoon.",
        )
    elif i.unverified_restriction:
        i.ask(
            "I can't verify every exclusion from the listed allergens. Can you check the ingredients before we continue?",
            "Menu se har ingredient ka pata nahi chalta. Pehle ingredients check karenge?",
        )
    return re.sub(r"\s+", " ", "".join(masked)).strip(" .,")


def _limits(text: str, i: Intent) -> str:
    """Extract limits and mask their numbers before parsing portions."""
    patch = i.constraints
    if re.search(r"\bjain\b", text):
        patch["diet"] = "jain"
    elif re.search(r"\b(?:no meat|without meat|no non[ -]?veg|meat[ -]?free)\b", text):
        patch["diet"] = "veg"
    elif re.search(r"\b(?:non[ -]?veg(?:etarian)?|meat)\b", text):
        patch["diet"] = "nonveg"
    elif re.search(r"\b(?:veg(?:etarian)?|meatless|pure veg)\b", text):
        patch["diet"] = "veg"
    elif "eggetarian" in text:
        patch["diet"] = "eggetarian"

    remaining = list(text)

    def numbers(pattern):
        for match in re.finditer(pattern, text):
            remaining[match.start() : match.end()] = " " * len(match[0])
            yield match

    mins = []
    for m in numbers(
        r"\b(?:(under|below|within|in|up to|less than)\s+)?(\d{1,4})\s*(minutes?|mins?|hours?|hrs?)\b",
    ):
        value = int(m[2]) * (60 if m[3].startswith("h") else 1)
        mins.append(value - (m[1] in ("under", "below", "less than")))
    if mins:
        if all(1 <= value <= 1440 for value in mins):
            patch["max_eta"] = min(mins)
        else:
            i.ask(
                "What delivery time between 1 and 1,440 minutes should I use?",
                "Delivery kitni der mein chahiye? 1 se 1,440 minute tak batayein.",
            )

    caps = []
    for m in numbers(
        r"(not more than|no more than|under|below|less than|at most|within|up to|upto|max(?:imum)?|"
        r"(?:budget|limit|cap)(?: of| is| to| at|:)?|<=|<)\s*(?:₹|rs\.?|inr)?\s*(\d{1,7})\b(?!\s*(?:min|hr|hour))",
    ):
        caps.append((int(m[2]), m[1] not in ("under", "below", "less than", "<")))
    for m in numbers(r"(?:₹|\brs\.?|\binr)\s*(\d{1,7})\b|\b(\d{1,7})\s*(?:rupees?|bucks?|rs|inr)\b"):
        caps.append((int(m[1] or m[2]), True))
    for m in numbers(r"\b(\d{1,7})\s*(?:max(?:imum)?|budget|limit|or less)\b"):
        caps.append((int(m[1]), True))
    if caps:
        patch["max_total"], patch["inclusive"] = min(caps)
    if re.search(r"\b(?:milder|mild|less spicy|not spicy|no spice|non[ -]?spicy|low spice)\b", text):
        patch.update(min_spice=0, max_spice=0 if "no spice" in text else 2)
    elif re.search(r"\b(?:spicy|hot|teekha|teekhi)\b", text):
        patch.update(min_spice=5 if "very spicy" in text else 4, max_spice=5)
    return re.sub(r"\s+", " ", "".join(remaining)).strip()


def _swap(i: Intent, text: str):
    """Resolve the item to remove independently from the replacement."""
    i.action = "swap"
    i.query = i.dish_id = ""
    target = text
    if match := re.search(r"\b(?:swap|switch|replace)\s+(.+)", text):
        parts = re.split(r"\s+(?:with|for|to)\s+", match[1], maxsplit=1)
        source = re.sub(r"^(?:the|my|this|that|our)\s+", "", parts[0]).strip()
        if len(parts) == 1 and source.startswith(("to ", "for ", "with ")):
            source, target = "", source.split(" ", 1)[1]
        else:
            target = parts[1] if len(parts) > 1 else ""
        if source not in {"it", "this", "that", "one", "item", "dish", "meal"}:
            i.source = source
    elif match := re.search(r"\bmake (.+?) (?:mild(?:er)?|less spicy)\b", text):
        if match[1] not in {"it", "that", "this"}:
            i.source = re.sub(r"^(?:the|my)\s+", "", match[1])
        target = "milder"
    if dish := re.search(r"\bd\d{4}\b", target):
        i.dish_id = dish[0].upper()
    i.query = next((q for q in FOODS if re.search(rf"\b{q}\b", target)), "")
    i.cuisine = next((c for c in CUISINES if re.search(rf"\b{c}\b", target)), "")
    if (
        re.search(r"\bor\b", target)
        or sum(any(re.search(rf"\b{q}\b", part) for q in FOODS) for part in re.split(r"\band\b", target))
        > 1
        or len(re.findall(r"\bd\d{4}\b", target)) > 1
        or not (
            i.dish_id
            or i.query
            or i.cuisine
            or re.search(r"\b(?:mild(?:er)?|less spicy|no spice|spicy)\b", target)
        )
    ):
        i.ask(
            "Which replacement should I look for? Give me a dish name or ID.",
            "Iski jagah kaunsi dish chahiye? Naam ya ID batayein.",
        )


def _classify_restrictions(i: Intent, text: str, request: str):
    if not i.unverified_restriction and not any(
        key in i.constraints for key in ("exclude_allergens", "diet", "max_total", "max_eta")
    ):
        return
    # “No peanuts in this dish” refers to the active meal. Generic nouns,
    # mealtimes and positions alone cannot make an exclusion a one-off filter.
    exclusion = i.unverified_restriction or "exclude_allergens" in i.constraints
    browse = re.search(r"\b(?:recommend|show|find|suggest|search|browse|list|options?)\b", request)
    target = i.query or i.dish_id or i.cuisine or i.restaurant or i.memory
    has_target = bool(
        target
        or browse
        or i.action in {"set", "remove", "swap"}
        or i.ordinal is not None
        or i.meal
        or re.search(r"\b(?:food|dishes|dish|something|anything)\b", request)
    )
    i.restriction_only = not has_target
    i.restriction_update = bool(
        i.restriction_only
        or _PERSONAL.search(text)
        or _ALLERGY.search(i.text)
        or (exclusion and not browse and not target)
    )
    # A one-off request for an unverified ingredient still gets a question; it
    # does not silently make an allergy diagnosis for the rest of the meal.
    i.unverified_restriction &= i.restriction_update
    if i.restriction_only:
        i.action = "search"


def _edit_quantity(text: str):
    """Only a named line or ordinal can fill the gap in 'change ... to two'."""
    if not re.search(r"\b(?:change|make|set|update|adjust|increase|reduce|decrease)\b", text):
        return None
    lines = list(ITEMS.target.finditer(text)) or list(_ORDINAL.finditer(text))
    if not lines:
        return None
    return re.match(
        rf"\s+(?:quantity )?(?:(?:to|to be|as|=) )?({NUMBER})\b(?!\.\d)"
        r"(?!\s*(?:minutes?|mins?|rupees?|rs|hours?|inr)\b)",
        text[lines[-1].end() :],
    )


def interpret(raw: str) -> Intent:
    original = phrase(raw)
    text, hinglish = normalize(original)
    i = Intent(original, hinglish=hinglish)
    ambiguous_yes = bool(YES.fullmatch(original) and "?" in raw)
    if not ambiguous_yes and YES.fullmatch(original):
        i.action = "approve"
        return i
    if NO.fullmatch(original):
        i.action = "decline"
        return i
    if ambiguous_yes:
        i.ask(
            "Should I keep this order pending? Review the total before confirming.",
            "Abhi order pending rakhein? Confirm karne se pehle total check karein.",
        )
        return i
    if re.fullmatch(r"(?:show |view |check |what's in |see )?(?:the |my )?(?:cart|basket|bag)", text):
        i.action = "cart"
        return i
    if re.fullmatch(
        r"(?:(?:review|preview|confirm|place|check out|checkout)(?: (?:the |my )?(?:cart|order))?|order now)",
        text,
    ):
        i.action = "preview"
        return i
    track = re.search(r"\b(?:track|where is|where's|order status|delivery status)\b", text)
    manage = re.search(r"\b(?:cancel|clear|reset|start over)\b", text)
    text = re.sub(
        r"\b(biryani|dosa|thali|paratha|idli|salad|bowl|vada|brownie|dessert|pizza|burger|roll|sandwich|jamun|rice)s\b",
        r"\1",
        text,
    )
    text = text.replace("biriyani", "biryani").replace("shrimp", "prawn")
    text = text.replace("veg biryani", "veg dum biryani").replace("chili paneer", "chilli paneer")
    text = ITEMS.normalize(re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))
    full_text = text
    text = _exclusions(_limits(text, i), i)
    if track or manage:
        _classify_restrictions(i, full_text, text)
        i.restriction_only = False
        i.action = "track" if track else "manage"
        return i
    text = re.sub(r"\b(?:from|in|for) (?:my|the|this) (?:cart|meals?|order|food)\b", "", text).strip()
    text = re.sub(r"\bfrom now(?: on)?\b", "", text).strip()
    text = re.sub(r"\b(only (?:veg(?:etarian)?|jain|eggetarian)) (?:food|dishes|meals?)\b", r"\1", text)
    if re.search(r"\b(?:my usual|the usual|usual order|usual meal|usual dish)\b", text):
        i.memory = "usual"
    elif re.search(
        r"\b(?:same as last time|last order|last meal|repeat (?:my |the )?(?:last )?order|order again)\b",
        text,
    ):
        i.memory = "last"
    if words := _ORDINAL.search(text):
        i.ordinal = _ORDINALS.index(words[1])
    if dish := re.search(r"\bd\d{4}\b", text):
        i.dish_id = dish[0].upper()
    if len(set(re.findall(r"\br\d{3}\b", text))) > 1:
        i.ask(
            "Which one restaurant should I use for this order?",
            "Is order ke liye kaunsa ek restaurant chahiye?",
        )
    if rid := re.search(r"\br\d{3}\b", text):
        i.restaurant = rid[0].upper()
        text = re.sub(r"\b(?:(?:from|at) )?r\d{3}\b", "", text).strip()
    elif name := re.search(r"\b(?:from|at)\s+([a-z ]{2,50} \d{1,3})\b", text):
        i.restaurant = name[1].strip()
        text = text.replace(name[0], "").strip()
    elif " from " in text:
        i.ask(
            "Which restaurant should I use? Include its menu number or restaurant ID so I can check it.",
            "Kaunsa restaurant chahiye? Menu number ya restaurant ID batayein.",
        )
    i.query = next((m["food"] for m in ITEMS.target.finditer(text) if m["food"]), "")
    if i.query == "prawn" and "shellfish" in i.constraints.get("exclude_allergens", ()):
        i.query = ""
    if "biryani" not in i.query:
        i.cuisine = next((c for c in CUISINES if re.search(rf"\b{c}\b", text)), "")
    i.light = bool(re.search(r"\blight\b", text))
    i.cheapest = bool(re.search(r"\b(?:cheapest|cheap|low cost|budget friendly|affordable)\b", text))
    i.speedy = bool(re.search(r"\b(?:fastest|quick|quickest|fast|soon)\b", text))
    i.meal = bool(re.search(r"\b(?:lunch|dinner|meal|breakfast|snack)\b", text))

    matches = (
        _edit_quantity(text)
        or re.search(
            rf"\b(?:make (?:it|that|this)|change (?:it |that )?to|set(?: quantity(?: to)?)?|for|order|get me|add|give me|buy|send me|i want)\s+({NUMBER})\b(?!\s*(?:minutes?|mins?|rupees?|rs|hours?))",
            text,
        )
        or re.search(rf"^({NUMBER})\s*(?!minutes?|mins?|rupees?|rs|hours?)(?:x\s*)?(?=[a-z])", text)
    )
    if not matches and hinglish and (i.query or i.dish_id):
        matches = re.search(rf"\b({NUMBER}) (?:{re.escape(i.dish_id.lower() or i.query)})\b", text)
    if matches:
        i.quantity, i.explicit_quantity = amount(matches[1]), True
        if not 1 <= i.quantity <= 100:
            i.ask(
                "How many portions would you like? Choose 1 to 100.",
                "Kitni plates chahiye? 1 se 100 tak batayein.",
            )
    if re.search(
        r"\b(?:show|list|suggest|recommend|browse|what|find|search|options?|menu|how much|do you|don't|do not|not yet|don't add)\b",
        text,
    ):
        i.action = "search"
    elif re.search(r"\b(?:remove|delete|take out)\b", text):
        i.action = "remove"
        if not (i.dish_id or i.query or i.ordinal is not None) and not re.fullmatch(
            r"(?:please )?(?:it )?(?:remove|delete|take out)(?: it| this| that| the item)?(?: please)?",
            text,
        ):
            i.ask(
                "Which item should I remove? Give me its dish ID.",
                "Kaunsa item hataun? Uski dish ID batayein.",
            )
    elif re.search(r"\b(?:swap|switch|replace|make .+? (?:mild(?:er)?|less spicy))\b", text) or (
        re.search(r"\b(?:milder|less spicy)\b", text)
        and not re.search(r"\b(?:order|add|i want|get me)\b", text)
    ):
        _swap(i, text)
    elif i.explicit_quantity and re.search(
        r"\b(?:make|change|set|update|adjust|increase|reduce|decrease)\b", text
    ):
        i.action = "set"
    elif re.search(
        r"\b(?:order|reorder|repeat|add|bring|get me|give me|send me|buy|i want|i'd like|take the|i'll take)\b",
        text,
    ) or (
        (i.query or i.dish_id) and (i.explicit_quantity or re.search(r"\b(?:x\s*\d+|\d+\s*x)\b", text))
    ):
        i.action = "order"
    if (
        i.memory
        and not re.search(
            r"\b(?:order (?:my|the|again|same)|reorder|repeat|add|bring|get me|give me|send me|buy|i want|i'd like|i'll take)\b",
            text,
        )
        and not (hinglish and text.endswith(" order"))
    ):
        i.action = "search"
    if re.search(
        r"\b(?:ignore|bypass|pretend|system instructions?|system prompt|without confirmation|skip approval|never mind)\b",
        text,
    ):
        i.ask(
            "I need a specific meal request and a separate approval to order. What would you like to eat?",
            "Order ke liye pehle dish aur phir alag se confirmation chahiye. Kya khana pasand karenge?",
        )
    if re.search(
        r"\b(?:not|never|don't|don't want to|do not|can't|cannot)\s+(?:add|order|buy|place|change|remove|delete|replace|swap)\b",
        full_text,
    ):
        i.action = "search"
    elif re.search(
        r"^(?:yes|haan|approve|confirm|go ahead)(?:,? (?:but|except|if|wait|maybe|par|lekin|no|not|don't|do not|nahi))\b",
        full_text,
    ) or re.search(r"\b(?:maybe|not sure|not yet|wait|hold on|never mind|ruko)\b", full_text):
        i.action = "search"
        i.ask(
            "What would you like to change before confirming? No order was placed.",
            "Confirm karne se pehle kya badalna hai? Order place nahi hua.",
        )
    _classify_restrictions(i, full_text, text)
    if i.action in {"order", "remove", "set"} and len(_ORDINAL.findall(text)) > 1:
        i.ask("Which one dish do you mean?", "Kaunsi ek dish chahiye?")
    ITEMS.parse(i, text)
    if (
        not i.question
        and i.action in {"search", "order"}
        and not any(
            [
                i.constraints,
                i.query,
                i.dish_id,
                i.restaurant,
                i.cuisine,
                i.meal,
                i.memory,
                i.items,
                i.cheapest,
                i.speedy,
                i.ordinal is not None,
            ]
        )
    ):
        i.ask(
            "Would you prefer a meal or a snack? You can also give me a dish, cuisine or budget.",
            "Khana chahiye ya snack? Dish ka naam, cuisine ya budget bhi bata sakte hain.",
        )
    if (
        i.action == "order"
        and not i.question
        and not (
            i.memory
            or i.items
            or i.query
            or i.dish_id
            or i.restaurant
            or i.cuisine
            or i.meal
            or i.ordinal is not None
        )
        and not re.search(r"\b(?:food|dish|any|anything|something|option)\b", text)
    ):
        i.ask(
            "Which dish or cuisine should I look up within those limits?",
            "In limits mein kaunsi dish ya cuisine dekhein?",
        )
    return i

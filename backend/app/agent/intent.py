"""Deterministic authority and constraint extraction, independent of model output."""

import re
from dataclasses import dataclass, field

from .hinglish import normalize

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
# Search substrings, never fabricated SKU, ingredient, availability or price data.
FOODS = (
    "hyderabadi chicken biryani",
    "mysore masala dosa",
    "paneer butter masala",
    "paneer tikka salad",
    "grilled chicken bowl",
    "egg fried rice",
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


def _limits(text, i):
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

    excluded = set()
    # Scan a bounded phrase after each exclusion once. Avoid repeating a
    # backtracking expression over arbitrary comma- or 'and'-separated text.
    phrases = re.findall(
        r"\b(?:without|except|no|exclude|avoid|allerg\w*(?: to)?|free of|intolerant to|"
        r"(?:can(?:not|'t| not)|must(?: not|n't))\s+(?:eat|have|consume|tolerate))\s+([^.;!?]{1,96})",
        text,
    )
    for name, pattern in ALLERGEN_WORDS.items():
        token = rf"\b(?:{pattern})\b"
        if re.search(rf"{token}[ -]?(?:free|allerg\w*|intoleran\w*)", text) or any(
            re.search(token, segment) for segment in phrases
        ):
            excluded.add(name)
    if re.search(r"\b(?:nut[ -]free|no nuts|allergic to nuts|without nuts)\b", text):
        excluded.update({"peanut", "tree_nut"})
    if excluded:
        patch["exclude_allergens"] = sorted(excluded)
    if re.search(r"\b(?:vegan|kosher|halal|celiac|coeliac)\b", text):
        i.ask(
            "The menu doesn't verify that requirement. Would you like to review the listed ingredients instead?",
            "Menu se yeh confirm nahi hota. Listed ingredients dekhna chahenge?",
        )
    if re.search(r"\ballerg\w*\b", text) and not excluded:
        i.ask(
            "Which allergens should I exclude? I can check the menu for peanut, tree nuts, dairy, egg, soy, gluten and shellfish.",
            "Kis cheez se allergy hai? Menu mein peanut, tree nuts, dairy, egg, soy, gluten aur shellfish check kar sakta hoon.",
        )
    for segment in phrases:
        # Do not silently drop an unsupported ingredient next to a known one.
        for item in re.split(r",\s*|\s+(?:and|or)\s+", segment):
            item = re.sub(r"^(?:any |either |no |and |or )+", "", item.strip())
            if not item or re.match(
                r"(?:meat|non[ -]?veg|spice|more than|limit|nuts?|budget|confirmation)\b", item
            ):
                continue
            if any(re.match(rf"(?:{pattern})\b", item) for pattern in ALLERGEN_WORDS.values()):
                continue
            if re.match(
                r"(?:i\b|under\b|within\b|in\b|please\b|up to\b|order\b|add\b|show\b|make\b)", item
            ):
                continue
            i.ask(
                "I can't verify every exclusion from the listed allergens. Can you check the ingredients before we continue?",
                "Menu se har ingredient ka pata nahi chalta. Pehle ingredients check karenge?",
            )
            break

    # Remove thousands separators before parsing. Distinguish ETA from rupees.
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    mins = []
    for m in re.finditer(
        r"\b(?:(under|below|within|in|up to|less than)\s+)?(\d{1,4})\s*(minutes?|mins?|hours?|hrs?)\b",
        text,
    ):
        value = int(m[2]) * (60 if m[3].startswith("h") else 1)
        mins.append(value - (m[1] in ("under", "below", "less than")))
    if mins:
        patch["max_eta"] = min(mins)
        if not 1 <= min(mins) <= 1440:
            i.ask(
                "What delivery time between 1 and 1,440 minutes should I use?",
                "Delivery kitni der mein chahiye? 1 se 1,440 minute tak batayein.",
            )

    caps = []
    for m in re.finditer(
        r"(not more than|no more than|under|below|less than|at most|within|up to|upto|max(?:imum)?|budget(?: of| is)?|<=|<)\s*(?:₹|rs\.?|inr)?\s*(\d{1,7})\b(?!\s*(?:min|hr|hour))",
        text,
    ):
        caps.append((int(m[2]), m[1] not in ("under", "below", "less than", "<")))
    for m in re.finditer(r"(?:₹|rs\.?|inr)\s*(\d{1,7})\b|(\d{1,7})\s*(?:rupees?|bucks?|rs|inr)\b", text):
        caps.append((int(m[1] or m[2]), True))
    if caps:
        patch["max_total"], patch["inclusive"] = min(caps)
    if re.search(r"\b(?:milder|mild|less spicy|not spicy|no spice|non[ -]?spicy|low spice)\b", text):
        patch.update(min_spice=0, max_spice=0 if "no spice" in text else 2)
    elif re.search(r"\b(?:spicy|hot|teekha|teekhi)\b", text):
        patch.update(min_spice=5 if "very spicy" in text else 4, max_spice=5)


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


def interpret(raw: str) -> Intent:
    original = phrase(raw)
    text, hinglish = normalize(original)
    i = Intent(original, hinglish=hinglish)
    if YES.fullmatch(original):
        i.action = "approve"
        return i
    if NO.fullmatch(original):
        i.action = "decline"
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
    if re.search(r"\b(?:track|where is|where's|order status|delivery status)\b", text):
        i.action = "track"
        return i
    if re.search(r"\b(?:cancel|clear|reset|start over)\b", text):
        i.action = "manage"
        return i
    text = re.sub(
        r"\b(biryani|dosa|thali|paratha|idli|salad|bowl|vada|brownie|dessert|pizza|burger)s\b",
        r"\1",
        text,
    )
    text = text.replace("biriyani", "biryani").replace("shrimp", "prawn")
    text = text.replace("veg biryani", "veg dum biryani").replace("chili paneer", "chilli paneer")
    _limits(text, i)
    if re.search(r"\b(?:my usual|the usual|usual order|usual meal|usual dish)\b", text):
        i.memory = "usual"
    elif re.search(
        r"\b(?:same as last time|last order|last meal|repeat (?:my |the )?(?:last )?order|order again)\b",
        text,
    ):
        i.memory = "last"
    if words := re.search(r"\b(first|second|third|fourth|fifth)(?: one)?\b", text):
        i.ordinal = ["first", "second", "third", "fourth", "fifth"].index(words[1])
    if dish := re.search(r"\bd\d{4}\b", text):
        i.dish_id = dish[0].upper()
    if rid := re.search(r"\br\d{3}\b", text):
        i.restaurant = rid[0].upper()
    elif name := re.search(r"\b(?:from|at)\s+([a-z ]{2,50} \d{1,3})\b", text):
        i.restaurant = name[1].strip()
    elif " from " in text:
        i.ask(
            "Which restaurant should I use? Include its menu number or restaurant ID so I can check it.",
            "Kaunsa restaurant chahiye? Menu number ya restaurant ID batayein.",
        )
    i.query = next((q for q in FOODS if re.search(rf"\b{q}\b", text)), "")
    if i.query == "prawn" and "shellfish" in i.constraints.get("exclude_allergens", ()):
        i.query = ""
    if "biryani" not in i.query:
        i.cuisine = next((c for c in CUISINES if re.search(rf"\b{c}\b", text)), "")
    i.light = bool(re.search(r"\blight\b", text))
    i.cheapest = bool(re.search(r"\b(?:cheapest|cheap|low cost|budget friendly|affordable)\b", text))
    i.speedy = bool(re.search(r"\b(?:fastest|quick|quickest|fast|soon)\b", text))
    i.meal = bool(re.search(r"\b(?:lunch|dinner|meal|breakfast|snack)\b", text))

    matches = re.search(
        rf"\b(?:make (?:it|that|this)|change (?:it |that )?to|set (?:quantity (?:to )?)?|for|order|get me|add|give me|buy|send me|i want)\s+({NUMBER})\b(?!\s*(?:minutes?|mins?|rupees?|rs|hours?))",
        text,
    ) or re.search(rf"^({NUMBER})\s*(?:x\s*)?(?=[a-z])", text)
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
        if not (i.dish_id or i.query) and not re.fullmatch(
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
    elif i.explicit_quantity and re.search(r"\b(?:make|change|set)\b", text):
        i.action = "set"
    elif re.search(
        r"\b(?:order|reorder|repeat|add|bring|get me|give me|send me|buy|i want|i'd like|take the|i'll take)\b",
        text,
    ) or (i.query and i.explicit_quantity):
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
    if (
        re.search(r"\b(?:or|instead of)\b", text)
        and i.action == "order"
        and not i.constraints.get("exclude_allergens")
    ):
        i.ask(
            "Which of those options should I add? I'll wait for a single choice.",
            "Inmein se kaunsi dish add karun? Ek option chuniye.",
        )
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
    if i.action in {"order", "swap", "set"} and re.search(
        r"\b(?:not|never|don't|don't want)\s+(?:add|order|buy|place|change|swap)\b", text
    ):
        i.action = "search"
    if re.search(
        r"\b(?:no|without|exclude|allergic to|avoid)\s+(?:onion|garlic|sugar|fish|sesame|mushrooms?)\b",
        text,
    ):
        i.ask(
            "I can't verify that exclusion from the listed allergens. Would you like to check another dish?",
            "Listed allergens se yeh confirm nahi hota. Doosri dish dekhein?",
        )
    return i

"""Roman Hindi meal phrases. Approval is checked separately against the original text."""

import re

NUMBERS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
}
_COUNT = r"(?:\d{1,3}|" + "|".join(NUMBERS) + r")"
_PRICE = r"(?:₹\s*|rs\.?\s*)?(\d{1,7})(?:\s*(?:rupaye?|rupaiye|rupe(?:e?s?)?|rs\.?))?"
_HI = re.compile(
    r"\b(?:haan|nahi|nahin|mera|meri|mere|mujhe|mujhko|mereko|chahiye|chahie|kuch|bhi|hai|hain|hoon|"
    r"karo|kardo|karna|dikhao|dikha|batao|bhej|bata|hatao|hatana|badlo|badal|rakh|lao|kahan|"
    r"teekha|teekhi|tikha|tikhi|mirch|jaldi|halka|halki|sasta|sasti|khana|khaana|nashta|"
    r"bina|mat|rupaye?|rupe|wal[aei]|waala|ke|ki|mein|isko|isse|yeh|usko|uski|aur|ya|pehla|dusra|kar do|kam spicy)\b"
)

_WORDS = {
    "moongfali": "peanut",
    "mungfali": "peanut",
    "moongphali": "peanut",
    "doodh": "dairy",
    "dudh": "dairy",
    "anda": "egg",
    "ande": "egg",
    "kaju": "cashew",
    "badam": "almond",
    "gehun": "wheat",
    "pyaaz": "onion",
    "pyaz": "onion",
    "lehsun": "garlic",
    "lahsun": "garlic",
    "shakahari": "vegetarian",
    "shaakahari": "vegetarian",
    "biriyani": "biryani",
    "chawal": "rice",
    "murgh": "chicken",
    "mithai": "dessert",
    "khana": "meal",
    "khaana": "meal",
    "nashta": "breakfast",
    "halka": "light",
    "halki": "light",
    "jaldi": "fast",
    "sasta": "cheap",
    "sasti": "cheap",
    "kuch": "something",
    "aur": "and",
    "ya": "or",
    "pehla": "first",
    "pehle": "first",
    "pehli": "first",
    "dusra": "second",
    "doosra": "second",
    "dusri": "second",
    "teesra": "third",
    "tisra": "third",
    "chautha": "fourth",
    "paanchva": "fifth",
}


def _amount(word: str) -> str:
    return str(NUMBERS.get(word, word))


def normalize(text: str) -> tuple[str, bool]:
    """Convert only recognised grammar. In particular 'do not' never means quantity two."""
    if not _HI.search(text) and not re.search(
        r"^(?:ek|do|teen) (?:dosa|biryani|thali|idli|paneer)\b", text
    ):
        return text, False
    if re.fullmatch(r"(?:mera |meri )?(?:cart|bag)(?: mein kya hai| dikhao| dikha do)?", text):
        return "show cart", True
    if re.fullmatch(
        r"(?:(?:mera |meri )?(?:cart|order) )?(?:review|preview|checkout)(?: karo| kar do| kardo)?", text
    ):
        return "review", True
    text = re.sub(
        r"\b(?:order|delivery) (?:kaha[n]?|kab|kidhar)\b|\b(?:kahan|kidhar) hai (?:mera )?order\b",
        "track my order",
        text,
    )
    text = re.sub(
        r"\b(\d+) (min(?:ute)?s?|ghant[ae]) se (?:kam|pehle)\b",
        lambda m: f"under {m[1]} {'hours' if m[2].startswith('g') else 'minutes'}",
        text,
    )
    text = re.sub(r"\b\w+\b", lambda m: _WORDS.get(m[0], m[0]), text)
    text = re.sub(r"\b(?:mera|meri) (budget|limit|diet)\b", r"my \1", text)
    text = re.sub(
        r"\b(?:main|mai) (veg(?:etarian)?|jain|eggetarian) (?:hoon|hu|hun)\b", r"i am \1", text
    )
    text = re.sub(
        r"\b(?:pichli|pichhli|last) (?:baar|bar|time) (?:wala|waala|wali|jaisa)\b",
        "same as last time",
        text,
    )
    text = re.sub(r"\b(?:mera|meri|roz ka|hamesha ka) usual\b", "my usual", text)
    text = re.sub(r"\b(?:wahi|wohi|vahi) (?:purana |pichla )?order\b", "my last order", text)
    text = re.sub(r"\b(?:aadhe?|aadha) ghante?\b", "30 minutes", text)
    text = re.sub(r"\bek ghant[ae]\b", "60 minutes", text)
    text = re.sub(
        _PRICE + r"\s*(?:se (?:kam|neeche|niche)|ke neeche)(?: mein| me)?\b", r"under \1", text
    )
    text = re.sub(_PRICE + r"\s*(?:tak|ke (?:andar|ander|andar hi)|mein|me)\b", r"within \1", text)
    text = re.sub(r"\b(?:rupaye?|rupaiye|rupe)\b", "rupees", text)
    text = re.sub(
        r"\b(?:bilkul )?(?:mirch|spicy|tikh[ai]|teekh[ai]) (?:nahi|nahin|mat)\b", "no spice", text
    )
    text = re.sub(r"\b(?:thoda |thodi )?kam (?:mirch|spicy|tikh[ai]|teekh[ai])\b", "mild", text)
    text = re.sub(
        r"\b(?:bahut |bohot |zyada )?(?:teekh[ai]|tikh[ai]|mirch)\b",
        lambda m: "very spicy" if " " in m[0] else "spicy",
        text,
    )
    text = re.sub(r"\b(?:non[ -]?veg|meat) (?:nahi|nahin|mat)\b", "vegetarian", text)
    action = r"(?:order|add|place|swap|change|remove|replace|hatao|badlo|badal|hata)"
    text = re.sub(
        rf"\b(?:{action} (?:mat|nahin?)|(?:mat|nahin?) {action})(?: (?:karo|karna|kar|kijiye|kardo))?\b",
        "do not order",
        text,
    )
    # Postpositions mark the end of the exclusion. Keep it separate from the next request.
    item = r"(?:tree nuts?|[a-z_]+)(?: (?:and|or) (?:tree nuts?|[a-z_]+)){0,6}"
    text = re.sub(rf"\b({item}) ke bina\b", r"without \1.", text)
    text = re.sub(rf"\bbina ({item})(?: ke)?\b", r"without \1.", text)
    text = re.sub(
        rf"\b({item}) (?:(?:se |ki )?allergy(?: hai)?|(?:nahi|nahin)(?: chahiye)?|mat (?:dalna|daalna|dena))\b",
        r"without \1.",
        text,
    )
    text = re.sub(r"\b(?:dikhao|dikha do|batao|bata do|suggest karo|dhundo|kya)\b", "show", text)
    text = re.sub(r"\b(?:hata do|hatao|nikaal do|nikal do|delete karo)\b", "remove", text)
    text = re.sub(
        r"\b(?:mujhe|mujhko|mereko|chahiye|chahie|bhej do|de do|lao|mangao|mangwa do)\b", "i want", text
    )
    text = re.sub(r"\b(?:daal do|dal do|rakh do|add karo|add kar do|add kardo)\b", "add", text)
    text = re.sub(r"\b(?:isko|isse|usko|yeh|ye|wo|woh) ", "it ", text)
    text = re.sub(
        rf"\b(?:it |quantity )?({_COUNT}) (?:kar do|kardo|karo|kar dena)\b",
        lambda m: "make it " + _amount(m[1]),
        text,
    )
    text = re.sub(r"\b(?:it )?mild (?:kar do|kardo|karo|kar dena)\b", "make it mild", text)
    text = re.sub(
        rf"\b({_COUNT}) (?=(?:[a-z]{{3,}}|d\d{{4}})\b)",
        lambda m: (
            m[0] if m[1] == "do" and text[m.end() :].startswith(("not", "you")) else _amount(m[1]) + " "
        ),
        text,
    )
    text = re.sub(r"\b(?:order|book) (?:kar do|kardo|karo|kar dena)\b", "order", text)
    swap = re.fullmatch(r"(?:i want )?(.+?) (?:ki jagah|ke badle|ki jagha) (.+)", text)
    swap = swap or re.fullmatch(
        r"(.+?) ko (.+?) (?:se |mein )?(?:badlo|badal do|replace karo|swap karo)", text
    )
    if swap:
        text = f"swap {swap[1]} for {swap[2]}"
    return text, True

"""Text keys of the curation (spec 0112, *Merchant key*), a copy of the rule for the build scripts.

The application module ``domain/merchant_key.py`` holds the same rule;
``tests/test_merchant_key.py`` compares both (the parity test). Standard library only.
"""

from __future__ import annotations

import re
import unicodedata

THANKS = ("sagt danke", "vielen dank", "danke")
PREFIX_WORDS = [
    "paypal",
    "pp",
    "sumup",
    "zettle",
    "izettle",
    "sq",
    "klarna",
    "visa",
    "mastercard",
    "maestro",
    "girocard",
    "lastschrift",
    "kartenzahlung",
    "sepa",
    "elv",
    "ec",
    "pos",
]
PAYMENT_WORDS = frozenset(PREFIX_WORDS[PREFIX_WORDS.index("visa") :])
LEGAL_FORMS = frozenset(
    [
        "gmbh",
        "mbh",
        "ag",
        "se",
        "kg",
        "kgaa",
        "ohg",
        "gbr",
        "ug",
        "ek",
        "ev",
        "co",
        "inc",
        "ltd",
        "bv",
        "sarl",
    ]
)
COUNTRY_CODES = frozenset(
    ["de", "deu", "at", "ch", "nl", "fr", "lu", "be", "gb", "ie", "us"]
)
# Words that name a kind of shop, never a brand. The application list of the same name
# (domain/merchant_list.GENERIC_WORDS) holds at least these words (a test compares them).
GENERIC_WORDS = frozenset(
    {
        *[
            "markt",
            "market",
            "supermarkt",
            "supermarket",
            "shop",
            "store",
            "stores",
            "tankstelle",
            "tank",
            "fuel",
            "oil",
        ],
        *[
            "apotheke",
            "pharmacy",
            "drogerie",
            "baeckerei",
            "backerei",
            "bäckerei",
            "restaurant",
            "cafe",
            "café",
            "bar",
        ],
        *[
            "hotel",
            "bank",
            "versicherung",
            "energie",
            "strom",
            "gas",
            "kiosk",
            "service",
            "center",
            "centre",
            "discount",
        ],
        *[
            "express",
            "city",
            "bio",
            "fashion",
            "mode",
            "sport",
            "sports",
            "auto",
            "taxi",
            "bus",
            "bahn",
            "post",
            "haus",
            "garten",
        ],
        *[
            "pizza",
            "burger",
            "kebab",
            "doner",
            "döner",
            "imbiss",
            "bistro",
            "pub",
            "kaffee",
            "coffee",
            "fleisch",
            "metzgerei",
        ],
        *[
            "fachmarkt",
            "getraenke",
            "getränke",
            "bau",
            "baumarkt",
            "moebel",
            "möbel",
            "schuhe",
            "optik",
            "optiker",
        ],
        *[
            "tabak",
            "lotto",
            "reisen",
            "fahrrad",
            "blumen",
            "the",
            "der",
            "die",
            "das",
            "und",
            "and",
        ],
    }
)

_NOT_ALNUM = re.compile(r"[\W_]+")
_DIGIT = re.compile(r"\d")


def name_key(text: str) -> str:
    folded = (
        text if text.isascii() else unicodedata.normalize("NFKC", text)
    ).casefold()
    return _NOT_ALNUM.sub(" ", folded).strip()


def _cut(raw: str) -> str:
    at = raw.find("//")
    if at > 0 and any(c.isalnum() for c in raw[:at]) and not raw[:at].endswith(":"):
        return raw[:at]
    return raw


def _drop_thanks(words: list[str]) -> list[str]:
    text = " " + " ".join(words) + " "
    for phrase in THANKS:
        text = text.replace(f" {phrase} ", " ")
    return text.split()


def merchant_key(raw: str) -> str:
    words = [w for w in name_key(_cut(raw)).split() if not _DIGIT.search(w)]
    while True:
        before = list(words)
        words = _drop_thanks(words)
        while len(words) > 1 and words[0] in PREFIX_WORDS:
            words.pop(0)
        words = [w for w in words if w not in PAYMENT_WORDS and w not in LEGAL_FORMS]
        if words and words[-1] in COUNTRY_CODES:
            words.pop()
        if words == before:
            return " ".join(words)


# Common words and family names that are no merchant by themselves (a single word pattern or alias
# of this set is refused, D-292 point 9). The application module holds the same set (a test
# compares them).
COMMON_WORDS = frozenset(
    {
        "fitness",
        "now",
        "luna",
        "flotte",
        "hans",
        "club",
        "energie",
        "bahn",
        "bus",
        "verkehr",
        "stadtwerke",
        "stadtwerk",
        "mobil",
        "express",
        "linie",
        "regio",
        "netz",
        "service",
        "online",
        "shop",
        "store",
        "tv",
        "music",
        "film",
        "video",
        "konrad",
        "grouper",
        "cantus",
        "periscope",
        "christ",
        "classic",
        "closed",
        "expert",
        "forever",
        "genesis",
        "office",
        "outfit",
        "picture",
        "persona",
        "quickly",
        "reserved",
        "rainbow",
        "roller",
        "sooner",
        "stadium",
        "stella",
        "subdued",
        "hammer",
        "orchestra",
        "specialized",
        "sprint",
        "defender",
        "champion",
        "alliance",
        "habitat",
        "electra",
        "tactical",
        "calliope",
        "paprika",
        "enchilada",
        "crackle",
        "shudder",
        "rebus",
        "cebus",
        "picard",
        "zenith",
        "alpine",
        "tidal",
        "adler",
        "bench",
        "coach",
        "combi",
        "comma",
        "giant",
        "guess",
        "lager",
        "lotus",
        "lucid",
        "roots",
        "salsa",
        "sonic",
        "start",
        "total",
        "volta",
        "yours",
        "könig",
        "youtu",
        "disney",
        "paramount",
        "stadt",
        "werke",
        "gruppe",
        "group",
        "media",
        "mobile",
        "digital",
        "travel",
        "ticket",
        "tickets",
        "net",
        "wasser",
        "radio",
        "kino",
        "cinema",
        "box",
        "world",
        "welt",
        "direkt",
        "live",
        "play",
        "plus",
        "gym",
        "health",
        "gesundheit",
        "kasse",
        "krankenkasse",
        "betriebskrankenkasse",
        "ersatzkasse",
        "eisenbahn",
        "nahverkehr",
        "verkehrsbetriebe",
        "verkehrsgesellschaft",
        "regionalbus",
        "stadtbus",
        "versorgung",
        "energieversorgung",
        "mobilitat",
        "mobilität",
        "tour",
        "tours",
        "land",
        "nord",
        "sued",
        "süd",
        "west",
        "ost",
        "tech",
        "global",
        "international",
        "deutschland",
        "germany",
        "bayern",
        "berlin",
        "hamburg",
    }
)


def is_digit_pattern(pattern: str) -> bool:
    return any(_DIGIT.search(w) and re.search(r"[^\W\d_]", w) for w in pattern.split())


def pattern_ok(pattern: str) -> str | None:
    """None when the pattern is allowed, else the reason it is dropped."""
    if not 3 <= len(pattern) <= 100:
        return "length"
    if pattern in GENERIC_WORDS or pattern in COMMON_WORDS:
        return "generic"
    if is_digit_pattern(pattern):
        words = pattern.split()
        if pattern != name_key(pattern):
            return "form"
        if any(_DIGIT.search(w) and not re.search(r"[^\W\d_]", w) for w in words):
            return "digit_word"
        plain = [w for w in words if not _DIGIT.search(w)]
        if " ".join(plain) != merchant_key(" ".join(plain)):
            return "form"
        return None
    if _DIGIT.search(pattern):
        return "form"
    return None if pattern == merchant_key(pattern) else "form"

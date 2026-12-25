"""Vietnamese-aware text normalisation shared by the dataset build and the query path.

Both sides must fold text identically, otherwise an indexed token can never be matched.
"""
import functools
import math
import re
import unicodedata

_WS = re.compile(r"\s+")
_NON = re.compile(r"[^0-9a-z]+")
_SYN = re.compile(r"\b(?:ca phe|caphe|coffee|caffe)\b")
# "Đường" (street) and "Dương" (as in Bình Dương) fold to the same letters, so street words go while accents are still there.
_STREET = re.compile(r"(?<!thành )\b(?:đường|phố|đ\.|street|st\.)(?=[\s,]|$)|(?<=\s)đ(?=\s)")
# Without accents, "duong" counts as a street word only at the start or right after a house number.
_STREET_FOLDED = re.compile(r"^((?:so )?\d\S* )?(?:duong|pho|d) (?=\S+ \S)")
_ADDR = [
    (re.compile(r"\b(q|quan)\.? ?(\d{1,2})\b"), r"quan \2"),
    (re.compile(r"\b(p|phuong)\.? ?(\d{1,2})\b"), r"phuong \2"),
    (re.compile(r"\bdistrict (\d{1,2})\b"), r"quan \1"),
    (re.compile(r"\bward (\d{1,2})\b"), r"phuong \1"),
    (re.compile(r"\bql\.? ?(\d+\w?)\b"), r"quoc lo \1"),
    (re.compile(r"\btp\.? ?hcm\b|\btphcm\b|\bhcmc?\b|\bsai gon\b|\bsaigon\b|\bho chi minh city\b"), "ho chi minh"),
    (re.compile(r"\bhanoi\b"), "ha noi"),
    (re.compile(r"\bdanang\b"), "da nang"),
    (re.compile(r"\bdalat\b"), "da lat"),
    (re.compile(r"\btp\.? "), "thanh pho "),
    (re.compile(r"\bq\. ?"), "quan "),
    (re.compile(r"\bp\. ?"), "phuong "),
    (re.compile(r"\btx\.? "), "thi xa "),
]


def _slow_strip(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


# Precomputed for Latin letters, which is nearly all input; anything else takes the general path.
_TABLE = {c: _slow_strip(chr(c)) for r in (range(0xC0, 0x250), range(0x1E00, 0x1F00)) for c in r}


def strip_accents(s: str) -> str:
    if s.isascii():
        return s
    s = s.translate(_TABLE)
    return s if s.isascii() else _slow_strip(s)


def has_accents(s: str) -> bool:
    return strip_accents(s) != unicodedata.normalize("NFKC", s)


def lower(s: str) -> str:
    """Lowercase, compose accents and collapse space, keeping accents."""
    return _WS.sub(" ", unicodedata.normalize("NFC", s or "").lower()).strip()


def fold(s: str) -> str:
    """Accent-free lowercase words separated by single spaces."""
    return _NON.sub(" ", strip_accents(s or "").lower()).strip()


@functools.lru_cache(100_000)
def fold_name(s: str) -> str:
    return _SYN.sub("cafe", fold(s))


@functools.lru_cache(100_000)
def fold_address(s: str, streets: bool = True) -> str:
    """Fold an address. streets=False keeps "phố/pho" and "st", which in a query may be a dish or a name."""
    s = lower(s)
    if streets:
        s = _STREET.sub(" ", s)
    typed_plain = s.isascii()
    s = _WS.sub(" ", strip_accents(s)).strip()
    if streets and typed_plain:
        s = _STREET_FOLDED.sub(r"\1", s)
    for rx, rep in _ADDR:
        s = rx.sub(rep, s)
    # Keep house numbers such as 106/5 or 25A together: "106/5" -> "106x5".
    s = re.sub(r"(\d+[a-z]?)[/-](?=\d)", r"\1x", s)
    return _NON.sub(" ", s).strip()


def house_number(folded: str) -> str | None:
    m = re.match(r"(?:so )?(\d+[a-z]?(?:x\d+[a-z]?)*)\b", folded)
    return m.group(1) if m else None


def slug(s: str) -> str:
    return fold(s).replace(" ", "")


def phone_key(s: str) -> str | None:
    """Last nine digits: equal for +84 94 709 4742, 0947094742 and 84947094742."""
    d = re.sub(r"\D", "", s or "")
    return d[-9:] if len(d) >= 9 else None


ADMIN_PREFIX = re.compile(r"^(thanh pho|thi xa|thi tran|dac khu|tinh|quan|huyen|phuong|xa) (?=\S)")


def bare_area(folded: str) -> str:
    return ADMIN_PREFIX.sub("", folded)


# Square grid cells, used as index tokens. Level -> cell size in degrees.
CELL = {0: 0.2, 1: 0.05, 2: 0.0125, 3: 0.004, 4: 1.0}


def cell(level: int, lat: float, lng: float) -> str:
    k = CELL[level]
    return f"g{level}a{int(math.floor(lat / k))}o{int(math.floor(lng / k))}"


def cells_for_box(s: float, w: float, n: float, e: float, max_cells: int = 60, coarse: bool = False) -> list[str] | None:
    """Smallest cells that cover the box with at most max_cells tokens; None if the box is too big.

    Cells with a negative index are left out, since no indexed place has one: [] means nothing can match.
    coarse adds the 1-degree level, which only datasets built with it carry.
    """
    for level in (3, 2, 1, 0) + ((4,) if coarse else ()):
        k = CELL[level]
        a0, a1 = math.floor(s / k), math.floor(n / k)
        o0, o1 = math.floor(w / k), math.floor(e / k)
        if (a1 - a0 + 1) * (o1 - o0 + 1) <= max_cells:
            return [f"g{level}a{a}o{o}" for a in range(max(a0, 0), a1 + 1) for o in range(max(o0, 0), o1 + 1)]
    return None


def distance_m(lat1, lng1, lat2, lng2) -> float:
    p = math.pi / 180
    h = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 12742000 * math.asin(min(1, math.sqrt(h)))

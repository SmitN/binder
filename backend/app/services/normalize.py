"""Deterministic normalizers: raw text as printed -> canonical string.

Every function is pure and returns ``None`` when the input is blank or cannot be
normalized; validation treats "raw present but normalized None" as a format problem.
Canonical forms: money "-1234.50" (Decimal, two places), SSN "123-45-6789",
EIN "12-3456789", masked TINs "XXX-XX-1234" / "XX-XXX1234", year "2025",
date ISO "2025-01-31", state "CA", bool "true"/"false", percent "12.50".
"""

import re
from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.schemas.doctypes import FieldKind

_CENTS = Decimal("0.01")
_BLANK_TOKENS = frozenset({"", "-", "--", "n/a", "na", "none"})


def _clean(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = " ".join(raw.split())
    return None if text.lower() in _BLANK_TOKENS else text


def parse_money(raw: str | None) -> Decimal | None:
    """"$1,234.50" -> Decimal("1234.50"); "(123.00)" and "123.00-" are negative."""
    text = _clean(raw)
    if text is None:
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text.endswith("-"):
        negative, text = True, text[:-1]
    text = text.replace("$", "").replace(",", "").replace(" ", "")
    if text.startswith("-"):
        negative, text = not negative, text[1:]
    if not re.fullmatch(r"\d+(\.\d*)?|\.\d+", text):
        return None
    try:
        value = Decimal(text).quantize(_CENTS, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    return -value if negative and value != 0 else value


def normalize_money(raw: str | None) -> str | None:
    value = parse_money(raw)
    return None if value is None else f"{value:.2f}"


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


_MASK = r"[xX*#•]"
_MASKED_SSN = re.compile(rf"^{_MASK}{{3}}-?{_MASK}{{2}}-?(\d{{4}})$")
_MASKED_EIN = re.compile(rf"^{_MASK}{{2}}-?{_MASK}{{3}}(\d{{4}})$")


def normalize_ssn(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    compact = text.replace(" ", "")
    masked = _MASKED_SSN.match(compact)
    if masked:
        return f"XXX-XX-{masked.group(1)}"
    if not re.fullmatch(r"\d{3}-?\d{2}-?\d{4}", compact):
        return None
    d = _digits(compact)
    return f"{d[:3]}-{d[3:5]}-{d[5:]}"


def normalize_ein(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    compact = text.replace(" ", "")
    masked = _MASKED_EIN.match(compact)
    if masked:
        return f"XX-XXX{masked.group(1)}"
    if not re.fullmatch(r"\d{2}-?\d{7}", compact):
        return None
    d = _digits(compact)
    return f"{d[:2]}-{d[2:]}"


def normalize_tin(raw: str | None) -> str | None:
    """SSN- or EIN-shaped input keeps its shape; nine bare digits stay bare because
    the type can't be known from the digits alone."""
    text = _clean(raw)
    if text is None:
        return None
    compact = text.replace(" ", "")
    if re.fullmatch(r"\d{9}", compact):
        return compact
    return normalize_ssn(compact) or normalize_ein(compact)


def normalize_year(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    found = re.findall(r"(?<!\d)(\d{4})(?!\d)", text)
    if len(found) != 1:
        return None
    year = int(found[0])
    return str(year) if 1900 <= year <= 2100 else None


_MONTHS = {
    name: index
    for index, names in enumerate(
        [
            ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
            ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
            ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for name in names
}


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def normalize_date(raw: str | None) -> str | None:
    """Accepts MM/DD/YYYY, M-D-YYYY, YYYY-MM-DD and "Jan 5, 2025". Two-digit years
    are rejected rather than guessed."""
    text = _clean(raw)
    if text is None:
        return None
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text):
        return _iso(int(m[3]), int(m[1]), int(m[2]))
    if m := re.fullmatch(r"([A-Za-z]+)\.? (\d{1,2}),? (\d{4})", text):
        month = _MONTHS.get(m[1].lower())
        return _iso(int(m[3]), month, int(m[2])) if month else None
    return None


_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico",
    "GU": "Guam", "VI": "U.S. Virgin Islands", "AS": "American Samoa",
    "MP": "Northern Mariana Islands",
}
_STATE_BY_NAME = {name.lower(): code for code, name in _STATES.items()}


def normalize_state(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    upper = text.upper().replace(".", "")
    if upper in _STATES:
        return upper
    return _STATE_BY_NAME.get(text.lower())


_TRUE = frozenset({"x", "✓", "✔", "yes", "y", "true", "checked", "[x]"})
_FALSE = frozenset({"no", "n", "false", "unchecked", "[ ]"})


def normalize_bool(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    lowered = text.lower()
    if lowered in _TRUE:
        return "true"
    if lowered in _FALSE:
        return "false"
    return None


def normalize_percent(raw: str | None) -> str | None:
    text = _clean(raw)
    if text is None:
        return None
    value = parse_money(text.rstrip("%").strip())
    if value is None or not (0 <= value <= 100):
        return None
    return f"{value:.2f}"


def normalize_code(raw: str | None) -> str | None:
    text = _clean(raw)
    return None if text is None else text.upper().replace(" ", "")


def normalize_text(raw: str | None) -> str | None:
    return _clean(raw)


_NORMALIZERS: dict[FieldKind, Callable[[str | None], str | None]] = {
    "money": normalize_money,
    "ssn": normalize_ssn,
    "ein": normalize_ein,
    "tin": normalize_tin,
    "text": normalize_text,
    "year": normalize_year,
    "date": normalize_date,
    "code": normalize_code,
    "state": normalize_state,
    "bool": normalize_bool,
    "percent": normalize_percent,
}


def normalize(kind: FieldKind, raw: str | None) -> str | None:
    return _NORMALIZERS[kind](raw)

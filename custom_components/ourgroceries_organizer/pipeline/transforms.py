"""Pure text transformations used by the organizer.

This module intentionally has no Home Assistant or network imports so it can be
unit-tested on its own.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import get_close_matches

# Our own output format: "Pollo (4)".
OUR_FORMAT_RE = re.compile(r"^(?P<base>.+?)\s+\((?P<quantity>\d+)\)$")
_LEADING_DIGITS_RE = re.compile(r"^(?P<quantity>\d+)\s+(?P<base>.+)$")
_TRAILING_DIGITS_RE = re.compile(r"^(?P<base>.+?)\s+(?P<quantity>\d+)$")
_LEADING_X_RE = re.compile(r"^(?P<quantity>\d+)\s*[xX]\s*(?P<base>.+)$")
_TRAILING_X_RE = re.compile(r"^(?P<base>.+?)\s*[xX]\s*(?P<quantity>\d+)$")
_PER_RE = re.compile(r"^(?P<base>.+?)\s+per\s+(?P<token>\S+)$", re.IGNORECASE)
_PAIR_LEADING_RE = re.compile(r"^un\s+paio(?:\s+di)?\s+(?P<base>.+)$", re.IGNORECASE)
_PAIR_TRAILING_RE = re.compile(r"^(?P<base>.+?)\s+un\s+paio(?:\s+di)?$", re.IGNORECASE)
_UN_PO_RE = re.compile(r"^un\s+p[oò]\b", re.IGNORECASE)

NUMBER_WORDS: dict[str, int] = {
    "un": 1,
    "uno": 1,
    "una": 1,
    "due": 2,
    "tre": 3,
    "quattro": 4,
    "cinque": 5,
    "sei": 6,
    "sette": 7,
    "otto": 8,
    "nove": 9,
    "dieci": 10,
    "undici": 11,
    "dodici": 12,
    "tredici": 13,
    "quattordici": 14,
    "quindici": 15,
    "sedici": 16,
    "diciassette": 17,
    "diciotto": 18,
    "diciannove": 19,
    "venti": 20,
}

MAX_QUANTITY = 999


@dataclass(frozen=True, slots=True)
class ParsedItem:
    """A grocery item split into a name and a piece count."""

    base: str
    quantity: int = 1
    explicit: bool = False


def capitalize_first(value: str) -> str:
    """Return the value with its first character uppercased."""
    if not value:
        return value
    return value[0].upper() + value[1:]


def split_on_conjunction(value: str) -> list[str]:
    """Split an item joined with a standalone ``e`` (Italian for "and")."""
    parts = [part.strip() for part in re.split(r"\be\b", value, flags=re.IGNORECASE)]
    parts = [part for part in parts if part]
    return parts if len(parts) > 1 else [value]


def normalize_key(value: str) -> str:
    """Normalize a name for cache lookups and grouping."""
    text = unicodedata.normalize("NFKD", value)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.casefold()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def parse_number_token(token: str) -> int | None:
    """Parse a digit or Italian number word, tolerating small typos."""
    token = token.strip().casefold()
    if not token:
        return None
    if token.isdigit():
        quantity = int(token)
        return quantity if 1 <= quantity <= MAX_QUANTITY else None
    if token in NUMBER_WORDS:
        return NUMBER_WORDS[token]
    # "cuattro" -> "quattro": only accept very close matches so ordinary
    # product words are not mistaken for numbers.
    matches = get_close_matches(token, NUMBER_WORDS.keys(), n=1, cutoff=0.8)
    if matches:
        return NUMBER_WORDS[matches[0]]
    return None


def _clean_base(base: str) -> str:
    return " ".join(base.split()).strip(" ,.;:-")


def _with_quantity(base: str, quantity: int) -> ParsedItem | None:
    base = _clean_base(base)
    if not base or quantity < 1 or quantity > MAX_QUANTITY:
        return None
    return ParsedItem(base=base, quantity=quantity, explicit=True)


def parse_quantity(value: str) -> ParsedItem:
    """Parse a piece count and the underlying name from an item value.

    Handles our own ``Name (n)`` format, digits at either end, ``per <n>``,
    ``Nx``/``xN``, ``un paio`` and Italian number words. When no count is
    present the whole value is the name and the quantity defaults to one.
    """
    text = " ".join(value.split())
    if not text:
        return ParsedItem(base="", quantity=1, explicit=False)

    match = OUR_FORMAT_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), int(match.group("quantity")))
        if parsed:
            return parsed

    if _UN_PO_RE.match(text):
        return ParsedItem(base=_clean_base(text), quantity=1, explicit=False)

    match = _PAIR_LEADING_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), 2)
        if parsed:
            return parsed
    match = _PAIR_TRAILING_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), 2)
        if parsed:
            return parsed

    match = _PER_RE.match(text)
    if match:
        quantity = parse_number_token(match.group("token"))
        if quantity is not None:
            parsed = _with_quantity(match.group("base"), quantity)
            if parsed:
                return parsed

    # Nx before plain digits so "2x latte" does not become base "x latte".
    match = _LEADING_X_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), int(match.group("quantity")))
        if parsed:
            return parsed
    match = _TRAILING_X_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), int(match.group("quantity")))
        if parsed:
            return parsed

    match = _LEADING_DIGITS_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), int(match.group("quantity")))
        if parsed:
            return parsed
    match = _TRAILING_DIGITS_RE.match(text)
    if match:
        parsed = _with_quantity(match.group("base"), int(match.group("quantity")))
        if parsed:
            return parsed

    tokens = text.split()
    if len(tokens) > 1:
        quantity = parse_number_token(tokens[0])
        if quantity is not None:
            parsed = _with_quantity(" ".join(tokens[1:]), quantity)
            if parsed:
                return parsed

        quantity = parse_number_token(tokens[-1])
        if quantity is not None:
            parsed = _with_quantity(" ".join(tokens[:-1]), quantity)
            if parsed:
                return parsed

    return ParsedItem(base=_clean_base(text), quantity=1, explicit=False)


def format_item(base: str, quantity: int) -> str:
    """Format an item using the ``Name (n)`` structure for n > 1."""
    name = capitalize_first(_clean_base(base))
    if quantity > 1:
        return f"{name} ({quantity})"
    return name

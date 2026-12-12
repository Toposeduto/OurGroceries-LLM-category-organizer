"""Tests for the pure text transformations."""

from __future__ import annotations

import pytest
from ourgroceries_organizer.pipeline.transforms import (
    format_item,
    normalize_key,
    parse_number_token,
    parse_quantity,
    split_on_conjunction,
)


@pytest.mark.parametrize(
    ("value", "base", "quantity"),
    [
        ("Uova (10)", "Uova", 10),
        ("Coca Cola (2)", "Coca Cola", 2),
        ("Latte (1)", "Latte", 1),
        ("10 uova", "uova", 10),
        ("uova 10", "uova", 10),
        ("2x latte", "latte", 2),
        ("latte x2", "latte", 2),
        ("cocacole per due", "cocacole", 2),
        ("un paio di guanti", "guanti", 2),
        ("guanti un paio", "guanti", 2),
        ("cuattro pollo", "pollo", 4),
        ("due mele", "mele", 2),
        ("mele due", "mele", 2),
        ("latte", "latte", 1),
    ],
)
def test_parse_quantity(value: str, base: str, quantity: int) -> None:
    parsed = parse_quantity(value)
    assert parsed.base == base
    assert parsed.quantity == quantity


def test_parse_quantity_explicit_flag() -> None:
    assert parse_quantity("10 uova").explicit is True
    assert parse_quantity("Uova (10)").explicit is True
    assert parse_quantity("latte").explicit is False
    assert parse_quantity("un po di sale").explicit is False


def test_parse_quantity_does_not_eat_product_words() -> None:
    # Words that merely resemble numbers must stay part of the name.
    assert parse_quantity("pane").quantity == 1
    assert parse_quantity("sei").base == "sei"


def test_parse_number_token() -> None:
    assert parse_number_token("12") == 12
    assert parse_number_token("quattro") == 4
    assert parse_number_token("cuattro") == 4  # common typo
    assert parse_number_token("venti") == 20
    assert parse_number_token("0") is None
    assert parse_number_token("1000") is None
    assert parse_number_token("latte") is None


@pytest.mark.parametrize(
    ("base", "quantity", "expected"),
    [
        ("latte", 1, "Latte"),
        ("uova", 10, "Uova (10)"),
        ("coca cola", 2, "Coca cola (2)"),
        ("", 1, ""),
        (" Pane  ", 1, "Pane"),
    ],
)
def test_format_item(base: str, quantity: int, expected: str) -> None:
    assert format_item(base, quantity) == expected


def test_split_on_conjunction() -> None:
    assert split_on_conjunction("pane e latte") == ["pane", "latte"]
    assert split_on_conjunction("Pane e Latte e Uova") == [
        "Pane",
        "Latte",
        "Uova",
    ]
    assert split_on_conjunction("pane") == ["pane"]
    # A standalone "e" is required; embedded letters are left alone.
    assert split_on_conjunction("paneelatte") == ["paneelatte"]


def test_normalize_key() -> None:
    assert normalize_key("Coca Colà!") == "coca cola"
    assert normalize_key("  CIPOLLE  ") == "cipolle"
    assert normalize_key("Coca-Cola") == "coca cola"

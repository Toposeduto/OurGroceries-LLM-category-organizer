"""Tests for tolerant JSON extraction."""

from __future__ import annotations

import pytest
from ourgroceries_organizer.pipeline.json_utils import (
    JsonParseError,
    coerce_quantity,
    extract_json_object,
)


def test_extract_plain_json() -> None:
    assert extract_json_object('{"items": []}') == {"items": []}


def test_extract_fenced_json() -> None:
    text = 'Here you go:\n```json\n{"assignments": {"1": "Frutta"}}\n```'
    assert extract_json_object(text) == {"assignments": {"1": "Frutta"}}


def test_extract_json_with_prose() -> None:
    text = 'Sure! {"a": 1} Hope that helps.'
    assert extract_json_object(text) == {"a": 1}


def test_extract_json_errors() -> None:
    with pytest.raises(JsonParseError):
        extract_json_object("")
    with pytest.raises(JsonParseError):
        extract_json_object("no json here")
    with pytest.raises(JsonParseError):
        extract_json_object("[1, 2, 3]")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2", 2),
        (3, 3),
        (2.0, 2),
        (0, None),
        (-1, None),
        (1000, None),
        (True, None),
        ("x", None),
    ],
)
def test_coerce_quantity(value: object, expected: int | None) -> None:
    assert coerce_quantity(value) == expected

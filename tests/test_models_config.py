"""Tests for stored-state serialization and option parsing."""

from __future__ import annotations

from datetime import time
from types import SimpleNamespace

import pytest
from ourgroceries_organizer.config import build_config, parse_run_at
from ourgroceries_organizer.models import StoredState


def test_stored_state_round_trip() -> None:
    state = StoredState(
        baseline={"l1": {"a": "Pane"}},
        canonical={"pane": "Pane"},
        todo_counts={"l1": 3},
        last_run={"l1": "2026-01-01T04:00:00+00:00"},
        last_stats={"l1": {"changed": True}},
    )

    restored = StoredState.from_dict(state.as_dict())

    assert restored.baseline == state.baseline
    assert restored.canonical == state.canonical
    assert restored.todo_counts == state.todo_counts
    assert restored.last_run == state.last_run
    assert restored.last_stats == state.last_stats
    assert restored.is_new is False


def test_stored_state_from_empty_is_new() -> None:
    state = StoredState.from_dict(None)
    assert state.is_new is True
    assert state.baseline == {}


def test_stored_state_ignores_bad_entries() -> None:
    state = StoredState.from_dict(
        {
            "todo_counts": {"l1": "3", "l2": 2, "l3": "x"},
            "last_stats": {"l1": "not-a-dict"},
        }
    )
    assert state.todo_counts == {"l2": 2}
    assert state.last_stats == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("04:00", time(hour=4)),
        ("04:00:00", time(hour=4)),
        ("23:59:59", time(hour=23, minute=59, second=59)),
        ("24:00", time(hour=0)),
        ("", time(hour=4)),
        (None, time(hour=4)),
        ("nope", time(hour=4)),
        ("99:00", time(hour=4)),
    ],
)
def test_parse_run_at(value: object, expected: time) -> None:
    assert parse_run_at(value) == expected


def test_build_config_merges_data_and_options() -> None:
    entry = SimpleNamespace(
        data={"username": "me@example.com", "password": "secret"},
        options={
            "lists": {"l1": "Spesa", "l2": ""},
            "todo_entities": {"l1": "todo.spesa"},
            "openrouter_api_key": "key",
            "run_at": "04:15",
            "debounce_seconds": 60,
            "run_on_start": True,
            "quantity_merge": False,
        },
    )

    config = build_config(entry)  # type: ignore[arg-type]

    assert config.username == "me@example.com"
    assert config.password == "secret"
    assert config.lists == {"l1": "Spesa"}
    assert config.todo_entities == {"l1": "todo.spesa"}
    assert config.openrouter_model  # default applied
    assert config.run_at == time(hour=4, minute=15)
    assert config.debounce_seconds == 60
    assert config.run_on_start is True
    assert config.quantity_merge is False


def test_build_config_clamps_debounce() -> None:
    entry = SimpleNamespace(
        data={},
        options={"debounce_seconds": 5},
    )
    assert build_config(entry).debounce_seconds == 30  # type: ignore[arg-type]

    entry.options = {"debounce_seconds": 999999}
    assert build_config(entry).debounce_seconds == 1800  # type: ignore[arg-type]

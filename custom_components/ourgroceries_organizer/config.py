"""Build runtime configuration from a config entry."""

from __future__ import annotations

from datetime import time
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_DEBOUNCE_SECONDS,
    CONF_LISTS,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_PASSWORD,
    CONF_QUANTITY_MERGE,
    CONF_RUN_AT,
    CONF_RUN_ON_START,
    CONF_TODO_ENTITIES,
    CONF_USERNAME,
    DEFAULT_DEBOUNCE_SECONDS,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_QUANTITY_MERGE,
    DEFAULT_RUN_AT,
    DEFAULT_RUN_ON_START,
    DEFAULT_RUN_TIME,
    MAX_DEBOUNCE_SECONDS,
    MIN_DEBOUNCE_SECONDS,
)
from .models import OrganizerConfig

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


def parse_run_at(value: Any) -> time:
    """Parse the ``run_at`` option into a ``datetime.time``."""
    if isinstance(value, time):
        return value
    if not isinstance(value, str) or not value.strip():
        return DEFAULT_RUN_TIME
    parts = value.strip().split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        second = int(parts[2]) if len(parts) > 2 else 0
    except (TypeError, ValueError):
        return DEFAULT_RUN_TIME
    # TimeSelector can return 24:00 for midnight in some versions.
    if hour == 24 and minute == 0 and second == 0:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return DEFAULT_RUN_TIME
    return time(hour=hour, minute=minute, second=second)


def _as_seconds(value: Any, default: int) -> int:
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_DEBOUNCE_SECONDS, min(seconds, MAX_DEBOUNCE_SECONDS))


def build_config(entry: ConfigEntry) -> OrganizerConfig:
    """Merge credentials with overridable options."""
    data = entry.data
    options = entry.options

    lists = {
        str(list_id): str(name)
        for list_id, name in (options.get(CONF_LISTS) or {}).items()
        if list_id and name
    }
    todo_entities = {
        str(list_id): str(entity_id)
        for list_id, entity_id in (options.get(CONF_TODO_ENTITIES) or {}).items()
        if list_id and entity_id
    }

    return OrganizerConfig(
        username=str(data.get(CONF_USERNAME, "")),
        password=str(data.get(CONF_PASSWORD, "")),
        lists=lists,
        todo_entities=todo_entities,
        openrouter_api_key=str(options.get(CONF_OPENROUTER_API_KEY, "")),
        openrouter_model=str(
            options.get(CONF_OPENROUTER_MODEL) or DEFAULT_OPENROUTER_MODEL
        ),
        run_at=parse_run_at(options.get(CONF_RUN_AT, DEFAULT_RUN_AT)),
        debounce_seconds=_as_seconds(
            options.get(CONF_DEBOUNCE_SECONDS), DEFAULT_DEBOUNCE_SECONDS
        ),
        run_on_start=bool(options.get(CONF_RUN_ON_START, DEFAULT_RUN_ON_START)),
        quantity_merge=bool(options.get(CONF_QUANTITY_MERGE, DEFAULT_QUANTITY_MERGE)),
    )

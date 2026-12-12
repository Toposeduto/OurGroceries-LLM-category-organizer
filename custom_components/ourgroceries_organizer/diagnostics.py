"""Diagnostics support for the integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_OPENROUTER_API_KEY, CONF_PASSWORD
from .runtime import OrganizerRuntime

TO_REDACT = {CONF_PASSWORD, CONF_OPENROUTER_API_KEY}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime: OrganizerRuntime = entry.runtime_data
    coordinator = runtime.coordinator
    last_exception = coordinator.last_exception
    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_options": async_redact_data(dict(entry.options), TO_REDACT),
        "lists": dict(runtime.lists),
        "todo_entities": dict(runtime.config.todo_entities),
        "state": {
            "baseline_lists": {
                list_id: len(items) for list_id, items in runtime.state.baseline.items()
            },
            "canonical_names": len(runtime.state.canonical),
            "todo_counts": dict(runtime.state.todo_counts),
            "last_run": dict(runtime.state.last_run),
            "last_stats": dict(runtime.state.last_stats),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "last_exception": (
                f"{type(last_exception).__name__}: {last_exception}"
                if last_exception
                else None
            ),
        },
    }

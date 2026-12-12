"""Sensor platform: organization status per list."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import OrganizerEntity
from .runtime import OrganizerRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create status sensors for each configured list."""
    runtime: OrganizerRuntime = entry.runtime_data
    entities: list[SensorEntity] = []
    for list_id in runtime.lists:
        entities.append(UncategorizedItemsSensor(runtime, list_id))
        entities.append(LastOrganizedSensor(runtime, list_id))
    async_add_entities(entities)


class UncategorizedItemsSensor(OrganizerEntity, SensorEntity):
    """Number of active items that still have no category."""

    _attr_icon = "mdi:shape-outline"

    def __init__(self, runtime: OrganizerRuntime, list_id: str) -> None:
        super().__init__(runtime, list_id)
        self._attr_translation_key = "uncategorized"
        self._attr_unique_id = f"{runtime.entry.entry_id}_{list_id}_uncategorized"

    @property
    def native_value(self) -> int | None:
        snapshot = (self.coordinator.data or {}).get(self.list_id)
        return snapshot.uncategorized_count if snapshot else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snapshot = (self.coordinator.data or {}).get(self.list_id)
        return {
            "list_id": self.list_id,
            "list_name": self.runtime.list_name(self.list_id),
            "total_items": snapshot.active_count if snapshot else None,
            "last_run": self.runtime.state.last_run.get(self.list_id),
            "last_stats": self.runtime.state.last_stats.get(self.list_id),
        }


class LastOrganizedSensor(OrganizerEntity, SensorEntity):
    """When the list was last organized successfully."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, runtime: OrganizerRuntime, list_id: str) -> None:
        super().__init__(runtime, list_id)
        self._attr_translation_key = "last_organized"
        self._attr_unique_id = f"{runtime.entry.entry_id}_{list_id}_last_run"

    @property
    def native_value(self) -> datetime | None:
        raw = self.runtime.state.last_run.get(self.list_id)
        if not raw:
            return None
        return dt_util.parse_datetime(raw)

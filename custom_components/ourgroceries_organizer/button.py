"""Button platform: manually organize one list."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import OrganizerEntity
from .runtime import OrganizerRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one organize button per configured list."""
    runtime: OrganizerRuntime = entry.runtime_data
    async_add_entities(OrganizeButton(runtime, list_id) for list_id in runtime.lists)


class OrganizeButton(OrganizerEntity, ButtonEntity):
    """Trigger the full pipeline for one list."""

    _attr_icon = "mdi:playlist-edit"

    def __init__(self, runtime: OrganizerRuntime, list_id: str) -> None:
        super().__init__(runtime, list_id)
        self._attr_translation_key = "organize"
        self._attr_unique_id = f"{runtime.entry.entry_id}_{list_id}_organize"

    async def async_press(self) -> None:
        """Run the pipeline now."""
        await self.runtime.trigger.async_run_list(self.list_id, force=True)

"""Base entity and device info for the integration."""

from __future__ import annotations

from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OrganizerCoordinator
from .runtime import OrganizerRuntime


class OrganizerEntity(CoordinatorEntity[OrganizerCoordinator]):
    """Base class for entities belonging to one shopping list."""

    _attr_has_entity_name = True

    def __init__(self, runtime: OrganizerRuntime, list_id: str) -> None:
        super().__init__(runtime.coordinator)
        self.runtime = runtime
        self.list_id = list_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{runtime.entry.entry_id}_{list_id}")},
            name=runtime.list_name(list_id),
            manufacturer="OurGroceries",
            model="Shopping list",
        )

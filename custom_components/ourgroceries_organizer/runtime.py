"""Runtime objects created for each config entry."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .config import OrganizerConfig
from .models import ListSnapshot, StoredState
from .pipeline.client import GroceryClient
from .pipeline.organizer import Organizer
from .state import StateStore

if TYPE_CHECKING:
    from .coordinator import OrganizerCoordinator
    from .trigger import TriggerManager


@dataclass
class OrganizerRuntime:
    """Everything the integration needs while a config entry is loaded."""

    hass: HomeAssistant
    entry: ConfigEntry
    config: OrganizerConfig
    client: GroceryClient
    store: StateStore
    state: StoredState
    lists: dict[str, str]
    coordinator: OrganizerCoordinator = field(init=False)
    organizer: Organizer = field(init=False)
    trigger: TriggerManager = field(init=False)

    def list_name(self, list_id: str) -> str:
        """Return a display name for a list."""
        return self.lists.get(list_id) or self.config.lists.get(list_id) or list_id

    def todo_count(self, list_id: str) -> int | None:
        """Return the current state (item count) of the mapped todo entity."""
        entity_id = self.config.todo_entities.get(list_id)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            return int(state.state)
        except (TypeError, ValueError):
            return None

    async def async_snapshot(self) -> dict[str, ListSnapshot]:
        """Fetch every configured list for the coordinator/sensors."""
        snapshots: dict[str, ListSnapshot] = {}
        for list_id, name in self.lists.items():
            items = await self.client.async_get_items(list_id)
            snapshots[list_id] = ListSnapshot(
                list_id=list_id,
                name=name,
                items=tuple(items),
                active_count=len(items),
                uncategorized_count=sum(1 for item in items if item.uncategorized),
            )
        return snapshots

    async def async_update_list_snapshot(self, list_id: str) -> None:
        """Refresh one list's coordinator data after a run."""
        items = await self.client.async_get_items(list_id)
        snapshot = ListSnapshot(
            list_id=list_id,
            name=self.list_name(list_id),
            items=tuple(items),
            active_count=len(items),
            uncategorized_count=sum(1 for item in items if item.uncategorized),
        )
        data = dict(self.coordinator.data or {})
        data[list_id] = snapshot
        self.coordinator.async_set_updated_data(data)

"""Persistent state backed by Home Assistant's ``Store`` helper."""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .models import StoredState

_LOGGER = logging.getLogger(__name__)


class StateStore:
    """Load and save the integration's snapshot/cache state."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")

    async def async_load(self) -> StoredState:
        """Load persisted state, or return a fresh state on first run."""
        try:
            data = await self._store.async_load()
        except (ValueError, TypeError) as err:
            _LOGGER.warning("Could not load stored state, starting fresh: %s", err)
            return StoredState(is_new=True)
        return StoredState.from_dict(data)

    async def async_save(self, state: StoredState) -> None:
        """Persist state."""
        await self._store.async_save(state.as_dict())

    async def async_remove(self) -> None:
        """Delete the persisted state file."""
        await self._store.async_remove()

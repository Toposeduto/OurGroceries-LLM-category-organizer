"""Coordinator that keeps sensor data fresh without polling for changes."""

from __future__ import annotations

import logging

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from ourgroceries.exceptions import InvalidLoginException

from .const import DOMAIN
from .models import ListSnapshot
from .runtime import OrganizerRuntime

_LOGGER = logging.getLogger(__name__)


class OrganizerCoordinator(DataUpdateCoordinator[dict[str, ListSnapshot]]):
    """Fetch list snapshots for the integration's entities.

    There is deliberately no polling interval: the todo entity listeners are
    the trigger, and the coordinator is refreshed at setup, after runs and on
    demand (``homeassistant.update_entity``).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        runtime: OrganizerRuntime,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,
        )
        self.runtime = runtime

    async def _async_update_data(self) -> dict[str, ListSnapshot]:
        """Fetch all configured lists."""
        try:
            return await self.runtime.async_snapshot()
        except InvalidLoginException as err:
            raise ConfigEntryAuthFailed(
                "OurGroceries rejected the stored credentials"
            ) from err
        except (TimeoutError, ClientError) as err:
            raise UpdateFailed(f"Could not reach OurGroceries: {err}") from err
        except Exception as err:
            raise UpdateFailed(f"Unexpected error fetching lists: {err}") from err

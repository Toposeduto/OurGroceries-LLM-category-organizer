"""The OurGroceries Organizer integration."""

from __future__ import annotations

import logging

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from ourgroceries.exceptions import InvalidLoginException

from .config import build_config
from .const import (
    CONF_DRY_RUN,
    CONF_ENTRY_ID,
    CONF_LIST_ID,
    DOMAIN,
    PLATFORMS,
    SERVICE_ORGANIZE,
)
from .coordinator import OrganizerCoordinator
from .pipeline.client import GroceryClient, LoginParseError
from .pipeline.llm import OpenRouterClient
from .pipeline.organizer import Organizer
from .runtime import OrganizerRuntime
from .schemas import Optional, Schema
from .state import StateStore
from .trigger import TriggerManager

_LOGGER = logging.getLogger(__name__)

SERVICE_ORGANIZE_SCHEMA = Schema(
    {
        Optional(CONF_ENTRY_ID): cv.string,
        Optional(CONF_LIST_ID): cv.string,
        Optional(CONF_DRY_RUN, default=False): cv.boolean,
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Integration-wide setup (the service is registered with the first entry)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one OurGroceries account."""
    config_data = build_config(entry)
    client = GroceryClient(config_data.username, config_data.password)

    try:
        await client.async_login()
        lists_meta = await client.async_get_lists_meta()
    except InvalidLoginException as err:
        raise ConfigEntryAuthFailed(
            "OurGroceries rejected the stored credentials"
        ) from err
    except (TimeoutError, ClientError) as err:
        raise ConfigEntryNotReady(f"Could not reach OurGroceries: {err}") from err
    except LoginParseError as err:
        raise ConfigEntryError(
            "OurGroceries answered in an unexpected format; the ourgroceries "
            "package may be outdated or the site changed"
        ) from err

    available = {
        list_id: lists_meta[list_id].name
        for list_id in config_data.lists
        if list_id in lists_meta
    }
    missing = set(config_data.lists) - set(available)
    if missing:
        _LOGGER.warning(
            "These configured OurGroceries lists no longer exist: %s", missing
        )
    if not available:
        raise ConfigEntryError(
            "None of the configured OurGroceries lists exist any more; "
            "reconfigure the integration"
        )

    store = StateStore(hass, entry.entry_id)
    state = await store.async_load()

    runtime = OrganizerRuntime(
        hass=hass,
        entry=entry,
        config=config_data,
        client=client,
        store=store,
        state=state,
        lists=available,
    )

    coordinator = OrganizerCoordinator(hass, entry, runtime)
    runtime.coordinator = coordinator

    llm = OpenRouterClient(
        async_get_clientsession(hass),
        config_data.openrouter_api_key,
        config_data.openrouter_model,
    )
    runtime.organizer = Organizer(
        client,
        llm,
        state,
        quantity_merge=config_data.quantity_merge,
    )
    runtime.trigger = TriggerManager(hass, runtime)

    entry.runtime_data = runtime

    await coordinator.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if not hass.services.has_service(DOMAIN, SERVICE_ORGANIZE):
        hass.services.async_register(
            DOMAIN,
            SERVICE_ORGANIZE,
            _async_handle_organize,
            schema=SERVICE_ORGANIZE_SCHEMA,
        )

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await runtime.trigger.async_start()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete persisted state when the account is removed."""
    await StateStore(hass, entry.entry_id).async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an account."""
    runtime: OrganizerRuntime | None = getattr(entry, "runtime_data", None)
    if runtime is not None:
        await runtime.trigger.async_stop()

    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unloaded:
        still_loaded = [
            candidate
            for candidate in hass.config_entries.async_entries(DOMAIN)
            if candidate.entry_id != entry.entry_id
            and getattr(candidate, "runtime_data", None) is not None
        ]
        if not still_loaded and hass.services.has_service(DOMAIN, SERVICE_ORGANIZE):
            hass.services.async_remove(DOMAIN, SERVICE_ORGANIZE)

    return unloaded


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_handle_organize(call: ServiceCall) -> None:
    """Handle the ``ourgroceries_organizer.organize`` service."""
    entry_id = call.data.get(CONF_ENTRY_ID)
    list_id = call.data.get(CONF_LIST_ID)
    dry_run = bool(call.data.get(CONF_DRY_RUN, False))

    runtimes: list[OrganizerRuntime] = []
    for entry in call.hass.config_entries.async_entries(DOMAIN):
        if entry_id and entry.entry_id != entry_id:
            continue
        runtime = getattr(entry, "runtime_data", None)
        if runtime is not None:
            runtimes.append(runtime)

    if not runtimes:
        raise ServiceValidationError(
            "No loaded OurGroceries Organizer account matches the request"
        )

    if list_id:
        runtimes = [runtime for runtime in runtimes if list_id in runtime.lists]
        if not runtimes:
            raise ServiceValidationError(
                f"List {list_id!r} is not configured in any loaded account"
            )

    for runtime in runtimes:
        if list_id:
            await runtime.trigger.async_run_list(list_id, force=True, dry_run=dry_run)
        else:
            await runtime.trigger.async_run_all(force=True, dry_run=dry_run)

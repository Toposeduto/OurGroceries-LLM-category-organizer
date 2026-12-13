"""Config and options flows for the OurGroceries Organizer integration."""

from __future__ import annotations

import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)
from ourgroceries.exceptions import InvalidLoginException

from .config import parse_run_at
from .const import (
    CONF_DEBOUNCE_SECONDS,
    CONF_LISTS,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_QUANTITY_MERGE,
    CONF_RUN_AT,
    CONF_RUN_ON_START,
    CONF_TODO_ENTITIES,
    CONF_TODO_ENTITY,
    DEFAULT_DEBOUNCE_SECONDS,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_QUANTITY_MERGE,
    DEFAULT_RUN_AT,
    DEFAULT_RUN_ON_START,
    DOMAIN,
    MAX_DEBOUNCE_SECONDS,
    MIN_DEBOUNCE_SECONDS,
)
from .pipeline.client import GroceryClient, LoginParseError
from .schemas import Optional, Required, Schema

_LOGGER = logging.getLogger(__name__)


async def _async_fetch_lists(username: str, password: str) -> dict[str, str]:
    """Log in and return shopping list id -> name."""
    client = GroceryClient(username, password)
    await client.async_login()
    meta = await client.async_get_lists_meta()
    return {list_id: info.name for list_id, info in meta.items()}


def _suggest_todo_entity(
    hass: HomeAssistant, list_id: str, list_name: str
) -> str | None:
    """Find the official OurGroceries todo entity for this list."""
    registry = er.async_get(hass)
    for entity in registry.entities.values():
        if (
            entity.domain == "todo"
            and entity.platform == "ourgroceries"
            and entity.unique_id == list_id
            and entity.disabled_by is None
        ):
            return entity.entity_id
    wanted = list_name.casefold()
    for state in hass.states.async_all("todo"):
        if state.name.casefold() == wanted:
            return state.entity_id
    return None


def _list_options(lists: dict[str, str]) -> list[SelectOptionDict]:
    return [
        SelectOptionDict(value=list_id, label=name)
        for list_id, name in sorted(lists.items(), key=lambda item: item[1].casefold())
    ]


class OurGroceriesOrganizerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one OurGroceries account."""

    VERSION = 1

    def __init__(self) -> None:
        self._username = ""
        self._password = ""
        self._lists: dict[str, str] = {}
        self._todo_entities: dict[str, str] = {}
        self._todo_ids: list[str] = []
        self._todo_index = 0
        self._api_key = ""
        self._model = DEFAULT_OPENROUTER_MODEL
        self._reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            username = str(user_input[CONF_USERNAME]).strip()
            password = str(user_input[CONF_PASSWORD])
            try:
                lists = await _async_fetch_lists(username, password)
            except InvalidLoginException:
                errors["base"] = "invalid_auth"
            except (TimeoutError, ClientError):
                errors["base"] = "cannot_connect"
            except LoginParseError:
                errors["base"] = "unexpected_response"
            except Exception:
                _LOGGER.exception("Unexpected error validating OurGroceries login")
                errors["base"] = "unknown"
            else:
                if not lists:
                    errors["base"] = "no_lists"
                else:
                    await self.async_set_unique_id(username.casefold())
                    self._abort_if_unique_id_configured()
                    self._username = username
                    self._password = password
                    self._lists = lists
                    return await self.async_step_lists()

        return self.async_show_form(
            step_id="user",
            data_schema=Schema(
                {
                    Required(CONF_USERNAME): TextSelector(),
                    Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_lists(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = list(user_input.get(CONF_LISTS) or [])
            if not selected:
                errors["base"] = "no_lists"
            else:
                self._lists = {
                    list_id: self._lists[list_id]
                    for list_id in selected
                    if list_id in self._lists
                }
                self._todo_ids = list(self._lists)
                self._todo_index = 0
                return await self.async_step_todo()

        default = list(self._lists)
        return self.async_show_form(
            step_id="lists",
            data_schema=Schema(
                {
                    Required(CONF_LISTS, default=default): SelectSelector(
                        SelectSelectorConfig(
                            options=_list_options(self._lists),
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_todo(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._todo_index >= len(self._todo_ids):
            return await self.async_step_llm()

        list_id = self._todo_ids[self._todo_index]
        list_name = self._lists[list_id]
        errors: dict[str, str] = {}

        if user_input is not None:
            entity_id = str(user_input.get(CONF_TODO_ENTITY) or "").strip()
            if entity_id:
                if not entity_id.startswith("todo."):
                    errors["base"] = "invalid_todo_entity"
                elif entity_id in {
                    mapped
                    for other_id, mapped in self._todo_entities.items()
                    if other_id != list_id
                }:
                    errors["base"] = "duplicate_todo_entity"
                else:
                    self._todo_entities[list_id] = entity_id
                    self._todo_index += 1
                    return await self.async_step_todo()
            else:
                self._todo_entities.pop(list_id, None)
                self._todo_index += 1
                return await self.async_step_todo()

        suggestion = _suggest_todo_entity(self.hass, list_id, list_name)
        field = Optional(CONF_TODO_ENTITY)
        if suggestion:
            field = Optional(
                CONF_TODO_ENTITY, description={"suggested_value": suggestion}
            )
        return self.async_show_form(
            step_id="todo",
            data_schema=Schema(
                {field: EntitySelector(EntitySelectorConfig(domain="todo"))}
            ),
            errors=errors,
            description_placeholders={"list": list_name},
        )

    async def async_step_llm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = str(user_input.get(CONF_OPENROUTER_API_KEY) or "").strip()
            if not api_key:
                errors["base"] = "no_api_key"
            else:
                self._api_key = api_key
                self._model = (
                    str(user_input.get(CONF_OPENROUTER_MODEL) or "").strip()
                    or DEFAULT_OPENROUTER_MODEL
                )
                return await self.async_step_schedule()

        return self.async_show_form(
            step_id="llm",
            data_schema=Schema(
                {
                    Required(CONF_OPENROUTER_API_KEY): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    Required(
                        CONF_OPENROUTER_MODEL, default=DEFAULT_OPENROUTER_MODEL
                    ): TextSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=f"OurGroceries Organizer ({self._username})",
                data={
                    CONF_USERNAME: self._username,
                    CONF_PASSWORD: self._password,
                },
                options={
                    CONF_LISTS: self._lists,
                    CONF_TODO_ENTITIES: self._todo_entities,
                    CONF_OPENROUTER_API_KEY: self._api_key,
                    CONF_OPENROUTER_MODEL: self._model,
                    CONF_RUN_AT: user_input[CONF_RUN_AT],
                    CONF_DEBOUNCE_SECONDS: user_input[CONF_DEBOUNCE_SECONDS],
                    CONF_RUN_ON_START: user_input[CONF_RUN_ON_START],
                    CONF_QUANTITY_MERGE: user_input[CONF_QUANTITY_MERGE],
                },
            )

        return self.async_show_form(
            step_id="schedule",
            data_schema=Schema(
                {
                    Required(CONF_RUN_AT, default=DEFAULT_RUN_AT): TimeSelector(),
                    Required(
                        CONF_DEBOUNCE_SECONDS,
                        default=DEFAULT_DEBOUNCE_SECONDS,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_DEBOUNCE_SECONDS,
                            max=MAX_DEBOUNCE_SECONDS,
                            step=10,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    Required(
                        CONF_RUN_ON_START, default=DEFAULT_RUN_ON_START
                    ): BooleanSelector(),
                    Required(
                        CONF_QUANTITY_MERGE, default=DEFAULT_QUANTITY_MERGE
                    ): BooleanSelector(),
                }
            ),
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        entry_id = self.context.get("entry_id")
        if not entry_id:
            return self.async_abort(reason="unknown")
        self._reauth_entry = self.hass.config_entries.async_get_entry(entry_id)
        if self._reauth_entry is None:
            return self.async_abort(reason="unknown")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None
        username = str(self._reauth_entry.data[CONF_USERNAME])

        if user_input is not None:
            password = str(user_input[CONF_PASSWORD])
            try:
                await _async_fetch_lists(username, password)
            except InvalidLoginException:
                errors["base"] = "invalid_auth"
            except (TimeoutError, ClientError):
                errors["base"] = "cannot_connect"
            except LoginParseError:
                errors["base"] = "unexpected_response"
            except Exception:
                _LOGGER.exception("Unexpected error during reauthentication")
                errors["base"] = "unknown"
            else:
                # The entry's update listener schedules the reload, so the
                # flow only updates the data (HA 2026.12 stops auto-reloading
                # entries that have an update listener).
                return self.async_update_and_abort(
                    self._reauth_entry,
                    data_updates={CONF_PASSWORD: password},
                    reason="reauth_successful",
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=Schema(
                {
                    Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            errors=errors,
            description_placeholders={"username": username},
        )

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return OurGroceriesOrganizerOptionsFlow(config_entry)


class OurGroceriesOrganizerOptionsFlow(OptionsFlow):
    """Change lists, todo mappings, LLM settings and schedule."""

    def __init__(self, config_entry: ConfigEntry | None = None) -> None:
        # Home Assistant before 2025 passed the entry to ``OptionsFlow``'s
        # constructor; newer versions inject it as ``self.config_entry``.
        try:
            super().__init__(config_entry)
        except TypeError:
            super().__init__()
        self._loaded = False
        self._lists: dict[str, str] = {}
        self._available: dict[str, str] = {}
        self._todo_entities: dict[str, str] = {}
        self._todo_ids: list[str] = []
        self._todo_index = 0
        self._api_key = ""
        self._model = DEFAULT_OPENROUTER_MODEL

    def _load_existing(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        options = self.config_entry.options
        self._lists = dict(options.get(CONF_LISTS) or {})
        self._available = dict(self._lists)
        self._todo_entities = dict(options.get(CONF_TODO_ENTITIES) or {})
        self._api_key = str(options.get(CONF_OPENROUTER_API_KEY) or "")
        self._model = str(
            options.get(CONF_OPENROUTER_MODEL) or DEFAULT_OPENROUTER_MODEL
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load_existing()
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = list(user_input.get(CONF_LISTS) or [])
            if not selected:
                errors["base"] = "no_lists"
            else:
                self._lists = {
                    list_id: self._available.get(
                        list_id, self._lists.get(list_id, list_id)
                    )
                    for list_id in selected
                }
                self._todo_entities = {
                    list_id: entity_id
                    for list_id, entity_id in self._todo_entities.items()
                    if list_id in self._lists
                }
                self._todo_ids = list(self._lists)
                self._todo_index = 0
                return await self.async_step_todo()

        try:
            self._available = await _async_fetch_lists(
                str(self.config_entry.data[CONF_USERNAME]),
                str(self.config_entry.data[CONF_PASSWORD]),
            )
        except InvalidLoginException:
            errors["base"] = "invalid_auth"
        except (TimeoutError, ClientError):
            errors["base"] = "cannot_connect"
        except LoginParseError:
            errors["base"] = "unexpected_response"
        except Exception:
            _LOGGER.exception("Unexpected error loading lists for options")
            errors["base"] = "unknown"

        default = [list_id for list_id in self._lists if list_id in self._available]
        return self.async_show_form(
            step_id="init",
            data_schema=Schema(
                {
                    Required(CONF_LISTS, default=default): SelectSelector(
                        SelectSelectorConfig(
                            options=_list_options(self._available),
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_todo(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load_existing()
        if self._todo_index >= len(self._todo_ids):
            return await self.async_step_settings()

        list_id = self._todo_ids[self._todo_index]
        list_name = self._lists[list_id]
        errors: dict[str, str] = {}

        if user_input is not None:
            entity_id = str(user_input.get(CONF_TODO_ENTITY) or "").strip()
            if entity_id:
                if not entity_id.startswith("todo."):
                    errors["base"] = "invalid_todo_entity"
                elif entity_id in {
                    mapped
                    for other_id, mapped in self._todo_entities.items()
                    if other_id != list_id
                }:
                    errors["base"] = "duplicate_todo_entity"
                else:
                    self._todo_entities[list_id] = entity_id
                    self._todo_index += 1
                    return await self.async_step_todo()
            else:
                self._todo_entities.pop(list_id, None)
                self._todo_index += 1
                return await self.async_step_todo()

        suggestion = self._todo_entities.get(list_id) or _suggest_todo_entity(
            self.hass, list_id, list_name
        )
        field = Optional(CONF_TODO_ENTITY)
        if suggestion:
            field = Optional(
                CONF_TODO_ENTITY, description={"suggested_value": suggestion}
            )
        return self.async_show_form(
            step_id="todo",
            data_schema=Schema(
                {field: EntitySelector(EntitySelectorConfig(domain="todo"))}
            ),
            errors=errors,
            description_placeholders={"list": list_name},
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load_existing()
        errors: dict[str, str] = {}

        if user_input is not None:
            api_key = str(user_input.get(CONF_OPENROUTER_API_KEY) or "").strip()
            if not api_key:
                api_key = self._api_key
            if not api_key:
                errors["base"] = "no_api_key"
            else:
                return self.async_create_entry(
                    data={
                        CONF_LISTS: self._lists,
                        CONF_TODO_ENTITIES: self._todo_entities,
                        CONF_OPENROUTER_API_KEY: api_key,
                        CONF_OPENROUTER_MODEL: str(
                            user_input.get(CONF_OPENROUTER_MODEL) or ""
                        ).strip()
                        or DEFAULT_OPENROUTER_MODEL,
                        CONF_RUN_AT: user_input[CONF_RUN_AT],
                        CONF_DEBOUNCE_SECONDS: user_input[CONF_DEBOUNCE_SECONDS],
                        CONF_RUN_ON_START: user_input[CONF_RUN_ON_START],
                        CONF_QUANTITY_MERGE: user_input[CONF_QUANTITY_MERGE],
                    },
                )

        options = self.config_entry.options
        run_at = parse_run_at(options.get(CONF_RUN_AT, DEFAULT_RUN_AT))
        run_at_value = f"{run_at.hour:02d}:{run_at.minute:02d}:{run_at.second:02d}"
        return self.async_show_form(
            step_id="settings",
            data_schema=Schema(
                {
                    Optional(CONF_OPENROUTER_API_KEY): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    Required(
                        CONF_OPENROUTER_MODEL,
                        default=str(
                            options.get(CONF_OPENROUTER_MODEL)
                            or DEFAULT_OPENROUTER_MODEL
                        ),
                    ): TextSelector(),
                    Required(CONF_RUN_AT, default=run_at_value): TimeSelector(),
                    Required(
                        CONF_DEBOUNCE_SECONDS,
                        default=int(
                            options.get(CONF_DEBOUNCE_SECONDS, DEFAULT_DEBOUNCE_SECONDS)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_DEBOUNCE_SECONDS,
                            max=MAX_DEBOUNCE_SECONDS,
                            step=10,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    Required(
                        CONF_RUN_ON_START,
                        default=bool(
                            options.get(CONF_RUN_ON_START, DEFAULT_RUN_ON_START)
                        ),
                    ): BooleanSelector(),
                    Required(
                        CONF_QUANTITY_MERGE,
                        default=bool(
                            options.get(CONF_QUANTITY_MERGE, DEFAULT_QUANTITY_MERGE)
                        ),
                    ): BooleanSelector(),
                }
            ),
            errors=errors,
        )

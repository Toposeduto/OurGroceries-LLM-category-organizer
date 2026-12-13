"""Home Assistant-level tests: config flow, options flow and setup/unload."""

from __future__ import annotations

from datetime import timedelta
from typing import ClassVar
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.ourgroceries_organizer.const import (
    CONF_DEBOUNCE_SECONDS,
    CONF_LISTS,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_QUANTITY_MERGE,
    CONF_RUN_AT,
    CONF_RUN_ON_START,
    CONF_TODO_ENTITIES,
    DOMAIN,
    EVENT_RUN_COMPLETED,
    SERVICE_ORGANIZE,
    STORAGE_VERSION,
)
from custom_components.ourgroceries_organizer.models import (
    CategorySet,
    GroceryItem,
    ListMeta,
)
from custom_components.ourgroceries_organizer.pipeline.llm import Normalization

FETCH_LISTS = "custom_components.ourgroceries_organizer.config_flow._async_fetch_lists"
SETUP_CLIENT = "custom_components.ourgroceries_organizer.GroceryClient"
SETUP_LLM = "custom_components.ourgroceries_organizer.OpenRouterClient"

OPTIONS = {
    CONF_LISTS: {"l1": "Spesa"},
    CONF_TODO_ENTITIES: {},
    CONF_OPENROUTER_API_KEY: "key",
    CONF_OPENROUTER_MODEL: "model",
    CONF_RUN_AT: "04:00:00",
    CONF_DEBOUNCE_SECONDS: 180,
    CONF_RUN_ON_START: False,
    CONF_QUANTITY_MERGE: True,
}


class FakeGroceryClient:
    """Stand-in for ``GroceryClient`` used by entry setup."""

    instances: ClassVar[list[FakeGroceryClient]] = []

    def __init__(self, username: str, password: str, timeout: int = 30) -> None:
        self.username = username
        self.items = [
            {"id": "i1", "value": "latte", "category_id": ""},
            {"id": "i2", "value": "pane", "category_id": "cat-pane"},
        ]
        FakeGroceryClient.instances.append(self)

    async def async_login(self) -> None:
        return None

    async def async_get_lists_meta(self) -> dict[str, ListMeta]:
        return {"l1": ListMeta(id="l1", name="Spesa")}

    async def async_get_items(self, list_id: str) -> list[GroceryItem]:
        return [
            GroceryItem(
                id=item["id"],
                value=item["value"],
                category_id=item["category_id"],
            )
            for item in self.items
        ]

    async def async_get_categories(self) -> CategorySet:
        return CategorySet(names=("Pane",), ids={"Pane": "cat-pane"})

    async def async_add_item(
        self, list_id: str, value: str, category_id: str = ""
    ) -> None:
        self.items.append(
            {
                "id": f"i{len(self.items) + 1}",
                "value": value,
                "category_id": category_id,
            }
        )

    async def async_remove_item(self, list_id: str, item_id: str) -> None:
        self.items = [item for item in self.items if item["id"] != item_id]

    async def async_update_item(
        self, list_id: str, item_id: str, value: str, category_id: str = ""
    ) -> None:
        for item in self.items:
            if item["id"] == item_id:
                item["value"] = value
                item["category_id"] = category_id

    async def async_set_category(
        self, list_id: str, item_id: str, value: str, category_id: str
    ) -> None:
        for item in self.items:
            if item["id"] == item_id:
                item["category_id"] = category_id


class FakeOpenRouterClient:
    """Stand-in for the OpenRouter client."""

    def __init__(self, session, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    async def async_normalize(
        self, items: list[dict[str, str]], known_canonicals: list[str]
    ) -> dict[str, Normalization]:
        return {
            item["id"]: Normalization(
                canonical=item["value"].split()[-1].capitalize(),
                quantity=None,
            )
            for item in items
        }

    async def async_categorize(
        self, items: list[dict[str, str]], categories: list[str]
    ) -> dict[str, str]:
        return {}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom integrations in every test."""
    yield


@pytest.fixture(autouse=True)
def reset_fake_client():
    FakeGroceryClient.instances.clear()
    yield
    FakeGroceryClient.instances.clear()


async def test_config_flow(hass) -> None:
    """Walk the whole config flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(SETUP_CLIENT, new=FakeGroceryClient):
        with patch(FETCH_LISTS, new=AsyncMock(return_value={"l1": "Spesa"})):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"username": "me@example.com", "password": "secret"},
            )
        assert result["step_id"] == "lists"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_LISTS: ["l1"]}
        )
        assert result["step_id"] == "todo"

        # Leave the todo entity empty: automatic runs are disabled for the list.
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["step_id"] == "llm"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_OPENROUTER_API_KEY: "key",
                CONF_OPENROUTER_MODEL: "model",
            },
        )
        assert result["step_id"] == "schedule"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_RUN_AT: "04:00:00",
                CONF_DEBOUNCE_SECONDS: 180,
                CONF_RUN_ON_START: False,
                CONF_QUANTITY_MERGE: True,
            },
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.data == {"username": "me@example.com", "password": "secret"}
        assert entry.options[CONF_LISTS] == {"l1": "Spesa"}
        assert entry.options[CONF_TODO_ENTITIES] == {}
        assert entry.options[CONF_OPENROUTER_API_KEY] == "key"
        assert entry.unique_id == "me@example.com"

        await hass.async_block_till_done()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_config_flow_rejects_invalid_auth(hass) -> None:
    """Show an error instead of creating an entry."""
    from ourgroceries.exceptions import InvalidLoginException

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    with patch(FETCH_LISTS, new=AsyncMock(side_effect=InvalidLoginException())):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": "me@example.com", "password": "bad"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_config_flow_shows_clear_error_on_parse_failure(hass) -> None:
    """A scrape failure shows its own message, not the generic one."""
    from custom_components.ourgroceries_organizer.pipeline.client import (
        LoginParseError,
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    with patch(FETCH_LISTS, new=AsyncMock(side_effect=LoginParseError())):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": "me@example.com", "password": "secret"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unexpected_response"}


async def test_options_flow(hass) -> None:
    """Change lists, mapping and settings through the options flow."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options=dict(OPTIONS),
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)

    with patch(FETCH_LISTS, new=AsyncMock(return_value={"l1": "Spesa", "l2": "Casa"})):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "init"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_LISTS: ["l1", "l2"]}
        )
    assert result["step_id"] == "todo"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"todo_entity": "todo.spesa"}
    )
    assert result["step_id"] == "todo"

    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["step_id"] == "settings"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_OPENROUTER_API_KEY: "",
            CONF_OPENROUTER_MODEL: "new-model",
            CONF_RUN_AT: "05:30:00",
            CONF_DEBOUNCE_SECONDS: 60,
            CONF_RUN_ON_START: True,
            CONF_QUANTITY_MERGE: False,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_LISTS] == {"l1": "Spesa", "l2": "Casa"}
    assert entry.options[CONF_TODO_ENTITIES] == {"l1": "todo.spesa"}
    assert entry.options[CONF_OPENROUTER_API_KEY] == "key"  # kept when empty
    assert entry.options[CONF_OPENROUTER_MODEL] == "new-model"
    assert entry.options[CONF_RUN_AT] == "05:30:00"


async def test_setup_and_unload(hass) -> None:
    """Set up the entry, create entities/device, then unload cleanly."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options=dict(OPTIONS),
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)

    with patch(SETUP_CLIENT, new=FakeGroceryClient):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert hass.services.has_service(DOMAIN, SERVICE_ORGANIZE)

    buttons = [
        state
        for state in hass.states.async_all("button")
        if state.entity_id.startswith("button.")
    ]
    assert len(buttons) == 1

    sensors = {state.entity_id: state for state in hass.states.async_all("sensor")}
    uncategorized = next(
        state for entity_id, state in sensors.items() if "uncategorized" in entity_id
    )
    assert uncategorized.state == "1"

    assert FakeGroceryClient.instances
    assert FakeGroceryClient.instances[-1].username == "me@example.com"

    from custom_components.ourgroceries_organizer.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["entry_data"]["password"] == "**REDACTED**"
    assert diagnostics["entry_options"][CONF_OPENROUTER_API_KEY] == "**REDACTED**"
    assert diagnostics["lists"] == {"l1": "Spesa"}

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, SERVICE_ORGANIZE)


async def test_setup_fails_clearly_on_parse_failure(hass) -> None:
    """A scrape failure during entry setup marks the entry as failed."""
    from homeassistant.config_entries import ConfigEntryState

    from custom_components.ourgroceries_organizer.pipeline.client import (
        LoginParseError,
    )

    class BrokenLoginClient(FakeGroceryClient):
        async def async_login(self) -> None:
            raise LoginParseError("unexpected format")

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options=dict(OPTIONS),
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)

    with patch(SETUP_CLIENT, new=BrokenLoginClient):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR


async def _advance(hass, seconds: int) -> None:
    """Move the test clock and let due timers and tasks run."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_added_item_triggers_debounced_run(hass) -> None:
    """A todo count increase triggers one debounced run; a no-op change is skipped."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options={
            **OPTIONS,
            CONF_TODO_ENTITIES: {"l1": "todo.spesa"},
            CONF_DEBOUNCE_SECONDS: 30,
        },
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("todo.spesa", "1", {"friendly_name": "Spesa"})

    runs: list = []
    unsub = hass.bus.async_listen(EVENT_RUN_COMPLETED, runs.append)

    with (
        patch(SETUP_CLIENT, new=FakeGroceryClient),
        patch(SETUP_LLM, new=FakeOpenRouterClient),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # First setup runs once, ten seconds after start.
        await _advance(hass, 11)
        assert len(runs) == 1
        assert runs[0].data["list"]["changed"] is True

        client = FakeGroceryClient.instances[-1]
        assert [item["value"] for item in client.items] == ["Latte", "Pane"]

        # A real addition increases the todo count; the run waits for the
        # debounce window.
        client.items.append({"id": "i3", "value": "10 uova", "category_id": ""})
        hass.states.async_set("todo.spesa", "2")
        await _advance(hass, 10)
        assert len(runs) == 1  # still debouncing

        await _advance(hass, 31)
        assert len(runs) == 2
        assert [item["value"] for item in client.items] == [
            "Latte",
            "Pane",
            "Uova (10)",
        ]

        # The count increases again but nothing changed on the list: the diff
        # gate prevents a self-trigger loop.
        hass.states.async_set("todo.spesa", "3")
        await _advance(hass, 40)
        assert len(runs) == 2

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    unsub()


async def test_service_dry_run_writes_nothing(hass) -> None:
    """The organize service with dry_run reports but does not write."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options=dict(OPTIONS),
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)

    runs: list = []
    unsub = hass.bus.async_listen(EVENT_RUN_COMPLETED, runs.append)

    with (
        patch(SETUP_CLIENT, new=FakeGroceryClient),
        patch(SETUP_LLM, new=FakeOpenRouterClient),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            DOMAIN,
            SERVICE_ORGANIZE,
            {"dry_run": True},
            blocking=True,
        )
        await hass.async_block_till_done()

        client = FakeGroceryClient.instances[-1]
        assert [item["value"] for item in client.items] == ["latte", "pane"]
        assert len(runs) == 1
        assert runs[0].data["dry_run"] is True

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    unsub()


async def test_reauth_updates_password(hass) -> None:
    """The reauth flow replaces the stored password."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "old"},
        options=dict(OPTIONS),
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)

    with (
        patch(SETUP_CLIENT, new=FakeGroceryClient),
        patch(SETUP_LLM, new=FakeOpenRouterClient),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        entry.async_start_reauth(hass)
        await hass.async_block_till_done()

        flow = next(
            flow
            for flow in hass.config_entries.flow.async_progress()
            if flow["handler"] == DOMAIN and flow["context"]["source"] == "reauth"
        )
        with patch(FETCH_LISTS, new=AsyncMock(return_value={"l1": "Spesa"})):
            result = await hass.config_entries.flow.async_configure(
                flow["flow_id"], {"password": "new"}
            )
        await hass.async_block_till_done()

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reauth_successful"
        assert entry.data["password"] == "new"

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_nightly_timer_runs_every_list(hass) -> None:
    """The configured daily time runs all lists, even with no changes."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options={**OPTIONS, CONF_TODO_ENTITIES: {"l1": "todo.spesa"}},
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("todo.spesa", "2", {"friendly_name": "Spesa"})

    runs: list = []
    unsub = hass.bus.async_listen(EVENT_RUN_COMPLETED, runs.append)

    with (
        patch(SETUP_CLIENT, new=FakeGroceryClient),
        patch(SETUP_LLM, new=FakeOpenRouterClient),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Let the startup run happen, then move to the next nightly slot.
        await _advance(hass, 11)
        assert len(runs) == 1

        now = dt_util.now()
        nightly = now.replace(hour=4, minute=0, second=0, microsecond=0)
        if nightly <= now:
            nightly += timedelta(days=1)
        async_fire_time_changed(hass, nightly)
        await hass.async_block_till_done()

        assert len(runs) == 2
        assert runs[1].data["dry_run"] is False
        # The list was already organized, so the forced run changes nothing.
        assert runs[1].data["list"]["changed"] is False

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    unsub()


async def test_restart_catches_up_after_a_day(hass) -> None:
    """A restart after more than 24 h runs even without a todo count change."""
    from homeassistant.helpers.storage import Store

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "me@example.com", "password": "secret"},
        options={**OPTIONS, CONF_TODO_ENTITIES: {"l1": "todo.spesa"}},
        unique_id="me@example.com",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("todo.spesa", "2", {"friendly_name": "Spesa"})

    runs: list = []
    unsub = hass.bus.async_listen(EVENT_RUN_COMPLETED, runs.append)

    with (
        patch(SETUP_CLIENT, new=FakeGroceryClient),
        patch(SETUP_LLM, new=FakeOpenRouterClient),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await _advance(hass, 11)
        assert len(runs) == 1

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

        # Pretend a day has passed: same items, same todo count, so only the
        # catch-up rule can start a run.
        store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        data = await store.async_load()
        assert data is not None
        data["baseline"]["l1"] = {"i1": "latte", "i2": "pane"}
        data["todo_counts"]["l1"] = 2
        data["last_run"]["l1"] = (dt_util.utcnow() - timedelta(days=2)).isoformat()
        await store.async_save(data)

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await _advance(hass, 11)

        assert len(runs) == 2
        client = FakeGroceryClient.instances[-1]
        assert [item["value"] for item in client.items] == ["Latte", "Pane"]

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    unsub()

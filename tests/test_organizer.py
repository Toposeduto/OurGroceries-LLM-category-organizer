"""Tests for the organization pipeline, using in-memory fakes."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from ourgroceries_organizer.models import CategorySet, GroceryItem, StoredState
from ourgroceries_organizer.pipeline.llm import LlmError, Normalization
from ourgroceries_organizer.pipeline.organizer import Organizer


class FakeClient:
    """In-memory replacement for ``GroceryClient``."""

    def __init__(
        self,
        items: list[tuple[str, str]],
        categories: dict[str, str] | None = None,
    ) -> None:
        self.categories = categories or {}
        self.items: list[dict[str, str]] = [
            {"id": f"i{index}", "value": value, "category_id": ""}
            for index, value in enumerate(items)
        ]
        self._next = len(self.items)
        self.removed: list[str] = []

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
        return CategorySet(names=tuple(self.categories), ids=dict(self.categories))

    async def async_add_item(
        self, list_id: str, value: str, category_id: str = ""
    ) -> None:
        self.items.append(
            {
                "id": f"i{self._next}",
                "value": value,
                "category_id": category_id,
            }
        )
        self._next += 1

    async def async_remove_item(self, list_id: str, item_id: str) -> None:
        self.removed.append(item_id)
        self.items = [item for item in self.items if item["id"] != item_id]

    async def async_update_item(
        self,
        list_id: str,
        item_id: str,
        value: str,
        category_id: str = "",
    ) -> None:
        for item in self.items:
            if item["id"] == item_id:
                item["value"] = value
                item["category_id"] = category_id or item["category_id"]

    async def async_set_category(
        self, list_id: str, item_id: str, value: str, category_id: str
    ) -> None:
        for item in self.items:
            if item["id"] == item_id:
                item["category_id"] = category_id


@dataclass
class FakeLLM:
    """Deterministic LLM stand-in driven by value -> (canonical, quantity)."""

    canonicals: dict[str, tuple[str, int | None]] = field(default_factory=dict)
    category_by_prefix: dict[str, str] = field(default_factory=dict)
    fail: bool = False

    async def async_normalize(
        self, items: list[dict[str, str]], known_canonicals: list[str]
    ) -> dict[str, Normalization]:
        if self.fail:
            raise LlmError("boom")
        result: dict[str, Normalization] = {}
        for item in items:
            key = item["value"].strip().casefold()
            canonical, quantity = self.canonicals.get(
                key, (item["value"].strip().capitalize(), None)
            )
            result[item["id"]] = Normalization(canonical=canonical, quantity=quantity)
        return result

    async def async_categorize(
        self, items: list[dict[str, str]], categories: list[str]
    ) -> dict[str, str]:
        if self.fail:
            raise LlmError("boom")
        result: dict[str, str] = {}
        for item in items:
            for prefix, category in self.category_by_prefix.items():
                if item["name"].casefold().startswith(prefix.casefold()):
                    result[item["id"]] = category
                    break
        return result


CATEGORIES = {
    "Pane": "cat-pane",
    "Latticini": "cat-latticini",
    "Carne": "cat-carne",
    "Bevande": "cat-bevande",
    "Verdura": "cat-verdura",
}

CANONICALS = {
    "pane": ("Pane", None),
    "latte": ("Latte", None),
    "10 uova": ("Uova", None),
    "cuattro pollo": ("Pollo", None),
    "cocacole per due": ("Coca Cola", None),
    "coca cola": ("Coca Cola", None),
    "una cipolla": ("Cipolle", None),
    "cipolle": ("Cipolle", None),
    "pane e latte": ("Pane e latte", None),
}

CATEGORY_PREFIXES = {
    "Pane": "Pane",
    "Latte": "Latticini",
    "Uova": "Latticini",
    "Pollo": "Carne",
    "Coca": "Bevande",
    "Cipolle": "Verdura",
}

ITEMS = [
    "pane e latte",
    "10 uova",
    "cuattro pollo",
    "cocacole per due",
    "coca cola",
    "una cipolla",
    "cipolle",
    "latte",
]


def make_organizer(
    items: list[str] | None = None,
    *,
    state: StoredState | None = None,
    quantity_merge: bool = True,
    llm: FakeLLM | None = None,
    categories: dict[str, str] | None = None,
) -> tuple[Organizer, FakeClient, StoredState, FakeLLM]:
    client = FakeClient(items or [], categories or CATEGORIES)
    llm = llm or FakeLLM(
        canonicals=dict(CANONICALS), category_by_prefix=dict(CATEGORY_PREFIXES)
    )
    state = state or StoredState()
    organizer = Organizer(client, llm, state, quantity_merge=quantity_merge)
    return organizer, client, state, llm


def values(client: FakeClient) -> list[str]:
    return sorted(item["value"] for item in client.items)


@pytest.mark.asyncio
async def test_full_pipeline() -> None:
    organizer, client, state, _ = make_organizer(list(ITEMS))

    result = await organizer.async_run("list-1", "Spesa")

    assert values(client) == [
        "Cipolle (2)",
        "Coca Cola (3)",
        "Latte (2)",
        "Pane",
        "Pollo (4)",
        "Uova (10)",
    ]
    assert result.total_items == 6
    assert result.split_count == 1
    assert result.merged_count == 3
    assert result.renamed_count == 6
    assert result.uncategorized_before == 6
    assert result.categorized_count == 6
    assert result.uncategorized_after == 0
    assert result.changed is True
    assert not result.errors

    # The merged item keeps a category when one of its duplicates had it, and
    # every surviving item ends up categorized.
    categories = {item["value"]: item["category_id"] for item in client.items}
    assert categories["Cipolle (2)"] == "cat-verdura"
    assert categories["Uova (10)"] == "cat-latticini"
    assert all(item["category_id"] for item in client.items)

    # The learned canonical spellings are cached for the next run.
    assert state.canonical["coca cola"] == "Coca Cola"
    assert state.canonical["cipolle"] == "Cipolle"


@pytest.mark.asyncio
async def test_second_run_is_idempotent() -> None:
    organizer, client, _state, _ = make_organizer(list(ITEMS))

    first = await organizer.async_run("list-1", "Spesa")
    assert first.changed is True
    snapshot = values(client)

    second = await organizer.async_run("list-1", "Spesa")

    assert values(client) == snapshot
    assert second.total_items == 6
    assert second.split_count == 0
    assert second.merged_count == 0
    assert second.renamed_count == 0
    assert second.capitalized_count == 0
    assert second.categorized_count == 0
    assert second.changed is False
    assert not second.errors


@pytest.mark.asyncio
async def test_dry_run_writes_nothing() -> None:
    organizer, client, state, _ = make_organizer(list(ITEMS))

    result = await organizer.async_run("list-1", "Spesa", dry_run=True)

    assert values(client) == sorted(ITEMS)
    assert client.removed == []
    assert result.split_count == 1
    assert result.merged_count == 2  # coca cola + cipolle duplicates
    assert result.changed is True
    assert state.canonical == {}


@pytest.mark.asyncio
async def test_quantity_merge_disabled_still_splits_and_categorizes() -> None:
    organizer, client, _, _ = make_organizer(
        ["uova", "latte e pane"], quantity_merge=False
    )

    result = await organizer.async_run("list-1", "Spesa")

    assert values(client) == ["Latte", "Pane", "Uova"]
    assert result.split_count == 1
    assert result.merged_count == 0
    assert result.categorized_count == 3


@pytest.mark.asyncio
async def test_llm_failure_does_not_abort_the_run() -> None:
    organizer, client, state, _ = make_organizer(
        ["latte", "pane"], llm=FakeLLM(fail=True)
    )

    result = await organizer.async_run("list-1", "Spesa")

    assert result.errors
    assert any("normalization" in error for error in result.errors)
    assert any("categorization" in error for error in result.errors)
    assert state.canonical == {}
    # Capitalization still happens.
    assert values(client) == ["Latte", "Pane"]


@pytest.mark.asyncio
async def test_empty_list_is_untouched() -> None:
    organizer, client, _, _ = make_organizer([])

    result = await organizer.async_run("list-1", "Spesa")

    assert result.changed is False
    assert result.total_items == 0
    assert client.items == []

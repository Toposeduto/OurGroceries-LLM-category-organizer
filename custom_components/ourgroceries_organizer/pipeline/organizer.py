"""The per-list organization pipeline.

Network access is injected through ``GroceryClient`` and an LLM object with
``async_normalize`` / ``async_categorize`` methods, so the pipeline can be
tested with fakes and reused by the standalone CLI.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from ..models import CategorySet, GroceryItem, RunResult, StoredState
from .llm import LlmError
from .transforms import (
    format_item,
    normalize_key,
    parse_quantity,
    split_on_conjunction,
)

_LOGGER = logging.getLogger(__name__)


class GroceryClientProtocol(Protocol):
    """Subset of the client used by the pipeline."""

    async def async_get_items(self, list_id: str) -> list[GroceryItem]: ...

    async def async_get_categories(self) -> CategorySet: ...

    async def async_add_item(
        self, list_id: str, value: str, category_id: str = ""
    ) -> None: ...

    async def async_remove_item(self, list_id: str, item_id: str) -> None: ...

    async def async_update_item(
        self,
        list_id: str,
        item_id: str,
        value: str,
        category_id: str = "",
    ) -> None: ...

    async def async_set_category(
        self, list_id: str, item_id: str, value: str, category_id: str
    ) -> None: ...


class LlmProtocol(Protocol):
    """Subset of the LLM client used by the pipeline."""

    async def async_normalize(
        self, items: list[dict[str, str]], known_canonicals: list[str]
    ) -> dict: ...

    async def async_categorize(
        self, items: list[dict[str, str]], categories: list[str]
    ) -> dict[str, str]: ...


@dataclass(slots=True)
class _NormalizedItem:
    item: GroceryItem
    canonical: str
    quantity: int

    @property
    def key(self) -> str:
        return normalize_key(self.canonical)


class Organizer:
    """Run the split -> normalize -> capitalize -> categorize pipeline."""

    def __init__(
        self,
        client: GroceryClientProtocol,
        llm: LlmProtocol,
        state: StoredState,
        *,
        quantity_merge: bool = True,
    ) -> None:
        self._client = client
        self._llm = llm
        self._state = state
        self._quantity_merge = quantity_merge

    async def async_run(
        self, list_id: str, list_name: str, *, dry_run: bool = False
    ) -> RunResult:
        """Organize one list and return statistics."""
        result = RunResult(list_id=list_id, list_name=list_name, dry_run=dry_run)
        items = await self._client.async_get_items(list_id)
        result.total_items = len(items)
        if not items:
            _LOGGER.debug("List %s is empty, nothing to do", list_name)
            return result

        items = await self._async_split(list_id, items, result, dry_run)

        if self._quantity_merge:
            items = await self._async_normalize(list_id, items, result, dry_run)

        result.capitalized_count = await self._async_capitalize(list_id, items, dry_run)
        if result.capitalized_count and not dry_run:
            items = await self._client.async_get_items(list_id)

        result.uncategorized_before = sum(1 for item in items if item.uncategorized)
        if result.uncategorized_before:
            result.categorized_count = await self._async_categorize(
                list_id, items, result, dry_run
            )
            if result.categorized_count and not dry_run:
                items = await self._client.async_get_items(list_id)

        if dry_run:
            result.uncategorized_after = max(
                0, result.uncategorized_before - result.categorized_count
            )
        else:
            result.total_items = len(items)
            result.uncategorized_after = sum(1 for item in items if item.uncategorized)

        result.changed = any(
            (
                result.split_count,
                result.merged_count,
                result.renamed_count,
                result.capitalized_count,
                result.categorized_count,
            )
        )
        prefix = "[dry-run] " if dry_run else ""
        _LOGGER.info(
            "%sOrganized %s: %d items, %d split, %d merged, %d renamed, "
            "%d capitalized, %d categorized (%d uncategorized left)",
            prefix,
            list_name,
            result.total_items,
            result.split_count,
            result.merged_count,
            result.renamed_count,
            result.capitalized_count,
            result.categorized_count,
            result.uncategorized_after,
        )
        for error in result.errors:
            _LOGGER.warning("%sOrganize %s: %s", prefix, list_name, error)
        return result

    async def _async_split(
        self,
        list_id: str,
        items: list[GroceryItem],
        result: RunResult,
        dry_run: bool,
    ) -> list[GroceryItem]:
        split_count = 0
        for item in items:
            parts = split_on_conjunction(item.value)
            if len(parts) <= 1:
                continue
            split_count += 1
            _LOGGER.debug("Split %r -> %r", item.value, parts)
            if dry_run:
                continue
            await self._client.async_remove_item(list_id, item.id)
            for part in parts:
                await self._client.async_add_item(list_id, part, item.category_id)

        result.split_count = split_count
        if split_count and not dry_run:
            return await self._client.async_get_items(list_id)
        return items

    async def _async_normalize(
        self,
        list_id: str,
        items: list[GroceryItem],
        result: RunResult,
        dry_run: bool,
    ) -> list[GroceryItem]:
        parsed = {item.id: parse_quantity(item.value) for item in items}
        cache = dict(self._state.canonical)

        # Ask the LLM only about names we have not learned yet. Cached names
        # keep the grouping stable across runs.
        ask = [
            {"id": item.id, "value": item.value}
            for item in items
            if normalize_key(parsed[item.id].base)
            and normalize_key(parsed[item.id].base) not in cache
        ]

        llm_quantities: dict[str, int | None] = {}
        if ask:
            known = sorted(set(cache.values()))
            try:
                proposals = await self._llm.async_normalize(ask, known)
            except LlmError as err:
                result.errors.append(f"LLM normalization failed: {err}")
                proposals = {}

            for item in items:
                proposal = proposals.get(item.id)
                if not proposal:
                    continue
                canonical = getattr(proposal, "canonical", "")
                quantity = getattr(proposal, "quantity", None)
                if not canonical:
                    continue
                key = normalize_key(parsed[item.id].base)
                if key:
                    cache.setdefault(key, canonical)
                cache.setdefault(normalize_key(canonical), canonical)
                if not parsed[item.id].explicit and quantity:
                    llm_quantities[item.id] = quantity

        if not dry_run:
            self._state.canonical = cache

        normalized: list[_NormalizedItem] = []
        for item in items:
            parsed_item = parsed[item.id]
            key = normalize_key(parsed_item.base)
            canonical = cache.get(key) or parsed_item.base
            quantity = parsed_item.quantity
            if not parsed_item.explicit:
                quantity = llm_quantities.get(item.id) or quantity
            if not canonical:
                canonical = item.value
            normalized.append(
                _NormalizedItem(
                    item=item,
                    canonical=canonical,
                    quantity=max(1, min(quantity, 999)),
                )
            )

        groups: dict[str, list[_NormalizedItem]] = {}
        for entry in normalized:
            groups.setdefault(entry.key or entry.item.id, []).append(entry)

        changed = False
        for group in groups.values():
            canonical = Counter(entry.canonical for entry in group).most_common(1)[0][0]
            total = sum(entry.quantity for entry in group)
            target = format_item(canonical, total)
            survivor = self._choose_survivor(group, target)

            if len(group) == 1:
                if survivor.item.value != target:
                    _LOGGER.debug("Normalize %r -> %r", survivor.item.value, target)
                    if not dry_run:
                        await self._client.async_update_item(
                            list_id,
                            survivor.item.id,
                            target,
                            survivor.item.category_id,
                        )
                    result.renamed_count += 1
                    changed = True
                continue

            _LOGGER.debug(
                "Merge %r into %r (%d items)",
                [entry.item.value for entry in group],
                target,
                len(group),
            )
            if survivor.item.value != target:
                if not dry_run:
                    await self._client.async_update_item(
                        list_id,
                        survivor.item.id,
                        target,
                        survivor.item.category_id,
                    )
                result.renamed_count += 1
                changed = True
            for entry in group:
                if entry is survivor:
                    continue
                if not dry_run:
                    await self._client.async_remove_item(list_id, entry.item.id)
                result.merged_count += 1
                changed = True

        result.changed = result.changed or changed
        if changed and not dry_run:
            return await self._client.async_get_items(list_id)
        return items

    @staticmethod
    def _choose_survivor(group: list[_NormalizedItem], target: str) -> _NormalizedItem:
        for entry in group:
            if entry.item.value == target:
                return entry
        for entry in group:
            if entry.item.category_id:
                return entry
        return group[0]

    async def _async_capitalize(
        self, list_id: str, items: list[GroceryItem], dry_run: bool
    ) -> int:
        changed = 0
        for item in items:
            new_value = item.value[0].upper() + item.value[1:] if item.value else ""
            if not new_value or new_value == item.value:
                continue
            _LOGGER.debug("Capitalize %r -> %r", item.value, new_value)
            if not dry_run:
                await self._client.async_update_item(
                    list_id, item.id, new_value, item.category_id
                )
            changed += 1
        return changed

    async def _async_categorize(
        self,
        list_id: str,
        items: list[GroceryItem],
        result: RunResult,
        dry_run: bool,
    ) -> int:
        try:
            categories = await self._client.async_get_categories()
        except Exception as err:  # noqa: BLE001 - a run should survive this
            result.errors.append(f"Could not load categories: {err}")
            return 0

        if not categories.names:
            result.errors.append("No categories exist on the account")
            return 0

        uncategorized = [item for item in items if item.uncategorized]
        if not uncategorized:
            return 0

        try:
            assignments = await self._llm.async_categorize(
                [{"id": item.id, "name": item.value} for item in uncategorized],
                list(categories.names),
            )
        except LlmError as err:
            result.errors.append(f"LLM categorization failed: {err}")
            return 0

        changed = 0
        for item in uncategorized:
            category_name = assignments.get(item.id)
            if not category_name:
                continue
            category_id = categories.id_for(category_name)
            if not category_id:
                result.errors.append(
                    f"No category id for {category_name!r} ({item.value!r})"
                )
                continue
            _LOGGER.debug("Categorize %r -> %s", item.value, category_name)
            if not dry_run:
                await self._client.async_set_category(
                    list_id, item.id, item.value, category_id
                )
            changed += 1
        return changed

"""Thin async wrapper around the ``ourgroceries`` package."""

from __future__ import annotations

import logging

from ourgroceries import OurGroceries

from ..models import CategorySet, GroceryItem, ListMeta

_LOGGER = logging.getLogger(__name__)


class GroceryClient:
    """Normalize the raw OurGroceries payloads into small dataclasses."""

    def __init__(self, username: str, password: str, timeout: int = 30) -> None:
        self._og = OurGroceries(username, password, timeout=timeout)

    async def async_login(self) -> None:
        """Log in (the library also re-logs automatically on expiry)."""
        await self._og.login()

    async def async_get_lists_meta(self) -> dict[str, ListMeta]:
        """Return shopping lists keyed by list id."""
        data = await self._og.get_my_lists()
        raw_lists = data.get("shoppingLists") or []
        dead = set(data.get("deadListIds") or [])
        result: dict[str, ListMeta] = {}
        for raw in raw_lists:
            list_id = raw.get("id")
            if not list_id or list_id in dead:
                continue
            result[str(list_id)] = ListMeta(
                id=str(list_id),
                name=str(raw.get("name") or list_id),
                version_id=str(raw.get("versionId") or ""),
            )
        return result

    async def async_get_items(self, list_id: str) -> list[GroceryItem]:
        """Return the active (not crossed-off) items of a list."""
        data = await self._og.get_list_items(list_id=list_id)
        raw_items = (data.get("list") or {}).get("items") or []
        items: list[GroceryItem] = []
        for raw in raw_items:
            item_id = raw.get("id")
            value = raw.get("name") or raw.get("value") or ""
            if not item_id or not value:
                continue
            crossed_off = bool(raw.get("crossedOff")) or bool(raw.get("crossedOffAt"))
            if crossed_off:
                continue
            items.append(
                GroceryItem(
                    id=str(item_id),
                    value=str(value),
                    category_id=str(raw.get("categoryId") or ""),
                )
            )
        return items

    async def async_get_categories(self) -> CategorySet:
        """Return the account's categories."""
        data = await self._og.get_category_items()
        raw_items = (data.get("list") or {}).get("items") or []
        ids: dict[str, str] = {}
        for raw in raw_items:
            category_id = raw.get("id")
            name = raw.get("name") or raw.get("value") or ""
            if category_id and name:
                ids[str(name)] = str(category_id)
        return CategorySet(names=tuple(ids), ids=ids)

    async def async_add_item(
        self, list_id: str, value: str, category_id: str = ""
    ) -> None:
        """Add an item, preserving a category when one is known."""
        await self._og.add_item_to_list(
            list_id, value, category=category_id or "uncategorized"
        )

    async def async_remove_item(self, list_id: str, item_id: str) -> None:
        """Remove an item."""
        await self._og.remove_item_from_list(list_id, item_id)

    async def async_update_item(
        self,
        list_id: str,
        item_id: str,
        value: str,
        category_id: str = "",
    ) -> None:
        """Rename/recategorize an item."""
        await self._og.change_item_on_list(list_id, item_id, category_id, value)

    async def async_set_category(
        self, list_id: str, item_id: str, value: str, category_id: str
    ) -> None:
        """Assign a category to an existing item."""
        await self._og.change_item_on_list(list_id, item_id, category_id, value)

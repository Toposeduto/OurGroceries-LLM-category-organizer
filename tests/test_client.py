"""GroceryClient hardening: old ``ourgroceries`` versions and odd site replies.

Home Assistant's own OurGroceries integration pins ``ourgroceries==1.6.0``,
whose ``OurGroceries`` class has no ``timeout`` argument. The organizer must
work with both versions, and the errors the package raises while scraping
the OurGroceries pages must surface as ``LoginParseError`` instead of bare
``IndexError``/``KeyError``/``ValueError``/``TypeError``.
"""

from __future__ import annotations

import pytest
from ourgroceries.exceptions import InvalidLoginException
from ourgroceries_organizer.pipeline import client as client_module
from ourgroceries_organizer.pipeline.client import (
    GroceryClient,
    LoginParseError,
)


class ModernOurGroceries:
    """Stand-in for ourgroceries 1.7.0 (accepts a timeout)."""

    def __init__(self, username, password, timeout=30):
        self.username = username
        self.password = password
        self.timeout = timeout

    async def login(self):
        return None

    async def get_my_lists(self):
        return {"shoppingLists": [], "deadListIds": []}


class LegacyOurGroceries:
    """Stand-in for ourgroceries 1.6.0 (no timeout argument)."""

    def __init__(self, username, password):
        self.username = username
        self.password = password

    async def login(self):
        return None

    async def get_my_lists(self):
        return {"shoppingLists": [], "deadListIds": []}


def test_client_passes_timeout_to_modern_package(monkeypatch):
    monkeypatch.setattr(client_module, "OurGroceries", ModernOurGroceries)
    client = GroceryClient("u@example.com", "secret", timeout=99)
    assert client._og.timeout == 99


def test_client_tolerates_package_without_timeout(monkeypatch):
    monkeypatch.setattr(client_module, "OurGroceries", LegacyOurGroceries)
    client = GroceryClient("u@example.com", "secret")
    assert client._og.username == "u@example.com"


async def test_login_scrape_error_becomes_parse_error(monkeypatch):
    class Broken(ModernOurGroceries):
        async def login(self):
            raise IndexError("no g_teamId on the page")

    monkeypatch.setattr(client_module, "OurGroceries", Broken)
    client = GroceryClient("u@example.com", "secret")
    with pytest.raises(LoginParseError):
        await client.async_login()


async def test_invalid_login_still_passes_through(monkeypatch):
    class Rejected(ModernOurGroceries):
        async def login(self):
            raise InvalidLoginException("Could not find session cookie")

    monkeypatch.setattr(client_module, "OurGroceries", Rejected)
    client = GroceryClient("u@example.com", "secret")
    with pytest.raises(InvalidLoginException):
        await client.async_login()


async def test_lists_meta_scrape_error_becomes_parse_error(monkeypatch):
    class Broken(ModernOurGroceries):
        async def get_my_lists(self):
            raise ValueError("malformed static metalist json")

    monkeypatch.setattr(client_module, "OurGroceries", Broken)
    client = GroceryClient("u@example.com", "secret")
    with pytest.raises(LoginParseError):
        await client.async_get_lists_meta()


async def test_lists_meta_still_parses_lists(monkeypatch):
    class Working(ModernOurGroceries):
        async def get_my_lists(self):
            return {
                "shoppingLists": [{"id": "l1", "name": "Spesa", "versionId": "v1"}],
                "deadListIds": ["l2"],
            }

    monkeypatch.setattr(client_module, "OurGroceries", Working)
    client = GroceryClient("u@example.com", "secret")
    meta = await client.async_get_lists_meta()
    assert set(meta) == {"l1"}
    assert meta["l1"].name == "Spesa"
    assert meta["l1"].version_id == "v1"

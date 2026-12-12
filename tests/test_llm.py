"""Tests for the OpenRouter response validation (no network)."""

from __future__ import annotations

import pytest
from ourgroceries_organizer.pipeline.llm import LlmError, OpenRouterClient


class StubClient(OpenRouterClient):
    """OpenRouter client whose network call is replaced by a canned reply."""

    def __init__(self, reply: str) -> None:
        super().__init__(None, "key", "model")  # type: ignore[arg-type]
        self.reply = reply
        self.prompts: list[str] = []

    async def _async_chat(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.reply


ITEMS = [{"id": "a", "value": "una cipolla"}, {"id": "b", "value": "pane"}]


@pytest.mark.asyncio
async def test_normalize_parses_and_filters() -> None:
    client = StubClient(
        '```json\n{"items": ['
        '{"id": "a", "canonical": "  Cipolle ", "quantity": 2},'
        '{"id": "b", "canonical": "Pane", "quantity": null},'
        '{"id": "unknown", "canonical": "X", "quantity": 1},'
        '{"id": "a", "canonical": ""}'
        "]}\n```"
    )

    result = await client.async_normalize(ITEMS, ["Latte"])

    assert set(result) == {"a", "b"}
    assert result["a"].canonical == "Cipolle"
    assert result["a"].quantity == 2
    assert result["b"].quantity is None


@pytest.mark.asyncio
async def test_normalize_rejects_malformed_json() -> None:
    client = StubClient("I cannot help with that.")

    with pytest.raises(LlmError):
        await client.async_normalize(ITEMS, [])


@pytest.mark.asyncio
async def test_normalize_empty_items_skips_request() -> None:
    client = StubClient("unused")

    assert await client.async_normalize([], []) == {}
    assert client.prompts == []


@pytest.mark.asyncio
async def test_categorize_accepts_only_known_names() -> None:
    client = StubClient('{"assignments": {"a": "frutta", "b": "Made Up Category"}}')

    result = await client.async_categorize(ITEMS, ["Frutta", "Verdura"])

    assert result == {"a": "Frutta"}


@pytest.mark.asyncio
async def test_categorize_rejects_missing_assignments() -> None:
    client = StubClient('{"nope": true}')

    with pytest.raises(LlmError):
        await client.async_categorize(ITEMS, ["Frutta"])

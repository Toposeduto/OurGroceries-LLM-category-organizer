"""OpenRouter client and prompt/response validation."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

import aiohttp

from ..const import OPENROUTER_URL
from .json_utils import JsonParseError, coerce_quantity, extract_json_object

_LOGGER = logging.getLogger(__name__)

MAX_CANONICAL_LENGTH = 80
MAX_KNOWN_CANONICALS = 120
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=90)


class LlmError(Exception):
    """Raised when the LLM request or response is unusable."""


@dataclass(slots=True, frozen=True)
class Normalization:
    """LLM-proposed canonical name and optional implied quantity."""

    canonical: str
    quantity: int | None = None


class OpenRouterClient:
    """Small OpenRouter chat-completions client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        model: str,
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._model = model

    async def async_normalize(
        self,
        items: list[dict[str, str]],
        known_canonicals: list[str],
    ) -> dict[str, Normalization]:
        """Return canonical names/quantities for the given items."""
        if not items:
            return {}

        known = [name for name in known_canonicals if name][:MAX_KNOWN_CANONICALS]
        prompt = (
            "You normalize a grocery shopping list written in Italian.\n"
            "For each item return the natural Italian product name and the "
            "number of pieces stated or implied.\n\n"
            "Rules:\n"
            "- canonical: Title Case, without the quantity and without a "
            "leading article (un, una, uno, il, lo, la, i, gli, le).\n"
            "- Use exactly the same canonical text for plural/singular, "
            "spelling and brand variants of the same product "
            '(e.g. "cocacole"/"cocacola" -> "Coca Cola"; '
            '"cipolle"/"una cipolla" -> "Cipolle").\n'
            "- quantity: an integer when the item states or implies a count "
            '(digits, Italian number words, "per due", "un paio", typos such '
            'as "cuattro"); otherwise null. Never invent a count.\n'
            "- Do not merge different products.\n\n"
            f"Known canonical names to reuse when the product matches:\n"
            f"{json.dumps(known, ensure_ascii=False)}\n\n"
            f"Items:\n{json.dumps(items, ensure_ascii=False)}\n\n"
            'Respond ONLY with JSON: {"items": [{"id": "<item id>", '
            '"canonical": "<name>", "quantity": <integer or null>}]}'
        )
        content = await self._async_chat(prompt)
        try:
            payload = extract_json_object(content)
        except (JsonParseError, ValueError) as err:
            raise LlmError(f"Could not parse normalization response: {err}") from err

        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise LlmError("Normalization response has no items list")

        known_ids = {item["id"] for item in items if item.get("id")}
        result: dict[str, Normalization] = {}
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("id") or raw.get("key") or "")
            if item_id not in known_ids:
                continue
            canonical = " ".join(str(raw.get("canonical") or "").split())
            if not canonical or len(canonical) > MAX_CANONICAL_LENGTH:
                continue
            result[item_id] = Normalization(
                canonical=canonical,
                quantity=coerce_quantity(raw.get("quantity")),
            )
        return result

    async def async_categorize(
        self,
        items: list[dict[str, str]],
        categories: list[str],
    ) -> dict[str, str]:
        """Return item id -> category name assignments."""
        if not items or not categories:
            return {}

        prompt = (
            "You organize a grocery shopping list written in Italian.\n"
            "Assign every item to exactly one category from the available "
            "categories. Never invent a category.\n\n"
            f"Available categories:\n{json.dumps(categories, ensure_ascii=False)}\n\n"
            f"Items:\n{json.dumps(items, ensure_ascii=False)}\n\n"
            'Respond ONLY with JSON: {"assignments": {"<item id>": '
            '"<category name>"}}'
        )
        content = await self._async_chat(prompt)
        try:
            payload = extract_json_object(content)
        except (JsonParseError, ValueError) as err:
            raise LlmError(f"Could not parse categorization response: {err}") from err

        raw_assignments = payload.get("assignments") or payload.get("categories")
        if not isinstance(raw_assignments, dict):
            raise LlmError("Categorization response has no assignments object")

        known_ids = {item["id"] for item in items if item.get("id")}
        valid_categories = {name.casefold(): name for name in categories}
        result: dict[str, str] = {}
        for item_id, category in raw_assignments.items():
            item_id = str(item_id)
            if item_id not in known_ids or not isinstance(category, str):
                continue
            canonical = valid_categories.get(category.strip().casefold())
            if canonical:
                result[item_id] = canonical
        return result

    async def _async_chat(self, prompt: str) -> str:
        if not self._api_key:
            raise LlmError("No OpenRouter API key configured")

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/Toposeduto/OurGroceries-LLM-category-organizer",
            "X-Title": "OurGroceries Organizer",
        }
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }

        last_error = "unknown error"
        for attempt in (1, 2):
            try:
                async with self._session.post(
                    OPENROUTER_URL,
                    json=payload,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                ) as response:
                    body = await response.text()
                    if response.status == 401:
                        raise LlmError("OpenRouter rejected the API key")
                    if (
                        response.status == 429 or response.status >= 500
                    ) and attempt == 1:
                        last_error = f"HTTP {response.status}"
                        await asyncio.sleep(2)
                        continue
                    if response.status >= 400:
                        raise LlmError(
                            f"OpenRouter error {response.status}: {body[:300]}"
                        )
                    data = await response.json()
            except (TimeoutError, aiohttp.ClientError) as err:
                last_error = str(err)
                if attempt == 1:
                    await asyncio.sleep(2)
                    continue
                raise LlmError(f"OpenRouter request failed: {err}") from err

            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as err:
                raise LlmError("Unexpected OpenRouter response shape") from err
            if not isinstance(content, str) or not content.strip():
                raise LlmError("OpenRouter returned an empty message")
            return content

        raise LlmError(f"OpenRouter request failed: {last_error}")

"""Helpers for parsing tolerant JSON from LLM responses."""

from __future__ import annotations

import json
import re


class JsonParseError(ValueError):
    """Raised when an LLM response does not contain a JSON object."""


def extract_json_object(text: str) -> dict:
    """Extract a JSON object from an LLM response.

    Tolerates markdown code fences and leading/trailing prose.
    """
    if not text:
        raise JsonParseError("empty response")

    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", candidate)
        candidate = re.sub(r"\s*```$", "", candidate).strip()

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end <= start:
            raise JsonParseError("no JSON object found") from None
        try:
            parsed = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError as err:
            raise JsonParseError(str(err)) from err

    if not isinstance(parsed, dict):
        raise JsonParseError("response is not a JSON object")
    return parsed


def coerce_quantity(value: object, maximum: int = 999) -> int | None:
    """Return a sane positive quantity or ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        quantity = int(value)
    except (TypeError, ValueError):
        return None
    if 1 <= quantity <= maximum:
        return quantity
    return None

"""Data models shared across the integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
from typing import Any

from .const import DEFAULT_DEBOUNCE_SECONDS, DEFAULT_RUN_TIME


@dataclass(slots=True, frozen=True)
class GroceryItem:
    """An active item on an OurGroceries shopping list."""

    id: str
    value: str
    category_id: str = ""

    @property
    def uncategorized(self) -> bool:
        """Return True when the item has no category."""
        return not self.category_id


@dataclass(slots=True, frozen=True)
class ListMeta:
    """Basic metadata about a shopping list."""

    id: str
    name: str
    version_id: str = ""


@dataclass(slots=True, frozen=True)
class CategorySet:
    """The categories available on the account."""

    names: tuple[str, ...]
    ids: dict[str, str]

    def id_for(self, name: str) -> str | None:
        """Return the category id for a case-insensitive name."""
        wanted = name.strip().casefold()
        for candidate, category_id in self.ids.items():
            if candidate.casefold() == wanted:
                return category_id
        return None


@dataclass(slots=True, frozen=True)
class ListSnapshot:
    """A read-only snapshot of one list, used by the coordinator/sensors."""

    list_id: str
    name: str
    items: tuple[GroceryItem, ...] = ()
    active_count: int = 0
    uncategorized_count: int = 0


@dataclass
class StoredState:
    """State persisted between Home Assistant restarts."""

    baseline: dict[str, dict[str, str]] = field(default_factory=dict)
    canonical: dict[str, str] = field(default_factory=dict)
    todo_counts: dict[str, int] = field(default_factory=dict)
    last_run: dict[str, str] = field(default_factory=dict)
    last_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    is_new: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Serialize the state for ``Store``."""
        return {
            "baseline": self.baseline,
            "canonical": self.canonical,
            "todo_counts": self.todo_counts,
            "last_run": self.last_run,
            "last_stats": self.last_stats,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> StoredState:
        """Build a state object from stored JSON."""
        if not data:
            return cls(is_new=True)
        return cls(
            baseline=dict(data.get("baseline") or {}),
            canonical={
                str(key): str(value)
                for key, value in (data.get("canonical") or {}).items()
            },
            todo_counts={
                str(key): int(value)
                for key, value in (data.get("todo_counts") or {}).items()
                if isinstance(value, (int, float))
            },
            last_run={
                str(key): str(value)
                for key, value in (data.get("last_run") or {}).items()
            },
            last_stats={
                str(key): dict(value)
                for key, value in (data.get("last_stats") or {}).items()
                if isinstance(value, dict)
            },
        )


@dataclass(slots=True)
class OrganizerConfig:
    """Merged config entry data/options, parsed for runtime use."""

    username: str
    password: str
    lists: dict[str, str]
    todo_entities: dict[str, str]
    openrouter_api_key: str
    openrouter_model: str
    run_at: time = DEFAULT_RUN_TIME
    debounce_seconds: int = DEFAULT_DEBOUNCE_SECONDS
    run_on_start: bool = False
    quantity_merge: bool = True


@dataclass(slots=True)
class RunResult:
    """Outcome of organizing one list."""

    list_id: str
    list_name: str
    dry_run: bool = False
    total_items: int = 0
    split_count: int = 0
    merged_count: int = 0
    renamed_count: int = 0
    capitalized_count: int = 0
    categorized_count: int = 0
    uncategorized_before: int = 0
    uncategorized_after: int = 0
    changed: bool = False
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Serialize the result for events, logs and diagnostics."""
        return {
            "list_id": self.list_id,
            "list_name": self.list_name,
            "dry_run": self.dry_run,
            "total_items": self.total_items,
            "split_count": self.split_count,
            "merged_count": self.merged_count,
            "renamed_count": self.renamed_count,
            "capitalized_count": self.capitalized_count,
            "categorized_count": self.categorized_count,
            "uncategorized_before": self.uncategorized_before,
            "uncategorized_after": self.uncategorized_after,
            "changed": self.changed,
            "errors": list(self.errors),
        }

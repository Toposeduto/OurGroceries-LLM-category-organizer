#!/usr/bin/env python3
"""Standalone CLI for the OurGroceries organizer pipeline.

This script reuses the integration's pipeline code without Home Assistant, which
makes it handy for trying the normalization on a real list before installing the
integration.

Requirements::

    pip install aiohttp ourgroceries

Usage::

    export OG_USERNAME="me@example.com"
    export OG_PASSWORD="secret"
    export OPENROUTER_API_KEY="sk-or-..."

    python scripts/og_cli.py lists
    python scripts/og_cli.py items "Spesa"
    python scripts/og_cli.py organize "Spesa" --dry-run
    python scripts/og_cli.py organize --all
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import types
from pathlib import Path

import aiohttp

COMPONENT = "ourgroceries_organizer"
COMPONENT_DIR = Path(__file__).resolve().parents[1] / "custom_components" / COMPONENT

# Import the pipeline modules without executing the integration's
# ``__init__.py`` (which requires Home Assistant).
if COMPONENT not in sys.modules:
    package = types.ModuleType(COMPONENT)
    package.__path__ = [str(COMPONENT_DIR)]
    package.__package__ = COMPONENT
    sys.modules[COMPONENT] = package

from ourgroceries_organizer.models import StoredState  # noqa: E402
from ourgroceries_organizer.pipeline.client import GroceryClient  # noqa: E402
from ourgroceries_organizer.pipeline.llm import (  # noqa: E402
    OpenRouterClient,
)
from ourgroceries_organizer.pipeline.organizer import Organizer  # noqa: E402


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def load_state(path: Path | None) -> StoredState:
    """Load the canonical-name cache/baseline from JSON."""
    if path is None or not path.exists():
        return StoredState(is_new=True)
    try:
        return StoredState.from_dict(json.loads(path.read_text("utf-8")))
    except (OSError, ValueError) as err:
        print(f"warning: could not read {path}: {err}", file=sys.stderr)
        return StoredState(is_new=True)


def save_state(path: Path | None, state: StoredState) -> None:
    """Persist the canonical-name cache/baseline as JSON."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state.as_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


async def resolve_lists(client: GroceryClient, wanted: list[str]) -> dict[str, str]:
    """Map requested names/ids to list ids."""
    meta = await client.async_get_lists_meta()
    if not wanted:
        return {list_id: info.name for list_id, info in meta.items()}

    by_name = {info.name.casefold(): list_id for list_id, info in meta.items()}
    resolved: dict[str, str] = {}
    for value in wanted:
        if value in meta:
            resolved[value] = meta[value].name
        elif value.casefold() in by_name:
            list_id = by_name[value.casefold()]
            resolved[list_id] = meta[list_id].name
        else:
            print(f"warning: no list named {value!r}", file=sys.stderr)
    return resolved


async def async_main(args: argparse.Namespace) -> int:
    username = args.username or _env("OG_USERNAME")
    password = args.password or _env("OG_PASSWORD")
    if not username or not password:
        print(
            "error: set OG_USERNAME/OG_PASSWORD or pass --username/--password",
            file=sys.stderr,
        )
        return 2

    state_path = Path(args.state_file).expanduser() if args.state_file else None
    state = load_state(state_path)

    client = GroceryClient(username, password)
    try:
        await client.async_login()
    except Exception as err:  # noqa: BLE001 - CLI boundary
        print(f"error: login failed: {err}", file=sys.stderr)
        return 1

    if args.command == "lists":
        meta = await client.async_get_lists_meta()
        for list_id, info in sorted(
            meta.items(), key=lambda item: item[1].name.casefold()
        ):
            print(f"{list_id}\t{info.name}")
        return 0

    lists = await resolve_lists(client, args.lists)
    if not lists:
        print("error: no matching lists", file=sys.stderr)
        return 1

    if args.command == "items":
        for list_id, name in lists.items():
            items = await client.async_get_items(list_id)
            print(f"# {name} ({list_id})")
            for item in items:
                category = f" [{item.category_id}]" if item.category_id else ""
                print(f"  {item.value}{category}")
        return 0

    api_key = args.api_key or _env("OPENROUTER_API_KEY")
    if not api_key:
        print("error: set OPENROUTER_API_KEY or pass --api-key", file=sys.stderr)
        return 2
    model = args.model or _env("OPENROUTER_MODEL", "mistralai/mistral-medium-3.1")

    async with aiohttp.ClientSession() as session:
        llm = OpenRouterClient(session, api_key, model)
        organizer = Organizer(client, llm, state)

        failures = 0
        for list_id, name in lists.items():
            result = await organizer.async_run(list_id, name, dry_run=args.dry_run)
            print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
            if result.errors:
                failures += 1

    save_state(state_path, state)
    return 1 if failures else 0


def _add_common_options(
    parser: argparse.ArgumentParser, *, suppress_defaults: bool = False
) -> None:
    """Add options accepted before and after the subcommand."""
    default = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument("--username", default=default, help="OurGroceries email")
    parser.add_argument("--password", default=default, help="OurGroceries password")
    parser.add_argument(
        "--state-file",
        default=default,
        help="JSON file used to keep the learned canonical names",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    _add_common_options(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    lists = sub.add_parser("lists", help="List the shopping lists on the account")
    _add_common_options(lists, suppress_defaults=True)

    items = sub.add_parser("items", help="Show the active items of a list")
    _add_common_options(items, suppress_defaults=True)
    items.add_argument("lists", nargs="*", help="List names or ids")

    organize = sub.add_parser("organize", help="Run the pipeline")
    _add_common_options(organize, suppress_defaults=True)
    organize.add_argument("lists", nargs="*", help="List names or ids")
    organize.add_argument("--all", action="store_true", help="Organize every list")
    organize.add_argument(
        "--dry-run", action="store_true", help="Do not write to OurGroceries"
    )
    organize.add_argument("--api-key", help="OpenRouter API key")
    organize.add_argument("--model", help="OpenRouter model slug")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "organize" and args.all:
        args.lists = []
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())

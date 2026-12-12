"""Tests for the standalone CLI parser (no network access)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "og_cli.py"
SPEC = importlib.util.spec_from_file_location("og_cli", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
og_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(og_cli)


def test_common_options_before_subcommand() -> None:
    """Credentials and the state file work in front of the command."""
    args = og_cli.build_parser().parse_args(
        ["--state-file", "state.json", "--username", "me", "organize", "--all"]
    )
    assert args.command == "organize"
    assert args.all is True
    assert args.state_file == "state.json"
    assert args.username == "me"


def test_common_options_after_subcommand() -> None:
    """The same options also work after the command."""
    args = og_cli.build_parser().parse_args(
        ["organize", "--all", "--state-file", "state.json", "--username", "me"]
    )
    assert args.command == "organize"
    assert args.all is True
    assert args.state_file == "state.json"
    assert args.username == "me"

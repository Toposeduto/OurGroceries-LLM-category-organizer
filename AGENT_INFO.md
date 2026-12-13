# Agent notes

## What this repo is

A Home Assistant custom integration (`custom_components/ourgroceries_organizer`)
that organizes OurGroceries shopping lists in place. It replaces an older
AppDaemon app.

The list transport is the PyPI package `ourgroceries`
(https://pypi.org/project/ourgroceries/), wrapped by `pipeline/client.py`.
Detection is event-driven: the integration listens to the official
`ourgroceries` integration's `todo.*` entities rather than polling.

## Layout

- `custom_components/ourgroceries_organizer/` — HA integration.
  - `__init__.py` — entry setup/unload, services, runtime wiring.
  - `config_flow.py` — config, options, reauth flows.
  - `schemas.py` — picks the schema helpers the running HA provides.
  - `config.py` — merges entry data/options into `OrganizerConfig`.
  - `trigger.py` — state listener, per-list debounce, nightly timer, diff
    gate, startup/catch-up logic, run lock. **The most delicate file.**
  - `coordinator.py` — manual-refresh coordinator (`update_interval=None`).
  - `entity.py`, `button.py`, `sensor.py` — entities (one device per list).
  - `state.py`, `models.py`, `runtime.py` — storage, dataclasses, runtime.
  - `diagnostics.py`, `services.yaml`, `strings.json`, `translations/`.
- `custom_components/ourgroceries_organizer/pipeline/` — Home-Assistant-free
  core: `transforms.py`, `json_utils.py`, `llm.py`, `client.py`,
  `organizer.py`. Keep it importable without HA.
- `scripts/og_cli.py` — standalone CLI using the same pipeline.
- `tests/` — pure pipeline unit tests plus HA-level flow/setup/trigger
  tests (`test_integration_ha.py`, skipped without the HA test plugin).

## Rules that keep it correct

- Output format is `Nome` for quantity 1 and `Nome (n)` for n > 1.
- The local parser decides digits/number words/`per N`/`Nx`/`un paio`; the
  LLM only resolves canonical spellings, plurals, typos and duplicate groups.
- Every LLM answer must be validated against real item IDs / category names.
- Never create categories; only use ones that already exist.
- A run must be idempotent: a second run with no changes reports zero changes.
- `dry_run` must write nothing and must not mutate the canonical cache.
- Detection only fires when the todo count increases. Renames and edits don't
  change the count; the nightly run and the manual button cover them.
- After a run, refresh items, save the baseline/counts/stats, and update the
  coordinator. The baseline is what prevents self-trigger loops.
- Unload must cancel the state listener, nightly timer and every debounce
  timer, and remove the service when the last entry unloads.
- `GroceryClient` must work with both `ourgroceries` 1.6.0 and 1.7.0:
  1.6.0's constructor takes no `timeout` argument (HA's official
  integration pins that version), and scraping failures from either
  version are re-raised as `LoginParseError` so the flows can show a
  specific message instead of "unexpected error".

## Commands

```bash
python3 -m venv .venv
.venv/bin/pip install pytest pytest-asyncio aiohttp ourgroceries ruff
.venv/bin/pip install pytest-homeassistant-custom-component  # optional HA tests
.venv/bin/python -m pytest
.venv/bin/ruff check custom_components scripts tests
.venv/bin/ruff format --check custom_components scripts tests
```

Home Assistant is not required for the pipeline tests. `tests/conftest.py`
loads the component package without executing its `__init__.py`, and the HA
tests are skipped when the HA test plugin is absent. Do not add HA imports to
`pipeline/`.

## Manifest notes

`manifest.json` declares `requirements: ["ourgroceries>=1.6.0"]` and
`after_dependencies: ["ourgroceries"]`. The range must keep including
1.6.0: HA's own OurGroceries integration pins `ourgroceries==1.6.0`,
and a range that excludes it makes the two integrations reinstall
different versions of the package on every restart. `GroceryClient`
must therefore keep working with a constructor that has no `timeout`
argument, and page-scraping failures from either version are re-raised
as `LoginParseError`. Bump `version` and the matching `VERSION` in
`const.py` together.

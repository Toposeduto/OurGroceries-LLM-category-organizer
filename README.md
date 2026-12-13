# OurGroceries LLM Category Organizer

A Home Assistant custom integration that keeps your [OurGroceries](https://www.ourgroceries.com/) shopping lists tidy:

- splits items joined with “e” (`Pane e latte` → `Pane`, `Latte`),
- turns piece counts into a consistent `Nome (n)` format (`10 uova` → `Uova (10)`, `cuattro pollo` → `Pollo (4)`),
- merges duplicates and spelling/plural variants (`cocacole` + `coca cola` → `Coca Cola (2)`),
- capitalizes item names,
- assigns each item to one of the **categories that already exist** on the account.

Only the ambiguous parts (typos, plural/singular, brand spellings, number words) are sent to an LLM through OpenRouter. Parsing, formatting, grouping, merging and writing to OurGroceries all happen locally, and every LLM answer is validated against the real item IDs and category names before it is applied.

It is event-driven: it listens to the official OurGroceries `todo.*` entities and runs automatically when an item is added, plus once a night. No YAML automation and no AppDaemon are required.

---

## Requirements

- Home Assistant **2025.4** or newer.
- The official **OurGroceries** integration configured, so each shopping list has a `todo.*` entity. The organizer uses those entities only as a wake-up signal.
- An **OpenRouter** API key ([openrouter.ai/keys](https://openrouter.ai/keys)). A free model works; the default is `mistralai/mistral-medium-3.1`.
- Your OurGroceries email and password.

## Installation

### HACS (recommended)

1. HACS → ⋮ → **Custom repositories**.
2. Add `https://github.com/Toposeduto/OurGroceries-LLM-category-organizer` with category **Integration**.
3. Install **OurGroceries Organizer**, then restart Home Assistant.

### Manual

Copy `custom_components/ourgroceries_organizer/` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Setup

1. Go to **Settings → Devices & services → Add integration → OurGroceries Organizer**.
2. Enter the OurGroceries email and password. The integration verifies them and loads your lists.
3. Select the lists you want to manage.
4. For each selected list, pick its `todo.*` entity. The matching entity is suggested automatically when the official integration is set up. You can leave it empty to disable automatic “item added” runs for that list — the nightly run still works.
5. Enter the OpenRouter API key and model.
6. Choose the nightly time (default **04:00**), the debounce after an addition (default **180 s**), whether to run at startup, and whether to normalize quantities and merge duplicates.
7. Finish. The first run for the selected lists starts a few seconds later.

Everything except the credentials can be changed later through **Configure** on the integration entry.

## When it runs

| Trigger | Behaviour |
| --- | --- |
| First setup | One run per selected list. |
| Item added | The mapped todo entity's state (its item count) increases → wait for the debounce → fetch the list → run only if an active item is new or changed. Multiple additions inside the debounce window produce one run. |
| Nightly | Every day at the configured time, unconditionally. This also catches renames and category edits, which do not change the todo count. |
| Home Assistant start | Runs when the todo count is higher than the last saved count, when the last run is older than 24 hours, or always if *Run when Home Assistant starts* is enabled. |
| Manual | The **Organize** button, or the `ourgroceries_organizer.organize` service. |

The official OurGroceries integration polls the cloud about once a minute, so an addition is noticed within that interval plus the configured debounce.

The organizer's own writes also change the todo entity. To avoid an endless loop, every run diffs the list against a persisted baseline and skips the run when nothing relevant changed. Check-offs and deletions deliberately do not trigger a run.

## What a run does

For one list, in order:

1. **Split** items containing a standalone Italian “e” into separate items (same category is copied).
2. **Normalize quantities and duplicates** (`quantity_merge` on):
   - Local parser: our own `Nome (n)` suffix, leading/trailing digits (`10 uova`, `uova 10`), `2x latte`, `latte x2`, `per due`, `un paio`, Italian number words, and close typos such as `cuattro`.
   - LLM: canonical product name, piece count implied by words, plural/singular and spelling/brand variants, duplicate groups.
   - Duplicates are merged by summing quantities. The surviving item keeps the category of a duplicate that already had one. Learned canonical names are cached in HA storage, so reruns are stable and the LLM is not asked again for known names.
   - Output uses `Nome` for one piece and `Nome (n)` for more than one.
3. **Capitalize** the first letter of every item.
4. **Categorize** items that have no category, using only the categories that exist on the account. The LLM never creates categories.

If an LLM call fails, the run continues with the local steps and reports the error; nothing is lost. No item is ever deleted without its quantity being merged into a survivor.

## Entities

For each configured list, on its own device:

- **button.…_organize** — run the pipeline for that list now.
- **sensor.…_uncategorized_items** — active items that still have no category. Attributes include the total item count, the last run time and the last run statistics.
- **sensor.…_last_organized** — timestamp of the last successful run.

## Service

```yaml
service: ourgroceries_organizer.organize
data:
  dry_run: true   # optional
  # entry_id: <config entry id>   # optional, limit to one account
  # list_id: <OurGroceries list id>  # optional, limit to one list
```

`dry_run: true` fetches and plans everything, logs what it would change, but writes nothing — use it before enabling destructive merges on a long list.

When a run finishes, the integration fires `ourgroceries_organizer_run_completed` with:

```json
{
  "entry_id": "…",
  "username": "…",
  "dry_run": false,
  "list": {
    "list_id": "…",
    "list_name": "Spesa",
    "total_items": 12,
    "split_count": 1,
    "merged_count": 2,
    "renamed_count": 4,
    "capitalized_count": 3,
    "categorized_count": 5,
    "uncategorized_before": 5,
    "uncategorized_after": 0,
    "changed": true,
    "errors": []
  }
}
```

## Stored data and privacy

- Credentials and the OpenRouter key are stored in the Home Assistant config entry; diagnostics redact both.
- The baseline, learned canonical names, last todo counts and last-run statistics are stored with `homeassistant.helpers.storage` in `.storage/ourgroceries_organizer.<entry_id>`. Removing the integration entry deletes that file.
- Item names and the list of existing category names are sent to OpenRouter when a run needs LLM help. Nothing else leaves your network; all OurGroceries traffic goes to OurGroceries as usual.

## Standalone CLI

The pipeline can be used without Home Assistant, for example to test normalization on a copy of a list:

```bash
python -m venv .venv && .venv/bin/pip install aiohttp ourgroceries
export OG_USERNAME="me@example.com"
export OG_PASSWORD="secret"
export OPENROUTER_API_KEY="sk-or-..."

.venv/bin/python scripts/og_cli.py lists
.venv/bin/python scripts/og_cli.py items "Spesa"
.venv/bin/python scripts/og_cli.py organize "Spesa" --dry-run
.venv/bin/python scripts/og_cli.py organize --all --state-file .og_state.json
```

`--state-file` keeps the learned canonical names between CLI runs.

## Migration from the old AppDaemon app

The previous `appdaemon/` app, the `automation_reorganize_groceries.yaml` automation, `SETUP_GUIDE.md` and the standalone test script have been replaced by this integration. Remove the old AppDaemon app entry and the YAML automation, then add the integration as described above. Secrets belong in the config entry now, not in YAML.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install pytest pytest-asyncio aiohttp ourgroceries ruff
# optional, for the Home Assistant-level tests:
.venv/bin/pip install pytest-homeassistant-custom-component
.venv/bin/python -m pytest
.venv/bin/ruff check custom_components scripts tests
.venv/bin/ruff format --check custom_components scripts tests
```

The pipeline tests need no Home Assistant. The Home Assistant-level tests
(`tests/test_integration_ha.py`) are skipped automatically when
`pytest-homeassistant-custom-component` is not installed.

| Path | Purpose |
| --- | --- |
| `custom_components/ourgroceries_organizer/` | Home Assistant integration (config/options/reauth flows, coordinator, trigger manager, entities, diagnostics). |
| `…/pipeline/transforms.py` | Local parsing/formatting/grouping helpers. |
| `…/pipeline/llm.py` | OpenRouter client and response validation. |
| `…/pipeline/organizer.py` | The split → normalize → capitalize → categorize run. |
| `…/pipeline/client.py` | Thin wrapper over the `ourgroceries` package. |
| `scripts/og_cli.py` | Standalone CLI. |

## Troubleshooting

- **"Unexpected error" / "Errore imprevisto" when entering email and password** — OurGroceries replied in a format the `ourgroceries` package could not parse. Home Assistant's own OurGroceries integration pins `ourgroceries==1.6.0`, and this integration works with both 1.6.0 and 1.7.0; if an old or broken package version is installed, or the OurGroceries site changed, login cannot scrape the account pages. Restart Home Assistant so the package is reinstalled, then retry. If the form now shows "replied in an unexpected format", check the log for `Unexpected error validating OurGroceries login` and report the traceback — the site may have changed.
- **Nothing runs after adding an item** — make sure the list has a todo entity mapped, that it is the official OurGroceries entity, and that the state (item count) actually increased. Only additions trigger; renames, check-offs and deletions don't. Use the nightly run or the button.
- **Duplicates are merged wrongly** — try the service with `dry_run: true` and check the log. Canonical names are cached; a wrong one stays until you edit the item or clear the entry's storage file (`.storage/ourgroceries_organizer.<entry_id>`), or remove and re-add the entry.
- **Items are not categorized** — the account must already have categories; the integration never creates them, and it only assigns names the LLM returns from the existing list.
- **Authentication prompt** — the password changed. Complete the re-auth flow; the entry reloads automatically.
- **OpenRouter errors** — check the key and model in the options; 401 means a bad key, 429/5xx are retried once and then reported in the run statistics and logs.

## License

[MIT](LICENSE)

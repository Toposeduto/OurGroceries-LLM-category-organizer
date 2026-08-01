# OurGroceries Organizer — Full Setup Guide

An AppDaemon app that automatically categorizes and capitalizes items on an
[OurGroceries](https://www.ourgroceries.com/) shopping list using an LLM
(via [OpenRouter](https://openrouter.ai/)).

It can run:

- **On a daily schedule** (e.g. every night at 04:00).
- **On demand** by firing the `ourgroceries.organize` event from Home Assistant.

---

## 1. Prerequisites

- A running **Home Assistant** instance.
- The **AppDaemon** add-on (or a standalone AppDaemon install).
- An **OurGroceries** account (the email + password you sign in with).
- An **OpenRouter** account and API key — create one at
  <https://openrouter.ai/keys>.

---

## 2. Install AppDaemon

If you use Home Assistant OS / Supervised:

1. Go to **Settings → Add-ons → Add-on Store**.
2. Install **AppDaemon**.
3. Start it once so it generates its config directory, then stop it.

The AppDaemon config directory is typically:

- `/addon_configs/<slug>_appdaemon/` (newer add-on), or
- `/config/appdaemon/` (older layouts / standalone).

This folder contains `appdaemon.yaml` and an `apps/` subfolder.

---

## 3. Add the Python dependency

The app requires the `ourgroceries` package (`aiohttp` already ships with
AppDaemon). In the **AppDaemon add-on configuration** (Configuration tab of the
add-on), add:

```yaml
python_packages:
  - ourgroceries
```

Restart the add-on so the package installs.

> Standalone AppDaemon: `pip install ourgroceries` in the same environment.

---

## 4. Copy the app files

Place the files so your config directory looks like this:

```
<appdaemon config>/
├── appdaemon.yaml
├── secrets.yaml                <-- you create this (step 6)
└── apps/
    ├── apps.yaml               <-- app configuration (step 5)
    └── ourgroceries_organizer/
        └── ourgroceries_organizer.py
```

Copy [ourgroceries_organizer.py](appdaemon/apps/ourgroceries_organizer/ourgroceries_organizer.py)
into `apps/ourgroceries_organizer/`.

---

## 5. Configure the app (apps.yaml)

Add this block to `apps/apps.yaml` (see [apps.yaml](appdaemon/apps/apps.yaml)):

```yaml
ourgroceries_organizer:
  module: ourgroceries_organizer
  class: OurGroceriesOrganizer
  # --- Credentials & config (values live in secrets.yaml) ---
  og_username: !secret og_username
  og_password: !secret og_password
  og_list_id: !secret og_list_id
  openrouter_api_key: !secret openrouter_api_key
  openrouter_model: mistralai/mistral-medium-3.1
  # Time of day (HH:MM:SS) to run automatically, every day.
  run_time: "04:00:00"
```

### Option reference

| Key | Required | Description |
| --- | --- | --- |
| `module` | ✅ | Must be `ourgroceries_organizer` (the filename). |
| `class` | ✅ | Must be `OurGroceriesOrganizer`. |
| `og_username` | ✅ | Your OurGroceries login email. |
| `og_password` | ✅ | Your OurGroceries password. |
| `og_list_id` | ✅ | ID of the list to organize (see step 6). |
| `openrouter_api_key` | ✅ | Your OpenRouter API key. |
| `openrouter_model` | ⬜ | LLM model slug. Defaults to `mistralai/mistral-medium-3.1`. |
| `run_time` | ⬜ | Daily run time `HH:MM:SS`. Omit to disable the schedule. |

---

## 6. Add your credentials (secrets.yaml)

The `!secret` references above are resolved from a `secrets.yaml` file in the
**AppDaemon config root** (next to `appdaemon.yaml`, one level above `apps/`).

Create `secrets.yaml` with:

```yaml
# OurGroceries account
og_username: "you@example.com"
og_password: "your-ourgroceries-password"

# ID of the list to organize.
# Open the list in the OurGroceries web app and copy the ID from the URL:
# https://www.ourgroceries.com/your-lists/list/<THIS_PART>
og_list_id: "abc123listid"

# OpenRouter API key — https://openrouter.ai/keys
openrouter_api_key: "sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

Notes:

- The keys here (e.g. `og_username`) must match the names after `!secret` in
  [apps.yaml](appdaemon/apps/apps.yaml).
- Keep `secrets.yaml` out of version control (add it to `.gitignore`).
- You *can* hard-code values directly in `apps.yaml` instead of using
  `!secret`, but storing them in `secrets.yaml` is safer.

---

## 7. Restart and verify

1. Restart the **AppDaemon** add-on.
2. Open the AppDaemon **log** (add-on **Log** tab). On startup you should see:
   - `Scheduled daily organize at 04:00:00` (if `run_time` is set)
3. Trigger a run, and watch the log for lines like:
   - `Found N uncategorized items and M categories.`
   - `Updated 'Milk' -> Dairy`
   - `Capitalized 'milk' -> 'Milk'`

### Manual trigger via event

Fire the `ourgroceries.organize` event from **Developer Tools → Events**
(event type: `ourgroceries.organize`), or from an automation:

```yaml
action: fire_event
data:
  event_type: ourgroceries.organize
```

---

## 9. How it works

On each run the app:

1. Logs in to OurGroceries.
2. Splits items joined with a standalone `e` (Italian "and") into separate
   items, e.g. `Pollo e fagiolini` becomes `Pollo` and `fagiolini`.
3. Capitalizes the first letter of every item on the list.
4. Fetches the list's categories and any **uncategorized** items.
5. Asks the configured OpenRouter LLM to map each uncategorized item to one of
   the existing categories.
6. Applies the category assignments back to the list.

Items already assigned to a category are left in place (only their
capitalization may change). Categories are **not** created automatically — the
LLM only chooses from categories that already exist on your list.

---

## 10. Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| `ModuleNotFoundError: ourgroceries` | Add `ourgroceries` under `python_packages` (step 3) and restart. |
| `Organize failed: ... 401` or login error | Wrong `og_username` / `og_password`. |
| `OpenRouter error 401` | Invalid or missing `openrouter_api_key`. |
| `Skipping 'X': no matching category` | The LLM returned a category name that doesn't exist on your list. Add that category in OurGroceries. |
| Nothing happens on schedule | Check `run_time` format is `HH:MM:SS` and the add-on is running. |
| No items updated | There may be no uncategorized items — the log will say so. |

Enable more detail by watching the AppDaemon log while triggering a manual run.

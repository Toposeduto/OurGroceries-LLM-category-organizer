"""Constants for the OurGroceries Organizer integration."""

from __future__ import annotations

from datetime import time

DOMAIN = "ourgroceries_organizer"
NAME = "OurGroceries Organizer"
VERSION = "0.1.1"

# Config entry data (credentials only; everything else is overridable options).
CONF_USERNAME = "username"
CONF_PASSWORD = "password"

# Options.
CONF_LISTS = "lists"  # dict[list_id, list_name]
CONF_TODO_ENTITIES = "todo_entities"  # dict[list_id, entity_id]
CONF_TODO_ENTITY = "todo_entity"  # single field used by the mapping step
CONF_OPENROUTER_API_KEY = "openrouter_api_key"
CONF_OPENROUTER_MODEL = "openrouter_model"
CONF_RUN_AT = "run_at"
CONF_DEBOUNCE_SECONDS = "debounce_seconds"
CONF_RUN_ON_START = "run_on_start"
CONF_QUANTITY_MERGE = "quantity_merge"

# Service fields.
CONF_ENTRY_ID = "entry_id"
CONF_LIST_ID = "list_id"
CONF_DRY_RUN = "dry_run"

DEFAULT_OPENROUTER_MODEL = "mistralai/mistral-medium-3.1"
DEFAULT_RUN_AT = "04:00:00"
DEFAULT_RUN_TIME = time(hour=4, minute=0, second=0)
DEFAULT_DEBOUNCE_SECONDS = 180
DEFAULT_RUN_ON_START = False
DEFAULT_QUANTITY_MERGE = True

MIN_DEBOUNCE_SECONDS = 30
MAX_DEBOUNCE_SECONDS = 1800

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

PLATFORMS = ["button", "sensor"]

SERVICE_ORGANIZE = "organize"
EVENT_RUN_COMPLETED = f"{DOMAIN}_run_completed"

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.{{entry_id}}"

# Trigger behaviour.
STARTUP_GRACE_SECONDS = 10
CATCH_UP_AFTER_SECONDS = 24 * 60 * 60

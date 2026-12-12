"""Schema compatibility helpers.

Home Assistant used ``voluptuous`` for config-flow and service schemas for a
long time; newer releases use ``probatio``. The two APIs are compatible for the
subset used here, so pick whichever the running Home Assistant provides.
"""

from __future__ import annotations

try:  # Home Assistant with probatio-based schemas
    from homeassistant.data_entry_flow import Optional, Required
    from probatio import Schema
except ImportError:  # pragma: no cover - older Home Assistant
    from voluptuous import Optional, Required, Schema

__all__ = ["Optional", "Required", "Schema"]

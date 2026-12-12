"""Test configuration.

The integration's ``__init__.py`` imports Home Assistant, which is not installed
in the unit-test environment. Register the component directory as a package so
the pure ``pipeline`` modules (and their relative imports) can be imported
without executing the Home Assistant entry point.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

PACKAGE = "ourgroceries_organizer"
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / PACKAGE

if PACKAGE not in sys.modules:
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(ROOT)]
    package.__package__ = PACKAGE
    package.__file__ = str(ROOT / "__init__.py")
    sys.modules[PACKAGE] = package

"""The core's Home Assistant stubs, and both packages on the path.

Run apart from the core's tests (`pytest addons/<domain>/tests`): this file and theirs are both `conftest`.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ADDON = Path(__file__).resolve().parents[1]
REPO = ADDON.parents[1]

# By file path under another name: "conftest" is already this file.
_spec = importlib.util.spec_from_file_location("pitterpatter_test_stubs", REPO / "tests/conftest.py")
_stubs = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _stubs
_spec.loader.exec_module(_stubs)  # installs the stubs and puts the core's custom_components on the path
sys.path.insert(0, str(ADDON / "custom_components"))

make_hass = _stubs.make_hass

import pitterpatter  # noqa: E402 - on the path only now
from pitterpatter import tuning_page  # noqa: E402


@pytest.fixture(autouse=True)
def radar_settings(monkeypatch):
    """The settings the core declares while the add-on has an entry."""
    spec = dict(pitterpatter.TUNING_SPEC)
    tuning_page.add(spec, tuning_page.RADAR_TUNING, {})
    monkeypatch.setattr(pitterpatter, "TUNING_SPEC", spec)

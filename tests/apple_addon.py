"""PitterPatter: Apple Devices as it is in addons/, for the core's tests of a house that has it: reading the adverts is its own."""
import importlib.util
import sys
import types
from pathlib import Path

import pitterpatter
from pitterpatter.const import ADDON_PEOPLE_APPLE

ROOT = Path(__file__).resolve().parents[1] / "addons/pitterpatter_people_apple"
sys.path.append(str(ROOT / "custom_components"))
import pitterpatter_people_apple  # noqa: E402, F401

# By its path: another add-on's tests have a "house" too.
_spec = importlib.util.spec_from_file_location("pitterpatter_people_apple_house", ROOT / "tests/house.py")
house = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(house)


def says(monkeypatch, *, worn=lambda *_: None, in_use=lambda *_: None):
    """An add-on that gives these answers serves until the test ends."""
    source = types.SimpleNamespace(worn=worn, in_use=in_use, attributes=lambda *_: {})
    monkeypatch.setitem(pitterpatter._engine.hooks, "adverts", {ADDON_PEOPLE_APPLE: source})

"""Sextant: People as it is in addons/, for the core's tests of a house that has it: reading GPS and telling the events are its own."""
import importlib.util
import sys
from pathlib import Path

import sextant
from sextant import api
from sextant.const import ADDON_PEOPLE

ROOT = Path(__file__).resolve().parents[1] / "addons/sextant_people"
sys.path.append(str(ROOT / "custom_components"))
import sextant_people  # noqa: E402
from sextant_people import engine, link  # noqa: E402

# By its path: another add-on's tests have a "house" too.
_spec = importlib.util.spec_from_file_location("sextant_people_house", ROOT / "tests/house.py")
house = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(house)


def source():
    """Its people source as the person stage asks it."""
    return api._shown_people(ADDON_PEOPLE, sextant_people.SOURCE)


def declare(monkeypatch):
    """Its settings are there until the test ends: the steps of two of them are the core's, and off without."""
    for _group, _after, settings in engine.TUNING:
        for name, (spec, *_) in settings.items():
            monkeypatch.setitem(sextant.TUNING_SPEC, name, spec)


def time_zone(monkeypatch):
    """The nights' time zone, which the stubs of Home Assistant do not have: this machine's."""
    monkeypatch.setattr(engine.dt_util, "get_default_time_zone", lambda: None, raising=False)


def serve(hass, monkeypatch):
    """It serves this house, with its settings, until the test ends; nothing else of its setup is done."""
    engine.reset()
    declare(monkeypatch)
    time_zone(monkeypatch)
    for name in ("_gps_asked", "_gps_fixes", "_event_visits", "_event_places", "_place_pending", "_person_sleep"):
        monkeypatch.setattr(engine, name, {})
    monkeypatch.setattr(engine, "_settles", None)
    monkeypatch.setattr(link, "_hass", hass)
    hass.data.setdefault(sextant.DOMAIN, {}).setdefault("api", api.SextantApi(hass))
    monkeypatch.setitem(sextant._engine.hooks, "people", {ADDON_PEOPLE: source()})

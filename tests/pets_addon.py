"""Sextant: Pets as it is in addons/, for the core's tests of a house that has it: the rules of the pets are its own."""
import sys
from pathlib import Path

import sextant
from sextant import api
from sextant.const import ADDON_PETS

ROOT = Path(__file__).resolve().parents[1] / "addons/sextant_pets"
sys.path.append(str(ROOT / "custom_components"))
import sextant_pets  # noqa: E402, F401
from sextant_pets import engine, link  # noqa: E402

SETTINGS = {name: spec for _group, _after, settings in engine.TUNING for name, (spec, *_) in settings.items()}


def declare(monkeypatch):
    """Its settings are there until the test ends: the step of one of them is the core's, and off without."""
    for name, spec in SETTINGS.items():
        monkeypatch.setitem(sextant.TUNING_SPEC, name, spec)


def serve(hass, monkeypatch):
    """It serves this house, with its settings, until the test ends; nothing else of its setup is done."""
    declare(monkeypatch)
    monkeypatch.setattr(link, "_hass", hass)
    hass.data.setdefault(sextant.DOMAIN, {}).setdefault("api", api.SextantApi(hass))
    monkeypatch.setitem(sextant._engine.hooks, "pets", {ADDON_PETS: api._shown_pets(ADDON_PETS, engine.SOURCE)})

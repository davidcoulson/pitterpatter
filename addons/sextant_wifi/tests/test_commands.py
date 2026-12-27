"""The three commands, on the sections of the layout Sextant keeps."""
import asyncio

import pytest

from conftest import make_hass
from house import PERSON, PHONE, WATCH, Api
from sextant_wifi import commands, engine, link


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["sextant"] = {"api": api}
    link.bind(hass)
    return hass, api


def _set(hass, **msg):
    return asyncio.run(commands.person_set(hass, {"person": PERSON, "trackers": [], **msg}))


def test_picking_removing_and_clearing_trackers(house):
    hass, api = house
    assert _set(hass, trackers=[PHONE, WATCH, PHONE, "sensor.x"])["trackers"] == [PHONE, WATCH]
    assert api.layout["person_wifi"] == {PERSON: [PHONE, WATCH]}
    out = _set(hass, ignore=[WATCH])
    assert out == {"person": PERSON, "trackers": [PHONE], "ignored": [WATCH]}
    assert api.layout == {"person_wifi": {PERSON: [PHONE]}, "wifi_ignored": [WATCH]}
    assert _set(hass, trackers=[WATCH])["ignored"] == [] and "wifi_ignored" not in api.layout
    _set(hass)
    assert api.layout == {}


def test_only_a_person(house):
    hass, api = house
    with pytest.raises(ValueError):
        asyncio.run(commands.person_set(hass, {"person": "device_tracker.x", "trackers": []}))
    assert api.saved == []


def test_the_map_is_reported_and_cleared(house):
    hass, api = house
    api.layout = {"floor": [{"name": "Ground", "scale": 100}]}
    hass.config_entries = type("E", (), {"async_entries": lambda self, domain: []})()
    assert asyncio.run(commands.heat(hass, {"floor": "Ground", "field": False}))["cells"] == []
    engine._wifi_heat["cells"] = {"Ground|1|2": {}}
    assert asyncio.run(commands.heat_clear(hass, {})) == {"cleared": True}
    assert engine._wifi_heat["cells"] == {}

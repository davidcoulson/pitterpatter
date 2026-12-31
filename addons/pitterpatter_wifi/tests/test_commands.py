"""The three commands, on the sections of the layout PitterPatter keeps."""
import asyncio

import pytest

from conftest import make_hass
from house import PERSON, PHONE, WATCH, Api
from pitterpatter_wifi import commands, engine, heat, link


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["pitterpatter"] = {"api": api}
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


def test_the_map_is_shown_with_its_field_and_cleared_on_disk(house, monkeypatch):
    hass, api = house
    ap, kept = "aa:bb:cc:00:01:01", heat.new_store()
    api.layout = {"floor": [{"name": "F", "scale": 100.0, "zones": [], "receivers": [], "access_points": [{"mac": ap, "cords": {"x": 250, "y": 250}}]}]}
    for x in (50, 150, 350, 450):
        for _ in range(3):
            heat.add(kept, "F", x, 250, 100.0, ap, -45 - abs(x - 250) / 20, f"p{x}", 0, reference=True)
    monkeypatch.setattr(engine, "_wifi_heat", kept)
    monkeypatch.setattr(engine, "_wifi_now", {})
    monkeypatch.setattr(engine, "_wifi_field_cache", {"at": 0.0, "key": None, "model": None})
    hass.config_entries = type("E", (), {"async_entries": lambda self, domain: []})()
    shown = asyncio.run(commands.heat(hass, {"floor": "F", "field": True}))
    assert len(shown["cells"]) == 4 and shown["field"]["models"]["mixed"]["used"] == 4
    assert asyncio.run(commands.heat_clear(hass, {})) == {"cleared": True}
    assert engine._wifi_heat is kept and kept == heat.new_store() == asyncio.run(engine.load_wifi_heat(hass))


def test_a_removed_tracker_is_ignored_until_it_is_picked_again(house):
    """Issue 429: the cross on a matched tracker only un-picked it, and the match came straight back."""
    hass, api = house
    mac = "device_tracker.mac"
    _set(hass, trackers=[PHONE, WATCH])
    # A match PitterPatter made by itself is removed: the picks stand, the Mac is ignored.
    _set(hass, trackers=[PHONE, WATCH], ignore=[mac, "sensor.nope"])
    assert api.layout == {"person_wifi": {PERSON: [PHONE, WATCH]}, "wifi_ignored": [mac]}
    # Two quick removals, each sent with the list from before the other: both go.
    _set(hass, trackers=[WATCH], ignore=[PHONE])
    _set(hass, trackers=[PHONE], ignore=[WATCH])
    assert "person_wifi" not in api.layout and set(api.layout["wifi_ignored"]) == {mac, PHONE, WATCH}
    # Picking one from the list brings it back.
    _set(hass, trackers=[mac])
    assert set(api.layout["wifi_ignored"]) == {PHONE, WATCH}

"""The real add-on on the real core interface: Wi-Fi goes over and comes back, never twice."""
import asyncio
import types

import pytest

import sextant
import sextant_wifi
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from sextant import api, group_wifi, tuning_page
from sextant_wifi import engine
from test_setup import _Entry

CELLS = {"F|0|0": {}, "F|0|1": {}}
LAYOUT = {"floor": [{"name": "F", "scale": 50.0, "receivers": [], "zones": [
    {"entity_id": "Office", "cords": [{"x": 0, "y": 0}, {"x": 100, "y": 0}, {"x": 100, "y": 100}]}]}]}


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A running core, and what each side writes to the stored signal map."""
    monkeypatch.setattr(sextant_wifi, "MIN_SEXTANT", "2000.1.1")
    monkeypatch.setattr(api, "_failing", set())
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    monkeypatch.setattr(group_wifi, "_map_is_current", True)
    monkeypatch.setattr(group_wifi, "_wifi_store", {"aps": {"m": {}}, "matches": {}})
    monkeypatch.setattr(group_wifi, "_wifi_heat", {"cells": dict(CELLS)})
    monkeypatch.setattr(engine, "_wifi_store", {"aps": {}, "matches": {}})
    monkeypatch.setattr(engine, "_wifi_heat", {})
    hass, wrote = make_hass(tmp_path), []

    async def core_save(hass, data):
        wrote.append("core")

    async def addon_save(hass):
        wrote.append("addon")

    monkeypatch.setattr(group_wifi, "save_wifi_heat", core_save)
    monkeypatch.setattr(engine, "save_heat", addon_save)

    async def serve(configs):
        pass

    entries = {"sextant": [types.SimpleNamespace(entry_id="core", domain="sextant", state=ConfigEntryState.LOADED)]}
    hass.http = types.SimpleNamespace(async_register_static_paths=serve)
    hass.config_entries = types.SimpleNamespace(
        async_entries=lambda domain, include_ignore=True, include_disabled=True: list(entries.get(domain, ())))
    hass.bus.async_listen = lambda event, target: (lambda: None)
    hass.data["sextant"] = {"layout": LAYOUT, "api": api.SextantApi(hass)}
    sextant._sync_addons(hass)
    yield types.SimpleNamespace(hass=hass, entries=entries, wrote=wrote)
    sextant._engine.hooks = was[0]
    for table, before in ((sextant.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


def _owners(kind):
    return list(sextant._engine.hooks[kind])


def _save(hass):
    asyncio.run(sextant._presence(sextant._engine).save(hass))


def _set_up(house):
    house.entries["sextant_wifi"] = [types.SimpleNamespace(entry_id="wifi")]
    entry = _Entry()
    assert asyncio.run(sextant_wifi.async_setup_entry(house.hass, entry)) is True
    return entry


def _unload(house, entry):
    assert asyncio.run(sextant_wifi.async_unload_entry(house.hass, entry)) is True
    entry.unload()


def test_over_reload_and_back(house):
    hass = house.hass
    assert _owners("presence") == ["wifi"]
    entry = _set_up(house)
    for kind in ("presence", "floor_factors", "floor_moved", "floor_cells", "payload"):
        assert _owners(kind)[-1] == "sextant_wifi" and "wifi" not in _owners(kind), kind
    assert engine._wifi_store["aps"] == {"m": {}}   # what the core had learned
    assert set(sextant.addon_payload("positions")) >= {"wifi_aps"}
    assert set(sextant.addon_payload("layout")) >= {"wifi", "access_points"}
    house.wrote.clear()
    _save(hass)
    assert house.wrote == ["addon"]

    _unload(house, entry)   # a reload, or disabled: the entry stays, so nobody runs Wi-Fi
    assert _owners("presence") == [] and sextant.addon_payload("positions")["wifi_aps"] == {}
    house.wrote.clear()
    _save(hass)
    asyncio.run(group_wifi.save_heat(hass))   # the core's copy is stale: not written
    assert house.wrote == []
    entry = _set_up(house)
    assert _owners("presence") == ["sextant_wifi"]

    engine._wifi_store["aps"] = {"learned by the add-on": {}}
    _unload(house, entry)
    del house.entries["sextant_wifi"]
    sextant._sync_addons(hass)
    assert _owners("presence") == ["wifi"] and _owners("payload") == []
    assert group_wifi._wifi_store["aps"] == {"learned by the add-on": {}}


def test_the_add_on_stays_across_a_reload_of_the_core(house):
    hass = house.hass
    _set_up(house)
    hass.data["sextant"].pop("api")
    asyncio.run(sextant._reset_runtime_state(hass))
    hass.data.setdefault("sextant", {}).update(layout=LAYOUT, api=api.SextantApi(hass))
    sextant._sync_addons(hass)
    assert _owners("presence") == ["sextant_wifi"]


def test_a_set_up_that_fails_runs_wifi_nowhere_twice_and_removal_gives_it_back(house, monkeypatch):
    async def refuse(*args):
        raise OSError("disk")

    monkeypatch.setattr(sextant_wifi.resources, "async_load", refuse)
    with pytest.raises((OSError, ConfigEntryNotReady)):
        _set_up(house)
    assert _owners("presence") == [] and _owners("floor_factors") == []
    del house.entries["sextant_wifi"]
    sextant._sync_addons(house.hass)
    assert _owners("presence") == ["wifi"]
    assert group_wifi._wifi_store["aps"] == {"m": {}}


def test_a_save_that_fails_does_not_stop_the_removal_and_a_cancellation_does(house, monkeypatch):
    entry = _set_up(house)

    async def fail(hass):
        raise OSError("disk")

    monkeypatch.setattr(engine, "save_heat", fail)
    assert asyncio.run(sextant_wifi.async_unload_entry(house.hass, entry)) is True

    async def cancel(hass):
        raise asyncio.CancelledError

    monkeypatch.setattr(engine, "save_heat", cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sextant_wifi.async_unload_entry(house.hass, entry))
    entry.unload()


def test_the_heat_map_s_rooms_are_the_drawn_ones(house):
    _set_up(house)
    assert sextant_wifi.link.room_at("F", 90, 50) == "Office"
    assert sextant_wifi.link.room_at("F", 102, 50) is None   # api.room_at would snap this onto the wall
    ring = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 0.0)]
    for x, y in [(x, y) for x in (-5, 0, 50, 100, 105) for y in (0, 50, 100)]:   # walls and corners too
        assert sextant_wifi.link._inside(x, y, ring) == sextant._point_in_ring(x, y, ring[:-1]), (x, y)


@pytest.mark.parametrize("corners", [
    [(0, 0), (90, 90), (90, 0), (0, 90)],                                          # drawn across itself
    [(0, 0), (90, 0), (90, 90), (0, 90), (0, 0), (30, 30), (60, 30), (30, 60), (30, 30)],   # with a hole
    [(0, 0), (30, 30), (90, 90)],                                                  # a straight line
])
def test_an_odd_drawing_is_the_same_room_as_the_core_s(house, monkeypatch, corners):
    zone = {"entity_id": "Odd", "poly": True, "cords": [{"x": x, "y": y} for x, y in corners]}
    monkeypatch.setitem(house.hass.data["sextant"], "layout", {"floor": [{"name": "F", "scale": 50.0, "zones": [zone]}]})
    _set_up(house)
    for x in range(5, 100, 10):
        for y in range(2, 100, 10):
            assert (sextant_wifi.link.room_at("F", x, y) == "Odd") == sextant._point_in_ring(x, y, corners), (x, y)

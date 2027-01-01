"""The engine: the floor hint, what it learns of a cycle, and what it gives the pages."""
import types

import pytest

from conftest import make_hass
from house import AP_DOWN, AP_UP, PERSON, PHONE, WATCH, Api, tracker
from pitterpatter import hooks
from pitterpatter_wifi import engine, link

LAYOUT = {"floor": [{"name": "Ground"}, {"name": "Upstairs"}],
          "thing_owners": {"e_phone": PERSON, "e_watch": PERSON, "e_keys": PERSON},
          "thing_classes": {"e_phone": "phone", "e_watch": "watch", "e_keys": "keys"},
          "person_wifi": {PERSON: [WATCH, PHONE]}}
BY_PERSON = {PERSON: ["e_phone", "e_watch", "e_keys"]}


@pytest.fixture
def house(tmp_path, monkeypatch):
    hass, api = make_hass(tmp_path), Api()
    api.trackers = [tracker(PHONE, AP_UP, "Sam iPhone"), tracker(WATCH, AP_DOWN, "Sam Watch")]
    hass.data["pitterpatter"] = {"api": api}
    link.bind(hass)
    engine._wifi_store.clear()
    engine._wifi_store.update(engine.wifi_mod.new_store())
    for _ in range(60):
        engine.wifi_mod.footprint_update(engine._wifi_store, AP_UP, "Upstairs", "office")
        engine.wifi_mod.footprint_update(engine._wifi_store, AP_DOWN, "Ground", "garage")
    return hass, api


def _view(hass):
    view = engine.begin(hass, LAYOUT, BY_PERSON)
    view["by_person"][PERSON] = engine._wifi_for(PERSON, view)
    return view


def test_the_floor_hint_is_the_phone_s_not_the_watch_s(house):
    hass, api = house
    _view(hass)
    factors = engine._wifi_floor_factors("e_watch", LAYOUT, ["Ground", "Upstairs"])
    assert factors["Upstairs"] > factors["Ground"]
    assert engine._wifi_floor_factors("e_keys", LAYOUT, ["Ground"]) == {}
    api.values["wifi_floor_weight"] = 0.0
    assert engine._wifi_floor_factors("e_phone", LAYOUT, ["Ground"]) == {}


def test_it_learns_from_a_fix_of_this_cycle_only(house):
    hass, _api = house
    view = _view(hass)

    def cycles(ap):
        return sum(engine._wifi_store["aps"][ap]["floors"].values())

    before = cycles(AP_UP)
    engine.learn(PERSON, view, "quiet", {"floor": "Upstairs", "zone": "office"}, 1000.0)
    assert cycles(AP_UP) == before
    engine.learn(PERSON, view, "here", {"floor": "Upstairs", "zone": "office"}, 1010.0)
    assert cycles(AP_UP) > before
    assert engine._wifi_store["matches"][PHONE][PERSON]["cycles"] > 0


def test_a_moved_floor_drops_its_cells_only(house):
    engine._wifi_heat["cells"] = {"Ground|1|2": {}, "Ground|3|4": {}, "Upstairs|1|2": {}, "Ground|Annex|1|2": {}}
    assert engine.floor_cells("Ground") == 2
    engine._wifi_floor_moved("Ground")
    assert list(engine._wifi_heat["cells"]) == ["Upstairs|1|2", "Ground|Annex|1|2"]
    engine._wifi_heat["cells"] = {}


def test_a_renamed_floor_keeps_its_cells_and_what_the_access_points_mean(house, monkeypatch):
    monkeypatch.setattr(engine, "_wifi_heat", {"cells": {"Ground|1|2": {"n": 1}, "Ground|Annex|1|2": {}}})
    monkeypatch.setattr(engine, "_wifi_store", {"aps": {"ap": {"floors": {"Ground": 3, "Upstairs": 1}}}})
    engine._wifi_floor_renamed("Ground", "Main")
    assert engine._wifi_heat["cells"] == {"Main|1|2": {"n": 1}, "Ground|Annex|1|2": {}}
    assert engine._wifi_store["aps"]["ap"]["floors"] == {"Main": 3, "Upstairs": 1}


def test_a_floor_moved_before_there_is_a_map_is_nothing_to_do(house, monkeypatch):
    monkeypatch.setattr(engine, "_wifi_heat", {})
    engine._wifi_floor_moved("Ground")
    assert engine._wifi_heat == {}


def test_the_page_s_extras_carry_the_trackers(house):
    hass, _api = house
    hass.config_entries = type("E", (), {"async_entries": lambda self, domain: []})()
    _view(hass)
    out = engine.layout_extras(hass)
    assert set(out["wifi"]["candidates"]) == {PHONE, WATCH} and out["access_points"] is None
    assert engine.positions_extras() == {"wifi_aps": {PHONE: AP_UP, WATCH: AP_DOWN}}


def test_the_page_is_shown_what_wifi_knows_and_no_mac_of_a_client(house, monkeypatch):
    hass, _api = house
    placed = {"name": "Hall AP", "floor": "F", "room": "Hall"}
    assigned = {PERSON: [{"entity": PHONE, "how": "name"}]}
    monkeypatch.setattr(engine, "_wifi_now", {
        "candidates": {PHONE: {"name": "iPhone", "home": True, "ap": AP_UP, "mac": "aa:bb:cc:00:04:91"}}, "aps": {AP_UP: {**placed, "area_id": "hall"}},
        "assigned": assigned, "by_person": {}})
    monkeypatch.setitem(engine._wifi_store, "aps", {AP_UP: {"floors": {"F": 3.0}, "rooms": {}}})
    raw = {"type": "uap", "mac": AP_UP, "name": "Hall AP", "num_sta": 2, "state": 1}
    hub = types.SimpleNamespace(api=types.SimpleNamespace(devices={"a": types.SimpleNamespace(raw=raw)}))
    hass.config_entries = type("E", (), {"async_entries": lambda self, domain: [types.SimpleNamespace(runtime_data=hub)]})()
    out = engine.layout_extras(hass)
    assert out["wifi"] == {"candidates": {PHONE: {"name": "iPhone", "home": True, "ap": AP_UP, "ssid": None}}, "aps": {AP_UP: placed},
                           "assigned": assigned, "footprints": {AP_UP: {"floors": {"F": 3.0}, "cycles": 3}}}
    assert [(a["mac"], a["clients"]) for a in out["access_points"]] == [(AP_UP, 2)]


def test_pitterpatter_sends_every_page_field_as_it_is_given(house):
    """It drops one of another type than it expects, or that is not plain JSON: a numpy number, a key that is no string."""
    hass, _api = house
    ap = types.SimpleNamespace(raw={"type": "uap", "mac": AP_UP, "name": "Office AP"})
    unifi = types.SimpleNamespace(runtime_data=types.SimpleNamespace(api=types.SimpleNamespace(devices={AP_UP: ap})))
    hass.config_entries = type("E", (), {"async_entries": lambda self, domain: [unifi]})()
    view = _view(hass)
    engine.learn(PERSON, view, "here", {"floor": "Upstairs", "zone": "office"}, 1000.0)

    def plain(value):
        assert type(value) in (dict, list, str, int, float, bool, type(None)), type(value)
        for key, item in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
            assert isinstance(value, list) or type(key) is str, key
            plain(item)

    made = hooks.new()
    hooks.add(made, "payload", "pitterpatter_wifi", lambda what: engine.payload(hass, what))
    for what in ("positions", "layout"):
        given = engine.payload(hass, what)
        plain(given)
        assert given and all(given.values()), given   # something in each, so there was something to check
        assert hooks.payload(made, what) == given

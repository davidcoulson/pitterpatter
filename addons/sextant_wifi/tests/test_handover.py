"""The real add-on on the real core interface: Wi-Fi goes over and comes back, never twice."""
import asyncio
import importlib.util
import json
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sextant
import sextant_wifi
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from sextant import api, group_people, group_wifi, heat as heat_mod, runtime, sensor as sensor_mod, tuning_page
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


PERSON, ROUTER, APP = "person.robin", "device_tracker.robins_iphone_wifi", "device_tracker.robins_iphone"
LEFT, ARRIVED = ["sextant_person_left", "sextant_everyone_left"], ["sextant_person_arrived", "sextant_first_arrived"]


@pytest.fixture
def cycle(house, monkeypatch):
    """One person only Wi-Fi hears, home for a while: cycle(seconds_later) runs the person cycle and returns
    (their tracker reads home, the visit's start, the events)."""
    hass, clock, on_wifi, fixes = house.hass, [1_800_000_000.0], [True], []
    monkeypatch.setattr(time, "time", lambda: clock[0])
    states = {}
    hass.states = types.SimpleNamespace(get=states.get, async_all=lambda domain=None: [])
    hass.config.latitude, hass.config.longitude = 51.50, -0.10
    hass.data["sextant"]["layout"] = {**LAYOUT, "thing_owners": {"phone": PERSON}, "thing_classes": {"phone": "phone"},
                                      "person_trackers": {PERSON: [APP]}, "tuning": {"person_log_hours": 0.0}}
    hass.data["sextant_trackers"] = {"robin": types.SimpleNamespace(set_fix=fixes.append)}

    def view(*args):
        return {"assigned": {PERSON: [{"entity": ROUTER}]}, "aps": {},
                "candidates": {ROUTER: {"home": on_wifi[0], "ap": "ap1", "mac": "aa"}}}

    for module in (group_wifi, engine):
        monkeypatch.setattr(module, "_wifi_cycle", view)
        monkeypatch.setattr(module, "_unifi_clients", lambda *args: {})
    visits = {PERSON: {"arrived": clock[0] - 9000, "departed": None, "via": "wifi"}}
    for name, value in {"_person_visits": visits, "_event_visits": dict(visits), "_settle_visits": {}, "_events_from": 0.0, "_settles": 0.0, "_wifi_since": {},
                        "_wifi_held": {}, "_wifi_lost": {}, "_wifi_settle": {}, "_person_sleep": {}, "_person_places": {}, "_person_last": {},
                        "_event_places": {}, "_place_pending": {}, "_last_seen": {}, "_gps_fixes": {},
                        "update_sextant_sensor_state": lambda *args: None, "_ask_phones_for_location": lambda *args: False}.items():
        monkeypatch.setattr(group_people if hasattr(group_people, name) else sextant, name, value, raising=False)
    monkeypatch.setattr(sensor_mod, "prune_person_sensors", lambda *args: None)
    monkeypatch.setattr(sensor_mod, "ensure_person_sensors", lambda *args: None)

    def run(later=10):
        clock[0] += later
        hass.events.clear()
        sextant._update_person_sensors(sextant._engine, hass)
        return sextant._person_visits[PERSON]["arrived"], [name for name, _ in hass.events]

    run.on_wifi, run.fixes, run.states, run.clock = on_wifi, fixes, states, clock
    return run


def test_nobody_leaves_while_the_add_on_is_installed_reloaded_or_disabled(house, cycle):
    since = cycle()[0]
    assert since and cycle() == (since, [])
    house.entries["sextant_wifi"] = [types.SimpleNamespace(entry_id="wifi")]   # installed, not set up yet
    sextant._sync_addons(house.hass)
    assert _owners("presence") == [] and cycle(30) == (since, [])
    entry = _set_up(house)
    assert cycle() == (since, [])
    _unload(house, entry)   # a reload
    assert cycle(30) == (since, [])
    entry = _set_up(house)
    assert cycle() == (since, [])
    _unload(house, entry)   # disabled
    assert cycle(30) == (since, [])
    assert cycle(40) == (None, [])   # the word is dropped: the tracker says so, the events do not
    assert cycle(400) == (None, []) and cycle() == (None, [])
    entry = _set_up(house)
    arrived, events = cycle(400)
    assert arrived and events == [] and cycle(400) == (arrived, [])
    _unload(house, entry)   # and a departure during the grace is still told
    cycle()
    cycle.on_wifi[0] = False
    _set_up(house)
    assert cycle() == (None, LEFT)


def test_a_departure_while_nobody_served_wifi_is_told_when_it_is_back(house, cycle):
    entry = _set_up(house)
    cycle()
    _unload(house, entry)
    assert cycle(30)[1] == [] and cycle(1800) == (None, [])
    cycle.on_wifi[0] = False
    _set_up(house)
    assert cycle(400) == (None, LEFT)
    cycle.on_wifi[0] = True
    cycle()
    assert cycle(400)[1] == ARRIVED


@pytest.mark.parametrize("removed", [False, True])
def test_a_floor_moved_while_the_add_on_is_not_loaded_loses_its_cells(house, monkeypatch, removed):
    async def load(hass):
        module._wifi_heat = {"cells": {"F|0|0": {}, "G|0|0": {}}}
        if removed:
            group_wifi._map_is_current = True

    def now(coroutine):   # the add-on's floor_moved saves in a task of its own
        with pytest.raises(StopIteration):
            coroutine.send(None)

    house.hass.async_create_task = now

    module = group_wifi if removed else engine
    monkeypatch.setattr(module, "load_heat", load)
    entry = _set_up(house)
    _unload(house, entry)
    sextant._frame_moved(house.hass, sextant._engine, "F")
    saved = runtime.restore(runtime.snapshot(100.0, wifi=sextant._wifi_state(house.hass, sextant._engine)), 101.0)["wifi"]
    assert saved["moved"] == ["F"]   # over a restart too
    house.hass.data[sextant._WIFI_SECTION] = saved
    house.wrote.clear()
    if removed:
        del house.entries["sextant_wifi"]
        sextant._sync_addons(house.hass)
        asyncio.run(sextant._wifi_reclaim(house.hass))
    else:
        _set_up(house)
    assert list(module._wifi_heat["cells"]) == ["G|0|0"] and house.wrote == ["core" if removed else "addon"]
    assert "moved" not in sextant._wifi_state(house.hass, sextant._engine)
    module._wifi_store["clients"] = {"device_tracker.a": {}}   # from here its own store is what is carried
    assert "moved" not in sextant._wifi_state(house.hass, sextant._engine), "or it would drop them once more"


def _gps(cycle, state="not_home", lat=51.54, accuracy=15):
    when = datetime.fromtimestamp(cycle.clock[0], timezone.utc)
    at = {} if lat is None else {"latitude": lat, "longitude": -0.10, "gps_accuracy": accuracy}
    return types.SimpleNamespace(state=state, attributes=at, last_updated=when, last_reported=when, last_changed=when)


@pytest.mark.parametrize("installed", [False, True])
@pytest.mark.parametrize("ssid", [12345, ["home"]])
def test_a_network_that_is_no_text_stops_nobody_s_wi_fi(house, cycle, monkeypatch, installed, ssid):
    seen = {"assigned": {PERSON: [{"entity": ROUTER}]}, "aps": {}, "candidates": {
        ROUTER: {"home": True, "ap": "ap1", "mac": "aa"}, "device_tracker.odd": {"home": True, "ap": "ap1", "mac": "bb", "ssid": ssid}}}
    monkeypatch.setattr(engine if installed else group_wifi, "_wifi_cycle", lambda *args: seen)
    if installed:
        _set_up(house)
    cycle()
    assert not api._failing and not sextant._wifi_lost


def test_only_a_gps_fix_made_since_the_last_word_says_they_left(house, cycle):
    entry = _set_up(house)
    cycle.states[APP] = _gps(cycle)   # a stray fix from before, and Wi-Fi has them home
    since = cycle()[0]
    _unload(house, entry)
    assert cycle(30) == (since, []) and cycle(60) == (None, []) and cycle(400) == (None, [])
    cycle.states[APP] = _gps(cycle)   # now one made while nobody served Wi-Fi
    assert cycle() == (None, LEFT)


def test_a_restart_in_the_gap_keeps_the_visit_the_events_know(house, cycle, monkeypatch):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    saved = {}
    monkeypatch.setattr(sextant.runtime_mod, "snapshot", lambda now, **kwargs: saved.update(kwargs) or {})
    asyncio.run(sextant._save_runtime(house.hass))
    assert saved["visits"][PERSON]["arrived"] == since


def _core_setup_stubs():
    """The core's own set-up test house, by path: the add-on's test_setup has the name already."""
    spec = importlib.util.spec_from_file_location("sextant_core_test_setup", Path(__file__).parents[3] / "tests/test_setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("order", ["reload", "start"])
def test_the_first_cycle_hears_wifi_at_a_start_and_after_a_code_reload(tmp_path, house, cycle, monkeypatch, order):
    core, entry, ready, heard = _core_setup_stubs(), None, [], []
    _set_up(house)   # the real hooks, registered: they outlive the core's object
    house.entries["sextant_wifi"][0].state = ConfigEntryState.LOADED
    since = cycle()[0]
    hass, entry = house.hass, core._Entry()
    full = core._full_hass(tmp_path, entry)
    for name, value in vars(full).items():
        if name not in ("data", "states"):
            setattr(hass, name, value)
    hass.config.latitude, hass.config.longitude = 51.50, -0.10
    hass.is_running = order == "reload"
    hass.bus.async_listen_once = lambda event, then: ready.append(then) if event == "homeassistant_started" else None
    hass.data["sextant"] = {"layout": hass.data["sextant"]["layout"]}   # no object: a new process, or unloaded code
    entries = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain=None, *args, **kwargs: (
        house.entries["sextant_wifi"] if domain == "sextant_wifi" else entries(domain, *args, **kwargs))
    view = engine._wifi_cycle
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *args: (sextant_wifi.link.device_trackers(), view(*args))[1])   # as the real one asks

    async def nothing(*args, **kwargs):
        pass

    async def loop(_hass):
        sextant._update_person_sensors(sextant._engine, hass)
        heard.append(bool((engine._wifi_now.get("by_person") or {}).get(PERSON)))

    def create_task(coroutine):   # begun at once, as Home Assistant does
        with pytest.raises(StopIteration):
            coroutine.send(None)
        return types.SimpleNamespace(cancel=lambda: None)

    async def scenario():
        if order == "start":   # Home Assistant sets the component up, then its entry; reload_code only the entry
            assert await sextant.async_setup(hass, {}) is True
        assert await sextant.async_setup_entry(hass, entry) is True
        for started in ready:
            await started(None)

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(sextant, "_start_layout", nothing)
    monkeypatch.setattr(sextant, "update_tracked_entities", loop)
    monkeypatch.setattr(sextant.group_radar, "_radar_loop", nothing)
    hass.async_create_task = create_task
    asyncio.run(scenario())
    assert heard == [True]
    assert sextant._person_visits[PERSON]["arrived"] == since and not sextant._wifi_lost
    asyncio.run(sextant.async_unload_entry(hass, entry))


def test_events_hold_nobody_at_home_for_ever_when_the_add_on_is_gone_for_good(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)   # disabled, and left so
    assert cycle(30) == (since, []) and cycle(60) == (None, [])
    assert sextant._told_visits(group_people.SOURCE)[PERSON]["arrived"] == since
    assert cycle(sextant.WIFI_LOST_S) == (None, [])   # silently: nothing says they moved
    assert sextant._told_visits(group_people.SOURCE)[PERSON]["arrived"] is None
    assert cycle() == (None, []) and PERSON in group_people._event_visits


def test_removing_the_add_on_gives_the_word_back_to_the_core(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    del house.entries["sextant_wifi"]
    sextant._sync_addons(house.hass)
    assert cycle() == (cycle.clock[0], []) and not sextant._wifi_lost


def _gone_past_the_hour(house, cycle):
    entry = _set_up(house)
    cycle()
    _unload(house, entry)
    cycle(30), cycle(60)
    assert cycle(sextant.WIFI_LOST_S) == (None, [])


def _wifi_back(house, how):
    if how == "enable":
        _set_up(house)
    else:
        del house.entries["sextant_wifi"]
        sextant._sync_addons(house.hass)


@pytest.mark.parametrize("how", ["enable", "remove"])
def test_wifi_coming_back_after_the_hour_tells_nothing(house, cycle, how):
    _gone_past_the_hour(house, cycle)
    _wifi_back(house, how)
    arrived, events = cycle()
    assert arrived and events == [] and cycle(400) == (arrived, [])


@pytest.mark.parametrize("by", ["ble", "gps"])
def test_a_return_on_ble_or_gps_after_the_hour_is_told(house, cycle, by):
    _gone_past_the_hour(house, cycle)
    cycle()
    if by == "ble":
        sextant._last_seen["phone"] = {"updated": cycle.clock[0]}
    else:
        cycle.states[APP] = _gps(cycle, state="home", lat=51.50)
    assert cycle()[1] == ARRIVED


def _restart(house, monkeypatch):
    """Save, lose everything Home Assistant holds in memory, restore."""
    asyncio.run(sextant._save_runtime(house.hass))
    for name, value in {"_person_visits": {}, "_settle_visits": None, "_wifi_lost": {}, "_wifi_held": {}, "_wifi_settle": {},
                        "_wifi_since": {}, "_events_from": 0.0}.items():
        monkeypatch.setattr(sextant, name, value)
    asyncio.run(sextant._restore_runtime(house.hass))


def test_wifi_back_after_a_restart_past_the_hour_tells_nothing(house, cycle, monkeypatch):
    _gone_past_the_hour(house, cycle)
    cycle()
    _restart(house, monkeypatch)
    cycle(30)
    _wifi_back(house, "enable")
    arrived, events = cycle(400)
    assert arrived and events == [] and cycle(400) == (arrived, [])


@pytest.mark.parametrize("in_the_grace", [False, True])
def test_a_restart_into_a_failing_add_on_tells_nobody_left(house, cycle, monkeypatch, in_the_grace):
    entry = _set_up(house)
    cycle()
    if in_the_grace:
        _unload(house, entry)
        cycle(30)
    _restart(house, monkeypatch)
    if not in_the_grace:
        _unload(house, entry)   # the add-on does not come up
    assert cycle(30)[1] == [] and cycle(400) == (None, []) and cycle(400) == (None, [])


@pytest.mark.parametrize("down, late", [(30, False), (7200, False), (7200, True)])
def test_leaving_while_home_assistant_was_down_is_told_once(house, cycle, monkeypatch, down, late):
    entry = _set_up(house)
    cycle()
    _restart(house, monkeypatch)
    cycle.clock[0] += down
    cycle.on_wifi[0] = False
    if late:   # the core's first cycle runs before the add-on is set up
        _unload(house, entry)
        assert cycle()[1] == []
        _set_up(house)
    assert cycle()[1] == []   # settling
    assert cycle(400) == (None, LEFT) and cycle(400) == (None, [])


def test_without_the_add_on_the_visits_are_saved_as_they_are(house, cycle, monkeypatch):
    cycle()
    saved = {}
    monkeypatch.setattr(sextant.runtime_mod, "snapshot", lambda now, **kwargs: saved.update(kwargs) or {})
    asyncio.run(sextant._save_runtime(house.hass))
    assert sextant._person_visits[PERSON]["via"] == "wifi" and saved["visits"] == sextant._person_visits


@pytest.mark.parametrize("fix", [{"lat": 51.501, "accuracy": 60}, {"lat": None}], ids=["near", "no coordinates"])
def test_a_weak_gps_fix_does_not_say_they_left(house, cycle, fix):
    entry = _set_up(house)
    cycle.states[APP] = _gps(cycle, **fix)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30)
    assert cycle(60) == (None, []) and cycle(400) == (None, [])
    cycle.states[APP] = _gps(cycle, **fix)   # the same fix, reported again
    assert cycle() == (None, []) and cycle(400) == (None, [])
    assert sextant._told_visits(group_people.SOURCE)[PERSON]["arrived"] == since


def test_a_word_dropped_just_before_ble_fades_holds_that_departure_for_the_settle(house, cycle):
    """Home on BLE when the word was dropped, BLE fading before Wi-Fi is back: not told as left."""
    entry = _set_up(house)
    sextant._last_seen["phone"] = {"updated": cycle.clock[0]}
    since = cycle()[0]
    _unload(house, entry)
    sextant._last_seen["phone"] = {"updated": cycle.clock[0] + 90}
    assert cycle(90) == (since, [])   # dropped
    assert sextant._events_from == 0.0   # nobody else waits
    del sextant._last_seen["phone"]
    assert cycle() == (None, [])
    _set_up(house)
    arrived, events = cycle()
    assert arrived and events == []


def test_a_departure_on_ble_during_that_settle_is_told_when_it_ends(house, cycle):
    entry = _set_up(house)
    sextant._last_seen["phone"] = {"updated": cycle.clock[0]}
    cycle()
    _unload(house, entry)
    sextant._last_seen["phone"] = {"updated": cycle.clock[0] + 90}
    cycle(90)
    del sextant._last_seen["phone"]
    assert cycle() == (None, [])
    assert cycle(sextant.EVENTS_SETTLE_S) == (None, LEFT)


def _answers(monkeypatch, call, answer):
    """One of the add-on's calls answers ``answer()`` while the returned flag is set. Patch before the set-up."""
    broken, real = [False], getattr(sextant_wifi.PresenceSource, call)
    monkeypatch.setattr(sextant_wifi.PresenceSource, call, staticmethod(lambda *args: answer() if broken[0] else real(*args)))
    return broken


def _raise():
    raise RuntimeError("no answer")


@pytest.mark.parametrize("call, answer", [("word", _raise), ("word", lambda: "home"), ("begin", _raise),
                                          ("begin", lambda: {"by_person": None}), ("begin", lambda: {"assigned": ["x"]}),
                                          ("begin", lambda: {"candidates": {"a": "x"}}), ("clients", lambda: ["x"]),
                                          ("clients", lambda: {"aa": "x"}), ("state", lambda: "x")],
                         ids=["word raises", "word is text", "begin raises", "by_person", "assigned", "candidates",
                              "clients list", "clients row", "state"])
def test_a_wifi_read_that_fails_or_is_malformed_is_not_a_departure(house, cycle, monkeypatch, call, answer):
    broken = _answers(monkeypatch, call, answer)
    _set_up(house)
    since = cycle()[0]
    broken[0] = True
    for later in (30, 60, 400, 400):
        assert cycle(later)[1] == []
    asyncio.run(sextant._save_runtime(house.hass))
    broken[0] = False
    arrived, events = cycle()
    assert since and arrived and events == [] and cycle(400) == (arrived, [])


def test_a_state_that_is_no_mapping_stops_no_set_up_and_no_save(house, cycle, monkeypatch):
    _answers(monkeypatch, "state", lambda: "x")[0] = True
    entry = _set_up(house)
    assert cycle()[0] and _owners("payload") == ["sextant_wifi"]
    asyncio.run(sextant._save_runtime(house.hass))
    _unload(house, entry)


def test_the_add_on_s_own_failed_read_is_not_a_departure(house, cycle, monkeypatch):
    real, broken = engine._wifi_cycle, [False]
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *args: _raise() if broken[0] else real(*args))
    _set_up(house)
    cycle()
    broken[0] = True
    for later in (30, 60, 400):
        assert cycle(later)[1] == []
    broken[0] = False
    assert cycle()[1] == []


def test_a_router_report_not_yet_confirmed_is_still_to_be_confirmed_after_wifi_was_away(house, cycle):
    entry = _set_up(house)
    cycle.on_wifi[0] = False
    assert cycle() == (None, LEFT)
    cycle.on_wifi[0] = True
    assert cycle() == (None, [])   # a router that has just seen them, or says it has
    _unload(house, entry)
    assert cycle(90) == (None, [])
    _set_up(house)
    assert cycle() == (None, [])
    assert cycle(600)[1] == ARRIVED


def _really_saved(monkeypatch):
    """The stored map read and written as it is, not mocked."""
    for module, names in (group_wifi, ("save_wifi_heat",)), (engine, ("save_heat",)):
        for name in names:
            monkeypatch.setattr(module, name, _REAL[module, name])


_REAL = {(group_wifi, "save_wifi_heat"): group_wifi.save_wifi_heat, (engine, "save_heat"): engine.save_heat}
SAMPLE = {"cells": {"F|0|0": {"t": 1.0, "aps": {"aa": [2.0, -100.0, 0.0, 0.0]}}}, "bias": {}, "last": {}}


@pytest.mark.parametrize("set_up", [True, False], ids=["set up", "removed before it came"])
def test_samples_not_saved_yet_go_over_to_the_add_on_and_back(house, monkeypatch, set_up):
    hass = house.hass
    _really_saved(monkeypatch)
    monkeypatch.setattr(group_wifi, "_wifi_heat", heat_mod.clean(SAMPLE))   # in memory only
    house.entries["sextant_wifi"] = [types.SimpleNamespace(entry_id="wifi")]
    sextant._sync_addons(hass)
    if set_up:
        entry = _set_up(house)
        assert engine._wifi_heat == SAMPLE
        engine._wifi_heat["cells"]["F|1|1"] = dict(SAMPLE["cells"]["F|0|0"])   # learned there, not saved yet
        kept = json.loads(json.dumps(engine._wifi_heat))
        _unload(house, entry)
    else:
        kept = SAMPLE
    del house.entries["sextant_wifi"]
    group_wifi._wifi_heat = heat_mod.new_store()   # the core reloads
    sextant._sync_addons(hass)
    asyncio.run(sextant._wifi_reclaim(hass))
    assert group_wifi._wifi_heat == kept
    assert asyncio.run(group_wifi.load_wifi_heat(hass)) == kept


@pytest.mark.parametrize("call", ["begin", "word"])
def test_an_answer_that_cannot_be_looked_up_stops_nobody_else(house, cycle, monkeypatch, call):
    other, its = "person.sam", "device_tracker.sams_iphone_wifi"
    real, broken = getattr(sextant_wifi.PresenceSource, call), [False]

    def answer(*args):
        found = real(*args)
        if broken[0] and call == "begin":
            found["candidates"][ROUTER]["mac"] = ["aa"]
        elif broken[0] and args[0] == PERSON:
            return {**found, "entity": [ROUTER]}
        return found

    monkeypatch.setattr(sextant_wifi.PresenceSource, call, staticmethod(answer))

    def view(*args):
        return {"assigned": {PERSON: [{"entity": ROUTER}], other: [{"entity": its}]}, "aps": {},
                "candidates": {e: {"home": cycle.on_wifi[0] or e == ROUTER, "ap": "ap1", "mac": "aa"} for e in (ROUTER, its)}}

    for module in (group_wifi, engine):
        monkeypatch.setattr(module, "_wifi_cycle", view)
    layout = house.hass.data["sextant"]["layout"]
    layout["thing_owners"]["other phone"], layout["thing_classes"]["other phone"] = other, "phone"
    layout["person_trackers"][other] = [APP + "_2"]
    for visits in (sextant._person_visits, group_people._event_visits):
        visits[other] = dict(visits[PERSON])
    _set_up(house)
    cycle()
    broken[0] = True
    cycle.on_wifi[0] = False   # Sam leaves while Robin's answer is bad
    assert cycle()[1] == ["sextant_person_left"]


def _people_go(house):
    """The people source stops serving, as an add-on's does while it is reloaded."""
    house.entries["sextant_people"] = [types.SimpleNamespace(entry_id="people")]
    sextant._sync_addons(house.hass)
    assert not sextant._engine.hooks["people"]


def _saved_visit(house, monkeypatch):
    saved = {}
    monkeypatch.setattr(sextant.runtime_mod, "snapshot", lambda now, **kwargs: saved.update(kwargs) or {})
    asyncio.run(sextant._save_runtime(house.hass))
    return saved["visits"].get(PERSON)


@pytest.mark.parametrize("first", ["people", "wifi"])
def test_people_and_wifi_both_away_and_back_tell_no_arrival(house, cycle, monkeypatch, first):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    assert cycle(30) == (since, []) and cycle(60) == (None, [])   # Wi-Fi's word is dropped; the events count them home
    _people_go(house)
    for _ in range(2):
        assert cycle() == (None, []) and _saved_visit(house, monkeypatch)["arrived"] == since
    del house.entries["sextant_people"]
    monkeypatch.setattr(group_people, "_event_visits", {})   # one that knows nothing yet
    monkeypatch.setattr(group_people, "_settles", None)
    if first == "people":
        sextant._sync_addons(house.hass)
        assert cycle() == (None, []) and _saved_visit(house, monkeypatch)["arrived"] == since
    _set_up(house)
    arrived, events = cycle()
    assert arrived and events == [] and cycle(400) == (arrived, [])


def test_someone_gone_past_the_hour_is_forgotten_with_nobody_serving_people_too(house, cycle, monkeypatch):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    _people_go(house)
    assert cycle()[1] == [] and _saved_visit(house, monkeypatch)["arrived"] == since
    cycle(sextant.WIFI_LOST_S)
    assert _saved_visit(house, monkeypatch) is None, "neither home nor gone"


def test_a_people_source_whose_told_fails_does_not_lose_who_wifi_lost(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    broken = types.SimpleNamespace(**{**vars(group_people.SOURCE), "told": lambda person: 1 / 0})
    assert sextant._told_visits(api._shown_people("sextant_wifi", broken))[PERSON]["arrived"] == since


def test_leaving_while_home_assistant_was_down_is_told_by_a_people_source_that_comes_late(house, cycle, monkeypatch):
    entry = _set_up(house)
    cycle()
    _restart(house, monkeypatch)
    cycle.clock[0] += 7200
    cycle.on_wifi[0] = False
    _unload(house, entry)
    _people_go(house)
    assert cycle()[1] == []
    del house.entries["sextant_people"]
    _set_up(house)
    assert cycle()[1] == []   # settling
    assert cycle(400) == (None, LEFT) and cycle(400) == (None, [])


REAL_CYCLE = {module: module._wifi_cycle for module in (group_wifi, engine)}
WATCH_WIFI = "device_tracker.robins_watch_wifi"


@pytest.fixture(params=[False, True], ids=["core", "add-on"])
def router(request, house, cycle, monkeypatch):
    """The real Wi-Fi view over the router's trackers: router[entity] is its state, None for one that is removed. As Home
    Assistant has them, an unavailable one keeps no more than its name."""
    states = {ROUTER: "home"}
    for module, real in REAL_CYCLE.items():
        monkeypatch.setattr(module, "_wifi_cycle", real)
        monkeypatch.setattr(module, "_unavailable_since", {})
    house.hass.data["sextant"]["layout"]["person_wifi"] = {PERSON: [ROUTER, WATCH_WIFI]}
    cycle.states[PERSON] = types.SimpleNamespace(state="home", attributes={"friendly_name": "Robin Example"})

    def trackers(domain=None):
        return [types.SimpleNamespace(entity_id=entity, state=state, attributes={"friendly_name": name} if state == "unavailable" else {
                    "friendly_name": name, "source_type": "router", "mac": mac, **({"ap_mac": "aa:bb:cc:00:00:01"} if state == "home" else {})})
                for entity, name, mac in ((ROUTER, "Robin's iPhone", "02:00:00:00:00:01"), (WATCH_WIFI, "Robin's Watch", "02:00:00:00:00:02"))
                if (state := states.get(entity)) is not None]

    house.hass.states.async_all = trackers
    if request.param:
        _set_up(house)
    return states


def _learned(house):
    """Nobody picked the tracker on the People card: its name says whose it is."""
    house.hass.data["sextant"]["layout"]["person_wifi"] = {}


def _during(cycle, secs):
    """The events of an outage this long, a cycle every 10 seconds."""
    return [event for _ in range(secs // 10) for event in cycle()[1]]


@pytest.mark.parametrize("learned", [False, True], ids=["picked", "learned"])
@pytest.mark.parametrize("secs", [20, 600, 4500])
def test_a_controller_out_of_reach_tells_nobody_left(house, cycle, router, learned, secs):
    if learned:
        _learned(house)
    since = cycle()[0]
    assert since
    router[ROUTER] = "unavailable"
    assert _during(cycle, secs) == []
    assert (sextant._person_visits[PERSON]["arrived"] == since) == (secs == 20)   # the tracker says away after a minute
    assert (sextant._told_visits(group_people.SOURCE)[PERSON]["arrived"] == since) == (secs < sextant.WIFI_LOST_S)   # nobody is held for ever
    router[ROUTER] = "home"
    assert _during(cycle, 900) == [] and sextant._person_visits[PERSON]["arrived"]


@pytest.mark.parametrize("secs, told", [(20, LEFT), (600, LEFT), (4500, [])])
def test_leaving_while_the_controller_is_out_of_reach_is_told_when_it_is_back(house, cycle, router, secs, told):
    cycle()
    router[ROUTER] = "unavailable"
    assert _during(cycle, secs) == []
    router[ROUTER] = "not_home"
    assert _during(cycle, 900) == told   # past the hour the events have taken up the tracker's word, silently
    router[ROUTER] = "home"
    assert _during(cycle, 900) == ARRIVED


def test_gps_still_says_they_left_while_the_controller_is_out_of_reach(house, cycle, router):
    cycle()
    router[ROUTER] = "unavailable"
    _during(cycle, 120)
    at = datetime.fromtimestamp(cycle.clock[0] + 5, timezone.utc)
    cycle.states[APP] = types.SimpleNamespace(state="not_home", last_updated=at, last_changed=at, last_reported=at,
                                              attributes={"latitude": 51.6, "longitude": -0.10, "gps_accuracy": 10})
    assert _during(cycle, 600) == LEFT


def test_a_working_tracker_at_home_speaks_whatever_the_other_is(cycle, router):
    router[WATCH_WIFI] = "unavailable"
    since = cycle()[0]
    assert since and _during(cycle, 4500) == [] and cycle()[0] == since


def test_one_tracker_gone_quiet_is_waited_for_beside_one_that_is_away(cycle, router):
    router[WATCH_WIFI] = "home"
    cycle()   # both are known
    router[ROUTER] = "not_home"
    since = cycle()[0]
    router[WATCH_WIFI] = "unavailable"
    assert since and _during(cycle, 50) == []
    router[WATCH_WIFI] = "home"
    assert _during(cycle, 600) == []


@pytest.mark.parametrize("learned", [False, True], ids=["picked", "learned"])
def test_leaving_with_one_tracker_unavailable_for_good_is_told_after_the_wait(house, cycle, router, learned):
    """The wait ends within WIFI_GRACE_S: past it the events would settle first, for five minutes more."""
    if learned:
        _learned(house)
    router[WATCH_WIFI] = "home"
    cycle()
    router[ROUTER] = "not_home"
    cycle()
    router[WATCH_WIFI] = "unavailable"
    assert _during(cycle, 50) == [] and _during(cycle, 20) == LEFT
    assert "sextant_everyone_left" in LEFT and _during(cycle, 7200) == []


def test_the_first_tracker_back_after_an_outage_does_not_say_it_alone(cycle, router):
    """A controller restores its trackers within seconds of each other. However long the outage was, the wait starts here."""
    router[WATCH_WIFI] = "home"
    cycle()
    router[ROUTER] = router[WATCH_WIFI] = "unavailable"
    assert _during(cycle, 1200) == []
    router[ROUTER] = "not_home"
    assert _during(cycle, 30) == []
    router[WATCH_WIFI] = "home"
    assert _during(cycle, 900) == []


def test_leaving_in_an_outage_that_one_tracker_does_not_come_back_from_is_told(cycle, router):
    router[WATCH_WIFI] = "home"
    cycle()
    router[ROUTER] = router[WATCH_WIFI] = "unavailable"
    assert _during(cycle, 1200) == []
    router[ROUTER] = "not_home"
    assert _during(cycle, 50) == [] and _during(cycle, 20) == LEFT


def test_a_tracker_unavailable_for_good_hides_no_departure(cycle, router):
    router[WATCH_WIFI] = "home"
    cycle()
    router[WATCH_WIFI] = "unavailable"
    assert _during(cycle, 700) == []
    router[ROUTER] = "not_home"
    assert cycle() == (None, LEFT)
    router[ROUTER] = "home"
    assert _during(cycle, 600) == ARRIVED


def test_a_picked_tracker_that_was_never_a_wifi_client_is_not_waited_for(cycle, router):
    router[WATCH_WIFI] = "unavailable"   # a phone app's: no router ever had it
    cycle()
    router[ROUTER] = "not_home"
    assert cycle() == (None, LEFT)


def test_a_wait_does_not_outlive_who_serves(house, cycle, router):
    """Between two that serve, a tracker may have worked: whoever takes over starts its own wait."""
    router[WATCH_WIFI] = "home"
    cycle()
    router[WATCH_WIFI] = "unavailable"
    cycle()
    for module, source in ((group_wifi, group_wifi.SOURCE), (engine, sextant_wifi.PresenceSource)):
        module._unavailable_since["old"] = 0.0
        source.restore({"clients": {}})
        assert module._unavailable_since == {}


@pytest.mark.parametrize("state", ["unknown", None], ids=["unknown", "removed"])
def test_a_tracker_that_is_unknown_or_removed_is_not_at_home(cycle, router, state):
    cycle()
    router[ROUTER] = state
    assert cycle() == (None, LEFT)


@pytest.mark.parametrize("learned", [False, True], ids=["picked", "learned"])
def test_a_restart_into_an_outage_tells_nobody_left(house, cycle, router, monkeypatch, learned):
    if learned:
        _learned(house)
    cycle()
    router[ROUTER] = "unavailable"
    _during(cycle, 120)
    _restart(house, monkeypatch)
    for module in (group_wifi, engine):   # what the runtime file keeps
        store = {k: v for k, v in module._wifi_store.items() if k in ("aps", "matches", "clients")}
        monkeypatch.setattr(module, "_wifi_store", store)
        monkeypatch.setattr(module, "_unavailable_since", {})
    assert _during(cycle, 600) == []
    router[ROUTER] = "home"
    assert _during(cycle, 600) == [] and sextant._person_visits[PERSON]["arrived"]


def test_a_core_view_that_cannot_be_built_is_no_departure(house, cycle, monkeypatch):
    since, real = cycle()[0], group_wifi._wifi_cycle
    monkeypatch.setattr(group_wifi, "_wifi_cycle", _raise)
    assert since and _during(cycle, 600) == []
    monkeypatch.setattr(group_wifi, "_wifi_cycle", real)
    assert _during(cycle, 600) == []


def test_saying_unread_is_no_failure(house, cycle, router, caplog):
    cycle()
    router[ROUTER] = "unavailable"
    _during(cycle, 100)
    assert "failed" not in caplog.text


def test_the_floor_hint_is_never_asked_of_an_unread_word(router, cycle):
    router[WATCH_WIFI] = "unavailable"
    router[ROUTER] = "not_home"
    cycle()
    for module in (group_wifi, engine):
        view = module._wifi_now
        assert module._wifi_for(PERSON, view, skip={ROUTER}) is None

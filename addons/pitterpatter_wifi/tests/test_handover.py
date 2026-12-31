"""The real add-on on the real core interface: what is kept for it reaches it, and is kept again when it goes."""
import asyncio
import importlib.util
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

import pitterpatter
import pitterpatter_wifi
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from pitterpatter import api, runtime, sensor as sensor_mod, tuning_page
from pitterpatter_wifi import engine
from test_setup import _Entry

# The core's helper that loads PitterPatter: People, which tells the events and reads GPS here.
_spec = importlib.util.spec_from_file_location("people_addon", Path(__file__).resolve().parents[3] / "tests/people_addon.py")
people_addon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(people_addon)
people_engine = people_addon.engine

CELLS = {"F|0|0": {}, "F|0|1": {}}
LAYOUT = {"floor": [{"name": "F", "scale": 50.0, "receivers": [], "zones": [
    {"entity_id": "Office", "cords": [{"x": 0, "y": 0}, {"x": 100, "y": 0}, {"x": 100, "y": 100}]}]}]}


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A running core that keeps what the add-on learned, and what it writes to the stored signal map."""
    monkeypatch.setattr(pitterpatter_wifi, "MIN_PITTERPATTER", "2000.1.1")
    monkeypatch.setattr(api, "_failing", set())
    was = pitterpatter._engine.hooks, dict(pitterpatter.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    monkeypatch.setattr(engine, "_wifi_store", {"aps": {}, "matches": {}})
    monkeypatch.setattr(engine, "_wifi_heat", {})
    hass, wrote = make_hass(tmp_path), []

    async def addon_save(hass):
        wrote.append("addon")

    monkeypatch.setattr(engine, "save_heat", addon_save)

    async def serve(configs):
        pass

    entries = {"pitterpatter": [types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED)]}
    hass.http = types.SimpleNamespace(async_register_static_paths=serve)
    hass.config_entries = types.SimpleNamespace(
        async_entries=lambda domain, include_ignore=True, include_disabled=True: list(entries.get(domain, ())))
    hass.bus.async_listen = lambda event, target: (lambda: None)
    hass.data["pitterpatter"] = {"layout": LAYOUT, "api": api.PitterPatterApi(hass)}
    hass.data[pitterpatter._WIFI_SECTION] = {"aps": {"m": {}}, "matches": {}}
    pitterpatter._sync_addons(hass)
    yield types.SimpleNamespace(hass=hass, entries=entries, wrote=wrote)
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


def _owners(kind):
    return list(pitterpatter._engine.hooks[kind])


def _save(hass):
    asyncio.run(pitterpatter._presence(pitterpatter._engine).save(hass))


def _set_up(house):
    house.entries["pitterpatter_wifi"] = [types.SimpleNamespace(entry_id="wifi")]
    entry = _Entry()
    assert asyncio.run(pitterpatter_wifi.async_setup_entry(house.hass, entry)) is True
    return entry


def _unload(house, entry):
    assert asyncio.run(pitterpatter_wifi.async_unload_entry(house.hass, entry)) is True
    entry.unload()


def test_over_reload_and_back(house):
    hass = house.hass
    assert _owners("presence") == []
    entry = _set_up(house)
    for kind in ("presence", "floor_factors", "floor_moved", "floor_cells", "payload"):
        assert "pitterpatter_wifi" in _owners(kind), kind
    assert engine._wifi_store["aps"] == {"m": {}}   # what was kept for it
    assert set(pitterpatter.addon_payload("positions")) >= {"wifi_aps"}
    assert set(pitterpatter.addon_payload("layout")) >= {"wifi", "access_points"}
    house.wrote.clear()
    _save(hass)
    assert house.wrote == ["addon"]

    _unload(house, entry)   # a reload, or disabled: the entry stays, so nobody runs Wi-Fi
    assert _owners("presence") == [] and pitterpatter.addon_payload("positions")["wifi_aps"] == {}
    house.wrote.clear()
    _save(hass)
    assert house.wrote == []
    entry = _set_up(house)
    assert _owners("presence") == ["pitterpatter_wifi"]

    engine._wifi_store["aps"] = {"learned by the add-on": {}}
    _unload(house, entry)
    del house.entries["pitterpatter_wifi"]
    pitterpatter._sync_addons(hass)
    assert _owners("presence") == [] and pitterpatter.addon_payload("positions")["wifi_aps"] == {}
    assert pitterpatter._wifi_state(hass, pitterpatter._engine)["aps"] == {"learned by the add-on": {}}


def test_the_add_on_stays_across_a_reload_of_the_core(house):
    hass = house.hass
    _set_up(house)
    hass.data["pitterpatter"].pop("api")
    asyncio.run(pitterpatter._reset_runtime_state(hass))
    hass.data.setdefault("pitterpatter", {}).update(layout=LAYOUT, api=api.PitterPatterApi(hass))
    pitterpatter._sync_addons(hass)
    assert _owners("presence") == ["pitterpatter_wifi"]


def test_a_set_up_that_fails_leaves_nothing_running_and_loses_nothing(house, monkeypatch):
    async def refuse(*args):
        raise OSError("disk")

    monkeypatch.setattr(pitterpatter_wifi.resources, "async_load", refuse)
    with pytest.raises((OSError, ConfigEntryNotReady)):
        _set_up(house)
    assert _owners("presence") == [] and _owners("floor_factors") == []
    del house.entries["pitterpatter_wifi"]
    pitterpatter._sync_addons(house.hass)
    assert _owners("presence") == []
    assert pitterpatter._wifi_state(house.hass, pitterpatter._engine)["aps"] == {"m": {}}


def test_a_save_that_fails_does_not_stop_the_removal_and_a_cancellation_does(house, monkeypatch):
    entry = _set_up(house)

    async def fail(hass):
        raise OSError("disk")

    monkeypatch.setattr(engine, "save_heat", fail)
    assert asyncio.run(pitterpatter_wifi.async_unload_entry(house.hass, entry)) is True

    async def cancel(hass):
        raise asyncio.CancelledError

    monkeypatch.setattr(engine, "save_heat", cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(pitterpatter_wifi.async_unload_entry(house.hass, entry))
    entry.unload()


def test_the_heat_map_s_rooms_are_the_drawn_ones(house):
    _set_up(house)
    assert pitterpatter_wifi.link.room_at("F", 90, 50) == "Office"
    assert pitterpatter_wifi.link.room_at("F", 102, 50) is None   # api.room_at would snap this onto the wall
    ring = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 0.0)]
    for x, y in [(x, y) for x in (-5, 0, 50, 100, 105) for y in (0, 50, 100)]:   # walls and corners too
        assert pitterpatter_wifi.link._inside(x, y, ring) == pitterpatter._point_in_ring(x, y, ring[:-1]), (x, y)


@pytest.mark.parametrize("corners", [
    [(0, 0), (90, 90), (90, 0), (0, 90)],                                          # drawn across itself
    [(0, 0), (90, 0), (90, 90), (0, 90), (0, 0), (30, 30), (60, 30), (30, 60), (30, 30)],   # with a hole
    [(0, 0), (30, 30), (90, 90)],                                                  # a straight line
])
def test_an_odd_drawing_is_the_same_room_as_the_core_s(house, monkeypatch, corners):
    zone = {"entity_id": "Odd", "poly": True, "cords": [{"x": x, "y": y} for x, y in corners]}
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {"floor": [{"name": "F", "scale": 50.0, "zones": [zone]}]})
    _set_up(house)
    for x in range(5, 100, 10):
        for y in range(2, 100, 10):
            assert (pitterpatter_wifi.link.room_at("F", x, y) == "Odd") == pitterpatter._point_in_ring(x, y, corners), (x, y)


PERSON, ROUTER, APP = "person.robin", "device_tracker.robins_iphone_wifi", "device_tracker.robins_iphone"
LEFT, ARRIVED = ["pitterpatter_person_left", "pitterpatter_everyone_left"], ["pitterpatter_person_arrived", "pitterpatter_first_arrived"]


@pytest.fixture
def cycle(house, monkeypatch):
    """One person only Wi-Fi hears, home for a while: cycle(seconds_later) runs the person cycle and returns
    (their tracker reads home, the visit's start, the events)."""
    hass, clock, on_wifi, fixes = house.hass, [1_800_000_000.0], [True], []
    monkeypatch.setattr(time, "time", lambda: clock[0])
    states = {}
    hass.states = types.SimpleNamespace(get=states.get, async_all=lambda domain=None: [])
    hass.config.latitude, hass.config.longitude = 51.50, -0.10
    hass.data["pitterpatter"]["layout"] = {**LAYOUT, "thing_owners": {"phone": PERSON}, "thing_classes": {"phone": "phone"},
                                      "person_trackers": {PERSON: [APP]}, "tuning": {"person_log_hours": 0.0}}
    hass.data["pitterpatter_trackers"] = {"robin": types.SimpleNamespace(set_fix=fixes.append)}

    def view(*args):
        return {"assigned": {PERSON: [{"entity": ROUTER}]}, "aps": {},
                "candidates": {ROUTER: {"home": on_wifi[0], "ap": "ap1", "mac": "aa"}}}

    monkeypatch.setattr(engine, "_wifi_cycle", view)
    monkeypatch.setattr(engine, "_unifi_clients", lambda *args: {})
    monkeypatch.setattr(people_addon.link, "_hass", hass)
    people_addon.time_zone(monkeypatch)
    _people_come(house)
    visits = {PERSON: {"arrived": clock[0] - 9000, "departed": None, "via": "wifi"}}
    for name, value in {"_person_visits": visits, "_event_visits": dict(visits), "_settle_visits": {}, "_events_from": 0.0, "_settles": 0.0, "_wifi_since": {},
                        "_wifi_held": {}, "_wifi_lost": {}, "_wifi_settle": {}, "_person_sleep": {}, "_person_places": {}, "_person_last": {},
                        "_event_places": {}, "_place_pending": {}, "_last_seen": {}, "_gps_fixes": {},
                        "update_pitterpatter_sensor_state": lambda *args: None, "_ask_phones_for_location": lambda *args: False}.items():
        monkeypatch.setattr(people_engine if hasattr(people_engine, name) else pitterpatter, name, value, raising=False)
    monkeypatch.setattr(sensor_mod, "prune_person_sensors", lambda *args: None)
    monkeypatch.setattr(sensor_mod, "ensure_person_sensors", lambda *args: None)


    def run(later=10):
        clock[0] += later
        hass.events.clear()
        pitterpatter._update_person_sensors(pitterpatter._engine, hass)
        return pitterpatter._person_visits[PERSON]["arrived"], [name for name, _ in hass.events]

    run.on_wifi, run.fixes, run.states, run.clock = on_wifi, fixes, states, clock
    return run


def test_nobody_leaves_while_the_add_on_is_reloaded_or_disabled(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    assert since and cycle() == (since, [])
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


def test_a_floor_moved_while_the_add_on_is_not_loaded_loses_its_cells(house, monkeypatch):
    async def load(hass):
        engine._wifi_heat = {"cells": {"F|0|0": {}, "G|0|0": {}}}

    def now(coroutine):   # the add-on's floor_moved saves in a task of its own
        with pytest.raises(StopIteration):
            coroutine.send(None)

    house.hass.async_create_task = now
    monkeypatch.setattr(engine, "load_heat", load)
    entry = _set_up(house)
    _unload(house, entry)
    pitterpatter._frame_moved(house.hass, pitterpatter._engine, "F")
    saved = runtime.restore(runtime.snapshot(100.0, wifi=pitterpatter._wifi_state(house.hass, pitterpatter._engine)), 101.0)["wifi"]
    assert saved["moved"] == ["F"]   # over a restart too
    house.hass.data[pitterpatter._WIFI_SECTION] = saved
    house.wrote.clear()
    _set_up(house)
    assert list(engine._wifi_heat["cells"]) == ["G|0|0"] and house.wrote == ["addon"]
    assert "moved" not in pitterpatter._wifi_state(house.hass, pitterpatter._engine)
    engine._wifi_store["clients"] = {"device_tracker.a": {}}   # from here its own store is what is carried
    assert "moved" not in pitterpatter._wifi_state(house.hass, pitterpatter._engine), "or it would drop them once more"


def _gps(cycle, state="not_home", lat=51.54, accuracy=15):
    when = datetime.fromtimestamp(cycle.clock[0], timezone.utc)
    at = {} if lat is None else {"latitude": lat, "longitude": -0.10, "gps_accuracy": accuracy}
    return types.SimpleNamespace(state=state, attributes=at, last_updated=when, last_reported=when, last_changed=when)


@pytest.mark.parametrize("ssid", [12345, ["home"]])
def test_a_network_that_is_no_text_stops_nobody_s_wi_fi(house, cycle, monkeypatch, ssid):
    seen = {"assigned": {PERSON: [{"entity": ROUTER}]}, "aps": {}, "candidates": {
        ROUTER: {"home": True, "ap": "ap1", "mac": "aa"}, "device_tracker.odd": {"home": True, "ap": "ap1", "mac": "bb", "ssid": ssid}}}
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *args: seen)
    _set_up(house)
    cycle()
    assert not api._failing and not pitterpatter._wifi_lost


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
    monkeypatch.setattr(pitterpatter.runtime_mod, "snapshot", lambda now, **kwargs: saved.update(kwargs) or {})
    asyncio.run(pitterpatter._save_runtime(house.hass))
    assert saved["visits"][PERSON]["arrived"] == since


def _core_setup_stubs():
    """The core's own set-up test house, by path: the add-on's test_setup has the name already."""
    spec = importlib.util.spec_from_file_location("pitterpatter_core_test_setup", Path(__file__).parents[3] / "tests/test_setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("order", ["reload", "start"])
def test_the_first_cycle_hears_wifi_at_a_start_and_after_a_code_reload(tmp_path, house, cycle, monkeypatch, order):
    core, entry, ready, heard = _core_setup_stubs(), None, [], []
    _set_up(house)   # the real hooks, registered: they outlive the core's object
    house.entries["pitterpatter_wifi"][0].state = ConfigEntryState.LOADED
    since = cycle()[0]
    hass, entry = house.hass, core._Entry()
    full = core._full_hass(tmp_path, entry)
    for name, value in vars(full).items():
        if name not in ("data", "states"):
            setattr(hass, name, value)
    hass.config.latitude, hass.config.longitude = 51.50, -0.10
    hass.is_running = order == "reload"
    hass.bus.async_listen_once = lambda event, then: ready.append(then) if event == "homeassistant_started" else None
    hass.data["pitterpatter"] = {"layout": hass.data["pitterpatter"]["layout"]}   # no object: a new process, or unloaded code
    entries = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain=None, *args, **kwargs: (
        house.entries["pitterpatter_wifi"] if domain == "pitterpatter_wifi" else entries(domain, *args, **kwargs))
    view = engine._wifi_cycle
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *args: (pitterpatter_wifi.link.device_trackers(), view(*args))[1])   # as the real one asks

    async def nothing(*args, **kwargs):
        pass

    async def loop(_hass):
        pitterpatter._update_person_sensors(pitterpatter._engine, hass)
        heard.append(bool((engine._wifi_now.get("by_person") or {}).get(PERSON)))

    def create_task(coroutine):   # begun at once, as Home Assistant does
        with pytest.raises(StopIteration):
            coroutine.send(None)
        return types.SimpleNamespace(cancel=lambda: None)

    async def scenario():
        if order == "start":   # Home Assistant sets the component up, then its entry; reload_code only the entry
            assert await pitterpatter.async_setup(hass, {}) is True
        assert await pitterpatter.async_setup_entry(hass, entry) is True
        for started in ready:
            await started(None)

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(pitterpatter, "_start_layout", nothing)
    monkeypatch.setattr(pitterpatter, "update_tracked_entities", loop)
    hass.async_create_task = create_task
    asyncio.run(scenario())
    assert heard == [True]
    assert pitterpatter._person_visits[PERSON]["arrived"] == since and not pitterpatter._wifi_lost
    asyncio.run(pitterpatter.async_unload_entry(hass, entry))


def test_events_hold_nobody_at_home_for_ever_when_the_add_on_is_gone_for_good(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)   # disabled, and left so
    assert cycle(30) == (since, []) and cycle(60) == (None, [])
    assert pitterpatter._told_visits(people_addon.source())[PERSON]["arrived"] == since
    assert cycle(pitterpatter.WIFI_LOST_S) == (None, [])   # silently: nothing says they moved
    assert pitterpatter._told_visits(people_addon.source())[PERSON]["arrived"] is None
    assert cycle() == (None, []) and PERSON in people_engine._event_visits


def test_removing_the_add_on_drops_its_word(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    del house.entries["pitterpatter_wifi"]
    pitterpatter._sync_addons(house.hass)
    assert since and cycle() == (None, []) and cycle(pitterpatter.WIFI_LOST_S + 1) == (None, [])   # silently: nothing says they moved
    assert pitterpatter._told_visits(people_addon.source())[PERSON]["arrived"] is None


def _gone_past_the_hour(house, cycle):
    entry = _set_up(house)
    cycle()
    _unload(house, entry)
    cycle(30), cycle(60)
    assert cycle(pitterpatter.WIFI_LOST_S) == (None, [])


def test_wifi_coming_back_after_the_hour_tells_nothing(house, cycle):
    _gone_past_the_hour(house, cycle)
    _set_up(house)
    arrived, events = cycle()
    assert arrived and events == [] and cycle(400) == (arrived, [])


@pytest.mark.parametrize("by", ["ble", "gps"])
def test_a_return_on_ble_or_gps_after_the_hour_is_told(house, cycle, by):
    _gone_past_the_hour(house, cycle)
    cycle()
    if by == "ble":
        pitterpatter._last_seen["phone"] = {"updated": cycle.clock[0]}
    else:
        cycle.states[APP] = _gps(cycle, state="home", lat=51.50)
    assert cycle()[1] == ARRIVED


def _restart(house, monkeypatch):
    """Save, lose everything Home Assistant holds in memory, restore."""
    asyncio.run(pitterpatter._save_runtime(house.hass))
    for name, value in {"_person_visits": {}, "_settle_visits": None, "_wifi_lost": {}, "_wifi_held": {}, "_wifi_settle": {},
                        "_wifi_since": {}, "_events_from": 0.0}.items():
        monkeypatch.setattr(pitterpatter, name, value)
    asyncio.run(pitterpatter._restore_runtime(house.hass))


def test_wifi_back_after_a_restart_past_the_hour_tells_nothing(house, cycle, monkeypatch):
    _gone_past_the_hour(house, cycle)
    cycle()
    _restart(house, monkeypatch)
    cycle(30)
    _set_up(house)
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
    assert pitterpatter._told_visits(people_addon.source())[PERSON]["arrived"] == since


def test_a_word_dropped_just_before_ble_fades_holds_that_departure_for_the_settle(house, cycle):
    """Home on BLE when the word was dropped, BLE fading before Wi-Fi is back: not told as left."""
    entry = _set_up(house)
    pitterpatter._last_seen["phone"] = {"updated": cycle.clock[0]}
    since = cycle()[0]
    _unload(house, entry)
    pitterpatter._last_seen["phone"] = {"updated": cycle.clock[0] + 90}
    assert cycle(90) == (since, [])   # dropped
    assert pitterpatter._events_from == 0.0   # nobody else waits
    del pitterpatter._last_seen["phone"]
    assert cycle() == (None, [])
    _set_up(house)
    arrived, events = cycle()
    assert arrived and events == []


def test_a_departure_on_ble_during_that_settle_is_told_when_it_ends(house, cycle):
    entry = _set_up(house)
    pitterpatter._last_seen["phone"] = {"updated": cycle.clock[0]}
    cycle()
    _unload(house, entry)
    pitterpatter._last_seen["phone"] = {"updated": cycle.clock[0] + 90}
    cycle(90)
    del pitterpatter._last_seen["phone"]
    assert cycle() == (None, [])
    assert cycle(pitterpatter.EVENTS_SETTLE_S) == (None, LEFT)


def _answers(monkeypatch, call, answer):
    """One of the add-on's calls answers ``answer()`` while the returned flag is set. Patch before the set-up."""
    broken, real = [False], getattr(pitterpatter_wifi.PresenceSource, call)
    monkeypatch.setattr(pitterpatter_wifi.PresenceSource, call, staticmethod(lambda *args: answer() if broken[0] else real(*args)))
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
    asyncio.run(pitterpatter._save_runtime(house.hass))
    broken[0] = False
    arrived, events = cycle()
    assert since and arrived and events == [] and cycle(400) == (arrived, [])


def test_a_state_that_is_no_mapping_stops_no_set_up_and_no_save(house, cycle, monkeypatch):
    _answers(monkeypatch, "state", lambda: "x")[0] = True
    entry = _set_up(house)
    assert cycle()[0] and "pitterpatter_wifi" in _owners("payload")
    asyncio.run(pitterpatter._save_runtime(house.hass))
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


REAL_SAVE = engine.save_heat
SAMPLE = {"t": 1.0, "aps": {"aa": [2.0, -100.0, 0.0, 0.0]}}


def test_samples_not_saved_yet_are_there_after_a_reload(house, monkeypatch):
    monkeypatch.setattr(engine, "save_heat", REAL_SAVE)
    entry = _set_up(house)
    engine._wifi_heat["cells"]["F|1|1"] = dict(SAMPLE)
    _unload(house, entry)
    engine._wifi_heat = {}
    _set_up(house)
    assert engine._wifi_heat["cells"] == {"F|1|1": SAMPLE}


@pytest.mark.parametrize("call", ["begin", "word"])
def test_an_answer_that_cannot_be_looked_up_stops_nobody_else(house, cycle, monkeypatch, call):
    other, its = "person.sam", "device_tracker.sams_iphone_wifi"
    real, broken = getattr(pitterpatter_wifi.PresenceSource, call), [False]

    def answer(*args):
        found = real(*args)
        if broken[0] and call == "begin":
            found["candidates"][ROUTER]["mac"] = ["aa"]
        elif broken[0] and args[0] == PERSON:
            return {**found, "entity": [ROUTER]}
        return found

    monkeypatch.setattr(pitterpatter_wifi.PresenceSource, call, staticmethod(answer))

    def view(*args):
        return {"assigned": {PERSON: [{"entity": ROUTER}], other: [{"entity": its}]}, "aps": {},
                "candidates": {e: {"home": cycle.on_wifi[0] or e == ROUTER, "ap": "ap1", "mac": "aa"} for e in (ROUTER, its)}}

    monkeypatch.setattr(engine, "_wifi_cycle", view)
    layout = house.hass.data["pitterpatter"]["layout"]
    layout["thing_owners"]["other phone"], layout["thing_classes"]["other phone"] = other, "phone"
    layout["person_trackers"][other] = [APP + "_2"]
    for visits in (pitterpatter._person_visits, people_engine._event_visits):
        visits[other] = dict(visits[PERSON])
    _set_up(house)
    cycle()
    broken[0] = True
    cycle.on_wifi[0] = False   # Sam leaves while Robin's answer is bad
    assert cycle()[1] == ["pitterpatter_person_left"]


def _people_come(house):
    """PitterPatter: People serves, as after its setup."""
    house.entries["pitterpatter_people"] = [types.SimpleNamespace(entry_id="people")]
    interface = house.hass.data["pitterpatter"]["api"]
    house.people = (interface.register_tuning("pitterpatter_people", people_engine.TUNING),
                    interface.register_hook("pitterpatter_people", "people", people_addon.pitterpatter_people.SOURCE))


def _people_go(house):
    """The people source stops serving, as while the add-on is reloaded."""
    for stop in house.people:
        stop()
    assert not pitterpatter._engine.hooks["people"]


def _saved_visit(house, monkeypatch):
    saved = {}
    monkeypatch.setattr(pitterpatter.runtime_mod, "snapshot", lambda now, **kwargs: saved.update(kwargs) or {})
    asyncio.run(pitterpatter._save_runtime(house.hass))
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
    people_engine.reset()   # one that knows nothing yet
    if first == "people":
        _people_come(house)
        assert cycle() == (None, []) and _saved_visit(house, monkeypatch)["arrived"] == since
        _set_up(house)
    else:
        _set_up(house)
        _people_come(house)
    arrived, events = cycle()
    assert arrived and events == [] and cycle(400) == (arrived, [])


def test_someone_gone_past_the_hour_is_forgotten_with_nobody_serving_people_too(house, cycle, monkeypatch):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    _people_go(house)
    assert cycle()[1] == [] and _saved_visit(house, monkeypatch)["arrived"] == since
    cycle(pitterpatter.WIFI_LOST_S)
    assert _saved_visit(house, monkeypatch)["gps_unknown"], "neither home nor gone"


def test_a_people_source_whose_told_fails_does_not_lose_who_wifi_lost(house, cycle):
    entry = _set_up(house)
    since = cycle()[0]
    _unload(house, entry)
    cycle(30), cycle(60)
    broken = types.SimpleNamespace(**{**vars(people_addon.pitterpatter_people.SOURCE), "told": lambda person: 1 / 0})
    assert pitterpatter._told_visits(api._shown_people("pitterpatter_wifi", broken))[PERSON]["arrived"] == since


def test_leaving_while_home_assistant_was_down_is_told_by_a_people_source_that_comes_late(house, cycle, monkeypatch):
    entry = _set_up(house)
    cycle()
    _restart(house, monkeypatch)
    cycle.clock[0] += 7200
    cycle.on_wifi[0] = False
    _unload(house, entry)
    _people_go(house)
    assert cycle()[1] == []
    _people_come(house)
    _set_up(house)
    assert cycle()[1] == []   # settling
    assert cycle(400) == (None, LEFT) and cycle(400) == (None, [])


REAL_CYCLE = engine._wifi_cycle
WATCH_WIFI = "device_tracker.robins_watch_wifi"


@pytest.fixture
def router(house, cycle, monkeypatch):
    """The real Wi-Fi view over the router's trackers: router[entity] is its state, None for one that is removed. As Home
    Assistant has them, an unavailable one keeps no more than its name."""
    states = {ROUTER: "home"}
    monkeypatch.setattr(engine, "_wifi_cycle", REAL_CYCLE)
    monkeypatch.setattr(engine, "_unavailable_since", {})
    house.hass.data["pitterpatter"]["layout"]["person_wifi"] = {PERSON: [ROUTER, WATCH_WIFI]}
    cycle.states[PERSON] = types.SimpleNamespace(state="home", attributes={"friendly_name": "Robin Example"})

    def trackers(domain=None):
        return [types.SimpleNamespace(entity_id=entity, state=state, attributes={"friendly_name": name} if state == "unavailable" else {
                    "friendly_name": name, "source_type": "router", "mac": mac, **({"ap_mac": "aa:bb:cc:00:00:01"} if state == "home" else {})})
                for entity, name, mac in ((ROUTER, "Robin's iPhone", "02:00:00:00:00:01"), (WATCH_WIFI, "Robin's Watch", "02:00:00:00:00:02"))
                if (state := states.get(entity)) is not None]

    house.hass.states.async_all = trackers
    _set_up(house)
    return states


def _learned(house):
    """Nobody picked the tracker on the People card: its name says whose it is."""
    house.hass.data["pitterpatter"]["layout"]["person_wifi"] = {}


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
    assert (pitterpatter._person_visits[PERSON]["arrived"] == since) == (secs == 20)   # the tracker says away after a minute
    assert (pitterpatter._told_visits(people_addon.source())[PERSON]["arrived"] == since) == (secs < pitterpatter.WIFI_LOST_S)   # nobody is held for ever
    router[ROUTER] = "home"
    assert _during(cycle, 900) == [] and pitterpatter._person_visits[PERSON]["arrived"]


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
    assert "pitterpatter_everyone_left" in LEFT and _during(cycle, 7200) == []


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
    engine._unavailable_since["old"] = 0.0
    pitterpatter_wifi.PresenceSource.restore({"clients": {}})
    assert engine._unavailable_since == {}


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
    store = {k: v for k, v in engine._wifi_store.items() if k in ("aps", "matches", "clients")}   # what the runtime file keeps
    monkeypatch.setattr(engine, "_wifi_store", store)
    monkeypatch.setattr(engine, "_unavailable_since", {})
    assert _during(cycle, 600) == []
    router[ROUTER] = "home"
    assert _during(cycle, 600) == [] and pitterpatter._person_visits[PERSON]["arrived"]


def test_saying_unread_is_no_failure(house, cycle, router, caplog):
    cycle()
    router[ROUTER] = "unavailable"
    _during(cycle, 100)
    assert "failed" not in caplog.text


def test_the_floor_hint_is_never_asked_of_an_unread_word(router, cycle):
    router[WATCH_WIFI] = "unavailable"
    router[ROUTER] = "not_home"
    cycle()
    assert engine._wifi_for(PERSON, engine._wifi_now, skip={ROUTER}) is None

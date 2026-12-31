"""Wi-Fi is all in PitterPatter: Wi-Fi: the core reads no access point, keeps what is stored for it, and runs it unchanged."""
import copy
import sys
import time
import types
from pathlib import Path

import pytest

import pitterpatter
from pitterpatter import api, runtime, sensor as sensor_mod, storage as st, tuning_page, ws
from pitterpatter.const import ADDON_COMMANDS, ADDON_NAMES, ADDON_PAYLOAD, ADDON_WIFI

from test_addon_notice import _with_addon
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import _Entry, run
from test_ws import tuning_page as drawn_page, tuning_page_sends

sys.path.append(str(Path(__file__).resolve().parents[1] / "addons/pitterpatter_wifi/custom_components"))
import pitterpatter_wifi  # noqa: E402
from pitterpatter_wifi import engine  # noqa: E402

PERSON, ROUTER, AP = "person.robin", "device_tracker.robins_iphone_wifi", "aa:bb:cc:00:00:01"
FLOOR = {"name": "F", "scale": 50.0, "receivers": [], "zones": [], "subzones": [],
         "access_points": [{"ap_id": "a", "mac": AP, "cords": {"x": 1.0, "y": 2.0}}]}
LAYOUT = {"floor": [FLOOR], "thing_owners": {"phone": PERSON}, "thing_classes": {"phone": "phone"},
          "person_wifi": {PERSON: [ROUTER]}, "wifi_ignored": ["device_tracker.guest"],
          "tuning": {"wifi_floor_weight": 0.1, "wifi_confirm_secs": 0.0, "person_log_hours": 0.0}}
WIFI_KEYS = ("person_wifi", "wifi_ignored", "tuning")
HEAT = {"cells": {"F|1|2": {"t": 1.0, "aps": {f"{AP}|5": [1.0, -50.0, 0.0, 1.0]}}, "G|0|0": {"t": 1.0, "aps": {f"{AP}|5": [1.0, -60.0, 0.0, 1.0]}}}}
LEARNED = {"aps": {AP: {"floors": {"F": 50.0}, "rooms": {}}}, "matches": {}, "clients": {ROUTER: {"mac": "02:00:00:00:00:01"}}}
COMMANDS = {"pitterpatter/person/wifi/set": (ws.ws_person_wifi_set, {"person": PERSON, "trackers": [ROUTER]}),
            "pitterpatter/wifi/heat": (ws.ws_wifi_heat, {"field": False}), "pitterpatter/wifi/heat/clear": (ws.ws_wifi_heat_clear, {})}


class _Conn:
    def __init__(self):
        self.errors, self.results = [], []

    def send_error(self, *args):
        self.errors.append(args)

    def send_result(self, *args):
        self.results.append(args)


def _ask(hass, handler, **msg):
    conn = _Conn()
    run(handler(hass, conn, {"id": 1, **msg}))
    return conn


def _heat_store(hass):
    return st.Store(hass, st.STORAGE_VERSION, st.STORAGE_KEY_WIFI_HEAT)


@pytest.fixture
def used(house, monkeypatch):  # noqa: F811
    """A house that used Wi-Fi, with everything the group kept, and one person whose phone only the router has."""
    hass = house.hass
    states = {ROUTER: types.SimpleNamespace(entity_id=ROUTER, state="home", attributes={
        "source_type": "router", "mac": "02:00:00:00:00:01", "ap_mac": AP, "friendly_name": "Robin's iPhone"})}
    hass.states = types.SimpleNamespace(get=states.get, async_remove=lambda e: None,
                                        async_all=lambda domain=None: [s for e, s in states.items() if domain in (None, e.split(".")[0])])
    for name, value in {"_person_visits": {}, "_event_visits": {}, "_settle_visits": {}, "_wifi_since": {}, "_wifi_held": {}, "_wifi_lost": {},
                        "_wifi_settle": {}, "_last_seen": {}}.items():
        monkeypatch.setattr(pitterpatter, name, value, raising=False)
    for name in ("prune_person_sensors", "ensure_person_sensors"):
        monkeypatch.setattr(sensor_mod, name, lambda *args: None)
    monkeypatch.setattr(pitterpatter_wifi, "MIN_PITTERPATTER", "2000.1.1")   # the checkout's manifest has an old version
    monkeypatch.setattr(engine, "_wifi_store", {"aps": {}, "matches": {}, "clients": {}})
    monkeypatch.setattr(engine, "_wifi_heat", {})

    async def serve(configs):
        pass

    hass.http.async_register_static_paths = serve
    run(st.save_layout(hass, copy.deepcopy(LAYOUT)))
    run(_heat_store(hass).async_save(copy.deepcopy(HEAT)))
    run(st.save_runtime(hass, runtime.snapshot(time.time(), wifi=copy.deepcopy(LEARNED))))
    _with_addon(house, monkeypatch, ADDON_WIFI)
    house.wifi_entry = house.addons.pop()   # not added yet
    entries = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain, **_kw: entries(domain)
    house.wifi_up = []
    yield house
    for entry in list(house.wifi_up):   # its hooks are the process's
        _unload(house, entry)


def _start(house):  # noqa: F811
    assert run(pitterpatter.async_setup_entry(house.hass, house.entry)) is True
    house.entry.state = house.wifi_entry.state


def _restart(house):  # noqa: F811
    run(pitterpatter.async_unload_entry(house.hass, house.entry))
    house.hass.data.pop("pitterpatter_runtime_wifi", None)   # memory is gone; unloading saved it
    _start(house)


def _set_up(house):  # noqa: F811
    house.addons[:] = [house.wifi_entry]
    entry = _Entry()
    assert run(pitterpatter_wifi.async_setup_entry(house.hass, entry)) is True
    house.wifi_up.append(entry)
    return entry


def _unload(house, entry):  # noqa: F811
    assert run(pitterpatter_wifi.async_unload_entry(house.hass, entry)) is True
    for remove in entry.on_unload:
        remove()
    house.wifi_up.remove(entry)


def _at_home(house):  # noqa: F811
    """Whether the person cycle reads them home, whom only the router has."""
    pitterpatter._update_person_sensors(pitterpatter._engine, house.hass)
    return pitterpatter._person_visits.get(PERSON, {}).get("arrived") is not None


def _stored(house):  # noqa: F811
    layout = st.get_layout(house.hass)
    return ({k: layout.get(k) for k in WIFI_KEYS}, layout["floor"][0]["access_points"], run(_heat_store(house.hass).async_load()),
            runtime.restore(run(st.load_runtime(house.hass)), time.time())["wifi"])


def test_the_core_has_no_wi_fi_group():
    assert not any(kind.get("wifi") for kind in pitterpatter._engine.hooks.values() if isinstance(kind, dict))


def test_without_the_add_on_the_router_holds_nobody_home_and_every_command_says_why(used):
    _start(used)
    assert _at_home(used) is False and pitterpatter._engine.hooks["presence"] == {}
    for what in ("positions", "layout"):
        given = pitterpatter.addon_payload(what)
        assert {k: given[k] for k in ADDON_PAYLOAD[ADDON_WIFI][what]} == ADDON_PAYLOAD[ADDON_WIFI][what]
    assert set(COMMANDS) == {command for command, addon in ADDON_COMMANDS.items() if addon == ADDON_WIFI}
    for name, (handler, msg) in COMMANDS.items():
        conn = _ask(used.hass, handler, type=name, **msg)
        assert conn.results == [] and conn.errors == [(1, "pitterpatter_error", "PitterPatter: Wi-Fi is not installed, or not running")]
    assert issues(used.hass)["pitterpatter", f"moved_{ADDON_WIFI}"]["translation_key"] == f"moved_{ADDON_WIFI}"


def test_what_is_stored_outlives_saves_restarts_and_a_moved_floor_and_works_again(used):
    _start(used)
    before = _stored(used)
    assert before[2] == HEAT and before[3] == LEARNED
    edited = copy.deepcopy(st.get_layout(used.hass))
    edited["floor"][0]["zones"] = [{"entity_id": "Office", "cords": [{"x": 0, "y": 0}, {"x": 90, "y": 0}, {"x": 90, "y": 90}]}]
    saved = _ask(used.hass, ws.ws_layout_save, type="pitterpatter/layout/save", layout={k: v for k, v in edited.items() if k not in WIFI_KEYS})
    assert saved.errors == [] and st.get_layout(used.hass)["floor"][0]["zones"]
    for _ in range(2):
        _restart(used)
        _at_home(used)
    assert _stored(used) == before
    drawn = drawn_page(used.hass)
    assert "wifi_floor_weight" not in drawn[0] and run(tuning_page_sends(used.hass, drawn, {})) == LAYOUT["tuning"]
    assert _stored(used) == before

    pitterpatter._frame_moved(used.hass, pitterpatter._engine, "F")
    _restart(used)
    assert _stored(used)[2] == HEAT and _stored(used)[3] == {**LEARNED, "moved": ["F"]}
    tasks = []
    used.hass.async_create_task = tasks.append   # the add-on saves the map it dropped the cells of
    _set_up(used)
    for task in tasks:
        run(task)
    assert list(engine._wifi_heat["cells"]) == ["G|0|0"] == list(_stored(used)[2]["cells"])
    assert run(tuning_page_sends(used.hass, drawn, {})) == LAYOUT["tuning"], "the page was open all the time"
    assert engine._wifi_store["aps"] == LEARNED["aps"] and "moved" not in used.hass.data[pitterpatter._WIFI_SECTION]


def test_the_add_on_is_served_all_of_it(used):
    _start(used)
    _set_up(used)
    for kind in ("presence", "floor_factors", "floor_moved", "floor_cells", "payload"):
        assert ADDON_WIFI in pitterpatter._engine.hooks[kind], kind
    assert pitterpatter._engine.hooks["floor_cells"][ADDON_WIFI]("F") == 1
    assert _at_home(used) is True
    assert pitterpatter.addon_payload("positions")["wifi_aps"] == {ROUTER: AP}
    assert pitterpatter.addon_payload("layout")["wifi"]["assigned"][PERSON][0]["entity"] == ROUTER
    floors = list(tuning_page.PAGE["Floors"])
    assert floors[floors.index("wifi_floor_weight") - 1] == "floor_proximity_near_m"
    assert pitterpatter.TUNING_SPEC["wifi_floor_weight"] == (0.25, float, 0.0, 1.0)
    assert pitterpatter._tuning(st.get_layout(used.hass), "wifi_floor_weight") == 0.1
    assert engine._wifi_heat["cells"] == HEAT["cells"]
    for name, (handler, msg) in COMMANDS.items():
        conn = _ask(used.hass, handler, type=name, **msg)
        assert conn.errors == [] and len(conn.results) == 1, name


def test_the_access_point_a_phone_is_on_weighs_its_floor_in_the_election(used):
    def scored(entity):
        solved = {floor: {"fix": (10.0, 10.0), "conf": 0.5} for floor in ("F", "Up")}
        candidates = [{"name": floor, "nearest_m": 3.0} for floor in solved]
        case = pitterpatter._FloorCase(pitterpatter._engine, used.hass, entity, st.get_layout(used.hass), candidates, solved, None, None)
        pitterpatter._floor_scores(case)
        return case.scores["Up"] / case.scores["F"]

    _start(used)
    assert _at_home(used) is False and scored("phone") == 1.0, "without it the floors tie"
    _set_up(used)
    assert _at_home(used) is True
    assert scored("phone") == pytest.approx(0.9), "it was learned on F, and wifi_floor_weight is stored as 0.1"
    assert scored("keys") == 1.0, "a thing that is no phone or watch of theirs"


def test_its_access_points_are_drawn_while_it_has_an_entry_and_keep_their_places_without_one(used):
    used.hass.config.components = set()

    def drawn():
        return _ask(used.hass, ws.ws_property, type="pitterpatter/property").results[0][1]["floors"][0]["access_points"]

    _start(used)
    placed = st.get_layout(used.hass)["floor"][0]["access_points"]
    assert drawn() == [] and placed == FLOOR["access_points"]
    entry = _set_up(used)
    there = drawn()
    assert [a["mac"] for a in there] == [AP]
    _unload(used, entry)   # a reload, or disabled: its entry stays
    assert drawn() == there


def test_an_add_on_that_is_not_running_is_waited_for(used):
    _start(used)
    entry = _set_up(used)
    assert _at_home(used) is True
    _unload(used, entry)   # a reload, or disabled: its entry stays
    assert pitterpatter._engine.hooks["presence"] == {} and pitterpatter._wifi_held
    assert _at_home(used) is True, "its last word is held"
    assert "is not installed, or not running" in str(_ask(used.hass, ws.ws_wifi_heat, type="pitterpatter/wifi/heat", field=False).errors)
    run(pitterpatter._check_moved_groups(used.hass))
    assert ("pitterpatter", f"moved_{ADDON_WIFI}") not in issues(used.hass)
    used.addons.clear()   # removed: nobody is coming
    pitterpatter._sync_addons(used.hass)
    assert not pitterpatter._wifi_held and _at_home(used) is False


def test_a_failed_read_of_the_add_on_is_no_departure(used, monkeypatch):
    _start(used)
    _set_up(used)
    assert _at_home(used) is True
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *args: 1 / 0)
    pitterpatter._update_person_sensors(pitterpatter._engine, used.hass)
    assert pitterpatter._wifi_held[PERSON][0]["entity"] == ROUTER and _at_home(used) is True
    assert api.UNREAD == engine.wifi_mod.UNREAD and ADDON_NAMES[ADDON_WIFI] == "PitterPatter: Wi-Fi"

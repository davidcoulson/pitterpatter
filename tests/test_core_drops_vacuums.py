"""Robot vacuums live in PitterPatter: Vacuums: the core places none, keeps what is stored of them, and tells a house that has one."""
import asyncio
import copy
import importlib.util
import sys
import time
import types
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState

import pitterpatter
from pitterpatter import const, hooks, sensor, storage as st, tuning_page, world
from pitterpatter.const import ADDON_VACUUMS

import cycle_house
from test_addon_notice import _to, _with_addon
from test_api_groups import _call
from test_requires import house, issues  # noqa: F401 - house is a fixture
from conftest import make_hass
from test_ws import tuning_page as drawn_page, tuning_page_sends
from test_setup import _Entry, run

ADDON = Path(__file__).resolve().parents[1] / "addons/pitterpatter_vacuums/custom_components"
MOVED, NOT_RUNNING = ("pitterpatter", "moved_pitterpatter_vacuums"), ("pitterpatter", "addon_not_running_pitterpatter_vacuums")
COMMANDS = [name for name, addon in const.ADDON_COMMANDS.items() if addon == ADDON_VACUUMS]
ROOM = {"entity_id": "Den", "poly": True, "cords": [{"x": 0, "y": 0}, {"x": 500, "y": 0}, {"x": 500, "y": 500}, {"x": 0, "y": 500}]}
FLOOR = {"name": "G", "scale": 100.0, "receivers": [], "subzones": [], "zones": [ROOM]}
LINED_UP = {"floor": "G", "dock_map": [1000.0, 1000.0], "fit": {"rms_m": 0.4, "transform": {
    "scale": 0.1, "theta": 0.0, "reflect": False, "tx": 0.0, "ty": 0.0}}}
LAYOUT = {"floor": [FLOOR], "robots": {"vacuum.rocky": LINED_UP, "vacuum.upstairs": {"floor": "G"}},
          "thing_classes": {"vacuum_rocky": "robot"}, "tuning": {"robot_poll_secs": 300.0}}


@pytest.fixture(autouse=True)
def _core_as_it_was(monkeypatch):
    monkeypatch.setattr(pitterpatter, "apitricords", [])
    was = pitterpatter._engine.hooks, dict(pitterpatter.TUNING_SPEC), {group: dict(rows) for group, rows in tuning_page.PAGE.items()}
    yield
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


def _start(house, layout=LAYOUT):  # noqa: F811
    run(st.save_layout(house.hass, copy.deepcopy(layout)))
    run(pitterpatter.async_setup_entry(house.hass, house.entry))


def _things(hass):
    return hooks.things(pitterpatter._engine.hooks, st.get_layout(hass))


def _row(age=0.0):
    return {"ent": "vacuum_rocky", "cords": [100.0, 100.0], "zone": "Den", "floor": "G", "updated": time.time() - age,
            "robot": "vacuum.rocky", "robot_state": "cleaning"}


def _box(name, x0, y0, x1, y1, **extra):
    return {"entity_id": name, "poly": True, "cords": [{"x": x0, "y": y0}, {"x": x1, "y": y0}, {"x": x1, "y": y1}, {"x": x0, "y": y1}], **extra}


# --- what the core keeps ------------------------------------------------------------ #

def _placed(tmp_path, monkeypatch, place):
    """What `place(hass, layout)` leaves in an invented house: the row, every sensor written, and the history's points."""
    hass = make_hass(tmp_path)
    run(st.save_layout(hass, copy.deepcopy(LAYOUT)))
    layout = st.get_layout(hass)
    pitterpatter.apitricords = []
    layout["floor"][0]["zones"] = [_box("Pantry", 0, 0, 300, 400, area_id="pantry"), _box("Den", 700, 0, 1000, 400)]
    layout["floor"][0]["subzones"] = [_box("Shelf", 200, 100, 300, 300, parent="Pantry")]
    monkeypatch.setattr(pitterpatter.time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(pitterpatter, "_presence_published", {})
    sensors, points = {}, []
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda _hass, entity_id, state, attrs=None: sensors.update({entity_id: (state, attrs)}))
    monkeypatch.setattr(pitterpatter, "get_position_history", lambda _hass: types.SimpleNamespace(record=lambda *a: points.append(a)))
    run(place(hass, layout))
    return list(next(r for r in pitterpatter.apitricords if r["ent"] == "vacuum_rocky").items()), [(entity_id, state, list(attrs.items())) for entity_id, (state, attrs) in sensors.items()], points, pitterpatter._presence_published


def test_place_thing_writes_the_row_a_robot_had(tmp_path, monkeypatch):
    """The literal is what the core wrote of a robot when it did all of this in one function."""
    heard, here = 1_799_999_990.0, [("presence", "here"), ("last_heard", "2027-01-15T07:59:50+00:00")]
    expected = (
        [("ent", "vacuum_rocky"), ("cords", [300.0, 200.0]), ("zone", "Pantry"), ("zone_raw", "Pantry"), ("zone_locked", False), ("since", None),
         ("spot_since", None), ("sub_zone", "Shelf"), ("sub_zones", None), ("anchor", None), ("speed", None), ("floor", "G"), ("radii", []),
         ("floors", {"G": 1.0}), ("floor_cands", {}), ("raw", [350.0, 200.0]), ("rms_m", 0.4), ("conf", 1.0), ("estimator", "robot"),
         ("fp", None), ("updated", heard), ("robot", "vacuum.rocky"), ("robot_state", "cleaning")],
        [("sensor.vacuum_rocky_pitterpatter_room", "Pantry", [("area_id", "pantry"), *here]),
         ("sensor.vacuum_rocky_pitterpatter_nearest_room", "Pantry", here),
         ("sensor.vacuum_rocky_pitterpatter_floor", "G", here),
         ("sensor.vacuum_rocky_pitterpatter_spot", "Shelf", [("room", "Pantry"), *here]),
         ("sensor.vacuum_rocky_pitterpatter_location", "Shelf",
          [("kind", "spot"), ("room", "Pantry"), ("spot", "Shelf"), ("floor", "G"), ("area_id", "pantry"), ("floor_id", None), *here,
           ("vacuum_state", "cleaning"), ("trail_d", "M1,2 L3,4")])],
        [("vacuum_rocky", heard, 3.0, 2.0, "G", 100.0, "Pantry", "Shelf")],
        {"vacuum_rocky": "here"})
    assert _placed(tmp_path, monkeypatch, lambda hass, layout: pitterpatter.place_thing(
        hass, layout, "vacuum_rocky", "G", (350.0, 200.0), heard, estimator="robot", rms_m=0.4,
        extra={"robot": "vacuum.rocky", "robot_state": "cleaning"}, location={"vacuum_state": "cleaning", "trail_d": "M1,2 L3,4"})) == expected
    row, sensors, _points, _presence = _placed(tmp_path, monkeypatch, lambda hass, layout: pitterpatter.place_thing(
        hass, layout, "vacuum_rocky", "G", (350.0, 200.0), heard, estimator="beacon", rms_m=1.7, extra={}, location={}))
    assert row == [{"rms_m": ("rms_m", 1.7), "estimator": ("estimator", "beacon")}.get(key, (key, value)) for key, value in expected[0][:-2]]
    assert sensors[-1][2] == expected[1][-1][2][:-2]


def test_a_robot_row_outlives_a_position_timeout_shorter_than_the_robot_timer(monkeypatch):
    async def nothing(*args, **kwargs):
        return None
    monkeypatch.setattr(pitterpatter, "get_layout", lambda hass: {"position_timeout": 5})
    monkeypatch.setattr(pitterpatter, "update_apitricords", nothing)
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda *a, **k: None)
    monkeypatch.setattr(pitterpatter, "get_position_history", lambda hass: None)
    monkeypatch.setattr(pitterpatter._engine, "last_floor", {})
    now = time.time()
    monkeypatch.setattr(pitterpatter, "apitricords", [
        {"ent": "vacuum_eco", "robot": "vacuum.eco", "updated": now - 12},
        {"ent": "meg", "updated": now - 12},
    ])
    run(pitterpatter.prune_stale_positions(pitterpatter._engine, object()))
    assert [r["ent"] for r in pitterpatter.apitricords] == ["vacuum_eco"]


# --- without the add-on ------------------------------------------------------------ #

def test_the_vacuums_are_not_the_core_s():
    for module in ("group_vacuums", "ecovacs"):
        assert importlib.util.find_spec(f"pitterpatter.{module}") is None
    assert "robot_poll_secs" not in pitterpatter._CORE_TUNING[0]
    assert "robot_poll_secs" not in [key for rows in pitterpatter._CORE_TUNING[1].values() for key in rows]


def test_a_house_without_the_add_on_is_told_and_nothing_of_it_runs(house, monkeypatch):  # noqa: F811
    timers = []
    monkeypatch.setattr(sys.modules["homeassistant.helpers.event"], "async_track_time_interval", lambda *a: timers.append(a) or (lambda: None))
    _start(house)
    assert issues(house.hass)[MOVED]["severity"] == "warning" and NOT_RUNNING not in issues(house.hass)
    assert timers == [] and "pitterpatter_robot_tick_stop" not in house.hass.data
    assert _things(house.hass) == {"vacuum_rocky": True, "vacuum_upstairs": False}, "known, so their sensors are not swept away"


def test_the_commands_say_that_it_is_not_installed(house):  # noqa: F811
    _start(house)
    assert len(COMMANDS) == 4
    for command in COMMANDS:
        conn = _call(house.hass, command, vacuum="vacuum.rocky", floor="G", x=1.0, y=2.0)
        assert conn.results == [] and "PitterPatter: Vacuums is not installed, or not running" in str(conn.errors), command


def test_what_is_stored_outlives_a_floor_save_a_setting_and_a_restart(house):  # noqa: F811
    _start(house)
    saved = st.get_layout_for_edit(house.hass)
    saved["floor"][0]["name_shown"] = "Ground"
    run(st.save_layout(house.hass, saved))
    run(pitterpatter.async_apply_tuning(house.hass, {"zone_switch_secs": 12.0}))
    run(tuning_page_sends(house.hass, drawn_page(house.hass)))
    run(pitterpatter.async_unload_entry(house.hass, house.entry))
    house.hass.data.pop("pitterpatter", None)
    house.hass.data["pitterpatter"] = {}
    run(pitterpatter.async_setup_entry(house.hass, house.entry))
    run(pitterpatter._start_layout(house.hass))
    layout = st.get_layout(house.hass)
    assert layout["robots"] == LAYOUT["robots"] and layout["thing_classes"] == LAYOUT["thing_classes"]
    assert layout["tuning"] == LAYOUT["tuning"]


def test_the_vacuum_keeps_its_sensors(house, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_tracked_device_prefixes", lambda _hass: {"phone"})
    monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_tracked_unique_ids", lambda *_: {})
    monkeypatch.setattr(pitterpatter.bermuda_source, "async_subscribe", lambda *_: None)
    registry = sensor.er.async_get(house.hass)
    registry.add("vacuum.rocky", platform="roborock")
    registry.add("sensor.vacuum_rocky_pitterpatter_room", unique_id="pitterpatter_room_vacuum_rocky")
    _start(house)
    run(sensor.async_setup_entry(house.hass, None, lambda *_a, **_kw: None))
    assert registry.async_get("sensor.vacuum_rocky_pitterpatter_room") is not None
    assert "sensor.vacuum_rocky_pitterpatter_room" in house.hass.data["pitterpatter_sensors"]


def test_a_cycle_runs_with_a_row_the_add_on_left(tmp_path, monkeypatch):
    """The add-on reloads, or is removed: nobody declares its setting, and its last row is shown on until it is too old."""
    async def scenario():
        hass, _bermuda, _asked = await cycle_house.open_house(tmp_path, monkeypatch)
        await cycle_house.start(hass)
        layout = st.get_layout_for_edit(hass)
        layout["robots"] = copy.deepcopy(LAYOUT["robots"])
        await st.save_layout(hass, layout)

        async def slept(_secs, result=None):
            pass

        monkeypatch.setattr(pitterpatter.asyncio, "sleep", slept)
        shown = []
        for age in (0.0, 1000.0):
            pitterpatter.apitricords[:] = [_row(age)]
            await pitterpatter._cycle_once(hass)
            shown.append([r["ent"] for r in pitterpatter.apitricords if r.get("robot")])
        assert shown == [["vacuum_rocky"], []]
        await pitterpatter.cycle_recorder.async_close(hass)

    asyncio.run(scenario())


@pytest.mark.parametrize("stored, polled", [(300.0, 300.0), (600, 600), (None, 30.0), (5.0, 30.0), (601, 30.0), (True, 30.0), ("300", 30.0), (float("nan"), 30.0)])
def test_a_row_waits_for_the_stored_interval_with_nobody_there_to_declare_it(stored, polled):
    assert "robot_poll_secs" not in pitterpatter.TUNING_SPEC
    layout = {"position_timeout": 1, "tuning": {} if stored is None else {"robot_poll_secs": stored}}
    assert pitterpatter._robot_timeout(layout) == polled + 20
    assert pitterpatter._robot_timeout({"position_timeout": 1, "tuning": "broken"}) == 50.0


# --- with the add-on that is published --------------------------------------------- #

class _AddOnEntry(_Entry):
    entry_id, domain, disabled_by, state = "vac", ADDON_VACUUMS, None, ConfigEntryState.NOT_LOADED


@pytest.fixture
def addon(house, monkeypatch):  # noqa: F811
    """The real add-on beside the core in one house, with an entry and not set up yet."""
    _with_addon(house, monkeypatch, ADDON_VACUUMS)
    monkeypatch.syspath_prepend(str(ADDON))
    for table in ("READERS", "TICKS", "PUSHES"):   # what it taps is not the core's: gone again after the test
        monkeypatch.setattr(world, table, dict(getattr(world, table)))
    import pitterpatter_vacuums  # noqa: PLC0415 - found only here
    hass, entry = house.hass, _AddOnEntry()
    house.addons[:] = [entry]
    entries = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain, *_a, **_kw: entries(domain)
    house.timers, house.static = [], []

    def every(_hass, target, _interval):
        house.timers.append(target)
        return lambda: house.timers.remove(target)

    async def serve(configs):
        house.static.extend(configs)

    monkeypatch.setattr(sys.modules["homeassistant.helpers.event"], "async_track_time_interval", every)
    hass.http.async_register_static_paths = serve
    rocky = types.SimpleNamespace(state="docked", attributes={})
    hass.states.get = lambda entity_id: rocky if entity_id == "vacuum.rocky" else None

    def start():
        _start(house)
        hass.data["pitterpatter"]["api"].release = pitterpatter_vacuums.const.MIN_PITTERPATTER   # the checkout's manifest has an older one
        house.entry.domain, house.entry.disabled_by, house.entry.state = "pitterpatter", None, ConfigEntryState.LOADED

    def set_up():
        run(pitterpatter_vacuums.async_setup_entry(hass, entry))
        _to(house, "LOADED", entry=entry)

    def unload():
        run(pitterpatter_vacuums.async_unload_entry(hass, entry))
        while entry.on_unload:
            entry.on_unload.pop()()
        _to(house, "NOT_LOADED", entry=entry)

    def remove():
        unload()
        run(pitterpatter_vacuums.async_remove_entry(hass, entry))
        house.addons.clear()
        _to(house, "NOT_LOADED", change="REMOVED", entry=entry)

    yield types.SimpleNamespace(module=pitterpatter_vacuums, house=house, hass=hass, entry=entry, start=start, set_up=set_up, unload=unload, remove=remove)
    if ADDON_VACUUMS in hass.data:
        unload()
    for name in [n for n in sys.modules if n.partition(".")[0] == ADDON_VACUUMS]:
        del sys.modules[name]


def _robots(hass):
    return [(r["ent"], r["zone"], r["cords"], r["robot"]) for r in pitterpatter.apitricords if r.get("robot")]


def test_the_published_add_on_does_all_of_it_on_this_core(addon):
    addon.start()
    addon.set_up()
    hass, (served,) = addon.hass, addon.house.static
    assert (Path(served.path) / "pitterpatter-vacuums.js").is_file()
    assert set(pitterpatter.api_mod._registered(hass, "commands")) == set(COMMANDS)
    assert pitterpatter._engine.hooks["things"].keys() == {ADDON_VACUUMS}, "the core's own word is not asked beside it"
    assert pitterpatter.TUNING_SPEC["robot_poll_secs"] == (30.0, float, 10.0, 600.0) and "robot_poll_secs" in tuning_page.PAGE["Robots and mmWave"]
    assert pitterpatter.api_mod.get(hass).robot_timeout() == 320.0, "its setting, as stored before it was added"
    (tick,) = addon.house.timers
    run(tick(None))
    assert _robots(hass) == [("vacuum_rocky", "Den", [100.0, 100.0], "vacuum.rocky")]
    assert MOVED not in issues(hass) and NOT_RUNNING not in issues(hass)
    run(pitterpatter.async_apply_tuning(hass, {"robot_poll_secs": 60.0}))
    assert pitterpatter.api_mod.get(hass).robot_timeout() == max(60.0 + 20, pitterpatter._position_timeout(st.get_layout(hass)))
    listed = _call(hass, "pitterpatter/robot/list")
    assert listed.errors == [] and [r["vacuum"] for r in listed.results[0][1]["robots"]] == ["vacuum.rocky", "vacuum.upstairs"]


def test_removed_again_the_notice_is_back_and_the_core_goes_on_without(addon):
    addon.start()
    addon.set_up()
    run(addon.house.timers[0](None))
    addon.remove()
    hass = addon.hass
    assert MOVED in issues(hass) and addon.house.timers == []
    assert "robot_poll_secs" not in pitterpatter.TUNING_SPEC and _things(hass) == {"vacuum_rocky": True, "vacuum_upstairs": False}
    assert _robots(hass), "shown on until it is too old"
    run(pitterpatter.prune_stale_positions(pitterpatter._engine, hass))
    assert _robots(hass)
    for row in pitterpatter.apitricords:
        row["updated"] -= 321.0
    run(pitterpatter.prune_stale_positions(pitterpatter._engine, hass))
    assert _robots(hass) == [] and st.get_layout(hass)["robots"] == LAYOUT["robots"]


# --- with one that is installed and not running -------------------------------------- #

def test_an_add_on_that_is_late_is_waited_for_and_one_that_failed_is_told_of(addon):
    addon.start()
    assert MOVED not in issues(addon.hass) and NOT_RUNNING not in issues(addon.hass)
    assert addon.house.timers == [] and _things(addon.hass) == {"vacuum_rocky": True, "vacuum_upstairs": False}
    assert "not installed, or not running" in str(_call(addon.hass, "pitterpatter/robot/list").errors)
    _to(addon.house, "SETUP_ERROR", entry=addon.entry)
    assert NOT_RUNNING in issues(addon.hass) and MOVED not in issues(addon.hass)
    addon.set_up()
    assert NOT_RUNNING not in issues(addon.hass) and len(addon.house.timers) == 1


def test_a_failed_set_up_of_the_add_on_leaves_the_things_the_core_s(addon, monkeypatch):
    addon.start()
    monkeypatch.setattr(addon.module.vacuums, "start", lambda *_a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        addon.set_up()
    assert addon.house.timers == [] and _things(addon.hass) == {"vacuum_rocky": True, "vacuum_upstairs": False}
    assert pitterpatter.api_mod._registered(addon.hass, "commands") == {}

"""Renaming a floor: what is kept under its name follows, and no entity id changes."""
import asyncio
import json
import types
from pathlib import Path

import pytest

import pitterpatter
from pitterpatter import binary_sensor as bs
from pitterpatter import fingerprint, floor_rename, history
from pitterpatter import storage as st
from pitterpatter.engine_state import EngineState

from conftest import make_hass
from homeassistant.helpers import entity_registry as er

SQUARE = [{"x": 0, "y": 0}, {"x": 400, "y": 0}, {"x": 400, "y": 400}, {"x": 0, "y": 400}]


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _floor(name):
    return {"name": name, "scale": 100.0, "receivers": [], "subzones": [],
            "zones": [{"entity_id": f"{name} Den", "zone_id": f"zone_{name}", "cords": SQUARE, "poly": True}]}


def _hass(tmp_path, monkeypatch):
    for lock in ("FRAME_LOCK", "LAYOUT_LOCK", "TRUTH_LOCK"):   # asyncio ties a lock to the loop that waited for it
        monkeypatch.setattr(pitterpatter, lock, asyncio.Lock())
    hass = make_hass(tmp_path)
    hass.data["pitterpatter"] = {}
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [], get=lambda e: None)
    run(st.save_layout(hass, {"floor": [_floor("Ground"), _floor("Upstairs")], "tuning": {},
                              "robots": {"vacuum.olive": {"floor": "Ground"}}}))
    maps = Path(pitterpatter.maps_dir(hass))
    maps.mkdir(parents=True, exist_ok=True)
    (maps / "Ground.png").write_bytes(b"plan")
    return hass, maps


def _sensors(hass):
    """The sensors as the platform has them, with their registry entries."""
    layout = st.get_layout(hass)
    added = []
    hass.data["pitterpatter_room_sensors"] = {}
    hass.data["pitterpatter_room_add"] = lambda new, update_before_add=False: added.extend(new)
    bs.ensure_room_sensors(hass, layout)
    registry = er.async_get(hass)
    for sensor in added:
        registry.add(sensor.entity_id, unique_id=sensor._attr_unique_id)
    return {s._attr_unique_id: s for s in added}


@pytest.fixture(autouse=True)
def no_logged_errors(caplog):
    """What fails after the floor is renamed is only logged, so a logged error fails the test."""
    yield
    assert [r.getMessage() for r in caplog.get_records("call") if r.levelname in ("ERROR", "CRITICAL")] == []


def test_renames_the_floor_its_plan_and_what_names_it(tmp_path, monkeypatch):
    hass, maps = _hass(tmp_path, monkeypatch)
    run(pitterpatter.async_rename_floor(hass, "Ground", "  Main  "))
    layout = st.get_layout(hass)
    assert [f["name"] for f in layout["floor"]] == ["Main", "Upstairs"]
    assert layout["floor"][0]["zones"][0]["zone_id"] == "zone_Ground"
    assert layout["robots"]["vacuum.olive"]["floor"] == "Main"
    assert (maps / "Main.png").read_bytes() == b"plan" and not (maps / "Ground.png").exists()


def test_sensors_keep_their_unique_and_entity_ids(tmp_path, monkeypatch):
    hass, _maps = _hass(tmp_path, monkeypatch)
    before = _sensors(hass)
    ids = {uid: s.entity_id for uid, s in before.items()}
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    bs.ensure_room_sensors(hass, st.get_layout(hass))   # what the change event runs
    cache = hass.data["pitterpatter_room_sensors"]
    assert ("Main", "Ground Den") in cache and ("Ground", "Ground Den") not in cache
    people = hass.data["pitterpatter_room_people"]
    assert {s._attr_unique_id: s.entity_id for s in [*cache.values(), *people.values()]} == ids
    assert set(er.async_get(hass).entities) == set(ids.values())


@pytest.mark.parametrize(("old", "name"), [("Ground", ""), ("Ground", "   "), ("Ground", "Upstairs"), ("Ground", " upstairs "),
                                           ("Ground", "a/b"), ("Ground", ".hidden"), ("Cellar", "Main")])
def test_refused_names_change_nothing(tmp_path, monkeypatch, old, name):
    hass, maps = _hass(tmp_path, monkeypatch)
    before = st.get_layout_for_edit(hass)
    with pytest.raises(ValueError):
        run(pitterpatter.async_rename_floor(hass, old, name))
    assert st.get_layout(hass) == before and (maps / "Ground.png").exists()


def test_a_failed_save_puts_everything_back(tmp_path, monkeypatch):
    hass, maps = _hass(tmp_path, monkeypatch)
    before = _sensors(hass)

    async def fails(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(pitterpatter, "save_layout", fails)
    with pytest.raises(OSError):
        run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    assert (maps / "Ground.png").exists() and not (maps / "Main.png").exists()
    assert set(hass.data["pitterpatter_room_sensors"]) == {("Ground", "Ground Den"), ("Upstairs", "Upstairs Den")}
    assert {s.key for s in before.values()} == set(hass.data["pitterpatter_room_sensors"])


def test_the_floor_and_its_unique_ids_survive_a_restart(tmp_path, monkeypatch):
    hass, _maps = _hass(tmp_path, monkeypatch)
    _sensors(hass)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    added = []
    hass.data["pitterpatter_room_add"] = lambda new, update_before_add=False: added.extend(new)
    bs.ensure_aggregate_sensors(hass, st.get_layout(hass))
    ids = {s._attr_unique_id: s.entity_id for s in added}
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    bs.ensure_aggregate_sensors(hass, st.get_layout(hass))
    assert {s._attr_unique_id: s.entity_id for s in hass.data["pitterpatter_aggregate_sensors"].values()} == ids
    assert ("floor", "Main") in hass.data["pitterpatter_aggregate_sensors"]
    stored = hass.data["pitterpatter_id_tails"]
    assert ("Main", "Ground Den") in stored["rooms"] and ("Ground", "Ground Den") not in stored["rooms"]


def test_what_was_learned_of_the_floor_s_proxies_stays():
    db = fingerprint.ReferenceDB()
    db.at = {"aa": [["Ground", 1.0, 2.0], ["Upstairs", 3.0, 4.0]]}
    db.rename_floor("Ground", "Zed")
    assert db.forget_moved({"aa": [["Upstairs", 3.0, 4.0], ["Zed", 1.0, 2.0]]}) == 0 and "aa" in db.at


def test_the_election_goes_on_under_the_new_name():
    state = EngineState()
    state.last_floor["tag"] = "Ground"
    state.floor_probability["tag"] = {"Ground": 0.9, "Upstairs": 0.1}
    state.still_spot["tag"] = {"floor": "Ground", "room": "Den"}
    state.shut_in["tag"] = ("Ground", "Den", 1.0)
    state.door_out["tag"] = (("Ground", "Den", 1.0), 2.0)
    state.habits_step["tag"] = (1.0, 1.0, "Ground|Den")
    state.habits["tag"] = {"slot": {"z": {"Ground|Den": 5, "Upstairs|Den": 1}, "s": {"Ground|Den\x1fBed": 2}}}
    floor_rename.engine(state, "Ground", "Main", ["Ground", "Upstairs"])
    assert state.last_floor["tag"] == "Main" and state.floor_probability["tag"] == {"Main": 0.9, "Upstairs": 0.1}
    assert state.still_spot["tag"]["floor"] == "Main" and state.shut_in["tag"] == ("Main", "Den", 1.0)
    assert state.door_out["tag"][0] == ("Main", "Den", 1.0) and state.habits_step["tag"][2] == "Main|Den"
    assert state.habits["tag"]["slot"] == {"z": {"Main|Den": 5, "Upstairs|Den": 1}, "s": {"Main|Den\x1fBed": 2}}


def test_a_night_slept_counts_under_the_new_name():
    tally = {"rooms": {"Den (Ground)": 60.0}, "places": {"Den (Ground)": ["Den", "Ground"]}, "place": ["Den", "Ground"]}
    assert floor_rename.night(tally, "Ground", "Main") == {
        "rooms": {"Den (Main)": 60.0}, "places": {"Den (Main)": ["Den", "Main"]}, "place": ["Den", "Main"]}


def test_position_history_is_rewritten(tmp_path):
    path = history.segment_path(str(tmp_path), "20270101")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"e":"tag","f":"Ground"}\n{"e":"tag","f":"Upstairs"}\n')
    history.rename_floor(str(tmp_path), "Ground", "Main")
    with open(path, encoding="utf-8") as f:
        assert [json.loads(line)["f"] for line in f] == ["Main", "Upstairs"]


def test_an_add_on_the_core_hands_nothing_to_may_hear_of_a_rename():
    from pitterpatter import api
    from pitterpatter.const import ADDON_CALIBRATION
    assert ADDON_CALIBRATION not in pitterpatter.HANDED_OVER
    assert api._addon(ADDON_CALIBRATION) == ADDON_CALIBRATION


def test_a_history_that_cannot_be_rewritten_does_not_stop_the_other_saves(tmp_path, monkeypatch, caplog):
    hass, _maps = _hass(tmp_path, monkeypatch)
    saved = []

    async def runtime(_hass):
        saved.append(True)

    def history_fails(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(pitterpatter, "_save_runtime", runtime)
    monkeypatch.setattr(pitterpatter.history_mod, "rename_floor", history_fails)
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    assert saved and "disk full" in caplog.text
    caplog.clear()   # that error was the point


def test_the_sensors_state_says_the_new_floor_once_it_is_saved(tmp_path, monkeypatch):
    hass, _maps = _hass(tmp_path, monkeypatch)
    sensors = list(_sensors(hass).values())
    added, not_added = sensors[:-1], sensors[-1]
    written = []
    for sensor in added:
        sensor.hass = hass
        sensor.async_write_ha_state = lambda s=sensor: written.append((s, s._attr_extra_state_attributes["floor"]))
    not_added.async_write_ha_state = lambda: pytest.fail("not added to Home Assistant")

    async def save_fails(*_args, **_kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(pitterpatter, "save_layout", save_fails)
        with pytest.raises(OSError):
            run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    assert written == []   # nothing was published of a rename put back
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    on_it = [s for s in added if s.key[0] == "Main"]
    assert on_it and written == [(s, "Main") for s in on_it]


def test_ids_that_cannot_be_saved_do_not_stop_the_other_saves(tmp_path, monkeypatch, caplog):
    hass, _maps = _hass(tmp_path, monkeypatch)
    saved = []

    async def runtime(_hass):
        saved.append(True)

    async def ids_fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(pitterpatter, "_save_runtime", runtime)
    monkeypatch.setattr(pitterpatter, "save_ids", ids_fail)
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    assert saved and "disk full" in caplog.text
    caplog.clear()   # that error was the point


def test_a_state_that_cannot_be_written_does_not_stop_the_rest(tmp_path, monkeypatch, caplog):
    hass, _maps = _hass(tmp_path, monkeypatch)
    written = []
    first, *rest = [s for s in _sensors(hass).values() if s.key[0] == "Ground"]

    def fails():
        raise RuntimeError("no platform")

    for sensor in (first, *rest):
        sensor.hass = hass
        sensor.async_write_ha_state = lambda s=sensor: written.append(s)
    first.async_write_ha_state = fails
    run(pitterpatter.async_rename_floor(hass, "Ground", "Main"))
    assert written == rest and "no platform" in caplog.text
    caplog.clear()   # that error was the point

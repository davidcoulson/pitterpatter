"""The mmWave radars live in PitterPatter: Radar: the core reads none, keeps what is stored of them, and serves the add-on."""
import asyncio
import copy
import types

import pytest
from homeassistant.config_entries import ConfigEntryState

import pitterpatter
from pitterpatter import api, sensor, storage, tuning_page, ws
from pitterpatter.const import ADDON_RADAR, UNTRACKED_ENTITY_ID

from test_core_drops_calibration import _Conn, _hass
from test_radar_handover import OFFICE, house, office  # noqa: F401 - house is a fixture
from test_requires import issues
from test_setup import run
from test_ws import tuning_page as drawn_page, tuning_page_sends

MOVED = ("pitterpatter", "moved_pitterpatter_radar")
TUNED = {"mmwave_hold_s": 60.0, "mmwave_rooms": False}
SETTINGS = {"mmwave_fusion": (True, bool), "mmwave_auto_pins": (True, bool), "mmwave_rooms": (True, bool),
            "mmwave_pair_m": (1.5, float, 0.3, 5.0), "mmwave_merge_m": (0.8, float, 0.2, 2.0), "mmwave_tick_s": (0.5, float, 0.2, 15.0),
            "mmwave_verify_s": (2.0, float, 0.0, 30.0), "mmwave_hold_s": (10.0, float, 0.0, 3600.0)}


def _stored():
    layout = {**office(), "tuning": dict(TUNED)}
    layout["floor"][0].update(receivers=[], subzones=[])
    layout["floor"][0]["zones"][0].update(hold_s=300, presence_entity="binary_sensor.office")
    return layout


def _commands(hass):
    async def ask(handler, msg):
        conn = _Conn()
        await handler(hass, conn, {"id": 1, **msg})
        return conn

    async def both():
        return [await ask(ws.ws_radar_devices, {"type": "pitterpatter/radar/devices"}),
                await ask(ws.ws_radar_targets, {"type": "pitterpatter/radar/targets", "device_id": "dev1", "floor": "Office Floor",
                                                "x": 500.0, "y": 900.0, "heading": 0.0, "flip": False})]
    return both()


def test_a_room_s_presence_sensor_alone_brings_the_notice(house):  # noqa: F811
    async def go(**zone):
        layout = _stored()
        layout["floor"][0].pop("radars")
        layout["floor"][0]["zones"][0] = {**office()["floor"][0]["zones"][0], **zone}
        house.hass.data["pitterpatter"] = {}
        await storage.save_layout(house.hass, layout)
        await pitterpatter._check_moved_groups(house.hass)
        return MOVED in issues(house.hass)
    assert run(go(presence_entity="binary_sensor.office")) and not run(go())


def test_a_house_without_the_add_on_cycles_keeps_what_is_stored_and_is_told(house):  # noqa: F811
    hass = house.hass

    async def go():
        hass.data["pitterpatter"] = {}
        await storage.save_layout(hass, _stored())
        await house.core_up()
        assert house.running() == [] and "pitterpatter_radar_task" not in hass.data
        assert issues(hass)[MOVED]["learn_more_url"].endswith("/pitterpatter-radar")
        assert not SETTINGS.keys() & set(pitterpatter.TUNING_SPEC) and tuning_page.PAGE["Robots and mmWave"].keys().isdisjoint(SETTINGS)
        await pitterpatter._cycle_once(hass)
        assert pitterpatter._push_payload(hass)["radar_targets"] == []
        for conn in await _commands(hass):
            assert conn.results == [] and conn.errors == [(1, "pitterpatter_error", "PitterPatter: Radar is not installed, or not running")]

        # The panel's save sends the floor it was given, with another thing changed.
        layout = copy.deepcopy(storage.get_layout(hass))
        layout["floor"][0]["zones"][0]["cords"][2] = {"x": 900, "y": 1000}
        conn = _Conn()
        await ws.ws_layout_save(hass, conn, {"id": 2, "type": "pitterpatter/layout/save", "layout": layout})
        assert conn.errors == []
        drawn = drawn_page(hass)
        assert await tuning_page_sends(hass, drawn, {"zone_switch_secs": 12.0}) == {**TUNED, "zone_switch_secs": 12.0}
        await house.core_down()
        hass.data["pitterpatter"].pop("layout", None)   # a restart reads the file
        await house.core_up()
        after = storage.get_layout(hass)
        assert after["floor"][0]["radars"] == _stored()["floor"][0]["radars"]
        assert after["floor"][0]["zones"][0]["hold_s"] == 300
        assert after["floor"][0]["zones"][0]["presence_entity"] == "binary_sensor.office"
        assert after["tuning"] == {**TUNED, "zone_switch_secs": 12.0} and MOVED in issues(hass)

        # A week later the add-on: its settings count again.
        house.install()
        await house.add_on_up()
        assert house.running() == ["add-on"] and MOVED not in issues(hass)
        assert api.get(hass).tuning("mmwave_hold_s") == 60.0 and api.get(hass).tuning("mmwave_rooms") is False
        assert await tuning_page_sends(hass, drawn, {"zone_switch_secs": 9.0}) == {**TUNED, "zone_switch_secs": 9.0}, "the page was open all the time"
        await house.add_on_down()
        await house.core_down()

    asyncio.run(go())


@pytest.mark.parametrize("owner", ["pitterpatter", ADDON_RADAR])
def test_the_core_makes_no_untracked_sensor_and_leaves_its_registry_entry_alone(tmp_path, monkeypatch, owner):
    hass = _hass(tmp_path)[0]
    registry = sensor.er.async_get(hass)
    old = registry.add(UNTRACKED_ENTITY_ID, owner, "pitterpatter_untracked_people", None)
    monkeypatch.setattr(sensor, "get_filtered_entities", lambda _hass: [])
    hass.bus.async_listen = lambda *_a: lambda: None
    added = []
    entry = types.SimpleNamespace(entry_id="core", options={}, async_on_unload=lambda f: None)
    run(sensor.async_setup_entry(hass, entry, lambda new, *_a, **_k: added.extend(new)))
    assert added and UNTRACKED_ENTITY_ID not in [e.entity_id for e in added] and UNTRACKED_ENTITY_ID not in hass.data["pitterpatter_sensors"]
    for _ in range(2):   # what is gone twice over is swept
        sensor.prune_sensors_for_untracked(hass, {"phone"})
    assert registry.entities[UNTRACKED_ENTITY_ID] is old and old.platform == owner
    run(api.PitterPatterApi(hass).release_entities([UNTRACKED_ENTITY_ID]))   # as the add-on asks before it takes the entry
    assert registry.entities[UNTRACKED_ENTITY_ID] is old


def test_the_published_add_on_is_served_all_it_uses(house):  # noqa: F811
    async def go():
        await house.core_up()
        house.install()
        await house.add_on_up()
        assert house.running() == ["add-on"]
        assert {kind for addon, kind, _ in api.addon_hooks(house.hass) if addon == ADDON_RADAR} == {
            "adjust_fix", "forget", "floor_moved", "floor_renamed", "payload"}
        assert all(ADDON_RADAR in pitterpatter._engine.hooks[kind] for kind in ("adjust_fix", "forget", "floor_moved", "payload"))
        for conn in await _commands(house.hass):
            assert conn.errors == [] and len(conn.results) == 1
        # Its release registers no settings: the core declares them for it.
        assert SETTINGS.items() <= pitterpatter.TUNING_SPEC.items() and list(tuning_page.PAGE["Robots and mmWave"]) == list(SETTINGS)
        assert api.get(house.hass).tuning("mmwave_tick_s") == 0.5
        a_later_release = api.get(house.hass).register_tuning(ADDON_RADAR, [
            ("Robots and mmWave", None, {"mmwave_tick_s": ((1.0, float, 0.2, 15.0), "Read", "how often")})])
        assert api.get(house.hass).tuning("mmwave_tick_s") == 1.0
        a_later_release()
        assert api.get(house.hass).tuning("mmwave_tick_s") == 0.5
        await house.add_on_down()
        await house.core_down()

    asyncio.run(go())


@pytest.mark.parametrize("disabled", [None, "user"])
def test_an_add_on_that_is_there_and_not_running_is_waited_for(house, disabled):  # noqa: F811
    hass = house.hass

    async def go():
        hass.data["pitterpatter"] = {}
        await storage.save_layout(hass, _stored())
        await house.core_up()
        house.install()
        house.entry.disabled_by, house.entry.state = disabled, ConfigEntryState.NOT_LOADED
        assert house.running() == [] and SETTINGS.keys() <= set(pitterpatter.TUNING_SPEC)
        await pitterpatter._cycle_once(hass)
        assert pitterpatter._push_payload(hass)["radar_targets"] == []
        for conn in await _commands(hass):
            assert conn.errors == [(1, "pitterpatter_error", "PitterPatter: Radar is not installed, or not running")]
        await house.core_down()
        hass.data["pitterpatter_radar_rooms"] = {OFFICE: {"count": 1, "held": 0}}
        await house.core_up()
        assert bool(hass.data.get("pitterpatter_radar_rooms")) is not bool(disabled), "a late one's last word is kept a while"
        assert MOVED not in issues(hass)
        await house.core_down()

    asyncio.run(go())


def test_forgetting_a_thing_forgets_its_declined_pins(monkeypatch):
    monkeypatch.setattr(pitterpatter, "_auto_pin_declined", {"phone": [{}], "watch": [{}]})
    pitterpatter._forget_thing_state("phone")
    assert pitterpatter._auto_pin_declined == {"watch": [{}]}
    pitterpatter._set_truth_marks([])
    assert pitterpatter._auto_pin_declined == {}

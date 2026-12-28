"""The real core and the real Sextant: Radar: the radars are run by one of them, and by the one that should."""
import asyncio
import logging
import sys
import time
import types
from pathlib import Path

import pytest
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady

import sextant
from sextant import api, group_radar, hooks, storage, tuning_page, world
from sextant.const import ADDON_RADAR
from test_setup import _Entry, _full_hass

_ADDON = Path(__file__).resolve().parents[1] / "addons/sextant_radar"
sys.path += [str(_ADDON / "custom_components"), str(_ADDON / "tests")]
import sextant_radar as radar  # noqa: E402
from house import SPEC, office, state  # noqa: E402
from sextant_radar import engine, handover, resources  # noqa: E402
from sextant_radar.const import ENTITY_ID  # noqa: E402

_TAKE_OVER, _GIVE_BACK = handover.take_over, handover.give_back   # House stands in for both
OFFICE = ("Office Floor", "Office")


class Registry:
    """The entity registry's move, keeping the entry: its id is what the user's history and names hang on."""

    def __init__(self):
        self.entries = {ENTITY_ID: ("sextant", "entry-1")}

    def async_get_entity_id(self, domain, platform, unique_id):
        return next((e for e, (p, _) in self.entries.items() if p == platform), None)

    def async_update_entity_platform(self, entity_id, platform, *, new_config_entry_id):
        self.entries[entity_id] = (platform, new_config_entry_id)


async def _until(check, seconds=3.0):
    for _ in range(int(seconds / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not come to that")


class _AddOnEntry:
    entry_id, domain, disabled_by = "ra1", ADDON_RADAR, None
    state = ConfigEntryState.LOADED

    def __init__(self):
        self.unloads, self.unloaded, self.tasks, self.runtime_data = [], [], [], None

    def async_on_unload(self, fn):
        self.unloads.append(fn)

    def async_create_background_task(self, hass, coro, name):
        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task


class House:
    """Home Assistant with Sextant's entry, and Sextant: Radar's once it is installed."""

    def __init__(self, tmp_path, monkeypatch):
        self.core_entry = entry = _Entry()
        entry.domain, entry.state, entry.disabled_by = "sextant", ConfigEntryState.LOADED, None
        self.hass = hass = _full_hass(tmp_path, entry)
        self.owned, self.reloads, self.entry, self.sensor_fails = {"sextant": [entry]}, [], None, False
        hass.config_entries.async_entries = lambda domain=None, **_: list(self.owned.get(domain, []))
        hass.config_entries.async_schedule_reload = self.reloads.append
        hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))

        async def executor(fn, *args):
            return fn(*args)

        hass.async_add_executor_job = executor
        forward = hass.config_entries.async_forward_entry_setups

        async def forwarding(who, platforms):
            if who is self.core_entry:
                return await forward(who, platforms)
            who.runtime_data = None if self.sensor_fails else "ready"

        hass.config_entries.async_forward_entry_setups = forwarding

        async def nothing(*_args, **_kw):
            return None

        monkeypatch.setattr(sextant.panel_custom, "async_register_panel", nothing)
        monkeypatch.setattr(radar.requires, "read_manifest_version", lambda path: radar.MIN_SEXTANT)
        monkeypatch.setattr(radar.requires, "verdict", lambda *_: "ok")
        monkeypatch.setattr(radar.requires, "report", lambda hass, **kw: kw["state"] == "ok")
        monkeypatch.setattr(radar, "_clear_marketplace_restart", lambda hass: None)
        monkeypatch.setattr(radar.ir, "async_delete_issue", lambda *_: None)
        monkeypatch.setattr(radar.handover, "take_over", nothing)
        monkeypatch.setattr(radar.handover, "give_back", lambda hass: None)
        monkeypatch.setattr(resources, "async_load", nothing)
        monkeypatch.setattr(engine, "_find_radars", lambda hass: {})

    async def core_up(self):
        assert await sextant.async_setup_entry(self.hass, self.core_entry) is True

    async def core_down(self):
        assert await sextant.async_unload_entry(self.hass, self.core_entry) is True
        while self.core_entry.on_unload:
            self.core_entry.on_unload.pop()()

    def _changed(self, change):
        sextant.async_dispatcher_send(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change], self.entry)

    def install(self):
        self.entry = _AddOnEntry()
        self.owned[ADDON_RADAR] = [self.entry]
        self._changed("ADDED")

    async def add_on_up(self):
        assert await radar.async_setup_entry(self.hass, self.entry) is True

    async def add_on_down(self):
        assert await radar.async_unload_entry(self.hass, self.entry) is True
        while self.entry.unloads:
            self.entry.unloads.pop()()

    async def remove(self):
        """In Home Assistant's order: unload, the entry deleted, then async_remove_entry, whose error it only logs."""
        await self.add_on_down()
        self.owned.pop(ADDON_RADAR)
        try:
            await radar.async_remove_entry(self.hass, self.entry)
        except Exception:  # noqa: BLE001 - as ConfigEntry.async_remove does
            logging.getLogger(__name__).exception("Error calling entry remove callback")
        self._changed("REMOVED")

    def running(self) -> list[str]:
        """Who reads the radars now; the engine's rules must be the same one's."""
        task, state = self.hass.data.get("sextant_radar_task"), self.hass.data.get(ADDON_RADAR) or {}
        found = ["core"] if task and not task.cancelled else []
        found += ["add-on"] if state.get("loop") and not state["loop"].done() else []
        if self.hass.data["sextant"].get("api") is not None:
            owners = {"core": ["radar"], "add-on": [ADDON_RADAR]}
            assert list(sextant._engine.hooks["adjust_fix"]) == [o for who in found for o in owners[who]]
        return found


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC), {group: dict(rows) for group, rows in tuning_page.PAGE.items()}
    monkeypatch.setattr(api, "_failing", set())
    monkeypatch.setattr(world, "TICKS", dict(world.TICKS))   # the add-on's loop taps its own
    yield House(tmp_path, monkeypatch)
    sextant._engine.hooks = was[0]
    for table, before in ((sextant.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)
    engine.reset()


def test_installed_on_a_running_sextant_then_reloaded_and_removed(house):
    async def go():
        await house.core_up()
        assert house.running() == ["core"]
        house.install()
        assert house.running() == [], "the core lets go before the add-on starts, so they never overlap"
        await house.add_on_up()
        assert house.running() == ["add-on"]
        assert api.addon_hooks(house.hass) and sextant.addon_payload("positions")["radar_targets"] == []

        await house.add_on_down()
        assert house.running() == []
        await house.add_on_up()   # a reload of the add-on
        assert house.running() == ["add-on"] and house.reloads == []

        await house.core_down()   # a reload of Sextant, with the add-on up
        assert house.running() == ["add-on"]
        await asyncio.sleep(0)   # its loop passes a Sextant that is not there
        await house.core_up()
        assert house.running() == ["add-on"]

        await house.remove()
        # The rules are the core's again at once; its loop starts with the reload it asks for.
        assert house.reloads == ["entry-1"] and list(sextant._engine.hooks["adjust_fix"]) == ["radar"]
        assert "sextant_radar_task" not in house.hass.data and ADDON_RADAR not in house.hass.data
        await house.core_down()
        await house.core_up()   # the reload it asked for
        assert house.running() == ["core"]
        await house.core_down()

    asyncio.run(go())


def test_removal_after_the_entry_has_gone_hands_the_sensor_and_the_rooms_back(house, monkeypatch):
    registry = Registry()
    monkeypatch.setattr(radar.handover, "give_back", _GIVE_BACK)
    monkeypatch.setattr(handover, "er", types.SimpleNamespace(async_get=lambda hass: registry))

    async def go():
        await house.core_up()
        house.install()
        await house.add_on_up()
        registry.entries[ENTITY_ID] = (ADDON_RADAR, "ra1")
        house.hass.data["sextant_radar_rooms"] = {OFFICE: {"count": 1, "held": 0}}
        await house.remove()
        assert registry.entries == {ENTITY_ID: ("sextant", "entry-1")}
        assert not house.hass.data.get("sextant_radar_rooms")
        await house.core_down()

    asyncio.run(go())


def test_a_restart_with_it_installed_in_either_order(house):
    async def go():
        house.entry = _AddOnEntry()
        house.owned[ADDON_RADAR] = [house.entry]
        with pytest.raises(ConfigEntryNotReady):   # before Sextant: it waits, with nothing left behind
            await house.add_on_up()
        await house.core_up()
        assert house.running() == []
        await house.add_on_up()   # Home Assistant's next try
        assert house.running() == ["add-on"]
        await house.add_on_down()
        await house.core_down()

    asyncio.run(go())


def test_a_setup_that_fails_or_a_disable_leaves_neither_running(house):
    async def go():
        await house.core_up()
        house.install()
        house.sensor_fails = True
        with pytest.raises(ConfigEntryNotReady):
            await house.add_on_up()
        assert house.running() == [] and api.addon_hooks(house.hass) == []
        assert sextant.addon_payload("positions") == {"radar_targets": []}
        house.sensor_fails = False
        await house.add_on_up()   # the next try
        assert house.running() == ["add-on"]

        await house.add_on_down()
        house.entry.disabled_by, house.entry.state = "user", ConfigEntryState.NOT_LOADED
        house._changed("UPDATED")
        assert house.running() == [], "disabled, its group stays its own and nothing of it runs"
        await house.core_down()
        await house.core_up()
        assert house.running() == []
        house.owned.pop(ADDON_RADAR)   # removed while disabled
        house._changed("REMOVED")
        await house.core_down()
        await house.core_up()
        assert house.running() == ["core"]
        await house.core_down()

    asyncio.run(go())


def test_installed_while_sextant_starts(house, monkeypatch):
    """Before the core listens for entries, and after it has looked: only possible in a reload."""
    start = sextant._start_engine

    async def and_then(hass):
        await start(hass)
        house.entry = _AddOnEntry()
        house.owned[ADDON_RADAR] = [house.entry]

    monkeypatch.setattr(sextant, "_start_engine", and_then)

    async def go():
        await house.core_up()
        assert house.running() == []
        await house.add_on_up()
        assert house.running() == ["add-on"]
        await house.add_on_down()
        await house.core_down()

    asyncio.run(go())


def test_one_radar_through_install_reading_reloads_and_removal(house, monkeypatch):
    hass, registry = house.hass, Registry()
    states = {"sensor.t1x": state(0, "in"), "sensor.t1y": state(39.37, "in"), "sensor.t1s": state(0, "mph"),
              "binary_sensor.t1a": state("on")}
    hass.states.get = states.get
    monkeypatch.setattr(engine, "_find_radars", lambda hass: {"dev1": dict(SPEC)})
    monkeypatch.setattr(radar.handover, "take_over", _TAKE_OVER)
    monkeypatch.setattr(radar.handover, "give_back", _GIVE_BACK)
    monkeypatch.setattr(handover, "er", types.SimpleNamespace(async_get=lambda hass: registry))
    monkeypatch.setattr(radar, "ROOMS_KEEP_S", 0.6)
    monkeypatch.setattr(sextant, "apitricords", [])
    published, pushed = [], []
    publish = sextant._publish_rooms
    monkeypatch.setattr(sextant, "_publish_rooms",
                        lambda hass: (published.append(dict(hass.data.get("sextant_radar_rooms") or {})), publish(hass)))
    sextant.async_dispatcher_connect(hass, sextant.SIGNAL_BPS_UPDATE, pushed.append)

    def rooms():
        return hass.data.get("sextant_radar_rooms") or {}

    def targets():
        return [p["radar_targets"] for p in pushed if p.get("radar")]

    async def go():
        hass.data["sextant"] = {}
        await storage.save_layout(hass, {**office(), "tuning": {"mmwave_verify_s": 0.2, "mmwave_tick_s": 0.05}})
        await house.core_up()
        house.install()
        await house.add_on_up()
        assert registry.entries == {ENTITY_ID: ("sextant_radar", "ra1")}
        await _until(lambda: rooms().get(OFFICE, {}).get("count") == 1)
        assert targets()[-1][0]["cords"] == [500.0, 800.0]
        sextant.apitricords.append({"ent": "phone", "floor": "Office Floor", "raw": [520, 815], "cords": [520, 815],
                                    "updated": time.time(), "speed": 0.0})
        fix = sextant._engine.hooks["adjust_fix"][ADDON_RADAR]
        await _until(lambda: fix("phone", "Office Floor", storage.get_layout(hass)) is not None)
        assert fix("phone", "Office Floor", storage.get_layout(hass))["cords"] == [500.0, 800.0]

        await house.core_down()
        await asyncio.sleep(0.1)
        await house.core_up()
        assert rooms()[OFFICE]["count"] == 1, "a reload of Sextant does not empty the room"

        del published[:], pushed[:]
        await house.add_on_down()
        assert targets()[-1] == [], "the open pages stop drawing them"
        await house.add_on_up()
        await asyncio.sleep(0.4)
        assert rooms()[OFFICE]["count"] == 1 and all(p.get(OFFICE) for p in published), "nor does a reload of the add-on"

        await house.add_on_down()   # and one whose next setup never comes
        assert rooms()
        await _until(lambda: not rooms())

        await house.add_on_up()
        await _until(lambda: rooms())
        house.entry.disabled_by = "user"   # as Home Assistant marks it before the unload
        await house.add_on_down()
        assert not rooms(), "disabled, at once"

        house.entry.disabled_by = None
        await house.add_on_up()
        await _until(lambda: rooms())
        del pushed[:]
        await house.remove()
        assert not rooms() and targets()[-1] == []
        assert registry.entries == {ENTITY_ID: ("sextant", "entry-1")}
        await house.core_down()

    asyncio.run(go())


@pytest.mark.parametrize("disabled", [False, True])
def test_rooms_kept_over_a_reload_of_sextant_do_not_outlast_a_silent_add_on(house, monkeypatch, disabled):
    monkeypatch.setattr(sextant, "RADAR_ROOMS_KEEP_S", 0.05)

    async def go():
        await house.core_up()
        house.install()
        house.entry.disabled_by = "user" if disabled else None
        await house.core_down()
        house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
        await house.core_up()
        assert bool(house.hass.data.get("sextant_radar_rooms")) is not disabled
        await asyncio.sleep(0.15)
        assert not house.hass.data.get("sextant_radar_rooms")
        await house.core_down()

    asyncio.run(go())


def test_a_code_reload_of_sextant_keeps_the_add_on_s_word_on_the_rooms(house):
    async def go():
        await house.core_up()
        house.install()
        house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
        await house.core_down()
        await sextant._reset_runtime_state(house.hass)
        assert house.hass.data["sextant_radar_rooms"]

    asyncio.run(go())


def _timers():
    return group_radar._radar_still, group_radar._radar_last_pin, group_radar._radar_pet_claims, group_radar._room_presence_on


@pytest.mark.parametrize("core_is_up", [True, False])
def test_an_add_on_installed_takes_the_core_s_radar_timers_with_it(house, core_is_up):
    async def go():
        await house.core_up()
        if not core_is_up:
            await house.core_down()
        for table in _timers():
            table["x"] = 1.0
        group_radar._radar_tracker.tracks = [{"floor": "F"}]
        group_radar._radar_frame = {"t": 1.0, "targets": [{"floor": "F"}], "claims": {"phone": {}}}
        house.install()
        if not core_is_up:
            await house.core_up()
        assert not any(_timers())
        assert not group_radar._radar_tracker.tracks and not group_radar._radar_frame["claims"], "nor what it last saw"
        await house.core_down()

    asyncio.run(go())


def test_the_time_limit_on_the_kept_rooms_ends_with_the_core_and_with_a_new_answer(house):
    async def go():
        await house.core_up()
        house.install()
        await house.core_down()
        for end in ("answer", "unload"):
            house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
            await house.core_up()
            timer = house.hass.data["sextant_rooms_timer"]
            if end == "answer":
                sextant.radar_rooms(house.hass, {("F", "Den"): {"count": 2, "held": 0}})
                assert timer.cancelled()
            await house.core_down()
            assert timer.cancelled()

    asyncio.run(go())


def test_reloads_of_sextant_do_not_start_the_kept_rooms_time_again(house, monkeypatch):
    monkeypatch.setattr(sextant, "RADAR_ROOMS_KEEP_S", 0.3)

    async def go():
        await house.core_up()
        house.install()
        house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
        for _ in range(2):   # an entry reload, then a code reload
            await house.core_down()
            await house.core_up()
            await asyncio.sleep(0.1)
        await house.core_down()
        await sextant._reset_runtime_state(house.hass)
        await house.core_up()
        await asyncio.sleep(0.2)
        assert not house.hass.data["sextant_radar_rooms"]
        await house.core_down()

    asyncio.run(go())


def test_home_assistant_stopping_ends_the_wait_on_the_kept_rooms(house):
    async def go():
        stops = []
        house.hass.bus.async_listen_once = lambda event, cb: stops.append(cb)
        await house.core_up()
        house.install()
        await house.core_down()
        house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
        await house.core_up()
        timer = house.hass.data["sextant_rooms_timer"]
        for stop in [cb for cb in stops if cb.__name__ == "handle_homeassistant_stop"]:
            await stop(None)
        assert timer.cancelled()
        await house.core_down()

    asyncio.run(go())

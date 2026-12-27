"""The real core and the real Sextant Radar: the radars are run by one of them, and by the one that should."""
import asyncio
import sys
import types
from pathlib import Path

import pytest
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady

import sextant
from sextant import api, hooks, tuning_page
from sextant.const import ADDON_RADAR
from test_setup import _Entry, _full_hass

sys.path.append(str(Path(__file__).resolve().parents[1] / "addons/sextant_radar/custom_components"))
import sextant_radar as radar  # noqa: E402
from sextant_radar import engine, resources  # noqa: E402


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
    """Home Assistant with Sextant's entry, and Sextant Radar's once it is installed."""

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
        await self.add_on_down()
        await radar.async_remove_entry(self.hass, self.entry)
        self.owned.pop(ADDON_RADAR)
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


def test_a_sextant_set_up_again_keeps_no_room_the_radars_once_held(house):
    """Disabled with Sextant down, the add-on had nobody to take its word back from."""
    async def go():
        await house.core_up()
        house.install()
        await house.core_down()
        house.hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
        await house.core_up()
        assert not house.hass.data.get("sextant_radar_rooms")
        await house.core_down()

    asyncio.run(go())

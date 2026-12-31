"""Waiting for a usable PitterPatter, setting up, unloading and removing."""
import asyncio
import json
import types

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady

import pitterpatter_radar as radar
from house import SPEC, house, run
from pitterpatter_radar import engine, link, resources
from pitterpatter_radar.const import MIN_PITTERPATTER


class Entry:
    entry_id, state, disabled_by = "ra1", ConfigEntryState.SETUP_IN_PROGRESS, None

    def __init__(self):
        self.unloads, self.tasks, self.runtime_data = [], [], None

    def async_on_unload(self, fn):
        self.unloads.append(fn)

    def async_create_background_task(self, hass, coro, name):
        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task


def _setup_house(tmp_path, monkeypatch, *, on_disk=MIN_PITTERPATTER, parent=ConfigEntryState.LOADED):
    hass, core, _ = house(tmp_path)
    manifest = tmp_path / "custom_components" / "pitterpatter" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"version": on_disk}))
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))

    async def executor(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = executor
    entries = [] if parent is None else [types.SimpleNamespace(state=parent, entry_id="s1", disabled_by=None)]
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain, **kw: entries, async_forward_entry_setups=None,
                                                async_unload_platforms=None, async_schedule_reload=lambda i: None)

    async def forward(entry, platforms):
        entry.runtime_data = "ready"

    async def unload(entry, platforms):
        return True

    hass.config_entries.async_forward_entry_setups, hass.config_entries.async_unload_platforms = forward, unload
    hass.bus.async_listen = lambda event, fn: lambda: None
    reports = []
    monkeypatch.setattr(radar.requires, "report", lambda hass, **kw: reports.append(kw) or kw["state"] == "ok")
    monkeypatch.setattr(radar, "async_dispatcher_connect", lambda hass, signal, fn: lambda: None)
    monkeypatch.setattr(radar, "_clear_marketplace_restart", lambda hass: None)

    async def nothing(*args):
        return None

    monkeypatch.setattr(radar.handover, "take_over", nothing)
    monkeypatch.setattr(resources, "async_load", nothing)
    return hass, core, reports


@pytest.mark.parametrize("change,state", [
    ({"parent": None}, "missing"),
    ({"release": "2026.1.1", "on_disk": "2026.1.1"}, "too_old"),
    ({"release": "2026.1.1"}, "not_loaded"),
    ({"interface": 2}, "too_new"),
    ({"no_radar_interface": True}, "not_loaded"),
    ({"no_radar_interface": True, "on_disk": "2026.1.1"}, "too_old"),
])
def test_it_waits_for_a_pitterpatter_it_can_use(tmp_path, monkeypatch, change, state):
    hass, core, reports = _setup_house(tmp_path, monkeypatch, **{k: v for k, v in change.items() if k in ("on_disk", "parent")})
    core.release, core.interface = change.get("release", MIN_PITTERPATTER), change.get("interface", 1)
    if change.get("no_radar_interface"):
        monkeypatch.setattr(link, "NEEDS", (*link.NEEDS, "not_there"))
    with pytest.raises(ConfigEntryNotReady):
        run(radar.async_setup_entry(hass, Entry()))
    assert reports[-1]["state"] == state and core.commands == {} and core.adjusters == []


def test_set_up_and_unload(tmp_path, monkeypatch):
    hass, core, _ = _setup_house(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "_find_radars", lambda h: {"dev1": dict(SPEC)})   # setup forgets the radars it had
    entry = Entry()

    async def go():
        assert await radar.async_setup_entry(hass, entry) is True
        assert set(core.commands) == {"pitterpatter/radar/devices", "pitterpatter/radar/targets"}
        assert len(core.adjusters) == len(core.forgets) == len(core.moves) == len(core.payloads) == 1
        await asyncio.sleep(0.05)   # the loop reads the house
        assert core.rooms and core.payloads[0]("positions")["radar_targets"]
        assert await radar.async_unload_entry(hass, entry) is True
        assert all(t.done() for t in entry.tasks)

    run(go())
    assert core.commands == {} and core.adjusters == core.forgets == core.moves == core.payloads == []
    assert core.pushed[-1] == [], "the open pages stop drawing them"
    assert core.rooms[-1], "a plain unload is a reload: the rooms keep their answer for now"


def test_a_disabled_entry_takes_its_word_on_the_rooms_with_it(tmp_path, monkeypatch):
    hass, core, _ = _setup_house(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "_find_radars", lambda h: {"dev1": dict(SPEC)})
    entry = Entry()

    async def go():
        assert await radar.async_setup_entry(hass, entry) is True
        await asyncio.sleep(0.05)
        entry.disabled_by = "user"
        assert await radar.async_unload_entry(hass, entry) is True

    run(go())
    assert core.rooms[-1] == {}


def test_a_sensor_that_fails_leaves_nothing_behind(tmp_path, monkeypatch):
    hass, core, _ = _setup_house(tmp_path, monkeypatch)

    async def fails(entry, platforms):
        return None

    hass.config_entries.async_forward_entry_setups = fails
    with pytest.raises(ConfigEntryNotReady):
        run(radar.async_setup_entry(hass, Entry()))
    assert core.commands == {} and core.adjusters == [] and "pitterpatter_radar" not in hass.data


def test_removing_gives_the_sensor_back(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)
    done = []
    monkeypatch.setattr(radar.ir, "async_delete_issue", lambda h, d, i: done.append(i))
    monkeypatch.setattr(radar.handover, "give_back", lambda h: done.append("given"))
    run(radar.async_remove_entry(hass, Entry()))
    assert done == ["needs_pitterpatter", "given"]


def test_an_unload_after_pitterpatter_went_older_still_ends_cleanly(tmp_path, monkeypatch):
    hass, core, _ = _setup_house(tmp_path, monkeypatch)
    entry = Entry()

    async def go():
        assert await radar.async_setup_entry(hass, entry) is True
        hass.data["pitterpatter"] = {"api": types.SimpleNamespace(interface=1)}   # a release with none of the radar calls
        assert await radar.async_unload_entry(hass, entry) is True

    run(go())


def test_a_sensor_that_will_not_go_does_not_keep_the_registry_entry(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)
    done = []
    monkeypatch.setattr(radar.ir, "async_delete_issue", lambda h, d, i: None)
    monkeypatch.setattr(radar.handover, "give_back", lambda h: done.append("given"))

    async def fails():
        raise RuntimeError("its first removal's error")

    hass.data["pitterpatter_radar_sensor"] = types.SimpleNamespace(async_remove=fails)
    run(radar.async_remove_entry(hass, Entry()))
    assert done == ["given"]


def test_a_setup_cancelled_after_the_sensor_keeps_no_reference_to_it(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)

    async def cancelled(entry, platforms):
        hass.data["pitterpatter_radar_sensor"] = object()
        raise asyncio.CancelledError

    hass.config_entries.async_forward_entry_setups = cancelled
    with pytest.raises(asyncio.CancelledError):
        run(radar.async_setup_entry(hass, Entry()))
    assert "pitterpatter_radar_sensor" not in hass.data


def test_a_stop_that_fails_still_gives_the_sensor_back(tmp_path, monkeypatch, caplog):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)
    done = []
    monkeypatch.setattr(radar.ir, "async_delete_issue", lambda h, d, i: None)
    monkeypatch.setattr(radar.handover, "give_back", lambda h: done.append("given"))

    async def fails(hass):
        raise RuntimeError("stop failed")

    monkeypatch.setattr(radar, "_stop", fails)
    hass.data["pitterpatter_radar"] = {}
    run(radar.async_remove_entry(hass, Entry()))
    assert done == ["given"] and "stop failed" in caplog.text


def test_a_clear_of_the_rooms_that_fails_still_gives_the_sensor_back(tmp_path, monkeypatch, caplog):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)
    done = []
    monkeypatch.setattr(radar.ir, "async_delete_issue", lambda h, d, i: None)
    monkeypatch.setattr(radar.handover, "give_back", lambda h: done.append("given"))

    def fails(hass):
        raise RuntimeError("clear failed")

    monkeypatch.setattr(radar, "_clear_rooms", fails)
    run(radar.async_remove_entry(hass, Entry()))
    assert done == ["given"] and "clear failed" in caplog.text


def test_a_cancelled_removal_is_let_through(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)
    done = []
    monkeypatch.setattr(radar.ir, "async_delete_issue", lambda h, d, i: None)
    monkeypatch.setattr(radar.handover, "give_back", lambda h: done.append("given"))

    async def cancelled():
        raise asyncio.CancelledError

    hass.data["pitterpatter_radar_sensor"] = types.SimpleNamespace(async_remove=cancelled)
    with pytest.raises(asyncio.CancelledError):
        run(radar.async_remove_entry(hass, Entry()))
    assert done == []


def test_a_remover_that_fails_still_ends_the_loop(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)

    def fails():
        raise RuntimeError("remover failed")

    async def go():
        loop = asyncio.ensure_future(asyncio.sleep(60))
        hass.data["pitterpatter_radar"] = {"loop": loop, "removers": [fails]}
        with pytest.raises(RuntimeError):
            await radar._stop(hass)
        await asyncio.sleep(0)
        assert loop.cancelled()

    run(go())


def test_a_stop_cancelled_while_it_waits_for_the_loop_stays_cancelled(tmp_path, monkeypatch):
    hass, _core, _ = _setup_house(tmp_path, monkeypatch)

    async def slow_to_end():
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)

    async def go():
        hass.data["pitterpatter_radar"] = {"loop": asyncio.ensure_future(slow_to_end())}
        await asyncio.sleep(0)
        stopping = asyncio.ensure_future(radar._stop(hass))
        await asyncio.sleep(0.01)
        stopping.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopping

    run(go())


def test_reloads_do_not_start_the_kept_answer_s_time_again(tmp_path):
    hass, _core, _ = house(tmp_path)

    async def go():
        radar._clear_rooms_later(hass)
        first = hass.data[radar.ROOMS_UNTIL]
        radar._clear_rooms_later(hass)
        assert hass.data[radar.ROOMS_UNTIL] is first and not first.cancelled()
        first.cancel()

    run(go())


@pytest.mark.parametrize("how", ["a remover raises", "it is cancelled while waiting"])
def test_a_stop_that_goes_wrong_still_lets_go(tmp_path, how):
    hass, core, _ = house(tmp_path)

    def boom():
        raise RuntimeError

    async def slow():
        try:
            await asyncio.sleep(9)
        except asyncio.CancelledError:
            await asyncio.sleep(0.05)
            raise

    async def go():
        task = asyncio.get_running_loop().create_task(slow())
        await asyncio.sleep(0)
        hass.data[radar.DOMAIN] = {"loop": task, "removers": [boom] if how == "a remover raises" else []}
        stop = asyncio.get_running_loop().create_task(radar._stop(hass))
        await asyncio.sleep(0.01)
        stop.cancel()
        with pytest.raises((RuntimeError, asyncio.CancelledError)):
            await stop
        assert core.pushed[-1] == [] and core.rooms[-1] == {}
        await asyncio.wait([task])

    run(go())

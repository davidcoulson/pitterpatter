"""Setup and unload round trip (pitterpatter.async_setup_entry / async_unload_entry).

Everything the integration wires at start is asserted from the outside: the
HTTP views, the services in services.yaml, every websocket command, the panel
at its per-release URL, the tracking task and the stop hook; then that unload
takes it all down and a second setup works on the same hass.
"""
import asyncio
import re
import types
from pathlib import Path

import pytest

import pitterpatter
from homeassistant.core import CoreState
from pitterpatter import ws
from pitterpatter import storage as st
from pitterpatter.const import ADDON_SERVICES

from conftest import make_hass


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class _Task:
    def __init__(self, coro):
        self.coro, self.cancelled = coro, False

    def cancel(self):
        self.cancelled = True
        self.coro.close()


class _Entry:
    entry_id = "entry-1"
    options = {}

    def __init__(self):
        self.forwarded, self.unloaded, self.on_unload = [], [], []
        self.data = {}

    def add_update_listener(self, fn):
        return lambda: None

    def async_on_unload(self, fn):
        self.on_unload.append(fn)

    def async_create_background_task(self, hass, coro, name):
        """Started at once, as Home Assistant does, and dropped at its first real wait."""
        try:
            coro.send(None)
        except StopIteration:
            return
        coro.close()


def _full_hass(tmp_path, entry):
    hass = make_hass(tmp_path)
    hass.is_running = True
    hass.state = CoreState.running
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [], async_remove=lambda eid: None, get=lambda eid: None)
    hass.http = types.SimpleNamespace(views=[], register_view=lambda v: hass.http.views.append(v))
    hass.services = types.SimpleNamespace(registered=[], async_register=lambda domain, name, *a, **k: hass.services.registered.append((domain, name)),
                                          has_service=lambda domain, name: False)
    hass.bus = types.SimpleNamespace(listeners=[], async_listen_once=lambda event, cb: hass.bus.listeners.append(event),
                                     async_listen=lambda event, cb: (hass.bus.listeners.append(event) or (lambda: None)),
                                     async_fire=lambda event, data=None: None)
    hass.tasks = []
    hass.async_create_task = lambda coro: (hass.tasks.append(_Task(coro)) or hass.tasks[-1])

    async def forward(e, platforms):
        entry.forwarded.append(list(platforms))

    async def unload_platforms(e, platforms):
        entry.unloaded.append(list(platforms))
        return True

    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [entry] if domain == "pitterpatter" else [], async_forward_entry_setups=forward,
                                                async_unload_platforms=unload_platforms)
    return hass


def _service_names():
    text = (Path(__file__).resolve().parents[1] / "custom_components" / "pitterpatter" / "services.yaml").read_text()
    return sorted(re.findall(r"^([a-z_]+):", text, re.M))


def test_setup_and_unload_round_trip(tmp_path, monkeypatch):
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    captured = {}

    async def register_panel(_hass, **kw):
        captured.update(kw)

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", register_panel)
    loaded = []   # what every page of the frontend loads
    def add_url(_hass, url):
        assert "PitterPatterFrontendView" in {v.__class__.__name__ for v in hass.http.views}, "a page would get a 404"
        loaded.append(url)

    monkeypatch.setattr(pitterpatter, "add_extra_js_url", add_url)
    monkeypatch.setattr(pitterpatter, "remove_extra_js_url", lambda _hass, url: loaded.remove(url))
    # A layout saved before start must be what the loop sees after it.
    hass.data["pitterpatter"] = {}
    run(st.save_layout(hass, {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}], "tuning": {}}))

    assert run(pitterpatter.async_setup_entry(hass, entry)) is True
    assert entry.forwarded == [["sensor", "binary_sensor", "switch", "device_tracker", "button"]]
    assert {v.__class__.__name__ for v in hass.http.views} == {
        "PitterPatterFrontendView", "PitterPatterMapImageView", "PitterPatterSaveAPIText", "PitterPatterUploadThingIconAPI",
        "PitterPatterCordsAPI", "PitterPatterSelfTestAPI"}
    # The five calibration services are made when PitterPatter: Calibration answers them (test_core_drops_calibration).
    assert sorted(name for domain, name in hass.services.registered if domain == "pitterpatter") == [
        name for name in _service_names() if name not in ADDON_SERVICES]
    handlers = [n for n in dir(ws) if n.startswith("ws_")]
    assert len(hass.data["_ws_commands"]) == len(handlers) + 1  # + the subscription
    assert captured["frontend_url_path"] == "pitterpatter" and captured["webcomponent_name"] == "pitterpatter-panel"
    # The version on disk, not the one Home Assistant cached at start (the stub says 9.9.9-test).
    assert captured["module_url"] == f"/pitterpatter/v/{pitterpatter._CODE_VERSION}/pitterpatter-panel.js"
    assert ws.RUNNING_VERSION == pitterpatter._CODE_VERSION
    assert loaded == [f"/pitterpatter/v/{pitterpatter._CODE_VERSION}/pitterpatter-{name}.js" for name in ("icons", "feedback-card")], "no dashboard resource needed"
    assert all((pitterpatter.FRONTEND_PATH / url.rsplit("/", 1)[1]).is_file() for url in loaded)
    assert st.get_layout(hass)["floor"][0]["name"] == "F"
    assert hass.data["pitterpatter_update_task"] is hass.tasks[-1] and not hass.tasks[-1].cancelled
    assert "homeassistant_stop" in hass.bus.listeners
    assert "state_changed" not in hass.bus.listeners   # pitterpatter_vacuums' alone
    assert (tmp_path / "pitterpatter_maps").is_dir() and (tmp_path / "www" / "pitterpatter_icons").is_dir()

    # A second setup on a running instance is a no-op, not a double registration.
    assert run(pitterpatter.async_setup(hass, {})) is True
    assert len(hass.http.views) == 6 and len(hass.data["_ws_commands"]) == len(handlers) + 1

    hass.data["pitterpatter_trackers"], hass.data["pitterpatter_tracker_add"] = {"jack": object()}, object()   # as the tracker platform leaves them
    assert run(pitterpatter.async_unload_entry(hass, entry)) is True
    assert entry.unloaded == [["sensor", "binary_sensor", "switch", "device_tracker", "button"]] and len(entry.on_unload) == 6   # the icon set's and the feedback card's modules, options, config entry changes, Bermuda reload, Home Assistant started and Marketplace repair listeners
    assert hass.tasks[-1].cancelled
    for undo in entry.on_unload[:2]:
        undo()
    assert loaded == []
    for key in ("pitterpatter_initialized", "pitterpatter_sensors", "pitterpatter_add_entities", "pitterpatter_update_task",
                "pitterpatter_trackers", "pitterpatter_tracker_add"):
        assert key not in hass.data

    # And it comes back after an unload (a reload from the options flow).
    assert run(pitterpatter.async_setup(hass, {})) is True
    assert hass.data["pitterpatter_initialized"] and not hass.tasks[-1].cancelled
    hass.tasks[-1].cancel()


def test_a_rollback_stops_what_the_failed_setup_started(tmp_path, monkeypatch):
    """Home Assistant never unloads a failed setup, so its loops would publish beside the restored code's."""
    State = pitterpatter.ConfigEntryState
    entry = _Entry()
    entry.title, entry.state = "PitterPatter", State.NOT_LOADED
    hass = _full_hass(tmp_path, entry)
    unsubs = ("pitterpatter_state_listener_unsub", "pitterpatter_bermuda_listener_unsub", "pitterpatter_bermuda_retry_unsub", "pitterpatter_started_unsub")
    setups, stopped, broken = [], [], []

    async def forward(e, platforms):   # what the sensor platform leaves, and a start event still waited for
        setups.append(len(setups))
        for key in unsubs:
            hass.data[key] = lambda key=key, n=setups[-1]: stopped.append((n, key))

    async def unload_platform(e, platform):
        return True

    async def moved_calibration(_hass):   # the last step of setup, after the loops have started
        if broken:
            raise RuntimeError(broken.pop())

    async def setup(entry_id):   # as Home Assistant does it: the callbacks run after a failure too
        try:
            await pitterpatter.async_setup_entry(hass, entry)
            entry.state = State.LOADED
        except RuntimeError:
            while entry.on_unload:
                entry.on_unload.pop()()
            entry.state = State.SETUP_ERROR

    async def unload(entry_id):   # and the integration is asked only when it was loaded
        if entry.state is State.LOADED:
            assert await pitterpatter.async_unload_entry(hass, entry)
        entry.state = State.NOT_LOADED
        return True

    async def nothing(*_a, **_kw):
        pass

    async def found(_hass):
        return {"pitterpatter": "new"}

    entries = hass.config_entries
    entries.async_entries = lambda domain, **_kw: [entry] if domain == "pitterpatter" else []
    entries.async_loaded_entries = lambda domain: [entry] if domain == "pitterpatter" and entry.state is State.LOADED else []
    entries.async_forward_entry_setups, entries.async_forward_entry_unload = forward, unload_platform
    entries.async_setup, entries.async_unload = setup, unload
    hass.async_add_import_executor_job = nothing
    hass.data.update({"pitterpatter": {}, pitterpatter.DATA_INTEGRATIONS: {"pitterpatter": "old"}})
    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(pitterpatter, "_check_moved_calibration", moved_calibration)
    monkeypatch.setattr(pitterpatter, "async_get_custom_components", found)
    monkeypatch.setattr(pitterpatter, "async_invalidate_translations", lambda _hass, domains: None)
    # The module under test stands in for the old and the new code.
    monkeypatch.setattr(pitterpatter, "_forget_code", lambda *a: ["the old code"])
    monkeypatch.setattr(pitterpatter, "_restore_code", lambda *a: None)

    async def scenario():
        await st.save_layout(hass, {"floor": [], "tuning": {}})
        await setup("entry-1")
        broken.append("the new code is broken")
        with pytest.raises(pitterpatter.HomeAssistantError, match="previous code is running again"):
            await pitterpatter._reload_code_once(hass)

    run(scenario())
    try:
        assert entry.state is State.LOADED and setups == [0, 1, 2]
        assert [t.cancelled for t in hass.tasks] == [True, True, False]   # one loop a setup
        assert hass.data["pitterpatter_update_task"] is hass.tasks[-1]
        assert stopped == [(n, key) for n in (0, 1) for key in unsubs]
    finally:
        for task in hass.tasks:
            task.cancel()


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
@pytest.mark.parametrize("where", ["_start_layout", "_check_moved_calibration", "_clear_restart_if_same_code"])
def test_a_failed_setup_leaves_nothing_behind_and_the_next_try_starts(tmp_path, monkeypatch, where, error):
    """Before the loops start, after them, and after the add-ons' object is there. The flag it left made every
    later try return early, set up but never positioning, with the first try's loops and entities beside it."""
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    panels, unloaded, saves, broken = hass.data.setdefault("frontend_panels", {}), [], [], [error("no luck")]
    listening = hass.bus.listeners

    async def register_panel(_hass, **kw):
        panels["pitterpatter"] = kw

    async def unload_platform(e, platform):
        unloaded.append(platform)
        return True

    real, real_save = getattr(pitterpatter, where), pitterpatter._save_runtime

    async def step(*a, **kw):
        if broken:
            raise broken.pop()
        return await real(*a, **kw)

    async def save(*a, **kw):
        saves.append(a)
        return await real_save(*a, **kw)

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", register_panel)
    monkeypatch.setattr(pitterpatter, "async_remove_panel", lambda _hass, name: panels.pop(name))
    monkeypatch.setattr(pitterpatter, where, step)
    monkeypatch.setattr(pitterpatter, "_save_runtime", save)
    hass.config_entries.async_forward_entry_unload = unload_platform
    hass.data["pitterpatter"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))

    with pytest.raises(error, match="no luck"):
        run(pitterpatter.async_setup_entry(hass, entry))
    assert all(task.cancelled for task in hass.tasks)
    assert unloaded == list(pitterpatter._PLATFORMS) and panels == {} and "api" not in hass.data["pitterpatter"]
    assert not {"pitterpatter_initialized", "pitterpatter_sensors", "pitterpatter_update_task"} & set(hass.data)
    assert saves == []   # it may not have read the saved state yet: writing then would replace it with nothing

    started = len(hass.tasks)
    assert run(pitterpatter.async_setup_entry(hass, entry)) is True
    assert len(hass.tasks) == started + 1 and not any(task.cancelled for task in hass.tasks[started:])
    assert "pitterpatter" in panels and "api" in hass.data["pitterpatter"]
    assert listening.count("homeassistant_stop") == 2   # the save and the loops' stop, once each over both tries
    run(pitterpatter.async_unload_entry(hass, entry))


@pytest.mark.parametrize("case", ["as imported", "a newer download", "a requirement waits for a restart"])
def test_setup_notes_the_files_it_runs_from(tmp_path, monkeypatch, case):
    """reload_code compares them: not noted, it does the whole reload."""
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    monkeypatch.setattr(ws, "RUNNING_CODE", None)
    monkeypatch.setattr(ws, "RUNNING_FILES", None)
    if case == "a newer download":
        monkeypatch.setattr(pitterpatter, "_CODE_VERSION", "older")
    elif case == "a requirement waits for a restart":
        hass.data["pitterpatter_started_requirements"] = "older"
    hass.data["pitterpatter"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))
    assert run(pitterpatter.async_setup_entry(hass, entry)) is True
    files = ws.files_signature(Path(pitterpatter.__file__).parent)
    assert files and ws.RUNNING_FILES == (files if case == "as imported" else None)
    run(pitterpatter.async_unload_entry(hass, entry))


def test_one_failing_step_does_not_stop_the_rest_of_the_clean_up(tmp_path, caplog):
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    cancelled, tried = [], []

    class Loop:
        def cancel(self):
            cancelled.append(True)

    def stop_listening():
        raise RuntimeError("stuck")

    async def unload_platform(e, platform):
        tried.append(platform)
        return False

    hass.config_entries.async_forward_entry_unload = unload_platform
    hass.data.update({"pitterpatter_initialized": True, "pitterpatter_update_task": Loop(),
                      "pitterpatter_state_listener_unsub": stop_listening})
    run(pitterpatter._undo_setup(hass, entry))
    assert len(cancelled) == 1 and tried == list(pitterpatter._PLATFORMS) and "pitterpatter_initialized" not in hass.data
    assert "did not unload" in caplog.text   # entities may be left: the log says to restart


@pytest.mark.parametrize("order", ["reload", "component first", "start", "start before the entry is done"])
def test_no_cycle_runs_before_the_add_ons_object_is_there(tmp_path, monkeypatch, order):
    """An add-on's hooks are attached first, and answer nothing without it: a cycle in between saw no Wi-Fi, say."""
    entry, seen, ready = _Entry(), [], []
    hass = _full_hass(tmp_path, entry)
    hass.is_running = not order.startswith("start")
    hass.bus.async_listen_once = lambda event, cb: ready.append(cb) if event == "homeassistant_started" else None
    forward = hass.config_entries.async_forward_entry_setups

    async def nothing(*_a, **_kw):
        pass

    async def slow_platforms(*a):
        await forward(*a)
        if order == "start before the entry is done":
            await ready.pop()(None)

    async def load(_hass):
        seen.append(("layout", pitterpatter.api_mod.get(hass) is not None))

    async def loop(_hass):
        seen.append(("loop", pitterpatter.api_mod.get(hass) is not None))

    def create_task(coro):   # begun at once, as Home Assistant does
        with pytest.raises(StopIteration):
            coro.send(None)
        return types.SimpleNamespace(cancel=lambda: None)

    async def scenario():
        if order != "reload":   # Home Assistant sets the component up, then its entry; reload_code only the entry
            assert await pitterpatter.async_setup(hass, {}) is True
        assert await pitterpatter.async_setup_entry(hass, entry) is True
        for started in ready:
            await started(None)

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(pitterpatter, "_start_layout", load)
    monkeypatch.setattr(pitterpatter, "update_tracked_entities", loop)
    hass.async_create_task, hass.config_entries.async_forward_entry_setups = create_task, slow_platforms
    hass.data["pitterpatter"] = {}
    run(scenario())
    # At a start of Home Assistant the entry is done first, and the add-ons wait for that alone.
    assert seen == [("layout", order == "start"), ("loop", True)]
    run(pitterpatter.async_unload_entry(hass, entry))
    assert pitterpatter.api_mod.get(hass) is None


@pytest.mark.parametrize("wakes", ["during the unload", "after it"])
def test_a_start_that_outlasts_the_unload_starts_nothing(tmp_path, monkeypatch, wakes):
    """Home Assistant has just started and PitterPatter is unloaded while it reads its layout."""
    entry, ready = _Entry(), []
    hass = _full_hass(tmp_path, entry)
    hass.is_running = False
    hass.bus.async_listen_once = lambda event, cb: ready.append(cb) if event == "homeassistant_started" else None

    async def nothing(*_a, **_kw):
        pass

    async def scenario():
        assert await pitterpatter.async_setup_entry(hass, entry) is True
        loading, loaded, late, real = asyncio.Event(), asyncio.Event(), [], pitterpatter._save_runtime

        async def load(_hass):
            loading.set()
            await loaded.wait()

        async def save(*a, **kw):
            if wakes == "during the unload":
                loaded.set()
                await late[0]
            return await real(*a, **kw)

        monkeypatch.setattr(pitterpatter, "_start_layout", load)
        monkeypatch.setattr(pitterpatter, "_save_runtime", save)
        late.append(asyncio.ensure_future(ready[0](None)))
        await loading.wait()
        assert await pitterpatter.async_unload_entry(hass, entry)
        loaded.set()
        await late[0]

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
    hass.data["pitterpatter"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))
    run(scenario())
    assert pitterpatter.api_mod.get(hass) is None and hass.tasks == []


def test_a_component_set_up_that_is_cancelled_leaves_no_object(tmp_path, monkeypatch):
    """Home Assistant has no entry to unload then: nobody else would take it back, nor the loops."""
    hass = _full_hass(tmp_path, _Entry())

    async def nothing(*_a, **_kw):
        pass

    async def cancelled(_hass):
        raise asyncio.CancelledError

    monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(pitterpatter, "_check_moved_calibration", cancelled)
    hass.data["pitterpatter"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))
    with pytest.raises(asyncio.CancelledError):
        run(pitterpatter.async_setup(hass, {}))
    assert pitterpatter.api_mod.get(hass) is None and len(hass.tasks) == 1 and all(task.cancelled for task in hass.tasks)

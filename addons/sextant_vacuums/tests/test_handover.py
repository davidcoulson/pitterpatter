"""The vacuums change hands between the running core and the add-on, both ways: always one of them at work, never two."""
import asyncio
import importlib.util
import logging
import sys
import types

import pytest
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send

import sextant
import sextant_vacuums as addon
from conftest import REPO
from sextant import api, group_vacuums, hooks
from sextant import storage as st
from sextant_vacuums import vacuums
from sextant_vacuums.const import DOMAIN, MIN_SEXTANT

_spec = importlib.util.spec_from_file_location("the_core_s_test_setup", REPO / "tests/test_setup.py")
_core_setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_core_setup)

_ROOM = {"entity_id": "Den", "poly": True, "cords": [{"x": 0, "y": 0}, {"x": 500, "y": 0}, {"x": 500, "y": 500}, {"x": 0, "y": 500}]}
LAYOUT = {"floor": [{"name": "G", "scale": 100.0, "receivers": [], "subzones": [], "zones": [_ROOM]}],
          "robots": {"vacuum.rocky": {"floor": "G", "dock_map": [1000.0, 1000.0], "fit": {"rms_m": 0.4, "transform": {
              "scale": 0.1, "theta": 0.0, "reflect": False, "tx": 0.0, "ty": 0.0}}}}}


class _AddOnEntry(_core_setup._Entry):
    entry_id, domain, disabled_by = "vac", DOMAIN, None
    state = ConfigEntryState.NOT_LOADED


class House:
    """Home Assistant with the real core and the real add-on, and what it does around their entries."""

    def __init__(self, tmp_path):
        self.core_entry, self.entry = _core_setup._Entry(), _AddOnEntry()
        self.core_entry.domain, self.core_entry.disabled_by, self.core_entry.state = "sextant", None, ConfigEntryState.NOT_LOADED
        self.hass = hass = _core_setup._full_hass(tmp_path, self.core_entry)
        self.entries, self.timers, self.sources, self.reloads = [self.core_entry], [], [], []
        hass.config_entries.async_entries = lambda domain, *a, **k: [e for e in self.entries if e.domain == domain]
        hass.config_entries.async_schedule_reload = self.reloads.append

        async def serve(configs):
            pass

        hass.http.async_register_static_paths = serve
        listen = hass.bus.async_listen
        hass.bus.async_listen = lambda event, target: (self._among(self.sources, target) if event == "state_changed"
                                                       else listen(event, target))
        state = types.SimpleNamespace(state="docked", attributes={})
        hass.states.get = lambda entity_id: state if entity_id == "vacuum.rocky" else None
        asyncio.run(st.save_layout(hass, LAYOUT))
        hass.data.pop("sextant", None)
        self.release = None

    @staticmethod
    def _among(targets, target):
        targets.append(target)
        return lambda: targets.remove(target)

    def every(self, _hass, target, _interval):
        return self._among(self.timers, target)

    def _said(self, change, entry):
        async_dispatcher_send(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change], entry)

    def start_core(self):
        asyncio.run(sextant.async_setup_entry(self.hass, self.core_entry))
        self.hass.data["sextant"]["api"].release = MIN_SEXTANT   # the checkout's manifest says 0.0.0 or an older one
        self.core_entry.state = ConfigEntryState.LOADED

    def stop_core(self):
        asyncio.run(sextant.async_unload_entry(self.hass, self.core_entry))
        self._after(self.core_entry)

    def _after(self, entry):
        while entry.on_unload:
            entry.on_unload.pop()()
        entry.state = ConfigEntryState.NOT_LOADED

    def add(self):
        self.entries.append(self.entry)
        self._said("ADDED", self.entry)
        self.set_up()

    def set_up(self):
        try:
            asyncio.run(addon.async_setup_entry(self.hass, self.entry))
        except BaseException as e:
            self._after(self.entry)
            self.entry.state = ConfigEntryState.SETUP_RETRY if isinstance(e, ConfigEntryNotReady) else ConfigEntryState.SETUP_ERROR
            self._said("UPDATED", self.entry)
            raise
        self.entry.state = ConfigEntryState.LOADED
        self._said("UPDATED", self.entry)

    def unload(self):
        asyncio.run(addon.async_unload_entry(self.hass, self.entry))
        self._after(self.entry)
        self._said("UPDATED", self.entry)

    def remove(self, unload=True):
        if unload:
            self.unload()
        asyncio.run(addon.async_remove_entry(self.hass, self.entry))
        self.entries.remove(self.entry)
        self._said("REMOVED", self.entry)

    def at_work(self):
        """Whose loops there are: ("timer" or "source", package) of each."""
        def owners(targets):
            return [t.__module__.partition(".")[0] for t in targets if t.__module__ in (vacuums.__name__, group_vacuums.__name__)]
        assert owners(self.timers) == owners(self.sources)
        return owners(self.timers)

    def tick(self):
        """The vacuum's row after one pass of whoever is at work, from none at all."""
        sextant.apitricords[:] = []
        for target in [t for t in self.timers if t.__module__ in (vacuums.__name__, group_vacuums.__name__)]:
            asyncio.run(target(None))
        return [{k: v for k, v in r.items() if k != "updated"} for r in sextant.apitricords if r["ent"] == "vacuum_rocky"]

    def things(self):
        return hooks.things(sextant._engine.hooks, st.get_layout(self.hass))


@pytest.fixture
def house(tmp_path, monkeypatch):
    async def register_panel(_hass, **_kw):
        pass

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    monkeypatch.setattr(sextant, "apitricords", [])
    made = House(tmp_path)
    monkeypatch.setattr(sys.modules["homeassistant.helpers.event"], "async_track_time_interval", made.every)
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC)
    yield made
    sextant._engine.hooks = was[0]
    sextant.TUNING_SPEC.clear()
    sextant.TUNING_SPEC.update(was[1])
    vacuums._robot_state.clear()
    group_vacuums._robot_state.clear()


def test_installed_and_removed_with_the_core_running(house):
    house.start_core()
    assert house.at_work() == ["sextant"]
    (by_the_core,) = house.tick()
    assert by_the_core["zone"] == "Den" and by_the_core["cords"] == [100.0, 100.0]

    house.add()
    assert house.at_work() == [DOMAIN] and house.things() == {"vacuum_rocky": True}
    assert house.tick() == [by_the_core], "the same row, whoever makes it"

    house.remove()
    assert house.at_work() == [] and house.reloads == ["entry-1"], "the core takes them back in the reload it asks for"
    house.stop_core()
    house.start_core()
    assert house.at_work() == ["sextant"] and house.tick() == [by_the_core]
    assert DOMAIN not in house.hass.data and api.addon_hooks(house.hass) == []


def test_at_a_start_with_the_add_on_first_it_waits_and_the_core_leaves_the_vacuums_alone(house):
    house.entries.append(house.entry)
    with pytest.raises(ConfigEntryNotReady):
        house.set_up()
    assert house.at_work() == [] and DOMAIN not in house.hass.data
    house.start_core()
    assert house.at_work() == [] and house.things() == {"vacuum_rocky": True}, "known, so its sensors are not swept away"
    house.set_up()   # Home Assistant's next try
    assert house.at_work() == [DOMAIN] and len(house.tick()) == 1


def test_a_reload_of_the_core_leaves_the_add_on_at_work(house, caplog):
    house.start_core()
    house.add()
    house.stop_core()
    house.hass.data.pop("sextant", None)
    with caplog.at_level(logging.DEBUG, logger=vacuums.__name__):
        assert house.at_work() == [DOMAIN] and house.tick() == [], "nobody to place it with"
    assert not [r for r in caplog.records if r.name == vacuums.__name__], "and no error"
    asyncio.run(house.sources[-1](types.SimpleNamespace(data={"entity_id": "vacuum.rocky"})))
    house.start_core()
    assert house.at_work() == [DOMAIN] and house.things() == {"vacuum_rocky": True} and len(house.tick()) == 1
    assert house.reloads == []


def test_a_reload_of_the_add_on_keeps_the_vacuum_and_does_not_wake_the_core(house):
    house.start_core()
    house.add()
    house.tick()
    vacuums._robot_state["vacuum.rocky"] = {"map": (0.0, 0.0), "at": 1.0}
    house.unload()
    assert house.at_work() == [] and house.things() == {"vacuum_rocky": True}
    assert vacuums._robot_state == {}, "an old read is not a fresh one at the next start"
    assert [r["ent"] for r in sextant.apitricords] == ["vacuum_rocky"], "it is shown on until its position is too old"
    house.set_up()
    assert house.at_work() == [DOMAIN] and len(house.tick()) == 1 and house.reloads == []


def test_disabled_nobody_places_and_the_sensors_stay(house):
    house.start_core()
    house.add()
    house.unload()
    house.entry.disabled_by = "user"
    house._said("UPDATED", house.entry)
    assert house.at_work() == [] and house.tick() == [] and house.things() == {"vacuum_rocky": True}
    house.stop_core()   # and so after a restart
    house.start_core()
    assert house.at_work() == [] and house.things() == {"vacuum_rocky": True}
    house.entry.disabled_by = None
    house.set_up()
    assert house.at_work() == [DOMAIN] and len(house.tick()) == 1


@pytest.mark.parametrize("fails", ["register_hook", "register_tuning", "register_command", "start"])
def test_a_set_up_that_fails_leaves_nothing_and_the_next_one_works(house, monkeypatch, fails):
    house.start_core()

    def no(*_args):
        raise RuntimeError("no")

    with monkeypatch.context() as patch:
        patch.setattr(*((vacuums, fails, no) if fails == "start" else (house.hass.data["sextant"]["api"], fails, no)), raising=True)
        with pytest.raises(RuntimeError):
            house.add()
    assert house.at_work() == [] and DOMAIN not in house.hass.data and api.addon_hooks(house.hass) == []
    assert house.things() == {"vacuum_rocky": True}
    house.set_up()
    assert house.at_work() == [DOMAIN] and len(house.tick()) == 1


def test_a_timer_that_cannot_be_set_leaves_no_listener(house, monkeypatch):
    house.start_core()

    def no(*_args):
        raise RuntimeError("no")

    with monkeypatch.context() as patch:
        patch.setattr(sys.modules["homeassistant.helpers.event"], "async_track_time_interval", no)
        with pytest.raises(RuntimeError):
            house.add()
    assert not [t for t in house.sources if t.__module__ == vacuums.__name__]


def test_removed_without_having_run_the_core_takes_the_vacuums_back(house):
    house.entries.append(house.entry)
    house.start_core()
    house.remove(unload=False)
    house.stop_core()
    house.start_core()
    assert house.reloads == ["entry-1"] and house.at_work() == ["sextant"] and len(house.tick()) == 1


@pytest.mark.parametrize("how", [RuntimeError("no"), asyncio.CancelledError()])
def test_a_stop_that_fails_at_a_removal_is_logged_and_the_rest_is_stopped_but_a_cancellation_goes_through(house, caplog, how):
    house.start_core()
    house.add()

    def no():
        raise how

    house.hass.data[DOMAIN].append(no)   # the first to be stopped; an unload Home Assistant could not finish left them all
    if isinstance(how, asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(addon.async_remove_entry(house.hass, house.entry))
        assert house.at_work() == [] and api.addon_hooks(house.hass) == [] and DOMAIN not in house.hass.data, "after the rest"
        return
    with caplog.at_level(logging.ERROR):
        house.remove(unload=False)
    assert "Could not stop all of Sextant Vacuums" in caplog.text
    assert house.at_work() == [] and api.addon_hooks(house.hass) == [] and house.reloads == ["entry-1"]


def test_the_setting_and_the_commands_are_the_add_on_s_while_it_runs(house):
    house.start_core()
    house.add()
    assert "robot_poll_secs" in sextant.TUNING_SPEC
    assert {n for n in api._registered(house.hass, "commands") if "robot" in n} == set(addon.commands.COMMANDS)
    house.unload()
    assert not api._registered(house.hass, "commands")


def test_the_layout_is_copied_once_a_save_however_often_the_house_changes(house, monkeypatch):
    house.start_core()
    house.add()
    interface, asked = house.hass.data["sextant"]["api"], []
    real = interface.sections
    monkeypatch.setattr(interface, "sections", lambda *names: asked.append(names) or real(*names))
    lamp = types.SimpleNamespace(data={"entity_id": "light.den"})
    for _ in range(3):
        asyncio.run(house.sources[-1](lamp))
    assert len(asked) <= 1
    asked.clear()
    asyncio.run(st.save_layout(house.hass, LAYOUT))
    for _ in range(3):
        asyncio.run(house.sources[-1](lamp))
    assert len(asked) == 1


def test_a_read_that_ends_while_the_core_is_away_is_passed_over(house):
    house.start_core()
    house.add()
    house.hass.states.get = lambda entity_id: types.SimpleNamespace(state="cleaning", attributes={})
    reads = []
    house.hass.async_create_background_task = lambda coro, name=None: reads.append(coro) or types.SimpleNamespace(cancel=lambda: None)
    house.tick()

    async def async_call(*_args, **_kw):
        house.hass.data.pop("sextant")
        return {"vacuum.rocky": {"x": 1000.0, "y": 1000.0}}

    house.hass.services.async_call = async_call
    asyncio.run(reads.pop())
    rs = vacuums._robot_state["vacuum.rocky"]
    assert rs["inflight"] is False and (rs.get("reads_ok", 0), rs.get("reads_failed", 0), rs["fails"]) == (0, 0, 0), "no failed read"
    assert rs["map"] is None, "which map it is on cannot be asked now: not kept, it may be another floor's"


@pytest.mark.parametrize("gone", ["add-on", "core"])
def test_an_alignment_that_outlasts_its_owner_is_refused_and_saves_nothing(house, gone):
    """The robot takes its time to give its map; by then the vacuums may be the core's, or Sextant away."""
    house.start_core()
    house.add()
    before = st.get_layout(house.hass)

    async def async_call(*_args, **_kw):
        if gone == "core":
            house.hass.data["sextant"].pop("api")
        else:
            addon._stop(house.hass)
        return {"vacuum.rocky": {"rooms": [], "charger": {"x": 1.0, "y": 2.0}}}

    house.hass.services.async_call = async_call
    house.hass.services.has_service = lambda *_: True
    with pytest.raises(ValueError, match="stopped"):
        asyncio.run(addon.commands._align(house.hass, {"vacuum": "vacuum.rocky", "floor": "G"}))
    assert st.get_layout(house.hass) is before


def test_an_ecovacs_change_during_which_the_core_goes_away_raises_nothing_and_any_other_failure_does(house, monkeypatch):
    house.start_core()
    house.add()
    asyncio.run(st.save_layout(house.hass, {**LAYOUT, "robots": {"vacuum.eco": {"provider": "ecovacs", "floor": "G"}}}))
    change = types.SimpleNamespace(data={"entity_id": "vacuum.eco"})

    async def fails(*_args):
        raise RuntimeError("no")

    async def goes_away(*_args):
        house.hass.data.pop("sextant")
        return True

    monkeypatch.setattr(vacuums, "_ecovacs_robot_cycle", fails)
    with pytest.raises(RuntimeError):
        asyncio.run(house.sources[-1](change))
    monkeypatch.setattr(vacuums, "_ecovacs_robot_cycle", goes_away)
    asyncio.run(house.sources[-1](change))

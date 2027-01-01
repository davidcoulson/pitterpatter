"""What Apple devices say of themselves is PitterPatter: Apple Devices': without it a watch's lock and a phone's use are unknown,
nothing stored is lost, and with it the core asks as before."""
import copy
import sys
import time
import types
from pathlib import Path

import pytest

import homeassistant.components as components
import pitterpatter
from pitterpatter import storage as st, world
from pitterpatter.const import ADDON_PEOPLE, ADDON_PEOPLE_APPLE

from apple_addon import house as devices, pitterpatter_people_apple
from test_addon_notice import _to, _with_addon
from test_api_groups import _core_as_it_was  # noqa: F401 - the fixture
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import run

IN_USE, LOCKED, WORN = devices.IN_USE, devices.LOCKED, devices.WORN
IPAD, IPAD_AT, WATCH, WATCH_AT = devices.IPAD, devices.IPAD_AT, devices.WATCH, devices.WATCH_AT
PERSON, LOCATION = "person.robin", "sensor.robin_pitterpatter_person_location"
MOVED = ("pitterpatter", "moved_" + ADDON_PEOPLE_APPLE)
LAYOUT = {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}],
          "thing_owners": {WATCH: PERSON, IPAD: PERSON}, "thing_classes": {WATCH: "watch", IPAD: "tablet"},
          "thing_charging_entity": {WATCH: "sensor.robin_watch_battery"}, "tuning": {"person_log_hours": 0.0}}
SHOWN = ("watches", "phones", "screens", "watches_since", "phones_since")
PACKAGE = Path(pitterpatter.__file__).parent


@pytest.fixture
def home(house, tmp_path, monkeypatch):  # noqa: F811
    """A house that used it when the core still had it: a watch and an iPad with an owner, and a watch log on the disk."""
    hass, bluetooth = house.hass, devices.Bluetooth()
    for name in ("_person_visits", "_settle_visits", "_events_from", "_served_at", "_person_last", "_last_seen", "_adverts_held"):
        monkeypatch.setattr(pitterpatter, name, copy.copy(getattr(pitterpatter, name)))
    monkeypatch.setattr(pitterpatter_people_apple, "MIN_PITTERPATTER", "2000.1.1")
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(components, "bluetooth", bluetooth, raising=False)
    monkeypatch.setitem(sys.modules, ADDON_PEOPLE, types.SimpleNamespace(_CODE_VERSION="2026.12.29.1"))
    hass.states.get = {f"device_tracker.{ent}": types.SimpleNamespace(entity_id=f"device_tracker.{ent}", state="home", attributes={"current_address": at})
                       for ent, at in ((WATCH, WATCH_AT), (IPAD, IPAD_AT))}.get
    run(st.save_layout(hass, copy.deepcopy(LAYOUT)))
    house.log = tmp_path / ".cache" / "pitterpatter" / "pitterpatter_watch_log" / "2026-12-20.jsonl"
    house.log.parent.mkdir(parents=True)
    house.log.write_text("{}\n")
    listen = hass.bus.async_listen
    hass.bus.async_listen = lambda event, listener, **_: listen(event, listener)
    monkeypatch.setattr(pitterpatter.tag_battery, "setup_frame_log", lambda _hass: None)   # it listens to the same Bluetooth
    _with_addon(house, monkeypatch, ADDON_PEOPLE_APPLE)
    house.added, house.bluetooth, house.written = house.addons.pop(), bluetooth, {}
    others, running = hass.config_entries.async_entries, devices.Entry
    beside = {"private_ble_device": [running("private_ble_device")], ADDON_PEOPLE: [running(ADDON_PEOPLE)]}
    hass.config_entries.async_entries = lambda domain, **_: beside.get(domain) or others(domain)
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda _hass, entity, state, attrs=None: house.written.update({entity: attrs}))
    yield house
    pitterpatter_people_apple.engine.reset()
    pitterpatter_people_apple.watch_adverts._heard.clear()


def _start(home):
    assert run(pitterpatter.async_setup_entry(home.hass, home.entry)) is True


def _stop(home):
    run(pitterpatter.async_unload_entry(home.hass, home.entry))
    while home.entry.on_unload:
        home.entry.on_unload.pop()()


def _cycle(home):
    """What the location sensor then says of their devices."""
    now = time.time()
    pitterpatter._last_seen[WATCH] = {"updated": now}
    home.hass.data["pitterpatter"]["apitricords"] = [{"ent": WATCH, "updated": now, "zone": "Kitchen", "sub_zone": "unknown", "floor": "F"}]
    pitterpatter._update_person_sensors(pitterpatter._engine, home.hass)
    return {name: home.written[LOCATION][name] for name in SHOWN if name in home.written[LOCATION]}


def _advert(home, ask, ent):
    return pitterpatter._advert(pitterpatter._engine, ask, home.hass, ent, 60)


# --- without the add-on ------------------------------------------------------------- #

def test_the_core_has_none_of_it():
    for gone in ("group_apple.py", "watch_adverts.py"):
        assert not (PACKAGE / gone).exists(), gone
    assert not {"adverts.worn_now", "adverts.in_use_now"} & world.READERS.keys()


def test_a_house_without_the_add_on_goes_on_and_loses_nothing_stored(home):
    _start(home)
    assert MOVED in issues(home.hass)
    for _ in range(2):   # and once more after a restart
        home.bluetooth.latest.clear()
        home.bluetooth.hear(WATCH_AT, LOCKED)
        assert home.bluetooth.listeners == home.bluetooth.followers == [], "nobody listens"
        assert _advert(home, "worn", WATCH) is _advert(home, "in_use", IPAD) is None
        assert _cycle(home) == {}
        run(st.save_layout(home.hass, {**st.get_layout(home.hass), "habits": {}}))
        run(pitterpatter._save_runtime(home.hass))
        assert {name: st.get_layout(home.hass)[name] for name in LAYOUT if name != "floor"} == {n: v for n, v in LAYOUT.items() if n != "floor"}
        assert home.log.read_text() == "{}\n"
        _stop(home)
        _start(home)


# --- with it -------------------------------------------------------------------------- #

def _install(home):
    """The add-on's entry is added and set up."""
    home.addons.append(home.added)
    _to(home, "NOT_LOADED", change="ADDED", entry=home.added)
    home.entry.disabled_by, home.entry.state = None, pitterpatter.ConfigEntryState.LOADED
    home.hass.async_add_executor_job = lambda job, *args: devices.Done(job(*args))
    home.hass.loop = types.SimpleNamespace(call_later=lambda _seconds, _job: types.SimpleNamespace(cancel=lambda: None))
    entry = devices.Entry(ADDON_PEOPLE_APPLE)
    assert run(pitterpatter_people_apple.async_setup_entry(home.hass, entry)) is True
    return entry


def test_the_add_on_is_given_all_of_it(home):
    _start(home)
    assert _cycle(home) == {}
    entry = _install(home)
    assert MOVED not in issues(home.hass) and len(home.bluetooth.listeners) == 1
    home.bluetooth.hear(WATCH_AT, WORN)
    home.bluetooth.hear(IPAD_AT, IN_USE)
    shown = _cycle(home)
    assert (shown["watches"], shown["screens"], shown["phones"]) == ({WATCH: True}, {IPAD: True}, {}) and WATCH in shown["watches_since"]
    home.bluetooth.hear(WATCH_AT, LOCKED)
    assert _cycle(home)["watches"] == {WATCH: False} and _advert(home, "worn", WATCH) is False

    # Removed again: the bits are unknown at once, the notice is back, and the cycle goes on.
    run(pitterpatter_people_apple.async_unload_entry(home.hass, entry))
    while entry.on_unload:
        entry.on_unload.pop()()
    home.addons.clear()
    run(pitterpatter_people_apple.async_remove_entry(home.hass, entry))
    _to(home, "NOT_LOADED", change="REMOVED", entry=home.added)
    assert MOVED in issues(home.hass) and home.bluetooth.listeners == home.bluetooth.followers == []
    assert _advert(home, "worn", WATCH) is None and _cycle(home) == {}
    assert home.log.read_text() == "{}\n"


# --- it is there and does not run --------------------------------------------------------- #

def test_an_add_on_that_does_not_run_is_waited_for(home):
    home.addons.append(home.added)
    _start(home)
    assert MOVED not in issues(home.hass)
    pitterpatter._adverts_held["worn", WATCH, 60] = (False, time.time())
    pitterpatter._sync_addons(home.hass)
    assert _advert(home, "worn", WATCH) is False, "its last word is held"
    assert _cycle(home) == {} and home.bluetooth.listeners == []

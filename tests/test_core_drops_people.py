"""People is PitterPatter: People's: the core alone places people by Bluetooth and Wi-Fi, keeps what is stored for it, and serves it as before."""
import asyncio
import copy
import types
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

import pitterpatter
from pitterpatter import api, sensor, storage as st, ws
from pitterpatter.const import ADDON_PEOPLE

import people_addon
from people_addon import engine, pitterpatter_people
from test_addon_notice import _to, _with_addon
from test_api_groups import _core_as_it_was  # noqa: F401 - the fixture
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import run
from test_ws import _Conn

PERSON, APP = "person.robin", "device_tracker.robin_app"
SLEEP, OWN = "sensor.robin_pitterpatter_person_sleep", {"zone_agree_secs", "floor_companion_secs", "gps_stale_secs", "gps_leave_m",
                                                   "sleep_start_hour", "sleep_end_hour"}
NIGHT = {"night": "2027-01-15", "rooms": {"Kitchen (F)": 60.0}, "places": {"Kitchen (F)": ["Kitchen", "F"]}, "place": None, "at": None}
KEPT = {"sleep": {PERSON: NIGHT}, "asked": {PERSON: 1_800_000_000.0}}
# The night's hours are off (equal, 6 is the default end): run between 22:00 and 06:00, a cycle would start a new night over the kept one.
STORED = {"person_trackers": {PERSON: [APP]},
          "tuning": {"person_log_hours": 0.0, "gps_leave_m": 350.0, "zone_agree_secs": 9.0, "sleep_start_hour": 6.0}}
LAYOUT = {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}],
          "thing_owners": {"robin_phone": PERSON}, "thing_classes": {"robin_phone": "phone"}, **STORED}
PACKAGE = Path(pitterpatter.__file__).parent


@pytest.fixture
def home(house, monkeypatch):  # noqa: F811
    """A house that used People when the core still had it: its trackers, settings and nights are stored, and one Slept In sensor registered."""
    hass = house.hass
    for name in ("_person_visits", "_settle_visits", "_gps_held", "_gps_unknown", "_events_from", "_served_at", "_person_last", "_last_seen"):
        monkeypatch.setattr(pitterpatter, name, copy.copy(getattr(pitterpatter, name)))
    monkeypatch.setattr(pitterpatter_people, "MIN_PITTERPATTER", "2000.1.1")
    engine.reset()
    people_addon.time_zone(monkeypatch)
    hass.config.latitude, hass.config.longitude = 51.50, -0.10
    run(st.save_layout(hass, copy.deepcopy(LAYOUT)))
    hass._store_backing[st.STORAGE_KEY_RUNTIME] = copy.deepcopy(KEPT)
    er.async_get(hass).add(SLEEP, "pitterpatter", "pitterpatter_person_sleep_robin", None)
    _with_addon(house, monkeypatch, ADDON_PEOPLE)
    house.added = house.addons.pop()
    yield house
    engine.nights = None
    engine.reset()


def _start(home):
    assert run(pitterpatter.async_setup_entry(home.hass, home.entry)) is True


def _stop(home):
    run(pitterpatter.async_unload_entry(home.hass, home.entry))
    while home.entry.on_unload:
        home.entry.on_unload.pop()()


def _cycle(home):
    pitterpatter._update_person_sensors(pitterpatter._engine, home.hass)


def _stored(home):
    saved = home.hass._store_backing[st.STORAGE_KEY_RUNTIME]
    layout = st.get_layout(home.hass)
    return {"sleep": saved["sleep"], "asked": saved["asked"]}, {name: layout[name] for name in STORED}


def _set_trackers(home, trackers):
    conn = _Conn()
    asyncio.run(ws.ws_person_trackers_set(home.hass, conn, {"id": 1, "type": "pitterpatter/person/trackers/set", "person": PERSON, "trackers": trackers}))
    return conn


# --- without the add-on ------------------------------------------------------------- #

def test_the_core_has_none_of_it():
    assert not OWN & pitterpatter._CORE_TUNING[0].keys()
    for gone in ("group_people.py", "people.py", "frontend/pitterpatter-person-gps.js"):
        assert not (PACKAGE / gone).exists(), gone


def test_a_house_without_the_add_on_goes_on_and_loses_nothing_stored(home):
    _start(home)
    assert ("pitterpatter", "moved_" + ADDON_PEOPLE) in issues(home.hass)
    for _ in range(2):   # and once more after a restart
        assert pitterpatter._people(pitterpatter._engine) is pitterpatter._PEOPLE_ABSENT
        _cycle(home)
        run(st.save_layout(home.hass, {**st.get_layout(home.hass), "habits": {}}))
        run(pitterpatter._save_runtime(home.hass))
        assert _stored(home) == (KEPT, STORED)
        entry = er.async_get(home.hass).entities[SLEEP]
        assert entry.platform == "pitterpatter" and SLEEP not in home.hass.data.get("pitterpatter_sensors", {})
        assert "People is not installed, or not running" in str(_set_trackers(home, []).errors)
        _stop(home)
        home.hass.data.pop(pitterpatter._PEOPLE_SECTION, None)
        _start(home)


def test_the_slept_in_entry_outlives_a_prune_while_they_own_something_and_no_sensor_is_made_for_it(home, monkeypatch):
    made = []
    home.hass.data.update(pitterpatter_sensors={}, pitterpatter_add_entities=lambda sensors, **_: made.extend(s.entity_id for s in sensors))
    monkeypatch.setattr(sensor, "_remove_pitterpatter_device", lambda *_a: False)
    registry = er.async_get(home.hass)
    registry.add("sensor.robin_pitterpatter_person_room", "pitterpatter", "pitterpatter_person_room_robin", None)
    sensor.ensure_person_sensors(home.hass, ["person.meg"])
    sensor.prune_person_sensors(home.hass, {PERSON})
    assert {SLEEP, "sensor.robin_pitterpatter_person_room"} <= set(registry.entities)
    sensor.prune_person_sensors(home.hass, set())
    assert not {SLEEP, "sensor.robin_pitterpatter_person_room"} & set(registry.entities), "nobody would take it over"
    assert made == [f"sensor.meg_pitterpatter_person_{kind}" for kind in ("location", "room", "floor")]


def test_a_replay_of_a_setting_nobody_has_is_refused_and_not_run(home):
    """A page that was open when the add-on went still offers it."""
    _start(home)
    conn = _Conn()
    asyncio.run(ws.ws_replay(home.hass, conn, {"id": 1, "type": "pitterpatter/replay", "tuning": {"zone_agree_secs": 4.0}, "hours": 6.0}))
    assert "not zone_agree_secs" in str(conn.errors)


# --- with it -------------------------------------------------------------------------- #

def _install(home):
    """The add-on's entry is added and set up, its sensors on a platform of their own."""
    hass, platform = home.hass, people_addon.house.Platform(home.hass, ADDON_PEOPLE, "people")
    core = hass.config_entries
    home.addons.append(home.added)
    _to(home, "NOT_LOADED", change="ADDED", entry=home.added)
    listen = hass.bus.async_listen
    people_addon.house.with_platform(hass, platform, {})
    hass.bus.async_listen = listen
    hass.config_entries = types.SimpleNamespace(**{**vars(hass.config_entries), "async_schedule_reload": core.async_schedule_reload,
                                                   "async_entries": lambda domain, **_: core.async_entries(domain)})
    home.entry.state = pitterpatter.ConfigEntryState.LOADED
    entry = people_addon.house.Entry()
    entry.domain = ADDON_PEOPLE
    assert run(pitterpatter_people.async_setup_entry(hass, entry)) is True
    return entry, platform


def test_the_add_on_is_given_all_of_it(home):
    _start(home)
    _cycle(home)
    dr.async_get(home.hass).add({("pitterpatter", "person_robin")})   # as PitterPatter's own sensors of theirs made it
    entry, platform = _install(home)
    _cycle(home)
    assert ("pitterpatter", "moved_" + ADDON_PEOPLE) not in issues(home.hass)
    assert pitterpatter._people(pitterpatter._engine).source is pitterpatter_people.SOURCE
    assert engine.state() == KEPT, "the nights kept while nobody served"
    assert OWN <= pitterpatter.TUNING_SPEC.keys()
    a = api.get(home.hass)
    assert (a.tuning("gps_leave_m"), a.tuning("zone_agree_secs"), a.tuning("gps_stale_secs")) == (350.0, 9.0, 7200.0), "as stored, else the default"
    assert er.async_get(home.hass).entities[SLEEP].platform == ADDON_PEOPLE and SLEEP in {s.entity_id for s in platform.live}
    conn = _set_trackers(home, [APP, "device_tracker.other"])
    assert conn.errors == [] and st.get_layout(home.hass)["person_trackers"] == {PERSON: [APP, "device_tracker.other"]}
    _set_trackers(home, [APP])

    # Removed again: what it kept is the core's to keep, the notice is back, and the cycle goes on.
    run(pitterpatter_people.async_unload_entry(home.hass, entry))
    entry.unload()
    home.addons.clear()
    run(pitterpatter_people.async_remove_entry(home.hass, entry))
    _to(home, "NOT_LOADED", change="REMOVED", entry=home.added)
    assert ("pitterpatter", "moved_" + ADDON_PEOPLE) in issues(home.hass)
    _cycle(home)
    run(pitterpatter._save_runtime(home.hass))
    assert _stored(home) == (KEPT, STORED) and er.async_get(home.hass).entities[SLEEP].platform == "pitterpatter"
    assert not OWN & pitterpatter.TUNING_SPEC.keys()


# --- it is there and does not run --------------------------------------------------------- #

def test_an_add_on_that_does_not_run_is_waited_for(home, monkeypatch):
    home.addons.append(home.added)
    _start(home)
    assert ("pitterpatter", "moved_" + ADDON_PEOPLE) not in issues(home.hass)
    assert pitterpatter._engine.hooks["people"] == {} and pitterpatter._people(pitterpatter._engine) is pitterpatter._NO_PEOPLE
    monkeypatch.setitem(pitterpatter._gps_held, PERSON, ({"sources": []}, 1.0))
    pitterpatter._sync_addons(home.hass)
    assert PERSON in pitterpatter._gps_held, "its last word is held"
    _cycle(home)
    assert "People is not installed, or not running" in str(_set_trackers(home, []).errors)
    run(pitterpatter._save_runtime(home.hass))
    assert _stored(home) == (KEPT, STORED)

"""The real add-on on the real core: the events, the nights and the "Slept In" sensors go over and come back.
One person whom only GPS places, and a pet."""
import asyncio
import time
import types

import pytest

import sextant
import sextant_people
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from house import APP, PERSON, PET, PET_SLEEP, SLEEP, Entry, Platform, fix, with_platform
from sextant import api, group_people, people, tuning_page
from sextant_people import engine
from sextant_people.const import DOMAIN

LEFT, ARRIVED = ["sextant_person_left", "sextant_everyone_left"], ["sextant_person_arrived", "sextant_first_arrived"]
LAYOUT = {"floor": [], "person_trackers": {PERSON: [APP]}, "thing_owners": {"meg": PET}, "thing_classes": {"meg": "cat"},
          "tuning": {"person_log_hours": 0.0, "sleep_start_hour": 0.0, "sleep_end_hour": 24.0}}


class House:
    def __init__(self, tmp_path, monkeypatch):
        self.clock, self.patch = [1_800_000_000.0], monkeypatch
        monkeypatch.setattr(time, "time", lambda: self.clock[0])
        monkeypatch.setattr(sextant_people, "MIN_SEXTANT", "2000.1.1")
        monkeypatch.setattr(api, "_failing", set())
        self.hass = hass = make_hass(tmp_path)
        core = types.SimpleNamespace(entry_id="core", domain="sextant", state=ConfigEntryState.LOADED, disabled_by=None)
        self.entries, self.fixes = {"sextant": [core]}, {APP: fix(at=self.clock[0])}
        self.core, self.addon = Platform(hass, "sextant", "core"), Platform(hass, DOMAIN, "people")
        with_platform(hass, self.addon, self.entries)
        hass.states = types.SimpleNamespace(get=self.fixes.get, async_all=lambda domain=None: [])
        hass.config.latitude, hass.config.longitude = 51.50, -0.10
        hass.data.update(sextant={"layout": LAYOUT, "api": api.SextantApi(hass)}, sextant_sensors={}, sextant_add_entities=self.core.add)
        self.start({PERSON: {"arrived": self.clock[0] - 9000, "departed": None, "via": "gps"}})
        sextant._sync_addons(hass)

    def start(self, visits):
        """A start of the engine, with these visits restored."""
        for name, value in {"_person_visits": visits, "_settle_visits": None, "_events_from": 0.0, "_people_at": 0.0, "_gps_held": {},
                            "_wifi_since": {}, "_wifi_held": {}, "_wifi_lost": {}, "_wifi_settle": {}, "_person_places": {},
                            "_person_last": {}, "_last_seen": {}}.items():
            self.patch.setattr(sextant, name, value)
        group_people.disown()

    def cycle(self, later=10):
        """The events of the cycle, and how the person's place is known."""
        self.clock[0] += later
        self.fixes[APP] = fix(self.fixes[APP].state, self.fixes[APP].attributes["latitude"], self.clock[0])
        self.hass.events.clear()
        sextant._update_person_sensors(sextant._engine, self.hass)
        return [name for name, _ in self.hass.events]

    def settled(self):
        assert self.cycle() == [] and self.cycle(sextant.EVENTS_SETTLE_S + 1) == [] and self.cycle() == []

    def go(self, home):
        self.fixes[APP] = fix("home", 51.50) if home else fix("not_home", 51.54)

    def install(self):
        self.entries[DOMAIN] = [types.SimpleNamespace(entry_id="people")]
        sextant._sync_addons(self.hass)

    def up(self):
        self.entry = Entry()
        assert asyncio.run(sextant_people.async_setup_entry(self.hass, self.entry)) is True

    def down(self):
        assert asyncio.run(sextant_people.async_unload_entry(self.hass, self.entry)) is True
        self.entry.unload()

    def remove(self):
        """In Home Assistant's order: unload, the entry deleted, then async_remove_entry, then the news of it."""
        self.down()
        del self.entries[DOMAIN]
        asyncio.run(sextant_people.async_remove_entry(self.hass, self.entry))
        sextant._sync_addons(self.hass)

    def sleepers(self):
        return {e.entity_id: e.platform for e in er.async_get(self.hass).entities.values() if e.unique_id.startswith("sextant_person_sleep_")}

    def loaded(self, platform):
        # Home Assistant takes an entity off when its registry entry goes.
        return {e.entity_id for e in platform.live if "sleep" in e.unique_id} & set(er.async_get(self.hass).entities)


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    engine.reset()
    yield House(tmp_path, monkeypatch)
    sextant._engine.hooks = was[0]
    for table, before in ((sextant.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)
    group_people.disown()
    engine.nights = None
    engine.reset()


BOTH = {SLEEP, PET_SLEEP}


def test_the_sensors_go_over_and_come_back_with_their_entries(house):
    house.settled()
    registry = er.async_get(house.hass)
    entries = {e: registry.entities[e] for e in BOTH}
    assert house.sleepers() == dict.fromkeys(BOTH, "sextant") and house.loaded(house.core) == BOTH
    house.install()
    house.cycle()   # a cycle before the add-on is up neither deletes nor makes them
    house.up()
    house.cycle()
    assert house.sleepers() == dict.fromkeys(BOTH, DOMAIN)
    assert (house.loaded(house.core), house.loaded(house.addon)) == (set(), BOTH)
    house.down()   # a reload, or disabled
    house.cycle()
    assert house.sleepers() == dict.fromkeys(BOTH, DOMAIN) and house.loaded(house.core) == set()
    house.up()
    house.cycle()
    house.remove()
    house.cycle()
    assert house.sleepers() == dict.fromkeys(BOTH, "sextant")
    assert (house.loaded(house.core), house.loaded(house.addon)) == (BOTH, set())
    assert {e: registry.entities[e] for e in BOTH} == entries, "moved, not made again"


def test_the_nights_go_over_and_come_back(house):
    house.settled()
    tally = people.sleep_tally(people.sleep_tally(None, ("Den", "Up"), house.clock[0] - 20, None, 0.0, 24.0), ("Den", "Up"), house.clock[0] - 10, None, 0.0, 24.0)
    group_people._person_sleep[PET] = tally
    group_people._gps_asked[PERSON] = 7.0
    house.install()
    house.cycle()
    kept = sextant._people_state(house.hass, sextant._engine)
    assert kept["sleep"][PET]["rooms"] and kept["asked"] == {PERSON: 7.0}, "a restart now saves it"
    house.up()
    house.cycle()
    assert engine._person_sleep[PET]["rooms"]["Den (Up)"] >= 10 and engine._gps_asked == {PERSON: 7.0}
    assert er.async_get(house.hass).states[PET_SLEEP]["value"] == "Den"
    house.remove()
    house.cycle()
    assert group_people._person_sleep[PET]["rooms"]["Den (Up)"] >= 10 and group_people._gps_asked == {PERSON: 7.0}
    assert er.async_get(house.hass).states[PET_SLEEP]["value"] == "Den"


@pytest.mark.parametrize("back", [False, True])
def test_a_change_of_hands_tells_nothing_twice_and_misses_nothing(house, back):
    """Into the add-on, or back to the core: the same."""
    house.settled()
    if back:
        house.install(), house.up(), house.cycle()
        change = house.remove
    else:
        def change():
            house.install()
            assert house.cycle() == [], "nobody serves"
            house.up()
    change()
    assert house.cycle() == [] and house.cycle() == [], "someone home by GPS alone did not come home"
    house.go(home=False)
    assert house.cycle() == LEFT and house.cycle() == []
    house.go(home=True)
    assert house.cycle() == ARRIVED and house.cycle() == []


def test_what_happens_between_the_two_is_told_once_by_the_next(house):
    house.settled()
    house.install()
    house.cycle()
    house.go(home=False)
    assert house.cycle() == []
    house.up()
    assert house.cycle() == LEFT and house.cycle() == []


@pytest.mark.parametrize("before", [0, 1])
def test_a_change_while_the_start_settles(house, before):
    """What was told in the first cycles is not told again, and who left while Home Assistant was down is told when it ends."""
    house.start({PERSON: {"arrived": None, "departed": 5.0, "via": None}})
    house.go(home=True)
    assert [e for _ in range(before) for e in house.cycle()] == (ARRIVED if before else [])
    house.install()
    house.up()
    assert house.cycle() == ([] if before else ARRIVED) and house.cycle() == []
    assert house.cycle(sextant.EVENTS_SETTLE_S + 1) == []


def test_a_restart_where_the_add_on_is_slow_keeps_the_nights_and_the_sensors(house):
    house.settled()
    house.install(), house.up(), house.cycle()
    engine._gps_asked[PERSON] = 7.0
    saved = sextant._people_state(house.hass, sextant._engine)
    house.down()
    house.hass.data[sextant._PEOPLE_SECTION] = saved   # as read back from disk
    house.start({PERSON: {"arrived": 5.0, "departed": None, "via": "gps"}})
    assert house.cycle() == [] and house.sleepers() == dict.fromkeys(BOTH, DOMAIN)
    assert sextant._people_state(house.hass, sextant._engine)["asked"] == {PERSON: 7.0}
    house.up()
    assert house.cycle() == [] and engine._gps_asked == {PERSON: 7.0}
    house.go(home=False)
    assert house.cycle(sextant.EVENTS_SETTLE_S + 1) == LEFT


def test_someone_who_owns_nothing_any_more_loses_the_sensor(house, monkeypatch):
    house.settled()
    house.install(), house.up(), house.cycle()
    monkeypatch.setitem(house.hass.data["sextant"], "layout", {**LAYOUT, "thing_owners": {}})
    house.cycle()
    assert house.sleepers() == {SLEEP: DOMAIN} and house.loaded(house.addon) == {SLEEP}
    monkeypatch.setitem(house.hass.data["sextant"], "layout", None)   # one that could not be read says nothing
    house.cycle()
    assert house.sleepers() == {SLEEP: DOMAIN}

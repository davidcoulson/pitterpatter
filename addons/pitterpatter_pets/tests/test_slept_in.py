"""The pets' "Slept In" sensors: this add-on's, on the real core, next to the real PitterPatter: People or without it.

A person, Robin, and a cat, Pepper."""
import asyncio
import importlib.util
import sys
import time
import types
from pathlib import Path

import pytest

import conftest  # noqa: F401 - the stubs, before the core is imported
import pitterpatter
import pitterpatter_pets
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pitterpatter import api, sensor as core_sensor, tuning_page
from pitterpatter_pets import engine, sensor
from pitterpatter_pets.const import DOMAIN

ADDONS = Path(__file__).resolve().parents[2]
sys.path.append(str(ADDONS / "pitterpatter_people/custom_components"))
import pitterpatter_people  # noqa: E402
from pitterpatter_people import engine as people_engine  # noqa: E402
from pitterpatter_people import sensor as people_sensor  # noqa: E402

# By its path: this folder has a "house" too.
_spec = importlib.util.spec_from_file_location("pitterpatter_people_house", ADDONS / "pitterpatter_people/tests/house.py")
platforms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(platforms)

PEOPLE, PERSON, PET = "pitterpatter_people", "person.robin", "person.pepper"
SLEEP, PET_SLEEP, PET_AS_PERSON = ("sensor.robin_pitterpatter_person_sleep", "sensor.pepper_pitterpatter_pet_sleep",
                                   "sensor.pepper_pitterpatter_person_sleep")
ADDON = {PEOPLE: (pitterpatter_people, people_sensor), DOMAIN: (pitterpatter_pets, sensor)}
ALL_DAY = {"sleep_start_hour": 0.0, "sleep_end_hour": 24.0, "pet_sleep_start_hour": 0.0, "pet_sleep_end_hour": 24.0}


class House:
    def __init__(self, tmp_path, monkeypatch):
        self.now, self.place = 1_800_000_000.0, ("Den", "Up")
        monkeypatch.setattr(time, "time", lambda: self.now)
        monkeypatch.setattr(api, "_failing", set())
        self.hass = hass = conftest.make_hass(tmp_path)
        core = types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED, disabled_by=None)
        self.entries, self.tasks, self.up_now = {"pitterpatter": [core]}, [], {}
        self.platform = {name: platforms.Platform(hass, name, name) for name in ADDON}
        platforms.with_platform(hass, None, self.entries)

        async def forward(entry, _platforms):
            await ADDON[entry.domain][1].async_setup_entry(hass, entry, self.platform[entry.domain].add)

        async def unload(entry, _platforms):
            await self.platform[entry.domain].unload()
            return True

        hass.config_entries.async_forward_entry_setups, hass.config_entries.async_unload_platforms = forward, unload
        hass.async_create_task = lambda coroutine, *_args, **_how: self.tasks.append(coroutine)
        hass.states = types.SimpleNamespace(get=lambda entity_id: None, async_all=lambda domain=None: [])
        self.layout = {"floor": [], "thing_owners": {"phone": PERSON, "tag": PET}, "thing_classes": {"phone": "phone", "tag": "cat"},
                       "tuning": {"person_log_hours": 0.0, **ALL_DAY}}
        hass.data.update(pitterpatter={"layout": self.layout, "api": api.PitterPatterApi(hass)}, pitterpatter_sensors={},
                         pitterpatter_add_entities=platforms.Platform(hass, "pitterpatter", "core").add)
        for name, value in {"_person_visits": {}, "_settle_visits": None, "_events_from": 0.0, "_served_at": 0.0, "_gps_held": {}, "_gps_unknown": set(),
                            "_wifi_since": {}, "_wifi_held": {}, "_wifi_lost": {}, "_wifi_settle": {}, "_person_places": self,
                            "_person_last": {}, "_last_seen": {}}.items():
            monkeypatch.setattr(pitterpatter, name, value)
        for module, _sensor in ADDON.values():
            monkeypatch.setattr(module, "MIN_PITTERPATTER", "2000.1.1")
        pitterpatter._sync_addons(hass)

    # As the core's table of where each person is: everybody where the test says.
    def get(self, person, default=None):
        return self.place

    def __setitem__(self, person, place):
        pass

    def __iter__(self):
        return iter(())

    def keys(self):
        return ()

    def cycle(self, n=3):
        for _ in range(n):
            self.now += 10
            pitterpatter._update_person_sensors(pitterpatter._engine, self.hass)
            while self.tasks:   # what the event loop does between two cycles
                asyncio.run(self.tasks.pop(0))

    def up(self, name):
        entry = self.up_now[name] = platforms.Entry()
        entry.entry_id = entry.domain = name
        self.entries[name] = [entry]
        pitterpatter._sync_addons(self.hass)
        assert asyncio.run(ADDON[name][0].async_setup_entry(self.hass, entry)) is True

    def down(self, name):
        assert asyncio.run(ADDON[name][0].async_unload_entry(self.hass, self.up_now[name])) is True
        self.up_now.pop(name).unload()

    def remove(self, name):
        entry = self.up_now[name]
        self.down(name)
        del self.entries[name]
        asyncio.run(ADDON[name][0].async_remove_entry(self.hass, entry))
        registry = er.async_get(self.hass)
        for left in [e.entity_id for e in registry.entities.values() if e.config_entry_id == entry.entry_id]:
            registry.async_remove(left)   # as Home Assistant does next
        pitterpatter._sync_addons(self.hass)

    def old_entry(self, platform):
        """Pepper's entry as it is before the update, with what the user changed."""
        registry = er.async_get(self.hass)
        self.entry = registry.add(PET_SLEEP, platform, "pitterpatter_person_sleep_pepper",
                                  dr.async_get(self.hass).async_get_device({("pitterpatter", "person_pepper")}).id)
        self.entry.config_entry_id = platform
        self.entry.name = "Pepper's bed"

    def sleepers(self):
        return {e.entity_id: e.platform for e in er.async_get(self.hass).entities.values() if e.unique_id.startswith("pitterpatter_person_sleep_")}

    def says(self, entity_id):
        return er.async_get(self.hass).states[entity_id].get("value")

    def is_a(self, kind):
        self.layout["thing_classes"] = {**self.layout["thing_classes"], "tag": kind}


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = pitterpatter._engine.hooks, dict(pitterpatter.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    people_engine.reset()
    yield House(tmp_path, monkeypatch)
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)
    engine.nights = people_engine.nights = None
    people_engine.reset()


def test_without_people_a_pet_has_one_and_a_person_has_none(house):
    house.up(DOMAIN)
    house.cycle()
    assert house.sleepers() == {PET_SLEEP: DOMAIN} and house.says(PET_SLEEP) == "Den"


def test_without_this_add_on_a_pet_has_none(house):
    house.up(PEOPLE)
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE}


@pytest.mark.parametrize("order", [(PEOPLE, DOMAIN), (DOMAIN, PEOPLE), (DOMAIN,)])
@pytest.mark.parametrize("held_by", [PEOPLE, "pitterpatter"])
def test_the_old_entry_comes_over_whoever_is_set_up_first(house, order, held_by):
    """Held by PitterPatter: where People was removed, or an older core made it."""
    house.cycle()   # the core's own sensors, and the devices with them
    house.old_entry(held_by)
    for name in order:
        house.up(name)
        house.cycle()
    assert house.sleepers()[PET_SLEEP] == DOMAIN and er.async_get(house.hass).entities[PET_SLEEP] is house.entry, "moved, not made again"
    assert house.entry.config_entry_id == DOMAIN and house.entry.name == "Pepper's bed" and house.says(PET_SLEEP) == "Den"
    assert len(house.sleepers()) == len(order), "no second one"


def test_one_an_older_people_still_has_loaded_is_taken_off_it_first(house):
    house.up(PEOPLE)
    house.cycle()
    house.old_entry(PEOPLE)
    old = sensor.SleptInSensor("pepper", "Pepper")
    house.hass.data[f"{PEOPLE}_sensors"]["pepper"] = old
    house.platform[PEOPLE].add([old])
    house.up(DOMAIN)
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE, PET_SLEEP: DOMAIN} and old not in house.platform[PEOPLE].live
    assert er.async_get(house.hass).entities[PET_SLEEP] is house.entry and house.says(PET_SLEEP) == "Den"


def test_people_leaves_a_pet_s_old_entry_alone_when_it_comes(house):
    house.cycle()
    house.old_entry("pitterpatter")
    house.up(PEOPLE)
    house.cycle()
    assert house.sleepers() == {PET_SLEEP: "pitterpatter", SLEEP: PEOPLE}


def test_an_owner_that_changes_kind_takes_the_sensor_along_and_back(house):
    house.up(PEOPLE), house.up(DOMAIN)
    house.cycle()
    entry = er.async_get(house.hass).entities[PET_SLEEP]
    house.is_a("phone")
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE, PET_AS_PERSON: PEOPLE} and house.says(PET_AS_PERSON) == "Den"
    house.is_a("cat")
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE, PET_SLEEP: DOMAIN} and house.says(PET_SLEEP) == "Den"
    assert er.async_get(house.hass).entities[PET_SLEEP] is entry


@pytest.mark.parametrize("name, kinds, entity_id", [(PEOPLE, ("phone", "cat"), PET_AS_PERSON), (DOMAIN, ("cat", "phone"), PET_SLEEP)])
def test_with_nobody_for_the_new_kind_the_sensor_stops_and_its_entry_waits(house, name, kinds, entity_id):
    house.is_a(kinds[0])
    house.up(name)
    house.cycle()
    assert house.says(entity_id) == "Den"
    house.is_a(kinds[1])
    house.cycle()
    assert house.sleepers()[entity_id] == name and house.says(entity_id) is None, "not left at what it said last"
    house.is_a(kinds[0])
    house.cycle()
    assert house.says(entity_id) == "Den"


def test_a_pet_that_owns_nothing_any_more_loses_it(house):
    house.up(DOMAIN)
    house.cycle()
    house.layout["thing_owners"] = {"phone": PERSON}
    house.cycle()
    assert house.sleepers() == {}
    house.layout["thing_owners"] = {"tag": PET}
    house.cycle()
    house.layout["thing_owners"] = {}   # the last one of the house
    house.cycle()
    assert house.sleepers() == {}


def test_the_night_people_counted_goes_on_and_outlives_a_restart(house):
    night = {"night": "2027-01-10", "rooms": {"Attic (Up)": 9000.0}, "places": {"Attic (Up)": ["Attic", "Up"]}, "place": None, "at": None}
    house.layout["tuning"].update(pet_sleep_start_hour=6.0)   # the night's hours are off: last night stands
    house.layout["tuning"].update(pet_sleep_end_hour=6.0)
    house.hass.data[pitterpatter._PEOPLE_SECTION] = {"sleep": {PET: night}, "asked": {}}   # as the last core saved it
    house.up(PEOPLE)
    house.cycle()   # this add-on is late
    house.up(DOMAIN)
    house.cycle()
    assert house.says(PET_SLEEP) == "Attic"
    house.layout["tuning"].update(pet_sleep_start_hour=0.0, pet_sleep_end_hour=24.0)
    house.cycle()
    saved = pitterpatter._people_state(house.hass, pitterpatter._engine)["sleep"]
    assert set(saved[PET]["rooms"]) == {"Den (Up)"} and set(saved[PERSON]["rooms"]) == {"Den (Up)"}
    house.down(DOMAIN)
    house.cycle()   # not there for a while
    assert pitterpatter._people_state(house.hass, pitterpatter._engine)["sleep"][PET] == saved[PET]


def test_a_night_reads_unknown_at_its_first_cycle_only_then_the_room_and_through_the_day(house, monkeypatch):
    """Why one can read unknown: at ten at night, for a cycle, before a minute of it was counted. The people's do too."""
    from datetime import datetime, timezone
    monkeypatch.setattr(engine.dt_util, "get_default_time_zone", lambda: timezone.utc, raising=False)
    del house.layout["tuning"]["pet_sleep_start_hour"], house.layout["tuning"]["pet_sleep_end_hour"]
    house.now = datetime(2027, 1, 15, 21, 59, 55, tzinfo=timezone.utc).timestamp()
    house.up(DOMAIN)
    said = []
    for _ in range(3):
        house.cycle(1)
        said.append(house.says(PET_SLEEP))
    assert said == ["unknown", "Den", "Den"]
    house.now, house.place = house.now + 16 * 3600, ("Kitchen", "Ground")
    house.cycle()
    assert house.says(PET_SLEEP) == "Den"


def test_removing_this_add_on_deletes_none_of_them_also_one_that_waits_for_people(house):
    house.cycle()
    house.old_entry("pitterpatter")
    house.up(DOMAIN)
    house.cycle()
    house.is_a("phone")   # and nobody makes a person's
    house.cycle()
    house.remove(DOMAIN)
    assert house.sleepers() == {PET_SLEEP: "pitterpatter"}
    house.up(PEOPLE)
    house.cycle()
    assert er.async_get(house.hass).entities[PET_AS_PERSON] is house.entry and house.entry.platform == PEOPLE


def test_one_handed_back_goes_with_the_pet_s_last_tag_and_no_other_does(house):
    house.up(PEOPLE), house.up(DOMAIN)
    house.cycle()
    registry = er.async_get(house.hass)
    registry.add("sensor.olive_nap", DOMAIN, "pitterpatter_person_sleep_olive")   # an add-on's own, whatever becomes of its owner
    core_sensor.prune_person_sensors(house.hass, {PERSON, PET})
    assert house.sleepers() == {SLEEP: PEOPLE, PET_SLEEP: DOMAIN, "sensor.olive_nap": DOMAIN}
    registry.async_remove("sensor.olive_nap")
    house.remove(DOMAIN)
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE, PET_SLEEP: "pitterpatter"}, "its owner is still there"
    house.layout["thing_owners"] = {"phone": PERSON}
    house.cycle()
    assert house.sleepers() == {SLEEP: PEOPLE}
    assert dr.async_get(house.hass).async_get_device({("pitterpatter", "person_pepper")}) is None


def test_removed_after_an_unload_that_was_refused_it_hands_them_back_too(house, monkeypatch):
    house.up(DOMAIN)
    house.cycle()
    asyncio.run(pitterpatter_pets.async_remove_entry(house.hass, house.up_now[DOMAIN]))
    house.cycle()
    assert house.sleepers() == {PET_SLEEP: "pitterpatter"} and house.says(PET_SLEEP) is None


@pytest.mark.parametrize("name, entity_id", [(PEOPLE, SLEEP), (DOMAIN, PET_SLEEP)])
def test_with_the_night_lost_in_a_restart_by_day_it_reads_what_was_recorded_last(house, monkeypatch, name, entity_id):
    house.layout["tuning"].update(dict.fromkeys(ALL_DAY, 0.0))   # outside the night: nothing starts a new one
    last = {"night": "2027-01-10", "floor": "Up", "tonight": True, "minutes": {"Den (Up)": 400}}
    monkeypatch.setattr(ADDON[name][1].SleptInSensor, "_test_last_state", types.SimpleNamespace(state="Den", attributes=last), raising=False)
    house.up(name)
    house.cycle()
    (made,) = house.platform[name].live
    assert house.says(entity_id) == "Den" and made._attr_extra_state_attributes == {**last, "tonight": False}
    house.layout["tuning"].update(ALL_DAY)
    house.place = None
    house.cycle()
    assert house.says(entity_id) == "unknown", "a new night with no room yet is no lost one"


def test_a_setup_whose_sensors_fail_leaves_nothing_and_an_unload_refused_keeps_all(house, monkeypatch):
    async def broken(*_args):
        pass   # Home Assistant only logs what a platform raises

    with monkeypatch.context() as patch:
        patch.setattr(house.hass.config_entries, "async_forward_entry_setups", broken)
        with pytest.raises(pitterpatter_pets.ConfigEntryNotReady):
            house.up(DOMAIN)
    assert DOMAIN not in house.hass.data and engine.nights is None
    house.up(DOMAIN)

    async def refuse(*_args):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(house.hass.config_entries, "async_unload_platforms", refuse)
        assert asyncio.run(pitterpatter_pets.async_unload_entry(house.hass, house.up_now[DOMAIN])) is False
    house.cycle()
    assert house.says(PET_SLEEP) == "Den", "still at work"

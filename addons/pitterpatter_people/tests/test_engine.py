"""The add-on's own engine: the GPS evidence, asking a phone, the events and the nights, and beginning anew."""
import asyncio
import types
from datetime import timedelta, timezone

import pytest

from conftest import make_hass
from homeassistant.helpers import entity_registry as er
from house import APP, OTHER, PERSON, PET, Api, fix
from pitterpatter_people import engine, link

LAYOUT = {"person_trackers": {PERSON: [APP, OTHER]}}
HOME = {"arrived": 5.0, "departed": None, "via": "ble"}
GONE = {"arrived": None, "departed": 9.0, "via": None}
NOW = 1_800_000_000.0


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["pitterpatter"] = {"api": api}
    link.bind(hass)
    engine.reset()
    yield hass, api
    engine.reset()


def _events(hass, visits, now, settles, places=None, first=None):
    hass.events.clear()
    engine.begin(hass, LAYOUT, {PERSON: []}, visits if first is None else first, settles)
    engine.events(hass, visits, places or {}, set(), now)
    return [name for name, _ in hass.events]


def test_the_evidence_of_someone_with_only_gps(house):
    hass, api = house
    api.states = {APP: fix(at=NOW - 9000), OTHER: fix("not_home", 51.54, NOW - 30)}
    found = engine.evidence(hass, LAYOUT, PERSON, NOW)
    assert [row["entity"] for row in found["sources"]] == [OTHER] and [row["entity"] for row in found["ignored"]] == [APP]
    assert (found["leave_m"], found["networks"]) == (200.0, [])
    assert engine.evidence(hass, LAYOUT, PET, NOW)["sources"] == []


def test_a_fix_stands_while_its_tracker_is_out(house):
    hass, api = house
    for state in ("home", "not_home", "unavailable"):
        api.states = {APP: fix(state, at=NOW)}
        found = engine.evidence(hass, LAYOUT, PERSON, NOW)
    assert [(row["zone"], row["out"]) for row in found["sources"]] == [("not_home", "unavailable")]


@pytest.fixture
def phone(house, monkeypatch):
    """The person's phone in the registry, with its network's sensor; .sent: the notify actions called."""
    hass, _api = house
    registry, sent = er.async_get(hass), []
    registry.add(APP, "mobile_app", "a", "phone").config_entry_id = "m"
    registry.add("sensor.robin_ssid", "mobile_app", "b", "phone").domain = "sensor"
    monkeypatch.setattr(er, "async_entries_for_device",
                        lambda reg, device: [e for e in reg.entities.values() if e.device_id == device and hasattr(e, "domain")], raising=False)
    hass.config_entries = types.SimpleNamespace(async_get_entry=lambda entry_id: types.SimpleNamespace(data={"device_name": "robin"}))

    async def call(domain, service, data, blocking):
        sent.append((domain, service, data))

    hass.services = types.SimpleNamespace(has_service=lambda domain, name: name == "mobile_app_robin", async_call=call)
    hass.async_create_task = asyncio.run
    return types.SimpleNamespace(registry=registry, sent=sent)


def _ask(hass, heard=NOW):
    return engine.ask(hass, LAYOUT, PERSON, "quiet", None, heard)


def test_a_phone_is_asked_once_for_each_time_they_were_heard_and_its_network_is_read(house, phone):
    hass, api = house
    assert [_ask(hass, heard) for heard in (NOW, NOW, NOW + 9)] == [True, False, True]
    assert phone.sent == [("notify", "mobile_app_robin", {"message": "request_location_update"})] * 2
    api.states = {"sensor.robin_ssid": fix("House", at=NOW)}
    assert engine.evidence(hass, LAYOUT, PERSON, NOW)["networks"] == [("House", NOW)]


def test_nobody_is_asked_with_the_setting_off(house, phone):
    hass, api = house
    api.values["gps_leave_m"] = 0.0
    assert _ask(hass) is False and phone.sent == [] and engine.evidence(hass, LAYOUT, PERSON, NOW)["leave_m"] == 0.0


@pytest.mark.parametrize("why", ["its notify action is not up yet", "no phone's tracker"])
def test_a_phone_that_could_not_be_asked_is_asked_again(house, phone, why):
    hass, _api = house
    if why == "no phone's tracker":
        phone.registry.entities[APP].platform = "icloud3"
    else:
        hass.services.has_service = lambda domain, name: False
    assert _ask(hass) is False and phone.sent == [] and engine._gps_asked == {}


def test_a_phone_that_fails_stops_neither_the_next_nor_the_cycle(house, phone, monkeypatch):
    hass, _api = house
    get = phone.registry.async_get
    phone.registry.add(OTHER, "mobile_app", "c", "tablet").config_entry_id = "m"
    monkeypatch.setattr(phone.registry, "async_get", lambda entity_id: 1 / 0 if entity_id == APP else get(entity_id))
    assert _ask(hass) is True and len(phone.sent) == 1
    assert engine.evidence(hass, LAYOUT, PERSON, NOW)["networks"] == []


def test_its_reads_have_the_names_a_recording_knows(house, phone):
    hass, api = house
    _ask(hass), engine.evidence(hass, LAYOUT, PERSON, NOW)
    assert set(api.taps) == {("reads", name) for name in ("registry.entities", "entries.mobile_app", "registry.phones")}
    phones = api.taps["reads", "registry.phones"]
    ids = phones["plain"]([entry for entry in phone.registry.entities.values() if hasattr(entry, "domain")])
    assert ids == ["sensor.robin_ssid"] and [entry.entity_id for entry in phones["back"]((), ids)] == ids


@pytest.mark.parametrize("start, end, counted", [(12.0, 14.0, True), (14.0, 15.0, False), (12.0, 13.0, False)])
def test_the_night_is_the_hours_set_in_the_house_s_time(house, monkeypatch, start, end, counted):
    hass, api = house   # NOW is 8:00 UTC
    monkeypatch.setattr(engine.dt_util, "get_default_time_zone", lambda: timezone(timedelta(hours=5)), raising=False)
    api.values.update(sleep_start_hour=start, sleep_end_hour=end)
    engine.rest(hass, LAYOUT, PERSON, ("Den", "Up"), False, NOW)
    assert bool(engine._person_sleep[PERSON]) is counted


def test_a_departure_is_told_once_and_nothing_before_the_settling_ends_but_an_arrival(house):
    hass, _api = house
    assert _events(hass, {PERSON: GONE}, NOW, NOW + 100, first={PERSON: HOME}) == []
    assert _events(hass, {PERSON: GONE}, NOW + 101, NOW + 100) == ["pitterpatter_person_left", "pitterpatter_everyone_left"]
    assert _events(hass, {PERSON: GONE}, NOW + 111, NOW + 100) == []


def test_a_move_is_told_once_it_lasts_and_a_pet_makes_no_event(house):
    hass, _api = house
    rooms = [("Kitchen", "Ground"), ("Office", "Ground"), ("Office", "Ground"), ("Office", "Ground")]
    told = []
    for settles, visits in ((NOW, [HOME, HOME, HOME, GONE]), (NOW + 900, [GONE, {**HOME, "arrived": NOW + 700}])):   # settled, and settling
        engine.reset()
        for at, visit in enumerate(visits):
            hass.events.clear()
            engine.begin(hass, LAYOUT, {PERSON: [], PET: []}, {PERSON: HOME, PET: visits[0]}, settles)
            engine.events(hass, {PERSON: HOME, PET: visit}, {PERSON: rooms[at], PET: rooms[at]}, {PET}, NOW + 700 + at)
            told += [(at, name, data["person"], data["room"]) for name, data in hass.events]
    assert told == [(2, "pitterpatter_person_room_changed", PERSON, "Office")]


def test_a_new_start_of_pitterpatter_is_a_new_baseline(house):
    hass, _api = house
    _events(hass, {PERSON: HOME}, NOW, 1.0)
    assert _events(hass, {PERSON: GONE}, NOW + 10, NOW + 5) == []


def test_serving_again_it_begins_from_what_it_is_given(house):
    """Another served in between: what this told and saw last is old, though the settling time is the same one."""
    hass, _api = house
    here, there = {PERSON: ("Kitchen", "Ground")}, {PERSON: ("Office", "Ground")}
    _events(hass, {PERSON: HOME}, NOW, 1.0, here)
    kept = engine.state()
    engine.restore(kept)
    assert _events(hass, {PERSON: GONE}, NOW + 10, 1.0, there) == [], "the other told it, as begin was given"
    assert [e for later in (20, 400) for e in _events(hass, {PERSON: GONE}, NOW + later, 1.0, there)] == []


def test_what_it_is_given_takes_the_place_of_what_it_kept(house):
    hass, _api = house
    engine.rest(hass, LAYOUT, PERSON, ("Den", "Up"), False, NOW)
    kept = {"sleep": {"person.sam": engine.state()["sleep"][PERSON]}, "asked": {PERSON: 7.0}}
    engine._gps_asked[PET] = 5.0
    engine.restore(kept)
    assert engine.state() == kept


def test_the_nights_and_who_was_asked_are_handed_on_and_taken(house):
    hass, _api = house
    engine.rest(hass, LAYOUT, PERSON, ("Den", "Up"), False, NOW)
    engine.rest(hass, LAYOUT, PERSON, ("Den", "Up"), False, NOW + 60)
    engine._gps_asked[PERSON] = 7.0
    kept = engine.state()
    assert kept["asked"] == {PERSON: 7.0} and kept["sleep"][PERSON]["rooms"]
    engine.reset()
    assert engine.state() == {"sleep": {}, "asked": {}} and kept["sleep"], "what was handed on is not emptied with it"
    engine.restore(kept)
    assert engine.state() == kept
    engine.begin(hass, LAYOUT, {PET: []}, {}, 1.0)
    assert engine.state()["sleep"] == {}, "the person owns nothing now"


def test_the_night_of_a_pet_is_not_counted_also_when_an_older_pitterpatter_asks(house):
    hass, _api = house
    engine.rest(hass, LAYOUT, PET, ("Den", "Up"), True, NOW)
    assert engine.state()["sleep"] == {}

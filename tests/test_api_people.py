"""The person stage with its people and adverts sources away, late, or an add-on's: what it goes on doing, and what it takes from them."""
import asyncio
import copy
import time
import types

import pytest

import sextant
from sextant import api, group_apple, group_people, sensor, storage as st, watch_adverts
from homeassistant.config_entries import ConfigEntryChange, ConfigEntryState, SIGNAL_CONFIG_ENTRY_CHANGED
from sextant.const import ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_SECTIONS, ADDON_WIFI, SHARED_SECTIONS
from conftest import make_hass
from test_api_groups import LAYOUT, SECRET, _core_as_it_was, _own, hass  # noqa: F401 - the fixtures
from test_setup import _Entry, _full_hass
from test_person_cycle import APP, ARRIVED, LEFT, LOCATION, OTHER, PERSON, _house, _tracker

SLEEP = "sensor.robin_sextant_person_sleep"
AT = 1_800_000_000.0
FIX = {"entity": APP, "zone": "not_home", "latitude": 51.54, "longitude": -0.1, "accuracy": 15, "reported": AT, "fix_at": None}


def _serve(monkeypatch, **sources):
    """These alone serve their kind of hook; None: nobody does."""
    for kind, source in sources.items():
        monkeypatch.setitem(sextant._engine.hooks, kind, {} if source is None else {ADDON_WIFI: source})


def _source(calls, **answers):
    """An add-on's object: each call answers what is given for it, or raises it."""
    def call(name):
        def answer(*args):
            if isinstance(answers.get(name), Exception):
                raise answers[name]
            return answers.get(name)
        return answer
    return types.SimpleNamespace(**{name: call(name) for name in calls})


def _people_source(**answers):
    return api._shown_people(ADDON_WIFI, _source(api.PEOPLE_CALLS, **answers))


def _adverts_source(**answers):
    return api._shown_adverts(ADDON_WIFI, _source(api.ADVERT_CALLS, **answers))


@pytest.fixture
def house(tmp_path, monkeypatch):
    """(states, cycle, written): the house of test_person_cycle, and the last write of each sensor."""
    states, cycle = _house(tmp_path, monkeypatch)
    written, write = {}, sextant.update_sextant_sensor_state

    def note(hass, entity, state, attrs=None):
        written[entity] = state, attrs
        write(hass, entity, state, attrs)
    monkeypatch.setattr(sextant, "update_sextant_sensor_state", note)
    return states, cycle, written


def _down_the_road(states):
    states.update({APP: _tracker("not_home", 51.54, 30), OTHER: _tracker("not_home", 51.54, 30)})


# --- nobody serves ------------------------------------------------------------- #

def test_with_nobody_serving_there_is_no_gps_no_event_no_sleep_and_nothing_of_the_watches(house, monkeypatch):
    states, cycle, written = house
    _down_the_road(states)
    _serve(monkeypatch, people=None, adverts=None)
    state, source, tracker, events = cycle()
    assert (state, tracker, events) == ("Kitchen", None, []) and source != "gps"
    assert SLEEP not in written and not set(api.ADVERT_FIELDS) & set(written[LOCATION][1])


def test_the_core_s_own_sources_give_all_of_it(house):
    states, cycle, written = house
    _down_the_road(states)
    assert cycle() == ("away", "gps", APP, LEFT)
    assert SLEEP in written and set(api.ADVERT_FIELDS) <= set(written[LOCATION][1])


# --- a source that comes late --------------------------------------------------- #

def _start(monkeypatch, visit):
    """A start of the engine, with this visit restored."""
    monkeypatch.setattr(sextant, "_settle_visits", None)
    monkeypatch.setattr(sextant, "_served_at", 0.0)
    monkeypatch.setattr(sextant, "_person_visits", {PERSON: visit})


AWAY = {"arrived": None, "departed": 1.0, "via": "gps"}


def test_a_source_that_comes_while_settling_tells_who_arrived_since_the_start_and_once(house, monkeypatch):
    _states, cycle, _written = house
    _start(monkeypatch, AWAY)
    _serve(monkeypatch, people=None)
    assert cycle()[3] == []
    sextant._person_visits[PERSON] = {"arrived": time.time(), "departed": None, "via": "ble"}   # home, and nobody there to tell it
    _serve(monkeypatch, people=group_people.SOURCE)
    assert cycle()[3] == ARRIVED
    assert cycle()[3] == []


def test_a_source_that_takes_over_while_settling_does_not_tell_an_arrival_again(house, monkeypatch):
    _states, cycle, _written = house
    _start(monkeypatch, AWAY)
    cycle()
    sextant._person_visits[PERSON] = {"arrived": time.time(), "departed": None, "via": "ble"}
    assert cycle()[3] == ARRIVED
    monkeypatch.setattr(group_people, "_settles", None)   # as a source that has just come
    monkeypatch.setattr(group_people, "_event_visits", {})
    assert cycle()[3] == []


def test_a_source_that_comes_after_settling_tells_nothing_old_but_what_happens_from_then_on(house, monkeypatch):
    states, cycle, _written = house
    _start(monkeypatch, AWAY)
    _serve(monkeypatch, people=None)
    cycle()
    sextant._person_visits[PERSON] = {"arrived": time.time(), "departed": None, "via": "ble"}
    monkeypatch.setattr(sextant, "_events_from", time.time() - 1)
    _serve(monkeypatch, people=group_people.SOURCE)
    assert cycle()[3] == []
    _down_the_road(states)
    assert cycle()[3] == LEFT


def test_a_first_cycle_that_fails_uses_up_none_of_the_settling(house, monkeypatch):
    _states, cycle, _written = house
    _start(monkeypatch, AWAY)
    clock, doors = [time.time()], sextant.persons_mod.exit_doors
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.setattr(sextant.persons_mod, "exit_doors", lambda layout: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        cycle()
    monkeypatch.setattr(sextant.persons_mod, "exit_doors", doors)
    clock[0] += 200
    cycle()
    assert sextant._events_from == group_people._settles == clock[0] + sextant.EVENTS_SETTLE_S


def test_the_core_s_group_that_comes_back_tells_nothing_of_what_it_missed(house, hass, monkeypatch):
    _states, cycle, _written = house
    sextant._sync_addons(hass)
    cycle()
    group_people._event_places[PERSON] = ("Kitchen", "F")
    group_people._place_pending[PERSON] = (("Den", "F"), 1)
    baseline = group_people._event_visits
    sextant._sync_addons(hass)   # still the one that serves
    assert group_people._event_visits is baseline and group_people._event_places and group_people._place_pending
    _own(hass, ADDON_PEOPLE)
    hass.config_entries.by_domain.clear()
    # They left meanwhile, and the add-on told it.
    sextant._person_visits[PERSON] = sextant._settle_visits[PERSON] = {"arrived": None, "departed": time.time(), "via": "ble"}
    sextant._sync_addons(hass)
    assert not group_people._event_places and not group_people._place_pending
    assert cycle()[3] == ARRIVED, "from the visit it was given, not from the home it last knew itself"


def test_restore_is_called_when_the_source_changes_and_not_at_every_sync(hass, monkeypatch):
    given, source = [], _source(api.PEOPLE_CALLS)
    source.restore = given.append
    _own(hass, ADDON_PEOPLE)
    forget = api.get(hass).register_hook(ADDON_PEOPLE, "people", source)
    sextant._sync_addons(hass), sextant._sync_addons(hass)
    assert len(given) == 1
    forget()
    api.get(hass).register_hook(ADDON_PEOPLE, "people", source)   # back again
    assert len(given) == 2


def test_a_reload_of_the_core_s_entry_is_no_new_source(house, hass, monkeypatch):
    _states, cycle, _written = house
    cycle()
    group_people._event_places[PERSON] = ("Kitchen", "F")
    asyncio.run(sextant._restore_runtime(hass))
    assert group_people._event_places == {PERSON: ("Kitchen", "F")} and PERSON in group_people._event_visits


def test_a_told_that_fails_leaves_the_visit_that_was_last_told(house, monkeypatch):
    _states, cycle, _written = house
    _start(monkeypatch, AWAY)
    _serve(monkeypatch, people=_people_source(told=AWAY))
    cycle()
    _serve(monkeypatch, people=_people_source(told=RuntimeError("broken")))
    cycle()
    assert sextant._settle_visits[PERSON]["departed"] == AWAY["departed"]


# --- a change of hands: some cycles with nobody serving between the two ------------ #

@pytest.fixture
def gps_only(house, monkeypatch):
    """The house of someone who carries nothing Sextant tracks: GPS alone places them, and both trackers say home."""
    states, cycle, _written = house
    layout = {"floor": [], "person_trackers": {PERSON: [APP, OTHER]}, "tuning": {"person_log_hours": 0.0}}
    monkeypatch.setattr(sextant, "get_layout", lambda hass: layout)
    _start(monkeypatch, {"arrived": 5.0, "departed": None, "via": "gps"})
    monkeypatch.setattr(sextant, "_events_from", 0.0)
    states.update({APP: _tracker("home", 51.50, 60), OTHER: _tracker("home", 51.50, 90)})
    cycle()
    monkeypatch.setattr(sextant, "_events_from", time.time() - 1)   # settled
    cycle()
    return states, cycle


def _next_source(monkeypatch):
    """The core's group again, knowing nothing: as an add-on's is when it comes, and the core's when it takes back."""
    group_people.restore({})
    _serve(monkeypatch, people=group_people.SOURCE)


def test_someone_home_by_gps_alone_is_not_told_to_come_home_when_the_source_changes(gps_only, monkeypatch):
    _states, cycle = gps_only
    _serve(monkeypatch, people=None)
    assert cycle()[1:] == ("gps", APP, []), "their tracker must not flip to away either"
    _next_source(monkeypatch)
    assert cycle()[1:] == ("gps", APP, []) and cycle()[3] == []


def test_an_add_on_whose_gps_fails_reads_as_nobody_serving(gps_only, monkeypatch):
    _states, cycle = gps_only
    _serve(monkeypatch, people=_people_source(evidence=RuntimeError("broken")))
    evidence, at = sextant._gps_held[PERSON]
    assert cycle()[1:3] == ("gps", APP) and sextant._gps_held[PERSON] == (evidence, at)
    monkeypatch.setitem(sextant._gps_held, PERSON, (evidence, at - sextant.EVENTS_SETTLE_S))
    assert cycle()[1] != "gps" and sextant._person_visits[PERSON]["arrived"] == 5.0


def test_someone_who_goes_while_nobody_serves_is_told_to_have_left_once(gps_only, monkeypatch):
    states, cycle = gps_only
    _serve(monkeypatch, people=None)
    cycle()
    _down_the_road(states)
    assert cycle()[3] == []
    _next_source(monkeypatch)
    assert cycle()[3] == LEFT and cycle()[3] == []


def test_after_a_long_time_with_nobody_serving_nothing_old_is_told_and_what_follows_is(gps_only, monkeypatch):
    states, cycle = gps_only
    _serve(monkeypatch, people=None)
    evidence, at = sextant._gps_held[PERSON]
    monkeypatch.setitem(sextant._gps_held, PERSON, (evidence, at - sextant.EVENTS_SETTLE_S))
    assert cycle()[1] != "gps", "an old fix is no word of where they are"
    assert sextant._person_visits[PERSON]["arrived"] == 5.0, "nobody said they left: a restart now must not tell them as come home"
    _next_source(monkeypatch)
    assert cycle()[1:] == ("gps", APP, [])
    _down_the_road(states)
    assert cycle()[3] == LEFT


def test_a_source_that_changes_while_settling_starts_from_what_was_told(house, monkeypatch):
    states, cycle, _written = house
    _start(monkeypatch, AWAY)
    cycle()
    sextant._person_visits[PERSON] = {"arrived": time.time(), "departed": None, "via": "ble"}
    assert cycle()[3] == ARRIVED
    _serve(monkeypatch, people=None)
    cycle()
    _next_source(monkeypatch)
    _down_the_road(states)
    assert cycle()[3] == [], "the departure waits for the end of the settling"
    monkeypatch.setattr(sextant, "_events_from", time.time() - 1)
    monkeypatch.setattr(group_people, "_settles", sextant._events_from)
    assert cycle()[3] == LEFT


# --- the group is dropped, and its add-on late or not there at all ------------------- #

def _dropped(monkeypatch, *, entry):
    late = {ADDON_PEOPLE} if entry else ()
    monkeypatch.setattr(sextant._engine, "hooks", sextant._hooks_with((), frozenset({ADDON_PEOPLE}), late))
    if not entry:
        monkeypatch.setattr(sextant, "_gps_held", {})   # as _sync_addons does


@pytest.mark.parametrize("entry", [False, True])
def test_someone_bluetooth_loses_has_left_unless_an_add_on_is_still_to_speak(house, monkeypatch, entry):
    _states, cycle, _written = house
    _start(monkeypatch, {"arrived": 5.0, "departed": None, "via": "ble"})
    _dropped(monkeypatch, entry=entry)
    cycle()
    assert sextant._person_visits[PERSON]["arrived"] == 5.0, "quiet, and still here"
    monkeypatch.setattr(sextant, "_events_from", time.time() - 1)   # settled
    monkeypatch.setattr(sextant, "_presence_of", lambda *_a: "away")
    cycle()
    assert (sextant._person_visits[PERSON]["arrived"] is None) is not entry
    assert PERSON in sextant._gps_unknown, "for whoever reads GPS next"


def test_someone_gps_alone_had_at_home_is_not_told_to_come_home_when_the_add_on_comes(gps_only, monkeypatch):
    _states, cycle = gps_only
    _dropped(monkeypatch, entry=False)
    monkeypatch.setattr(sextant, "_served_at", 0.0)   # long ago
    assert cycle()[1] != "gps", "nobody reads it, and nobody is waited for"
    assert PERSON in sextant._gps_unknown and sextant._person_visits[PERSON]["arrived"] == 5.0
    _next_source(monkeypatch)
    assert cycle()[1:] == ("gps", APP, [])


HOME = {APP: ("home", 51.50, 1), OTHER: ("home", 51.50, 1)}


def _installed(monkeypatch, cycle, slow=False):
    """The add-on's entry comes, and it serves at once or a cycle later; what is told in its first cycles."""
    _dropped(monkeypatch, entry=True)
    told = cycle()[3] if slow else []
    _next_source(monkeypatch)
    return told + cycle()[3] + cycle()[3]


def _settled(monkeypatch):
    monkeypatch.setattr(sextant, "_events_from", time.time() - 1)
    if group_people._settles is not None:   # it serves already
        monkeypatch.setattr(group_people, "_settles", sextant._events_from)


def _restart(tmp_path, monkeypatch):
    hass = make_hass(tmp_path)
    asyncio.run(sextant._save_runtime(hass))
    _start(monkeypatch, None)
    sextant._person_visits.clear(), sextant._gps_unknown.clear(), sextant._wifi_lost.clear()
    asyncio.run(sextant._restore_runtime(hass))


def _comes_and_goes(states, cycle):
    """What is told of somebody at home who leaves and is back later."""
    _down_the_road(states)
    left = cycle()[3]
    states.update({e: _tracker(*fix) for e, fix in HOME.items()})
    return left, cycle()[3]


@pytest.mark.parametrize("slow", [False, True])
@pytest.mark.parametrize("settled", [True, False])
@pytest.mark.parametrize("restarts", [0, 1, 2])
def test_installing_the_add_on_tells_nobody_at_home_as_come_home(gps_only, tmp_path, monkeypatch, restarts, settled, slow):
    """An install takes a restart, and then its entry is added: after the start has settled, or before."""
    states, cycle = gps_only
    _dropped(monkeypatch, entry=False)
    cycle()
    for _ in range(restarts):
        _restart(tmp_path, monkeypatch)
        assert cycle()[3] == []
        if settled:
            _settled(monkeypatch)
        cycle()
    assert _installed(monkeypatch, cycle, slow) == []
    _settled(monkeypatch)
    assert cycle()[1:] == ("gps", APP, [])
    assert _comes_and_goes(states, cycle) == (LEFT, ARRIVED)


@pytest.mark.parametrize("restart", [False, True])
def test_someone_away_when_the_add_on_is_installed_is_told_when_they_come_home(gps_only, tmp_path, monkeypatch, restart):
    states, cycle = gps_only
    _down_the_road(states)
    assert cycle()[3] == LEFT
    _dropped(monkeypatch, entry=False)
    monkeypatch.setattr(sextant, "_served_at", 0.0)   # long ago
    cycle()
    if restart:
        departed = sextant._person_visits[PERSON]["departed"]
        _restart(tmp_path, monkeypatch)
        cycle()
        assert sextant._person_visits[PERSON]["departed"] == departed, "since when they are away is kept"
        _settled(monkeypatch)
        cycle()
    assert _installed(monkeypatch, cycle) == []
    states.update({e: _tracker(*fix) for e, fix in HOME.items()})
    assert cycle()[3] == ARRIVED and cycle()[3] == []


@pytest.mark.parametrize("slow", [False, True])
@pytest.mark.parametrize("ago", [0, 3600])
def test_someone_bluetooth_lost_at_home_is_not_told_to_come_home_when_the_add_on_comes(house, monkeypatch, ago, slow):
    """Installed without a restart, or removed ``ago`` seconds before it is added again."""
    states, cycle, _written = house
    states.update({e: _tracker(*fix) for e, fix in HOME.items()})
    _start(monkeypatch, {"arrived": 5.0, "departed": None, "via": "ble"})
    cycle(), _settled(monkeypatch), cycle()
    _dropped(monkeypatch, entry=False)
    monkeypatch.setattr(sextant, "_served_at", time.time() - ago)
    monkeypatch.setattr(sextant, "_presence_of", lambda *_a: "away")
    cycle()
    assert cycle()[0] == "away" and sextant._person_visits[PERSON]["arrived"] is None, "Bluetooth's word, with nobody to read GPS"
    assert _installed(monkeypatch, cycle, slow) == []
    assert _comes_and_goes(states, cycle) == (LEFT, ARRIVED)


@pytest.mark.parametrize("slow", [False, True])
def test_someone_who_comes_home_in_the_minutes_the_add_on_was_removed_is_told(gps_only, monkeypatch, slow):
    states, cycle = gps_only
    _down_the_road(states)
    assert cycle()[3] == LEFT
    _dropped(monkeypatch, entry=False)
    cycle()
    states.update({e: _tracker(*fix) for e, fix in HOME.items()})
    assert cycle()[3] == [] and _installed(monkeypatch, cycle, slow) == ARRIVED


# --- the core yields to the add-on --------------------------------------------------- #

def test_the_nights_go_to_the_add_on_and_come_back(hass, monkeypatch):
    monkeypatch.setattr(group_people, "_person_sleep", {PERSON: NIGHT})
    monkeypatch.setattr(group_people, "_gps_asked", {PERSON: AT})
    _own(hass, ADDON_PEOPLE)
    assert sextant._engine.hooks["people"] == {}
    given, later = [], {"sleep": {PERSON: {**NIGHT, "rooms": {"Kitchen (F)": 90.0}}}, "asked": {PERSON: AT + 60}}
    source = _source(api.PEOPLE_CALLS, state=later)
    source.restore = given.append
    remove = api.get(hass).register_hook(ADDON_PEOPLE, "people", source)
    assert given == [{"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}]
    remove()
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert group_people.state() == later


def test_the_slept_in_sensor_is_neither_made_nor_deleted_while_the_core_does_not_keep_the_nights(hass, monkeypatch):
    made, removed = [], []
    hass.data.update(sextant_sensors={}, sextant_add_entities=lambda sensors, **_: made.extend(s.entity_id for s in sensors))
    entries = {i: types.SimpleNamespace(entity_id=i, platform="sextant", unique_id=u, device_id=None) for i, u in {
        "sensor.gone_sextant_person_sleep": "sextant_person_sleep_gone", "sensor.gone_sextant_person_room": "sextant_person_room_gone"}.items()}
    registry = types.SimpleNamespace(entities=entries, async_get=entries.get, async_remove=removed.append)
    monkeypatch.setattr(sensor, "er", types.SimpleNamespace(async_get=lambda hass: registry))
    monkeypatch.setattr(sensor, "_remove_sextant_device", lambda *args: False)
    _own(hass, ADDON_PEOPLE)
    sensor.ensure_person_sensors(hass, [PERSON, "person.meg"], {"person.meg"})
    sensor.prune_person_sensors(hass, {PERSON})
    assert len(made) == 6 and not [i for i in made if i.endswith("_sleep")]
    assert removed == ["sensor.gone_sextant_person_room"]

    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    sensor.ensure_person_sensors(hass, [PERSON, "person.meg"], {"person.meg"})
    assert made[6:] == [SLEEP, "sensor.meg_sextant_pet_sleep"]
    sensor.prune_person_sensors(hass, {PERSON})
    assert "sensor.gone_sextant_person_sleep" in removed


def test_the_add_on_reads_and_writes_the_trackers_and_no_other_add_on_writes_them():
    assert "person_trackers" in SHARED_SECTIONS
    assert [addon for addon, sections in ADDON_SECTIONS.items() if "person_trackers" in sections] == [ADDON_PEOPLE]


# --- a source that fails, or answers something else ----------------------------- #

@pytest.mark.parametrize("bad", [RuntimeError("broken"), "a text", [1], 5, {"sources": [{}], "rows": 3, "watches": [1]}], ids=lambda b: type(b).__name__)
def test_a_source_that_fails_in_every_call_stops_nothing_and_reads_as_nobody(house, monkeypatch, bad):
    states, cycle, written = house
    _down_the_road(states)
    _serve(monkeypatch, people=_people_source(**dict.fromkeys(api.PEOPLE_CALLS, bad)), adverts=_adverts_source(**dict.fromkeys(api.ADVERT_CALLS, bad)))
    monkeypatch.setattr(sextant, "_events_from", time.time() + 60)   # settling: told() is asked too
    state, source, _tracker_, events = cycle()
    assert (state, events) == ("Kitchen", []) and source != "gps"
    assert not set(api.ADVERT_FIELDS) & set(written[LOCATION][1])


def _evidence(**over):
    return {"sources": [FIX], "ignored": [{"entity": OTHER, "reason": "stale"}], "leave_m": 200.0, "networks": [("net", AT), (None, None)], **over}


def test_good_answers_are_passed_on():
    visit, kept = {"arrived": AT, "departed": None, "via": "gps"}, {"sleep": {PERSON: {}}, "asked": None}
    people = _people_source(evidence=_evidence(), ask=True, told=visit, state=kept)
    assert people.evidence(None, {}, PERSON, AT) == _evidence()
    assert people.ask(None, {}, PERSON, "quiet", False, AT) is True and people.told(PERSON) == visit and people.state() is kept
    said = {"watches": {"watch": True}, "phones": {}, "watches_since": {"watch": [AT, False]}}
    adverts = _adverts_source(worn=False, in_use=True, attributes=said)
    assert adverts.worn(None, "watch", 60) is False and adverts.in_use(None, "phone", 60) is True
    assert adverts.attributes({}, {}, {}, AT, None) is said


@pytest.mark.parametrize("over", [
    {"sources": None}, {"sources": ({},)}, {"ignored": ["x"]}, {"ignored": [{"entity": 5}]},
    {"leave_m": None}, {"leave_m": True}, {"leave_m": float("nan")}, {"networks": None}, {"networks": ["net"]}, {"networks": [("net", "now")]}])
def test_evidence_of_another_shape_is_none_at_all(over):
    assert _people_source(evidence=_evidence(**over)).evidence(None, {}, PERSON, AT) is None


@pytest.mark.parametrize("bad", ["x", {}, *({**FIX, **wrong} for wrong in (
    {"entity": None}, {"zone": 5}, {"latitude": None}, {"latitude": 91.0}, {"longitude": float("inf")}, {"longitude": "1"},
    {"accuracy": float("nan")}, {"accuracy": "wide"}, {"accuracy": 10 ** 400}, {"accuracy": [1]}, {"reported": "now"}, {"fix_at": True},
    {"stationary": "yes"}, {"out": ["unavailable"]}))])
def test_a_bad_fix_is_left_out_alone(bad):
    assert _people_source(evidence=_evidence(sources=[bad, FIX])).evidence(None, {}, PERSON, AT) == _evidence()


@pytest.mark.parametrize("over", [{"accuracy": "15.5"}, {"accuracy": 15.5}, {"accuracy": None}, {"stationary": True}, {"out": "unavailable"},
                                  {"latitude": None, "longitude": None}])
def test_whatever_the_core_s_own_group_answers_is_a_good_fix(over):
    assert _people_source(evidence=_evidence(sources=[{**FIX, **over}])).evidence(None, {}, PERSON, AT)["sources"] == [{**FIX, **over}]


def test_the_answers_are_copies_of_the_add_on_s_own_rows():
    fix, pair, visit = dict(FIX), ["net", AT], {"arrived": AT, "departed": None, "via": "gps", "secret": 1}
    people = _people_source(evidence=_evidence(sources=[fix], networks=[pair]), told=visit)
    given, told = people.evidence(None, {}, PERSON, AT), people.told(PERSON)
    fix["zone"], pair[1], visit["arrived"] = 5, "now", "x"
    assert given["sources"] == [FIX] and given["networks"] == [("net", AT)] and told == {"arrived": AT, "departed": None, "via": "gps"}


@pytest.mark.parametrize("call, answers", [("told", [{"arrived": "x"}, {"departed": float("inf")}, {"via": 1}, "home", {}, {"arrived": None, "departed": None},
                                                     {"arrived": AT, "departed": AT}, {"arrived": -1.0, "departed": None}, {"arrived": AT, "via": 1}]),
                                           ("state", [5, []]), ("ask", [None, 1, "yes"])])
def test_the_other_answers_of_a_wrong_shape_are_none(call, answers):
    arguments = {"told": (PERSON,), "state": (), "ask": (None, {}, PERSON, "quiet", False, AT)}[call]
    for answer in answers:
        assert not getattr(_people_source(**{call: answer}), call)(*arguments), answer


@pytest.mark.parametrize("answer", [
    {"room": {}}, {"watches": {"w": 1}}, {"phones": {5: True}}, {"screens": None}, {"watches_since": {"w": [AT]}},
    {"watches_since": {"w": ["x", True]}}, {"phones_since": {"p": [float("nan"), True]}}, {"phones_since": {"p": [AT, 1]}}])
def test_attributes_other_than_the_adverts_fields_are_not_published(answer):
    assert _adverts_source(attributes=answer).attributes({}, {}, {}, AT, None) == {}


def test_an_object_that_lacks_a_call_is_refused(hass):
    _own(hass, ADDON_WIFI)
    for kind, calls in (("people", api.PEOPLE_CALLS), ("adverts", api.ADVERT_CALLS)):
        for name in calls:
            with pytest.raises(ValueError, match=name):
                api.get(hass).register_hook(ADDON_WIFI, kind, _source(set(calls) - {name}))


def test_a_failure_is_said_once_until_it_works_again(monkeypatch, caplog):
    monkeypatch.setattr(api, "_failing", set())
    answers = {"told": RuntimeError("broken")}
    source = _source(api.PEOPLE_CALLS)
    source.told = lambda person: (_ for _ in ()).throw(answers["told"]) if answers["told"] else None
    people = api._shown_people(ADDON_WIFI, source)
    people.told(PERSON), people.told(PERSON)
    assert len(caplog.records) == 1
    answers["told"] = None
    people.told(PERSON)
    assert api._failing == set()


# --- what an add-on is shown ----------------------------------------------------- #

def test_an_add_on_s_reader_gets_the_tracker_and_never_the_id(monkeypatch):
    asked = []
    source = _source(api.ADVERT_CALLS)
    source.in_use = lambda *args: asked.append(args)
    monkeypatch.setattr(watch_adverts, "tracker_of", lambda hass, irk: "device_tracker.ipad" if irk == SECRET else None)
    adverts = api._shown_adverts(ADDON_WIFI, source)
    adverts.in_use(None, "ipad", 60, SECRET), adverts.in_use(None, "phone", 60)
    assert asked == [(None, "ipad", 60, "device_tracker.ipad"), (None, "phone", 60, None)]


def test_an_add_on_s_people_source_is_shown_the_shared_sections_only():
    seen = []
    source = _source(api.PEOPLE_CALLS)
    source.begin = lambda hass, layout, *rest: seen.append(layout)
    api._shown_people(ADDON_WIFI, source).begin(None, LAYOUT, {}, {}, 0.0)
    assert seen == [{name: LAYOUT[name] for name in SHARED_SECTIONS if name in LAYOUT}]


def test_an_add_on_s_people_source_can_change_none_of_the_core_s_own():
    source, places = _source(api.PEOPLE_CALLS), {PERSON: ("Kitchen", "F")}
    by_person, visits = {PERSON: ["phone"]}, {PERSON: dict(AWAY)}

    def begin(hass, layout, by_person, visits, settles):
        by_person[PERSON].clear(), visits[PERSON].clear(), by_person.clear(), visits.clear()

    def events(hass, visits, places, pets, now):
        visits[PERSON].clear(), visits.clear(), places.clear()
    source.begin, source.events = begin, events
    people = api._shown_people(ADDON_WIFI, source)
    people.begin(None, {}, by_person, visits, 0.0), people.events(None, visits, places, set(), AT)
    assert (by_person, visits, places) == ({PERSON: ["phone"]}, {PERSON: AWAY}, {PERSON: ("Kitchen", "F")})


# --- the two runtime sections ----------------------------------------------------- #

NIGHT = {"night": "2027-01-15", "rooms": {"Kitchen (F)": 60.0}, "places": {"Kitchen (F)": ["Kitchen", "F"]}, "place": None, "at": None}


def test_the_nights_and_who_was_asked_are_kept_through_every_save_while_nobody_serves(tmp_path, monkeypatch):
    hass = make_hass(tmp_path)
    monkeypatch.setattr(group_people, "_person_sleep", {PERSON: NIGHT})
    monkeypatch.setattr(group_people, "_gps_asked", {PERSON: AT})
    asyncio.run(sextant._save_runtime(hass))
    group_people._person_sleep.clear(), group_people._gps_asked.clear()
    _serve(monkeypatch, people=None)

    def stored():
        kept = hass._store_backing[st.STORAGE_KEY_RUNTIME]
        return kept["sleep"], kept["asked"]
    was = stored()
    assert was[0][PERSON]["rooms"] == NIGHT["rooms"] and was[1] == {PERSON: AT}
    hass.data.pop(sextant._PEOPLE_SECTION)
    asyncio.run(sextant._restore_runtime(hass))   # a restart
    for _ in range(2):
        asyncio.run(sextant._save_runtime(hass))
        assert stored() == was


def test_a_new_source_is_given_what_the_last_one_kept(hass, monkeypatch):
    monkeypatch.setattr(group_people, "_person_sleep", {PERSON: NIGHT})
    monkeypatch.setattr(group_people, "_gps_asked", {PERSON: AT})
    given, source = [], _source(api.PEOPLE_CALLS)
    source.restore = given.append
    _own(hass, ADDON_PEOPLE)
    api.get(hass).register_hook(ADDON_PEOPLE, "people", source)
    assert given == [{"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}]


# --- the core yields Apple --------------------------------------------------------------- #

def test_with_apple_s_add_on_not_running_every_bit_is_unknown_and_then_the_add_on_s(hass):
    _own(hass, ADDON_PEOPLE_APPLE)
    adverts = sextant._adverts(sextant._engine)
    assert adverts.worn(hass, "watch", 60) == adverts.in_use(hass, "phone", 60) == api.UNREAD and adverts.attributes({}, {}, {}, AT, None) == {}
    remove = api.get(hass).register_hook(ADDON_PEOPLE_APPLE, "adverts", _source(api.ADVERT_CALLS, worn=False))
    assert sextant._adverts(sextant._engine).worn(hass, "watch", 60) is False
    remove()
    assert sextant._adverts(sextant._engine).worn(hass, "watch", 60) == api.UNREAD
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant._adverts(sextant._engine) is group_apple.SOURCE


def test_an_unread_bit_is_known_by_its_text(hass, monkeypatch):
    says = [True, "".join(["un", "read"])]   # equal to api.UNREAD, but another object
    monkeypatch.setattr(sextant, "_adverts", lambda engine: types.SimpleNamespace(worn=lambda *args: says.pop(0)))
    monkeypatch.setattr(sextant, "_adverts_held", {})
    assert [sextant._advert(sextant._engine, "worn", hass, "watch", 60) for _ in range(2)] == [True, True]


@pytest.fixture
def watch_at_home(tmp_path, monkeypatch):
    """(cycle, serve): somebody away without GPS, whose locked watch the proxies still hear at home."""
    _states, cycle = _house(tmp_path, monkeypatch, watch=True)
    sextant._last_seen["phone"]["updated"] = time.time() - 5000
    _serve(monkeypatch, adverts=_adverts_source(worn=False))
    assert cycle()[3] == LEFT and cycle()[3] == []
    return cycle


@pytest.mark.parametrize("fails", [False, True])
def test_a_watch_left_at_home_brings_nobody_back_while_its_reader_is_away_for_a_moment(watch_at_home, monkeypatch, fails):
    cycle = watch_at_home
    _serve(monkeypatch, adverts=_adverts_source(worn=RuntimeError("broken")) if fails else None)
    assert cycle()[3] == [] and not sextant._carried(sextant._engine, None, {"thing_classes": {"watch": "watch"}}, "watch")
    _serve(monkeypatch, adverts=_adverts_source(worn=False))
    assert cycle()[3] == []
    _serve(monkeypatch, adverts=None)
    for key, (answer, at) in list(sextant._adverts_held.items()):
        sextant._adverts_held[key] = answer, at - sextant.EVENTS_SETTLE_S
    assert cycle()[3] == ARRIVED, "not for ever: then it is unknown, as before anything read it"


def test_a_reader_that_does_not_know_is_believed_at_once(watch_at_home, monkeypatch):
    _serve(monkeypatch, adverts=_adverts_source(worn=None))
    assert watch_at_home()[3] == ARRIVED


def test_taken_back_since_when_a_watch_is_worn_is_the_sensor_s_word_not_the_core_s_old_one(hass):
    watches = {"watch": True}
    group_apple.attributes(watches, {"phone": True}, {}, AT, None)
    _own(hass, ADDON_PEOPLE_APPLE)
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    told = {"watches": watches, "watches_since": {"watch": [AT + 500, False]}}   # taken off and put on again meanwhile
    found = group_apple.attributes(watches, {}, {}, AT + 900, told)
    group_apple.disown()
    assert found["watches_since"] == {"watch": [AT + 500, False]}


def test_the_watch_log_is_the_core_s_only_while_it_has_the_group(tmp_path, monkeypatch):
    async def register_panel(_hass, **_kw):
        pass

    log, entry = [], _Entry()
    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    monkeypatch.setattr(group_apple, "setup", lambda hass: log.append("on") or (lambda: log.append("off")))
    hass = _full_hass(tmp_path, entry)
    before, apple, reloads = hass.config_entries.async_entries, [], []
    hass.config_entries.async_entries = lambda domain=None: apple if domain == ADDON_PEOPLE_APPLE else before(domain)
    hass.config_entries.async_schedule_reload = reloads.append
    changed = types.SimpleNamespace(entry_id="apple", domain=ADDON_PEOPLE_APPLE, state=ConfigEntryState.NOT_LOADED, disabled_by=None)

    def tell(change):
        sextant.async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, change, changed)

    def unload():
        asyncio.run(sextant.async_unload_entry(hass, entry))
        while entry.on_unload:
            entry.on_unload.pop()()

    asyncio.run(sextant.async_setup_entry(hass, entry))
    assert log == ["on"]
    apple.append(changed)
    tell(ConfigEntryChange.ADDED)
    assert log == ["on", "off"], "before the add-on is set up"
    unload()
    asyncio.run(sextant.async_setup_entry(hass, entry))
    assert log == ["on", "off"], "closed once, and not opened beside the add-on's"
    apple.clear()
    tell(ConfigEntryChange.REMOVED)
    assert reloads == [entry.entry_id] and sextant._adverts(sextant._engine) is group_apple.SOURCE
    unload()
    asyncio.run(sextant.async_setup_entry(hass, entry))
    unload()
    assert log == ["on", "off", "on", "off"]


@pytest.mark.parametrize("state, sleep, asked", [
    ({}, {PERSON: NIGHT}, {PERSON: AT}), ({"sleep": [], "asked": 5}, {PERSON: NIGHT}, {PERSON: AT}),
    ({"sleep": {}, "asked": {}}, {PERSON: NIGHT}, {PERSON: AT}),   # as an add-on that has stopped says
    ({"sleep": {}, "asked": {PERSON: AT}}, {}, {PERSON: AT}),
    ({"sleep": {PERSON: NIGHT, "person.a": {"night": 5}, "person.b": 1, "person.c": {**NIGHT, "rooms": {"Kitchen (F)": "long"}}},
      "asked": {PERSON: AT, "person.a": "now"}}, {PERSON: NIGHT}, {PERSON: AT})])
def test_what_a_source_says_is_kept_section_by_section_and_cleaned(hass, monkeypatch, state, sleep, asked):
    hass.data[sextant._PEOPLE_SECTION] = {"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}
    _serve(monkeypatch, people=_people_source(state=state))
    assert sextant._people_state(hass, sextant._engine) == {"sleep": sleep, "asked": asked}


def test_a_source_that_changes_what_it_was_given_changes_nothing_the_core_keeps(hass, monkeypatch):
    def restore(saved):
        saved["sleep"][PERSON]["rooms"].clear(), saved["asked"].clear()
    _own(hass, ADDON_WIFI)
    monkeypatch.setattr(group_people, "attach", lambda hooks: None)
    _serve(monkeypatch, people=None)
    hass.data[sextant._PEOPLE_SECTION] = {"sleep": {PERSON: copy.deepcopy(NIGHT)}, "asked": {PERSON: AT}}
    source = _source(api.PEOPLE_CALLS)
    source.restore = restore
    api.get(hass).register_hook(ADDON_WIFI, "people", source)
    assert sextant._people_state(hass, sextant._engine) == {"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}
    asyncio.run(sextant._save_runtime(hass))
    monkeypatch.setattr(sextant, "_settle_visits", None)
    asyncio.run(sextant._restore_runtime(hass))   # and at a start
    assert sextant._people_state(hass, sextant._engine) == {"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}


def test_the_core_s_group_takes_the_saved_nights_in_place_of_its_own(monkeypatch):
    nights, asked = {PERSON: NIGHT, "person.gone": NIGHT}, {PERSON: AT, "person.gone": AT}
    monkeypatch.setattr(group_people, "_person_sleep", nights)
    monkeypatch.setattr(group_people, "_gps_asked", asked)
    for name in ("_event_visits", "_settles", "_event_places", "_place_pending"):
        monkeypatch.setattr(group_people, name, getattr(group_people, name))   # restore() rebinds them
    group_people.restore({"sleep": {PERSON: NIGHT}, "asked": {}})
    assert (nights, asked) == ({PERSON: NIGHT}, {}) and group_people._person_sleep is nights

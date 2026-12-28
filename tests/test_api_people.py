"""The person stage with its people and adverts sources away, late, or an add-on's: what it goes on doing, and what it takes from them."""
import asyncio
import time
import types

import pytest

import sextant
from sextant import api, group_people, storage as st, watch_adverts
from sextant.const import ADDON_WIFI, SHARED_SECTIONS
from conftest import make_hass
from test_api_groups import LAYOUT, SECRET, _core_as_it_was, _own, hass  # noqa: F401 - the fixtures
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


def test_good_answers_are_passed_on_as_they_are():
    visit, kept = {"arrived": AT, "departed": None, "via": "gps"}, {"sleep": {PERSON: {}}, "asked": None}
    people = _people_source(evidence=_evidence(), ask=True, told=visit, state=kept)
    assert people.evidence(None, {}, PERSON, AT) == _evidence()
    assert people.ask(None, {}, PERSON, "quiet", False, AT) is True and people.told(PERSON) is visit and people.state() is kept
    said = {"watches": {"watch": True}, "phones": {}, "watches_since": {"watch": [AT, False]}}
    adverts = _adverts_source(worn=False, in_use=True, attributes=said)
    assert adverts.worn(None, "watch", 60) is False and adverts.in_use(None, "phone", 60) is True
    assert adverts.attributes({}, {}, {}, AT, None) is said


@pytest.mark.parametrize("over", [
    {"sources": None}, {"sources": ({},)}, {"sources": ["x"]}, {"ignored": ["x"]}, {"ignored": [{"entity": 5}]},
    {"leave_m": None}, {"leave_m": True}, {"leave_m": float("nan")}, {"networks": None}, {"networks": ["net"]}, {"networks": [("net", "now")]},
    *({"sources": [{**FIX, **wrong}]} for wrong in (
        {"entity": None}, {"zone": 5}, {"latitude": None}, {"latitude": 91.0}, {"longitude": float("inf")}, {"longitude": "1"},
        {"accuracy": float("nan")}, {"reported": "now"}, {"fix_at": True}))])
def test_evidence_of_another_shape_is_none_at_all(over):
    assert _people_source(evidence=_evidence(**over)).evidence(None, {}, PERSON, AT) == {"sources": [], "ignored": [], "leave_m": 0.0, "networks": []}


@pytest.mark.parametrize("call, answers", [("told", [{"arrived": "x"}, {"departed": float("inf")}, {"via": 1}, "home"]),
                                           ("state", [{"sleep": []}, {"asked": 5}, []]), ("ask", [None, 1, "yes"])])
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
    _own(hass, ADDON_WIFI)
    monkeypatch.setattr(group_people, "attach", lambda hooks: None)   # as once the core yields it
    api.get(hass).register_hook(ADDON_WIFI, "people", source)
    assert given == [{"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}]

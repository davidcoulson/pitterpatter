"""The person stage with its people and adverts sources away, late, or an add-on's: what it goes on doing, and what it takes from them."""
import asyncio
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
    group_people.disown()
    _serve(monkeypatch, people=group_people.SOURCE)


def test_someone_home_by_gps_alone_is_not_told_to_come_home_when_the_source_changes(gps_only, monkeypatch):
    _states, cycle = gps_only
    _serve(monkeypatch, people=None)
    assert cycle()[1:] == ("gps", APP, []), "their tracker must not flip to away either"
    _next_source(monkeypatch)
    assert cycle()[1:] == ("gps", APP, []) and cycle()[3] == []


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
    monkeypatch.setattr(sextant, "_people_at", time.time() - sextant.EVENTS_SETTLE_S - 1)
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


# --- the core yields to the add-on --------------------------------------------------- #

def test_the_group_forgets_when_the_add_on_has_it_and_gets_the_nights_back(hass, monkeypatch):
    monkeypatch.setattr(group_people, "_person_sleep", {PERSON: NIGHT})
    monkeypatch.setattr(group_people, "_gps_asked", {PERSON: AT})
    for name, value in {"_event_visits": {PERSON: AWAY}, "_settles": 5.0, "_event_places": {PERSON: ("Kitchen", "F")},
                        "_place_pending": {PERSON: ("Office", "F")}, "_gps_fixes": {APP: ()}}.items():
        monkeypatch.setattr(group_people, name, value)
    _own(hass, ADDON_PEOPLE)
    assert sextant._engine.hooks["people"] == {}
    assert group_people.state() == {"sleep": {}, "asked": {}} and group_people._settles is None
    assert not (group_people._event_visits or group_people._event_places or group_people._place_pending or group_people._gps_fixes)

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
    _own(hass, ADDON_PEOPLE)
    api.get(hass).register_hook(ADDON_PEOPLE, "people", source)
    assert given == [{"sleep": {PERSON: NIGHT}, "asked": {PERSON: AT}}]


# --- the core yields Apple --------------------------------------------------------------- #

def test_with_apple_s_add_on_not_running_every_bit_is_unknown_and_then_the_add_on_s(hass):
    _own(hass, ADDON_PEOPLE_APPLE)
    adverts = sextant._adverts(sextant._engine)
    assert adverts.worn(hass, "watch", 60) is None and adverts.in_use(hass, "phone", 60) is None and adverts.attributes({}, {}, {}, AT, None) == {}
    remove = api.get(hass).register_hook(ADDON_PEOPLE_APPLE, "adverts", _source(api.ADVERT_CALLS, worn=False))
    assert sextant._adverts(sextant._engine).worn(hass, "watch", 60) is False
    remove()
    assert sextant._adverts(sextant._engine).worn(hass, "watch", 60) is None
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant._adverts(sextant._engine) is group_apple.SOURCE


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

"""The pet rules behind the "pets" object: those of PitterPatter: Pets, nobody's, late, or an add-on's that fails."""
import copy
import asyncio
import types

import pytest

import pitterpatter
import cycle_house
import pets_addon
from pitterpatter import api, storage as st
from pitterpatter.const import ADDON_PETS, ADDON_WIFI, SHARED_SECTIONS
from conftest import make_hass
from test_api_groups import LAYOUT, SECRET, _core_as_it_was, _own, hass  # noqa: F401 - the fixtures
from test_api_people import _people_source, _serve, _source
from test_person_cycle import APP, OTHER, PERSON, _house, _tracker

HOUR = "1800000000"
POINTS = {"meg": {HOUR: 2.5}, "rex": {HOUR: 1.0}}


def _pets_source(**answers):
    return api._shown_pets(ADDON_WIFI, _source(api.PET_CALLS, **answers))


@pytest.fixture
def points(monkeypatch):
    """The core's own table, POINTS in it."""
    table = {thing: dict(hours) for thing, hours in POINTS.items()}
    monkeypatch.setattr(pitterpatter, "_cat_activity", table)
    return table


# --- where a pet reads outside ------------------------------------------------- #

IN, OUT = (0.5, 0.5), (5.0, 5.0)   # by a proxy, and seven metres from every one of four


@pytest.fixture
def garden(tmp_path, monkeypatch):
    """(cycle, places): cycle(thing, place) runs one engine pass and answers the room published; ``beyond`` holds the
    things whose smoothed fix is three metres past the wall."""
    loop, beyond, kalman = asyncio.new_event_loop(), set(), pitterpatter._kalman_position_update
    monkeypatch.setattr(pitterpatter, "_kalman_position_update",
                        lambda state, thing, *rest: (-300.0, 500.0) if thing in beyond else kalman(state, thing, *rest))
    house_hass, bermuda, _asked = loop.run_until_complete(cycle_house.open_house(tmp_path, monkeypatch))
    layout = cycle_house._layout()
    layout["thing_classes"].update(meg="cat", rex="dog")
    layout["tuning"].update(outside_secs=0.0)
    house_hass._store_backing[st.STORAGE_KEY_LAYOUT] = layout
    loop.run_until_complete(cycle_house.start(house_hass))
    pets_addon.serve(house_hass, monkeypatch)

    def cycle(thing, place=IN):
        bermuda(True, more={(thing, "02:00:00:00:03:02"): place})
        loop.run_until_complete(pitterpatter._cycle_once(house_hass))
        row = next(row for row in pitterpatter.apitricords if row["ent"] == thing)
        return "Outside" if row["outside"] else row["zone"]

    yield cycle, beyond
    loop.run_until_complete(pitterpatter.cycle_recorder.async_close(house_hass))
    loop.close()


def _says(monkeypatch, how):
    """What serves "pets": PitterPatter: Pets, nobody, an add-on that has the place and is not there yet, or one that fails."""
    sources = {"nobody": None, "late": pitterpatter._PETS_LATE, "raises": _pets_source(outside=RuntimeError("broken")),
               "wrong": _pets_source(outside="Garden")}
    if how != "pets":
        _serve(monkeypatch, pets=sources[how])


def _outside_state(thing):
    return dict(pitterpatter._engine.outside_state.get(thing) or {})


@pytest.mark.parametrize("how, outside", [("pets", False), ("late", False), ("raises", False), ("wrong", False), ("nobody", True)])
def test_a_cat_whose_fix_is_past_the_wall(garden, monkeypatch, how, outside):
    cycle, beyond = garden
    beyond.add("meg")
    _says(monkeypatch, how)
    assert (cycle("meg") == "Outside") is outside
    if how in ("late", "raises", "wrong"):
        assert not _outside_state("meg")["outside"]
    row = next(row for row in pitterpatter.apitricords if row["ent"] == "meg")
    assert (row.get("outside_m") is not None) is outside


@pytest.mark.parametrize("how, outside", [("pets", False), ("late", True), ("raises", True), ("wrong", True), ("nobody", False)])
def test_a_dog_in_the_garden_stays_there_until_somebody_can_say(garden, monkeypatch, how, outside):
    cycle, _beyond = garden
    assert cycle("rex", OUT) == "Outside"
    was = _outside_state("rex")["outside_at"]
    _says(monkeypatch, how)
    assert (cycle("rex", IN) == "Outside") is outside
    if outside:
        assert _outside_state("rex")["outside_at"] == was


@pytest.mark.parametrize("how, outside", [("pets", True), ("late", False), ("raises", False), ("wrong", False), ("nobody", False)])
def test_a_dog_indoors_stays_in_until_somebody_can_say(garden, monkeypatch, how, outside):
    cycle, _beyond = garden
    assert cycle("rex", IN) != "Outside"
    _says(monkeypatch, how)
    assert (cycle("rex", OUT) == "Outside") is outside


def _ago(thing, key, seconds):
    pitterpatter._engine.outside_state[thing][key] -= seconds


def _takes(monkeypatch, seconds):
    """Outside needs a spell this long."""
    real = pitterpatter._tuning
    monkeypatch.setattr(pitterpatter, "_tuning", lambda layout, name: seconds if name == "outside_secs" else real(layout, name))


@pytest.mark.parametrize("how", ["late", "raises", "wrong"])
def test_a_dog_nobody_answers_for_is_held_five_minutes_then_goes_by_the_distance_rule(garden, monkeypatch, how):
    cycle, beyond = garden
    assert cycle("rex", OUT) == "Outside"
    _says(monkeypatch, how)
    assert cycle("rex", IN) == "Outside"
    _ago("rex", "unread_since", pitterpatter.EVENTS_SETTLE_S - 30)
    assert cycle("rex", IN) == "Outside"
    _ago("rex", "unread_since", 30)
    assert cycle("rex", IN) != "Outside" and cycle("rex", OUT) != "Outside", "nobody says faint"
    beyond.add("rex")
    assert cycle("rex", IN) == "Outside"


def test_the_five_minutes_are_each_thing_s_own_and_any_answer_ends_them(garden, monkeypatch):
    cycle, beyond = garden
    beyond.update(("meg", "rex"))
    _says(monkeypatch, "late")
    assert cycle("rex") != "Outside"
    _ago("rex", "unread_since", pitterpatter.EVENTS_SETTLE_S)
    assert cycle("meg") != "Outside" and cycle("rex") == "Outside"
    beyond.discard("rex")
    _serve(monkeypatch, pets=_pets_source(outside=None))
    assert cycle("rex") != "Outside" and "unread_since" not in _outside_state("rex")
    beyond.add("rex")
    _says(monkeypatch, "late")
    assert cycle("rex") != "Outside", "held again"


def test_going_upstairs_ends_the_five_minutes(garden, monkeypatch):
    cycle, beyond = garden
    _says(monkeypatch, "late")
    cycle("rex")
    _ago("rex", "unread_since", 3600)
    with monkeypatch.context() as upstairs:
        upstairs.setattr(pitterpatter, "_ground_floor", lambda *args: False)
        cycle("rex")
    beyond.add("rex")
    assert cycle("rex") != "Outside", "down again: held anew, not yet by the distance rule"


def test_a_cat_nobody_answers_for_reads_inside_after_the_five_minutes_too(garden, monkeypatch):
    cycle, beyond = garden
    beyond.add("meg")
    _says(monkeypatch, "late")
    cycle("meg")
    _ago("meg", "unread_since", pitterpatter.EVENTS_SETTLE_S)
    assert cycle("meg") != "Outside"
    assert next(row for row in pitterpatter.apitricords if row["ent"] == "meg").get("outside_m") is None


@pytest.mark.parametrize("was, place, key", [(IN, OUT, "out_since"), (OUT, IN, "in_since")])
def test_a_gap_without_answers_does_not_count_toward_a_spell(garden, monkeypatch, was, place, key):
    cycle, _beyond = garden
    before = cycle("rex", was) == "Outside"
    _takes(monkeypatch, 45.0)
    cycle("rex", place)
    _ago("rex", key, 30)
    rules = pitterpatter._pets(pitterpatter._engine)
    _says(monkeypatch, "late")
    cycle("rex", place)
    assert _outside_state("rex")["out_since"] is None and _outside_state("rex")["in_since"] is None
    _serve(monkeypatch, pets=rules)
    assert (cycle("rex", place) == "Outside") is before
    _ago("rex", key, 44)
    assert (cycle("rex", place) == "Outside") is before
    _ago("rex", key, 1)
    assert (cycle("rex", place) == "Outside") is not before


def test_after_the_five_minutes_a_dog_s_spell_runs_as_ever(garden, monkeypatch):
    cycle, beyond = garden
    _takes(monkeypatch, 45.0)
    beyond.add("rex")
    _says(monkeypatch, "late")
    cycle("rex")
    _ago("rex", "unread_since", pitterpatter.EVENTS_SETTLE_S)
    assert cycle("rex") != "Outside"
    _ago("rex", "out_since", 45)
    assert cycle("rex") == "Outside"


def test_a_pet_upstairs_is_not_asked_about(garden, monkeypatch):
    cycle, _beyond = garden
    asked, source = [], _source(api.PET_CALLS)
    source.outside = lambda *args: asked.append(args) or "out"
    _serve(monkeypatch, pets=api._shown_pets(ADDON_WIFI, source))
    assert cycle("rex", OUT) == "Outside" and len(asked) == 1
    monkeypatch.setattr(pitterpatter, "_ground_floor", lambda *args: False)
    assert cycle("rex", OUT) != "Outside" and len(asked) == 1


def test_a_thing_outside_when_its_class_becomes_cat_reads_inside(garden, monkeypatch):
    cycle, _beyond = garden
    assert cycle("rex", OUT) == "Outside"
    _takes(monkeypatch, 45.0)
    real = pitterpatter.thing_class
    monkeypatch.setattr(pitterpatter, "thing_class", lambda layout, thing: "cat" if thing == "rex" else real(layout, thing))
    assert cycle("rex", OUT) != "Outside"


def test_only_a_pet_s_way_out_is_asked_for_and_once_a_cycle(garden, monkeypatch):
    cycle, beyond = garden
    beyond.update(("phone", "tag"))
    asked, source = [], _source(api.PET_CALLS, outside="exempt")
    source.outside = lambda *args: asked.append(args)
    _serve(monkeypatch, pets=api._shown_pets(ADDON_WIFI, source))
    cycle("meg")
    ((_hass, layout, *rest),) = asked
    assert rest == ["meg", "cat", 3, 0.71] and set(layout) <= set(SHARED_SECTIONS)
    _serve(monkeypatch, pets=pitterpatter._PETS_LATE)
    cycle("meg")
    assert _outside_state("phone")["outside"] and _outside_state("tag")["outside"], "theirs is the core's own rule, whoever has the pets"


# --- an add-on that has the place, before it serves ------------------------------- #

def test_the_core_waits_for_an_add_on_with_an_entry_and_has_no_opinion_without(hass, points):
    assert pitterpatter._pets(pitterpatter._engine) is pitterpatter._NO_PETS
    _own(hass, ADDON_PETS)
    late = pitterpatter._pets(pitterpatter._engine)
    assert late.outside(hass, {}, "meg", "cat", 4, 1.0) == api.UNREAD and late.moved("meg", 0.0, 10.0, True, False) is None
    remove = api.get(hass).register_hook(ADDON_PETS, "pets", _source(api.PET_CALLS, moved=0.5))
    assert pitterpatter._pets(pitterpatter._engine).moved("meg", 0.0, 10.0, True, False) == 0.5
    remove()
    assert pitterpatter._pets(pitterpatter._engine) is pitterpatter._PETS_LATE
    hass.config_entries.by_domain.clear()
    pitterpatter._sync_addons(hass)
    assert pitterpatter._pets(pitterpatter._engine) is pitterpatter._NO_PETS
    assert points == POINTS, "whoever comes and goes"


def test_with_no_add_on_and_nobody_serving_there_is_no_opinion(hass, monkeypatch):
    _serve(monkeypatch, pets=None)
    pets = pitterpatter._pets(pitterpatter._engine)
    assert pets.outside(hass, {}, "meg", "cat", 4, 1.0) is None and pets.moved("meg", 0.0, 10.0, True, False) is None


# --- the points --------------------------------------------------------------------- #

@pytest.mark.parametrize("how", ["pets", "add-on", "nobody", "late", "raises", "wrong", "too much"])
def test_the_core_adds_what_a_moving_collar_earned_to_the_points_it_keeps(garden, points, monkeypatch, how):
    cycle, _beyond = garden
    asked, hour = [], []

    def moved(thing, before, now, shake, fall):
        asked.append((thing, now - before, shake, fall))
        hour.append(str(int(now // 3600 * 3600)))
        return 0.5
    theirs = _source(api.PET_CALLS)
    theirs.moved = moved
    if how != "pets":
        _serve(monkeypatch, pets={
            "add-on": api._shown_pets(ADDON_WIFI, theirs), "nobody": None, "late": pitterpatter._PETS_LATE,
            "raises": _pets_source(moved=RuntimeError("broken")), "wrong": _pets_source(moved=[1]),
            "too much": _pets_source(moved=2.1)}[how])

    def runs(state, thing, _beacon, now):
        state.slot_runs[thing] = [(now - 30.0, True, False), (now, True, False)]
        return {"n": 5, "shake": 1.0, "fall": 0.0} if thing == "meg" else None
    monkeypatch.setattr(pitterpatter, "_slot_share", runs)
    cycle("meg")
    earned = {hour_: value for hour_, value in points["meg"].items() if hour_ != HOUR}
    assert list(earned.values()) == {"pets": [0.5], "add-on": [0.5]}.get(how, []) and points["rex"] == POINTS["rex"]
    assert how != "add-on" or asked == [("meg", 30.0, True, False)] and list(earned) == hour


def test_a_call_that_fails_is_contained_and_told_once_for_each_thing(hass, caplog):
    def bad_for_meg(answer):
        def call(*args):
            if "meg" in args:
                raise RuntimeError("broken")
            return answer
        return call
    shown = api._shown_pets(ADDON_WIFI, types.SimpleNamespace(outside=bad_for_meg("in"), moved=bad_for_meg(0.5)))
    for _ in range(3):   # another thing it works for is no news of this one
        assert [shown.outside(hass, LAYOUT, thing, "dog", 1, 1.0) for thing in ("meg", "rex")] == [api.UNREAD, "in"]
        assert [shown.moved(thing, 0.0, 10.0, True, False) for thing in ("meg", "rex")] == [None, 0.5]
    assert len([r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]) == 2


def test_an_answer_only_like_the_right_one_is_none(hass, caplog):
    class Like(str):
        pass
    shown = _pets_source(outside=Like("out"), moved=0.7)   # 10 s of fast motion earn 0.67
    for _ in range(3):
        assert shown.outside(hass, LAYOUT, "rex", "dog", 1, 1.0) is api.UNREAD and shown.moved("rex", 0.0, 10.0, True, True) is None
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 2


def test_a_source_that_lacks_a_call_is_refused(hass):
    with pytest.raises(ValueError, match="moved"):
        api.get(hass).register_hook(ADDON_WIFI, "pets", _source(["outside"]))


# --- the let-out ------------------------------------------------------------------------ #

def test_the_let_out_is_off_while_nobody_declares_its_setting(monkeypatch):
    from test_positioning import _cat_shut_in_walking
    for name in ("zone_state", "shut_in", "away_since", "let_out", "door_out"):
        monkeypatch.setattr(pitterpatter._engine, name, {})
    assert "door_pet_out_secs" not in pitterpatter.TUNING_SPEC
    assert {room for _t, room in _cat_shut_in_walking(monkeypatch, "shake", {"door_pet_out_secs": 600.0})} == {"Hall"}
    assert "socks" in pitterpatter._engine.shut_in, "the door still holds it"
    pets_addon.declare(monkeypatch)
    assert _cat_shut_in_walking(monkeypatch, "shake")[-1][1] == "Office"


# --- the pets' nights ---------------------------------------------------------- #

NIGHT = {"night": "2027-01-15", "rooms": {"Den (Up)": 60.0}, "places": {"Den (Up)": ["Den", "Up"]}, "place": None, "at": None}
LATER = {**NIGHT, "rooms": {"Den (Up)": 90.0}}


@pytest.fixture
def cat(tmp_path, monkeypatch):
    """(hass, cycle, rest): PERSON's one thing is a cat, whose night People counted until now; ``rest``: whom People is asked about."""
    seen, rest, update = [], [], pitterpatter._update_person_sensors
    monkeypatch.setattr(pitterpatter, "_update_person_sensors", lambda engine, hass: (seen.append(hass), update(engine, hass)))
    states, cycle = _house(tmp_path, monkeypatch, cls="cat")
    states.update({APP: _tracker("home", 51.50, 60), OTHER: _tracker("home", 51.50, 90)})
    _serve(monkeypatch, people=None, pets=None)
    cycle()
    people = _people_source(state={"sleep": {PERSON: NIGHT, "person.sam": NIGHT}, "asked": {}})
    people.rest = lambda *args: rest.append(args)
    _serve(monkeypatch, people=people)
    return seen[0], cycle, rest


def _kept(hass):
    return pitterpatter._people_state(hass, pitterpatter._engine)["sleep"]


def test_a_pet_s_night_is_asked_of_the_pets_source_and_kept_with_the_people_s(cat, monkeypatch):
    hass, cycle, rest = cat
    asked, source = [], _source(api.PET_CALLS)
    source.nights = lambda *args: asked.append(args) or {PERSON: LATER, "person.stranger": LATER}
    _serve(monkeypatch, pets=api._shown_pets(ADDON_WIFI, source))
    cycle(), cycle()
    assert [list(args[1]) for args in asked] == [[PERSON]] * 2 and asked[0][2][PERSON][0] == "Kitchen"
    assert [args[3] for args in asked] == [{PERSON: NIGHT}, {PERSON: LATER}], "it goes on from what People counted"
    assert _kept(hass) == {PERSON: LATER, "person.sam": NIGHT} and rest == []


@pytest.mark.parametrize("how", ["lacks it", "raises", "a list", "a damaged night", "nobody", "late"])
def test_a_pet_s_night_stands_while_nobody_counts_it(cat, monkeypatch, how):
    """Without the call it is an older add-on, which is served as before."""
    hass, cycle, rest = cat
    source = _source([*api.PET_CALLS, *([] if how == "lacks it" else ["nights"])],
                     nights={"raises": RuntimeError("broken"), "a list": [NIGHT], "a damaged night": {PERSON: None}}.get(how))
    _serve(monkeypatch, pets={"nobody": None, "late": pitterpatter._PETS_LATE}.get(how, api._shown_pets(ADDON_WIFI, source)))
    cycle(), cycle()
    assert _kept(hass)[PERSON] == NIGHT and rest == []


def test_without_pets_the_source_is_told_so_and_no_night_is_read(cat, monkeypatch):
    hass, cycle, _rest = cat
    asked, source = [], _source(api.PET_CALLS)
    source.nights = lambda *args: asked.append(args[2:4]) or {}
    _serve(monkeypatch, pets=api._shown_pets(ADDON_WIFI, source))
    monkeypatch.setattr(pitterpatter, "_people_state", lambda *args: pytest.fail("every person's night was copied"))
    pitterpatter._count_pet_nights(hass, pitterpatter._engine, {"person.sam": []}, (), 0.0)
    assert asked == [({}, {})]


def test_a_malformed_night_does_not_take_the_place_of_a_good_one(cat, monkeypatch):
    hass, cycle, _rest = cat
    hass.data[pitterpatter._PEOPLE_SECTION] = {}   # nobody else has it
    answers, source = iter([LATER, {"night": "bad"}]), _source(api.PET_CALLS)
    source.nights = lambda *args: {PERSON: next(answers)}
    _serve(monkeypatch, people=None, pets=api._shown_pets(ADDON_WIFI, source))
    cycle(), cycle()
    assert _kept(hass) == {PERSON: LATER}


def test_a_source_that_spoils_what_it_was_handed_and_fails_costs_no_night(cat, monkeypatch):
    hass, cycle, _rest = cat
    hass.data[pitterpatter._PEOPLE_SECTION] = {}   # nobody else has it
    hass.data[pitterpatter._PET_NIGHTS] = {PERSON: copy.deepcopy(LATER)}
    source = _source(api.PET_CALLS)
    source.nights = lambda _hass, _by_person, _places, kept, _now: (kept[PERSON]["rooms"].clear(), kept.clear(), 1 / 0)
    _serve(monkeypatch, people=None, pets=api._shown_pets(ADDON_WIFI, source))
    cycle()
    assert _kept(hass) == {PERSON: LATER}

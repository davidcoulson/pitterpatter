"""The pet rules behind the "pets" object: the core's own, nobody's, late, or an add-on's that fails."""
import asyncio
import types

import pytest

import sextant
import cycle_house
from sextant import activity, api, group_pets, storage as st
from sextant.const import ADDON_PETS, ADDON_WIFI, FAMILY, SHARED_SECTIONS
from conftest import make_hass
from test_api_groups import LAYOUT, SECRET, _core_as_it_was, _own, hass  # noqa: F401 - the fixtures
from test_api_people import _serve, _source

HOUR = "1800000000"
POINTS = {"meg": {HOUR: 2.5}, "rex": {HOUR: 1.0}}


def _pets_source(**answers):
    return api._shown_pets(ADDON_WIFI, _source(api.PET_CALLS, **answers))


@pytest.fixture
def points(monkeypatch):
    """The core's own table, POINTS in it."""
    table = {thing: dict(hours) for thing, hours in POINTS.items()}
    monkeypatch.setattr(group_pets, "_points", table)
    return table


# --- where a pet reads outside ------------------------------------------------- #

IN, OUT = (0.5, 0.5), (5.0, 5.0)   # by a proxy, and seven metres from every one of four


@pytest.fixture
def garden(tmp_path, monkeypatch):
    """(cycle, places): cycle(thing, place) runs one engine pass and answers the room published; ``beyond`` holds the
    things whose smoothed fix is three metres past the wall."""
    loop, beyond, kalman = asyncio.new_event_loop(), set(), sextant._kalman_position_update
    monkeypatch.setattr(sextant, "_kalman_position_update",
                        lambda state, thing, *rest: (-300.0, 500.0) if thing in beyond else kalman(state, thing, *rest))
    house_hass, bermuda, _asked = loop.run_until_complete(cycle_house.open_house(tmp_path, monkeypatch))
    layout = cycle_house._layout()
    layout["thing_classes"].update(meg="cat", rex="dog")
    layout["tuning"].update(outside_secs=0.0)
    house_hass._store_backing[st.STORAGE_KEY_LAYOUT] = layout
    loop.run_until_complete(cycle_house.start(house_hass))

    def cycle(thing, place=IN):
        bermuda(True, more={(thing, "02:00:00:00:03:02"): place})
        loop.run_until_complete(sextant._cycle_once(house_hass))
        row = next(row for row in sextant.apitricords if row["ent"] == thing)
        return "Outside" if row["outside"] else row["zone"]

    yield cycle, beyond
    loop.run_until_complete(sextant.cycle_recorder.async_close(house_hass))
    loop.close()


def _says(monkeypatch, how):
    """What serves "pets": the core, nobody, an add-on that has the place and is not there yet, or one that fails."""
    sources = {"nobody": None, "late": sextant._PETS_LATE, "raises": _pets_source(outside=RuntimeError("broken")),
               "wrong": _pets_source(outside="Garden")}
    if how != "core":
        _serve(monkeypatch, pets=sources[how])


def _outside_state(thing):
    return dict(sextant._engine.outside_state.get(thing) or {})


@pytest.mark.parametrize("how, outside", [("core", False), ("late", False), ("raises", False), ("wrong", False), ("nobody", True)])
def test_a_cat_whose_fix_is_past_the_wall(garden, monkeypatch, how, outside):
    cycle, beyond = garden
    beyond.add("meg")
    _says(monkeypatch, how)
    assert (cycle("meg") == "Outside") is outside
    if how in ("late", "raises", "wrong"):
        assert _outside_state("meg") == {}, "not even touched"
    row = next(row for row in sextant.apitricords if row["ent"] == "meg")
    assert (row.get("outside_m") is not None) is outside


@pytest.mark.parametrize("how, outside", [("core", False), ("late", True), ("raises", True), ("wrong", True), ("nobody", False)])
def test_a_dog_in_the_garden_stays_there_until_somebody_can_say(garden, monkeypatch, how, outside):
    cycle, _beyond = garden
    assert cycle("rex", OUT) == "Outside"
    was = _outside_state("rex")
    _says(monkeypatch, how)
    assert (cycle("rex", IN) == "Outside") is outside
    if outside:
        assert _outside_state("rex") == was


@pytest.mark.parametrize("how, outside", [("core", True), ("late", False), ("raises", False), ("wrong", False), ("nobody", False)])
def test_a_dog_indoors_stays_in_until_somebody_can_say(garden, monkeypatch, how, outside):
    cycle, _beyond = garden
    assert cycle("rex", IN) != "Outside"
    was = _outside_state("rex")
    _says(monkeypatch, how)
    assert (cycle("rex", OUT) == "Outside") is outside
    if how in ("late", "raises", "wrong"):
        assert _outside_state("rex") == was


def test_only_a_pet_s_way_out_is_asked_for_and_once_a_cycle(garden, monkeypatch):
    cycle, beyond = garden
    beyond.update(("phone", "tag"))
    asked, source = [], _source(api.PET_CALLS, outside="exempt")
    source.outside = lambda *args: asked.append(args)
    _serve(monkeypatch, pets=api._shown_pets(ADDON_WIFI, source))
    cycle("meg")
    ((_hass, layout, *rest),) = asked
    assert rest == ["meg", "cat", 3, 0.71] and set(layout) <= set(SHARED_SECTIONS)
    _serve(monkeypatch, pets=sextant._PETS_LATE)
    cycle("meg")
    assert _outside_state("phone")["outside"] and _outside_state("tag")["outside"], "theirs is the core's own rule, whoever has the pets"


def test_the_core_s_rule_of_each_class(hass):
    ask = lambda cls, n, m, layout=LAYOUT: group_pets.outside(hass, layout, "x", cls, n, m)
    assert ask("cat", 4, 4.2) == "exempt"
    assert [ask("dog", *heard) for heard in ((4, 4.2), (11, 0.8), (8, 4.2))] == ["out", "in", "between"]
    assert ask("dog", 4, 4.2, {"tuning": {"outside_faint_prox": 0}}) is None and ask("paw", 4, 4.2) is None


# --- an add-on that has the place, before it serves ------------------------------- #

def test_the_core_waits_for_an_add_on_with_an_entry_and_takes_the_pets_back(hass, points, monkeypatch):
    assert sextant._pets(sextant._engine) is group_pets.SOURCE
    monkeypatch.setattr(api, "HANDED_OVER", api.HANDED_OVER | {ADDON_PETS})
    _own(hass, ADDON_PETS)
    pets = sextant._pets(sextant._engine)
    assert pets.outside(hass, {}, "meg", "cat", 4, 1.0) == api.UNREAD and pets.moved("meg", 0.0, 10.0, True, False) is None
    assert points == POINTS and sextant._pet_activity(hass)["things"] == POINTS
    points.clear()   # what the core's own kept in the meantime is not looked at
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant._pets(sextant._engine) is group_pets.SOURCE and points == POINTS


def test_with_no_add_on_and_nobody_serving_there_is_no_opinion(hass, monkeypatch):
    _serve(monkeypatch, pets=None)
    assert sextant._pets(sextant._engine).outside(hass, {}, "meg", "cat", 4, 1.0) is None


# --- the points --------------------------------------------------------------------- #

@pytest.mark.parametrize("how", ["nobody", "late", "raises", "wrong"])
def test_the_points_stand_through_every_save_and_a_restart_while_nobody_can_say(tmp_path, points, monkeypatch, how):
    hass = make_hass(tmp_path)
    asyncio.run(sextant._save_runtime(hass))
    points.clear()
    broken = RuntimeError("broken")
    _serve(monkeypatch, pets={"nobody": None, "late": sextant._PETS_LATE,
                              "raises": _pets_source(state=broken, activity=broken, restore=broken),
                              "wrong": _pets_source(state=[1], activity={"fast_weight": 4, "things": {"meg": 3}})}[how])

    def kept():
        return hass._store_backing[st.STORAGE_KEY_RUNTIME]["activity"], sextant._pet_activity(hass)
    assert kept() == (POINTS, {"fast_weight": activity.FAST_WEIGHT, "things": POINTS})
    hass.data.pop(sextant._PETS_SECTION)
    asyncio.run(sextant._restore_runtime(hass))
    for _ in range(2):
        asyncio.run(sextant._save_runtime(hass))
        assert kept() == (POINTS, {"fast_weight": activity.FAST_WEIGHT, "things": POINTS})


def test_a_new_server_is_given_the_points_and_gives_them_back(hass, points, monkeypatch):
    given, theirs = [], _source(api.PET_CALLS)
    theirs.restore, theirs.state = given.append, lambda: {"activity": {"meg": {HOUR: 9.0}}}
    monkeypatch.setattr(api, "HANDED_OVER", api.HANDED_OVER | {ADDON_PETS})
    monkeypatch.setattr(api, "FAMILY", (*FAMILY, ADDON_PETS))
    _own(hass, ADDON_PETS)
    api.get(hass).register_hook(ADDON_PETS, "pets", theirs)
    assert given == [{"activity": POINTS}]
    given[0]["activity"]["meg"][HOUR] = 0.0
    assert points == hass.data[sextant._PETS_SECTION] == POINTS, "a copy"
    sextant._sync_addons(hass)
    assert len(given) == 1, "the same one goes on serving"
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert points == {"meg": {HOUR: 9.0}}, "as the add-on had them, none added to the core's old ones"


def test_an_emptied_server_takes_no_points_with_it(hass, points, monkeypatch):
    sextant._pets_state(hass, sextant._engine)
    _serve(monkeypatch, pets=_pets_source(state={"activity": {}}))
    assert sextant._pets_state(hass, sextant._engine) == POINTS


def test_the_pages_of_the_toybox_get_the_server_s_points(hass, monkeypatch):
    theirs = {"fast_weight": 7, "things": {"socks": {HOUR: 3.0}, "gone": {HOUR: 1.0}}}
    _serve(monkeypatch, pets=_pets_source(activity=theirs))
    got = api.get(hass).pet_activity()
    assert got == {"fast_weight": 7, "things": {"socks": {"class": "cat", "owner": None, "buckets": {HOUR: 3.0}}}}
    got["things"]["socks"]["buckets"].clear()
    assert theirs["things"]["socks"] == {HOUR: 3.0}


@pytest.mark.parametrize("wrong", [
    [], {"things": {}}, {"fast_weight": 4}, {"fast_weight": True, "things": {}}, {"fast_weight": 4, "things": {"meg": {"noon": 1.0}}},
    {"fast_weight": 4, "things": {"meg": {HOUR: float("nan")}}}, {"fast_weight": 4, "things": {"meg": {HOUR: -1.0}}},
    {"fast_weight": 4, "things": {3: {}}},
])
def test_points_of_the_wrong_shape_are_no_answer(wrong):
    assert _pets_source(activity=wrong).activity() is None


def test_a_call_that_fails_is_contained_and_told_once_for_each_thing(hass, caplog):
    broken = _pets_source(**dict.fromkeys(api.PET_CALLS, RuntimeError("broken")))
    good = _source(api.PET_CALLS)
    def outside(_hass, _layout, thing, *_rest):
        if thing == "meg":
            raise RuntimeError("broken")
    good.outside = outside
    one_bad = api._shown_pets(ADDON_WIFI, good)
    for _ in range(3):   # another thing it works for is no news of this one
        assert [one_bad.outside(hass, LAYOUT, thing, "cat", 1, 1.0) for thing in ("meg", "rex")] == [api.UNREAD, None]
    assert len([r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]) == 1
    api._failing.clear()
    assert broken.outside(hass, LAYOUT, "meg", "cat", 1, 1.0) == api.UNREAD
    assert [broken.moved("meg", 0.0, 1.0, True, False), broken.activity(), broken.renamed("a", "b"), broken.forget("a"),
            broken.state(), broken.restore({})] == [None] * 6


def test_a_source_that_lacks_a_call_is_refused(hass, monkeypatch):
    monkeypatch.setattr(api, "HANDED_OVER", api.HANDED_OVER | {ADDON_PETS})
    with pytest.raises(ValueError, match="moved"):
        api.get(hass).register_hook(ADDON_WIFI, "pets", _source([call for call in api.PET_CALLS if call != "moved"]))


# --- rename and forget --------------------------------------------------------------- #

RENAMED = {"thing_ids": {"old": "device 1"}, "thing_names": {"old": "Meg"}}


def _told():
    told, source = [], _source(api.PET_CALLS)
    source.renamed, source.forget = lambda *args: told.append(args), lambda thing: told.append(thing)
    return told, api._shown_pets(ADDON_WIFI, source)


def test_a_rename_reaches_the_server_and_the_kept_points(tmp_path, monkeypatch):
    hass = make_hass(tmp_path)
    asyncio.run(st.save_layout(hass, {"floor": [], **RENAMED}))
    hass.data[sextant._PETS_SECTION] = {"old": {HOUR: 1.0}}
    told, source = _told()
    _serve(monkeypatch, pets=source)
    asyncio.run(sextant.carry_renamed_thing_settings(hass, {"new"}, {"new": "device 1"}))
    assert told == [("old", "new")] and hass.data[sextant._PETS_SECTION] == {"new": {HOUR: 1.0}}


def test_a_forgotten_thing_s_points_go_and_do_not_come_back(tmp_path, monkeypatch):
    hass = make_hass(tmp_path)
    asyncio.run(st.save_layout(hass, {"floor": []}))
    hass.data[sextant._PETS_SECTION] = {"old": {HOUR: 1.0}}
    told, source = _told()
    _serve(monkeypatch, pets=source)
    sextant._forget_thing_state("old")   # as for a pet that is still tracked: only its sighting goes
    assert told == [] and hass.data[sextant._PETS_SECTION]
    asyncio.run(sextant.forget_thing_settings(hass, ["old"]))
    assert told == ["old"] and not hass.data[sextant._PETS_SECTION]


def test_the_core_s_own_points_follow_a_rename_but_never_replace_another_s(points):
    group_pets.SOURCE.renamed("meg", "rex")
    assert points == POINTS
    group_pets.SOURCE.renamed("meg", "tom")
    assert points == {"tom": {HOUR: 2.5}, "rex": {HOUR: 1.0}}
    group_pets.SOURCE.forget("tom"), group_pets.SOURCE.forget("nobody")
    assert points == {"rex": {HOUR: 1.0}}


# --- the let-out ------------------------------------------------------------------------ #

def test_the_let_out_is_off_while_nobody_declares_its_setting(monkeypatch):
    from test_positioning import _cat_shut_in_walking
    for name in ("zone_state", "shut_in", "away_since", "let_out", "door_out"):
        monkeypatch.setattr(sextant._engine, name, {})
    assert _cat_shut_in_walking(monkeypatch, "shake")[-1][1] == "Office"
    monkeypatch.delitem(sextant.TUNING_SPEC, "door_pet_out_secs")
    assert {room for _t, room in _cat_shut_in_walking(monkeypatch, "shake", {"door_pet_out_secs": 600.0})} == {"Hall"}
    assert "socks" in sextant._engine.shut_in, "the door still holds it"

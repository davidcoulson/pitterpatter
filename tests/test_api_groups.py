"""What an add-on may register of a group (vacuums, mmWave, Wi-Fi), and how the core yields that group and takes it back."""
import asyncio
import copy
import re
import types
from pathlib import Path

import pytest
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError

import sextant
from sextant import api, const, group_wifi, hooks, layout_check, robots, storage, tuning_page, world, ws
from sextant.const import (
    ADDON_LAB, ADDON_NAMES, ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_PETS, ADDON_RADAR, ADDON_SECTIONS, ADDON_VACUUMS, ADDON_WIFI, FAMILY, GROUP_COMMANDS, GROUP_TAPS, SHARED_SECTIONS,
)
from conftest import make_hass
import test_floor_steps
from test_api import _Entries, _reloaded_api
from test_setup import _Entry, _full_hass
from test_ws import _Conn

SECRET = "0123456789abcdef-an-irk"
LAYOUT = {"floor": [{"name": "F", "scale": 50.0, "receivers": []}], "robots": {"vacuum.rocky": {"floor": "F"}},
          "thing_classes": {"socks": "cat"}, "thing_ids": {"socks": SECRET}, "something_else": SECRET,
          "tuning": {"zone_switch_secs": 12}}
GROUPS = {ADDON_VACUUMS: "vacuums", ADDON_RADAR: "radar", ADDON_WIFI: "wifi", ADDON_PEOPLE: "people",
          ADDON_PEOPLE_APPLE: "apple", ADDON_PETS: "pets"}


@pytest.fixture(autouse=True)
def _core_as_it_was(monkeypatch):
    monkeypatch.setattr(api, "_failing", set())
    monkeypatch.setattr(api, "HANDED_OVER", frozenset({*GROUPS, ADDON_LAB}))   # as on a core with every add-on's own part in
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC), {group: dict(rows) for group, rows in tuning_page.PAGE.items()}
    yield
    sextant._engine.hooks = was[0]
    for table, before in ((sextant.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


@pytest.fixture
def hass(tmp_path):
    hass = make_hass(tmp_path)
    hass.data["sextant"] = {"layout": copy.deepcopy(LAYOUT)}
    hass.data["sextant"]["api"] = api.SextantApi(hass)
    hass.config_entries = _Entries()
    return hass


def _own(hass, *addons):
    for addon in addons:
        hass.config_entries.by_domain[addon] = [types.SimpleNamespace(entry_id=addon)]
    sextant._sync_addons(hass)


def _owners():
    return {kind: list(owners) for kind, owners in sextant._engine.hooks.items()}


def test_the_vacuums_are_handed_over():
    assert const.HANDED_OVER == {ADDON_VACUUMS, ADDON_LAB, ADDON_RADAR, ADDON_WIFI, ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_PETS}


# --- hooks ----------------------------------------------------------------------


def test_without_an_add_on_every_group_is_the_core_s(hass):
    before = _owners()
    sextant._sync_addons(hass)
    assert _owners() == before and sextant._engine.hooks["things"]["vacuums"] is robots._vacuum_things


def test_the_core_yields_a_group_with_an_add_on_and_takes_it_back(hass):
    before = _owners()
    _own(hass, *GROUPS)
    assert _owners() == {**dict.fromkeys(hooks.KINDS, []), "things": ["vacuums"], "payload": [ADDON_RADAR, ADDON_WIFI], "pets": [ADDON_PETS]}
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"vacuum_rocky": False}, "the layout still says which vacuums there are"
    assert api._failing == set(), "an add-on that is still starting is no failure to warn of"

    remove = api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})
    assert _owners()["things"] == [ADDON_VACUUMS]
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"rocky": True}
    assert remove() is None   # Home Assistant refuses an unload callback that answers something true
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"vacuum_rocky": False}

    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert _owners() == before


def test_the_loops_of_a_group_this_core_cannot_hand_over_go_on(tmp_path, monkeypatch):
    """The add-on refuses to run on this core: without the core's loop there are no radars at all."""
    async def register_panel(_hass, **_kw):
        pass

    monkeypatch.setattr(api, "HANDED_OVER", frozenset())
    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    hass = _full_hass(tmp_path, entry := _Entry())
    before = hass.config_entries.async_entries
    add_on = {domain: types.SimpleNamespace(entry_id=domain, domain=domain, state=ConfigEntryState.SETUP_RETRY, disabled_by=None)
              for domain in (ADDON_RADAR,)}
    hass.config_entries.async_entries = lambda domain=None: [add_on[domain]] if domain in add_on else before(domain)
    asyncio.run(sextant.async_setup_entry(hass, entry))
    assert "sextant_radar_task" in hass.data
    radar = hass.data["sextant_radar_task"]
    for changed in add_on.values():
        sextant.async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.ADDED, changed)
    assert hass.data.get("sextant_radar_task") is radar and not radar.cancelled
    asyncio.run(sextant.async_unload_entry(hass, entry))


def test_a_group_this_core_cannot_hand_over_stays_the_core_s(hass, monkeypatch):
    """An add-on that needs a newer core has an entry too, and refuses to run: the group would run nowhere."""
    monkeypatch.setattr(api, "HANDED_OVER", frozenset({ADDON_VACUUMS}))
    before = _owners()
    _own(hass, ADDON_RADAR, ADDON_WIFI)
    assert _owners() == before
    a = api.get(hass)
    for addon in (ADDON_RADAR, ADDON_WIFI):
        with pytest.raises(ValueError, match="hand over"):   # or it would run beside the core's
            a.register_hook(addon, "forget", print)
        with pytest.raises(ValueError, match="hand over"):
            a.register_tuning(addon, [])

    async def answer(_hass, _msg):
        return "the add-on's"
    a.register_command("sextant/wifi/heat/clear", answer)
    assert (1, "the add-on's") not in _call(hass, "sextant/wifi/heat/clear").results
    _own(hass, ADDON_VACUUMS)
    assert _owners()["things"] == ["vacuums"]


def test_registrations_of_a_group_an_older_core_cannot_hand_over_are_ignored(hass, monkeypatch):
    before = _owners()
    _own(hass, ADDON_RADAR)
    api.get(hass).register_hook(ADDON_RADAR, "forget", print)
    api.get(hass).register_tuning(ADDON_RADAR, [("Robots and mmWave", None, {"mmwave_x": ((True, bool), "a", "b")})])
    monkeypatch.setattr(api, "HANDED_OVER", frozenset())   # reload_code to an older version
    sextant._sync_addons(hass)
    assert _owners() == before and sextant.TUNING_SPEC == sextant._CORE_TUNING[0]


def test_a_hook_of_a_kind_this_core_lacks_is_left_out_and_said(hass, caplog):
    """Registrations outlive reload_code, which may bring an older core."""
    _own(hass, ADDON_VACUUMS)
    api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})
    hass.data[api.REGISTERED]["hooks"]["later_kind", ADDON_VACUUMS] = (object(), print)
    sextant._sync_addons(hass)
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"rocky": True} and "later_kind" not in sextant._engine.hooks
    assert "later_kind" in caplog.text and ADDON_NAMES[ADDON_VACUUMS] in caplog.text


def test_a_kind_nobody_said_where_the_layout_is_in_is_refused(hass, monkeypatch, caplog):
    assert set(api.LAYOUT_ARGUMENT) == set(hooks.KINDS), "say of a new kind which argument is the layout, or None"
    _own(hass, ADDON_VACUUMS)
    monkeypatch.setattr(hooks, "KINDS", (*hooks.KINDS, "new_kind"))
    with pytest.raises(ValueError):
        api.get(hass).register_hook(ADDON_VACUUMS, "new_kind", print)
    hass.data.setdefault(api.REGISTERED, {}).setdefault("hooks", {})["new_kind", ADDON_VACUUMS] = (object(), print)
    sextant._sync_addons(hass)
    assert sextant._engine.hooks["new_kind"] == {} and "new_kind" in caplog.text


def test_an_add_on_s_hooks_are_asked_and_told(hass):
    _own(hass, ADDON_RADAR)
    told = []
    a = api.get(hass)
    a.register_hook(ADDON_RADAR, "adjust_fix", lambda entity, floor, layout: {"cords": (1, 2), "conf": 0.5, "by": floor})
    a.register_hook(ADDON_RADAR, "forget", told.append)
    a.register_hook(ADDON_RADAR, "floor_moved", told.append)
    assert hooks.adjusted_fix(sextant._engine.hooks, "socks", "F", LAYOUT) == {"cords": (1, 2), "conf": 0.5, "by": "F"}
    hooks.forget(sextant._engine.hooks, "socks")
    hooks.floor_moved(sextant._engine.hooks, "F")
    assert told == ["socks", "F"]


def test_a_hook_never_sees_an_id_or_a_section_that_is_not_shared(hass):
    _own(hass, *GROUPS)
    seen = []
    a = api.get(hass)
    a.register_hook(ADDON_VACUUMS, "things", lambda layout: seen.append(layout) or {})
    a.register_hook(ADDON_RADAR, "adjust_fix", lambda entity, floor, layout: seen.append(layout))
    for layout in (LAYOUT, []):   # a fresh install's is an empty list
        hooks.things(sextant._engine.hooks, layout)
        hooks.adjusted_fix(sextant._engine.hooks, "socks", "F", layout)
    assert SECRET not in repr(seen)
    assert seen[0] == seen[1] == {key: LAYOUT[key] for key in ("floor", "robots", "thing_classes")} and seen[2] == seen[3] == {}


def test_an_add_on_s_floor_factors_reach_the_floor_scores_and_see_only_the_shared_sections(hass, monkeypatch):
    layout = {**LAYOUT, "floor": test_floor_steps.LAYOUT["floor"]}
    monkeypatch.setattr(test_floor_steps, "LAYOUT", layout)
    _own(hass, ADDON_WIFI)
    seen = []
    api.get(hass).register_hook(ADDON_WIFI, "floor_factors", lambda *asked: seen.append(asked) or {"Up": 0.5})
    assert _owners()["floor_factors"] == [ADDON_WIFI], "and not the core's Wi-Fi beside it"
    state = sextant.engine_state.EngineState()
    state.hooks = sextant._engine.hooks
    case = test_floor_steps._elect(state, None, F=0.6, Up=0.6)[1]
    assert seen == [("x", {key: layout[key] for key in ("floor", "robots", "thing_classes")}, ["F", "Up"])]
    assert case.scores["F"] == case.prox_scores["F"] * case.biases["F"]
    assert case.scores["Up"] == case.prox_scores["Up"] * case.biases["Up"] * 0.5


@pytest.mark.parametrize("kind", hooks.KINDS)
def test_no_kind_of_hook_is_handed_an_id(hass, kind):
    _own(hass, *GROUPS)
    seen = []
    hook = lambda *args: seen.extend(args)
    if kind == "presence":   # an object, whose begin and sample get the layout
        source = types.SimpleNamespace(**{name: hook for name in api.PRESENCE_CALLS})
        api.get(hass).register_hook(ADDON_WIFI, kind, source)
        shown = sextant._engine.hooks[kind][ADDON_WIFI]
        shown.begin(hass, LAYOUT, {})
        shown.sample(hass, LAYOUT, {}, {}, [], {}, 0.0)
        layouts = [arg for arg in seen if isinstance(arg, dict) and "floor" in arg]
        assert len(layouts) == 2 and SECRET not in str(layouts)   # (hass itself holds the whole layout)
        return
    if kind in ("people", "adverts"):
        answers = {"evidence": sextant._NO_PEOPLE.evidence(), "ask": True, "attributes": {}}
        source = types.SimpleNamespace(**{name: lambda *args, name=name: seen.extend(args) or answers.get(name) for name in api.OBJECTS[kind]})
        api.get(hass).register_hook(ADDON_WIFI, kind, source)
        shown = sextant._engine.hooks[kind][ADDON_WIFI]
        if kind == "people":
            shown.begin(hass, LAYOUT, {}, {}, 0.0), shown.evidence(hass, LAYOUT, "p", 0.0), shown.rest(hass, LAYOUT, "p", None, False, 0.0)
            assert shown.ask(hass, LAYOUT, "p", "quiet", False, 0.0) is True
            assert len([arg for arg in seen if isinstance(arg, dict) and "floor" in arg]) == 4
        else:
            shown.in_use(hass, "ipad", 60.0, SECRET)
            assert seen[1:] == ["ipad", 60.0, None]   # no such entry: no tracker, and never the id asked with
        assert SECRET not in repr([arg for arg in seen if arg is not hass])
        return
    if kind == "pets":
        source = types.SimpleNamespace(**{name: hook for name in api.PET_CALLS})
        api.get(hass).register_hook(ADDON_WIFI, kind, source)
        sextant._engine.hooks[kind][ADDON_WIFI].outside(hass, LAYOUT, "socks", "cat", 1, 2.0)
        assert [arg for arg in seen if isinstance(arg, dict) and "floor" in arg] and SECRET not in repr([arg for arg in seen if arg is not hass])
        return
    api.get(hass).register_hook(ADDON_WIFI, kind, hook)
    # As the positioning calls them, not by what LAYOUT_ARGUMENT says: that may be wrong.
    asked = {"things": lambda all_: hooks.things(all_, LAYOUT), "adjust_fix": lambda all_: hooks.adjusted_fix(all_, "socks", "F", LAYOUT),
             "forget": lambda all_: hooks.forget(all_, "socks"), "floor_moved": lambda all_: hooks.floor_moved(all_, "F"),
             "payload": lambda all_: hooks.payload(all_, "positions"),
             "floor_factors": lambda all_: hooks.floor_factors(all_, "socks", LAYOUT, ["F"]),
             "floor_cells": lambda all_: all_["floor_cells"][ADDON_WIFI]("F")}
    asked[kind](sextant._engine.hooks)
    assert seen and SECRET not in repr(seen)


def test_a_hook_survives_a_core_reload_and_its_remover_works_while_the_core_is_down(hass):
    _own(hass, ADDON_VACUUMS)
    remove_old = api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"old": True})
    remove = api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})
    remove_old()   # replaced already: takes nothing out
    asyncio.run(sextant._reset_runtime_state(hass))   # as reload_code does
    sextant._sync_addons(hass)
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"rocky": True}
    assert api.get(hass) is None
    remove()
    sextant._sync_addons(hass)
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"vacuum_rocky": False}


def test_only_an_add_on_of_the_family_registers_and_only_a_known_hook(hass):
    a = api.get(hass)
    for addon, kind in (("light", "things"), ("sextant", "things"), (ADDON_VACUUMS, "elect")):
        with pytest.raises(ValueError):
            a.register_hook(addon, kind, print)
    with pytest.raises(ValueError):
        a.register_tuning("light", [])


# --- tuning ---------------------------------------------------------------------

BLOCKS = [("Robots and mmWave", None, {"robot_poll_secs": ((45.0, float, 20.0, 300.0), "Ask the vacuum", "Its help")}),
          ("Vacuums", None, {"robot_trail": ((True, bool), "Draw its trail", "Help")})]


def _apply(hass, *args, **kwargs):
    return asyncio.run(sextant.async_apply_tuning(hass, *args, **kwargs))


def test_an_add_on_s_settings_take_the_place_of_its_group_s_and_go_again(hass):
    spec, page = dict(sextant.TUNING_SPEC), {group: dict(rows) for group, rows in tuning_page.PAGE.items()}
    _own(hass, ADDON_WIFI, ADDON_VACUUMS)
    assert sextant.TUNING_SPEC == spec, "still declared while its add-on is not running: the core reads some"
    [(floors, before, _rows)] = sextant._GROUPS[ADDON_WIFI][1]
    remove_wifi = api.get(hass).register_tuning(ADDON_WIFI, [(floors, before, {"wifi_floor_weight": ((0.5, float, 0.0, 1.0), "Weigh the Wi-Fi", "Its help")})])
    remove = api.get(hass).register_tuning(ADDON_VACUUMS, BLOCKS)   # the core has none of these, and has a group for one
    assert sextant.TUNING_SPEC["wifi_floor_weight"][0] == api.get(hass).tuning("wifi_floor_weight") == 0.5
    assert list(tuning_page.PAGE[floors]) == list(page[floors]), "in its old place"
    assert tuning_page.PAGE[floors]["wifi_floor_weight"] == ("Weigh the Wi-Fi", "Its help")
    assert sextant.TUNING_SPEC["robot_poll_secs"][0] == api.get(hass).tuning("robot_poll_secs") == 45.0
    assert tuning_page.PAGE["Robots and mmWave"]["robot_poll_secs"] == ("Ask the vacuum", "Its help")
    assert list(tuning_page.PAGE)[-1] == "Vacuums" and ws._tuning_spec_json(sextant.TUNING_SPEC)["robot_trail"]["default"] is True
    assert _apply(hass, {"robot_trail": False}) == {"zone_switch_secs": 12, "robot_trail": False}
    assert api.get(hass).tuning("robot_trail") is False
    assert remove() is None and remove_wifi() is None
    assert (sextant.TUNING_SPEC, tuning_page.PAGE) == (spec, page) and list(tuning_page.PAGE) == list(page)


@pytest.mark.parametrize("key", ["zone_switch_secs", "mmwave_fusion", sorted(sextant.REMOVED_TUNING)[0]])
def test_a_setting_of_somebody_else_is_refused_and_nothing_changes(hass, key):
    spec = dict(sextant.TUNING_SPEC)
    with pytest.raises(ValueError):
        api.get(hass).register_tuning(ADDON_VACUUMS, [("Vacuums", None, {"robot_trail": ((True, bool), "a", "b"), key: ((True, bool), "a", "b")})])
    sextant._sync_addons(hass)
    assert sextant.TUNING_SPEC == spec


@pytest.mark.parametrize("entry", [
    (1.0, float), (1.0, float, None, None), (9.0, float, 0.0, 5.0), (1, bool), ("a", str), ("a", str, ("b",)), ({}, dict, 1), (1.0, list, 0, 2), 5,
], ids=repr)
def test_a_setting_the_panel_or_a_save_could_not_take_is_refused(hass, entry):
    spec = dict(sextant.TUNING_SPEC)
    with pytest.raises(ValueError):
        api.get(hass).register_tuning(ADDON_VACUUMS, [("Vacuums", None, {"robot_x": (entry, "a", "b")})])
    assert sextant.TUNING_SPEC == spec


def test_the_groups_own_settings_would_be_taken_from_an_add_on(hass):
    for addon, (_attach, tuning) in sextant._GROUPS.items():
        api.get(hass).register_tuning(addon, tuning)
    _own(hass, *GROUPS)
    assert sextant.TUNING_SPEC == sextant._CORE_TUNING[0]


def test_settings_a_newer_core_has_taken_do_not_stop_its_setup(hass, monkeypatch, caplog):
    api.get(hass).register_tuning(ADDON_VACUUMS, BLOCKS)
    api.get(hass).register_tuning(ADDON_WIFI, [("Wi-Fi", None, {"wifi_x": ((True, bool), "a", "b")})])
    _own(hass, ADDON_VACUUMS, ADDON_WIFI)
    monkeypatch.setitem(sextant._CORE_TUNING[0], "robot_trail", (True, bool))
    sextant._sync_addons(hass)
    assert "robot_poll_secs" not in sextant.TUNING_SPEC and "wifi_x" in sextant.TUNING_SPEC
    assert ADDON_NAMES[ADDON_VACUUMS] in caplog.text


def test_a_stored_setting_nobody_declares_blocks_no_save_and_is_kept(hass):
    """Its add-on is removed, or not running yet. The panel's Save sends every stored setting back with reset."""
    stored = hass.data["sextant"]["layout"]["tuning"]
    stored["robot_trail"] = False
    want = {"zone_switch_secs": 20, "robot_trail": False}
    assert _apply(hass, {"zone_switch_secs": 20, "robot_trail": False}, True, keep_maps=True) == want
    assert _apply(hass, {"zone_switch_secs": 20}, True, keep_maps=True) == want
    assert _apply(hass, {"zone_switch_secs": 20}) == want
    assert _apply(hass, {}, True) == {"robot_trail": False}, "Restore defaults is of the settings there are"
    for unknown in ({"robot_trail": True}, {"robot_nope": 1}):   # a change of one, or one never stored
        with pytest.raises(HomeAssistantError, match="unknown tuning key"):
            _apply(hass, unknown)

    layout = {**copy.deepcopy(LAYOUT), "tuning": {"robot_trail": False}, "section_of_an_absent_add_on": {"a": 1}}
    assert layout_check.layout_problem(layout) is None
    asyncio.run(storage.save_layout(hass, layout))
    assert storage.get_layout(hass)["tuning"] == {"robot_trail": False} and "section_of_an_absent_add_on" in storage.get_layout(hass)


# --- the layout's sections ------------------------------------------------------


def test_sections_are_copies_and_hold_no_id(hass):
    a = api.get(hass)
    got = a.sections(*SHARED_SECTIONS)
    assert SECRET not in repr(got) and got == {key: LAYOUT[key] for key in ("floor", "robots", "thing_classes")}
    got["floor"][0]["name"] = "changed"
    assert storage.get_layout(hass)["floor"][0]["name"] == "F"
    for key in ("thing_ids", "something_else", "tuning"):
        with pytest.raises(ValueError):
            a.sections("floor", key)
    hass.data["sextant"]["layout"] = []
    assert a.sections("floor") == {}


def test_an_add_on_edits_its_own_sections_and_nothing_else(hass):
    a = api.get(hass)

    def edit(change, addon=ADDON_VACUUMS):
        version = a.layout_version()
        asyncio.run(a.edit_sections(addon, change))
        return a.layout_version() - version

    def change(sections):
        assert SECRET not in repr(sections) and set(sections) <= set(ADDON_SECTIONS[ADDON_VACUUMS])
        sections["robots"]["vacuum.rocky"]["dock"] = [1, 2]
        sections["thing_classes"]["rocky"] = "robot"

    assert edit(change) == 1
    layout = storage.get_layout(hass)
    assert layout["robots"] == {"vacuum.rocky": {"floor": "F", "dock": [1, 2]}}
    assert layout["thing_classes"] == {"socks": "cat", "rocky": "robot"}
    assert {key: layout[key] for key in ("floor", "thing_ids", "tuning", "something_else")} == {
        key: LAYOUT[key] for key in ("floor", "thing_ids", "tuning", "something_else")}
    assert edit(lambda sections: None) == 0, "nothing changed: nothing saved"
    assert edit(lambda sections: sections.pop("robots")) == 1 and "robots" not in storage.get_layout(hass)

    def refuse(_sections):
        raise ValueError("no such floor")

    for bad in (refuse, lambda s: s.update(thing_ids={}), lambda s: s.update(robots=[]), lambda s: s.update(robots={"a": object()}),
                lambda s: s.update(robots={"a": float("nan")})):
        with pytest.raises(ValueError):
            edit(bad)
    assert "robots" not in storage.get_layout(hass) and storage.get_layout(hass)["thing_ids"] == LAYOUT["thing_ids"]
    with pytest.raises(ValueError):
        edit(change, ADDON_RADAR)   # it has none of its own
    hass.data["sextant"]["layout"] = []
    with pytest.raises(ValueError):
        edit(change)


# --- rooms, frames and what the pages get -----------------------------------------

def _square(name, x, **more):
    return {"entity_id": name, "poly": True, "cords": [{"x": a, "y": b} for a, b in ((x, 0), (x + 100, 0), (x + 100, 100), (x, 100))], **more}


def test_the_rooms_of_a_floor(hass):
    a = api.get(hass)
    layout = copy.deepcopy(LAYOUT)
    layout["floor"][0]["zones"] = [_square("Den", 0), _square("Stairwell", 100, no_go=True)]
    asyncio.run(storage.save_layout(hass, layout))
    assert [(name, polygon.bounds, no_go) for name, polygon, no_go in a.room_polygons("F")] == [
        ("Den", (0, 0, 100, 100), False), ("Stairwell", (100, 0, 200, 100), True)]
    assert a.room_at("F", 50, 50) == "Den" and a.room_at("F", 150, 50) == a.room_at("F", 900, 50) == "unknown"
    assert a.room_at("F", 101, 50) == "Den", "just outside its wall, as a thing's fix is placed"
    a.room_polygons("F").clear()
    assert len(a.room_polygons("F")) == 2
    assert a.room_polygons("Nowhere") == [] and a.room_at("Nowhere", 1, 1) == "unknown"
    assert SECRET not in repr(a.room_polygons("F"))
    hass.data["sextant"]["layout"] = []   # a fresh install
    assert a.room_polygons("G") == [] and a.room_at("G", 1, 1) == "unknown"


def test_rooms_read_before_a_save_are_not_kept_after_it(hass, monkeypatch):
    """A cycle that began before the save, or an add-on on another thread, may ask with the old plan afterwards."""
    def plan(name):
        return {"floor": [{**LAYOUT["floor"][0], "zones": [_square(name, 0)]}]}

    asyncio.run(storage.save_layout(hass, plan("Old")))
    a, read = api.get(hass), api.get_layout

    def saved_meanwhile(hass):
        old = read(hass)
        monkeypatch.setattr(api, "get_layout", read)
        asyncio.run(storage.save_layout(hass, plan("New")))
        return old

    monkeypatch.setattr(api, "get_layout", saved_meanwhile)
    assert a.room_at("F", 50, 50) == "Old"
    assert a.room_at("F", 50, 50) == "New" and [name for name, *_ in a.room_polygons("F")] == ["New"]


def test_the_frame_of_a_floor(hass, monkeypatch):
    monkeypatch.setattr(sextant, "_frame_epoch", {"F": 2})
    monkeypatch.setattr(sextant, "_frame_moved_at", {"F": 1000.5})
    assert api.get(hass).floor_frame("F") == (2, 1000.5) and api.get(hass).floor_frame("G") == (0, 0.0)


def test_an_add_on_gives_its_own_fields_of_the_payloads_and_no_other(hass, caplog):
    core = sextant._push_payload(hass)
    _own(hass, ADDON_RADAR, ADDON_WIFI)
    a = api.get(hass)
    assert sextant.addon_payload("positions") == {"radar_targets": [], "wifi_aps": {}}, "one that is not running"
    empty = sextant.addon_payload("layout")
    assert empty == {"wifi": {"candidates": {}, "aps": {}, "assigned": {}, "footprints": {}}, "access_points": None}
    empty["wifi"]["aps"]["x"] = 1
    assert sextant.addon_payload("layout")["wifi"]["aps"] == {}
    remove = a.register_hook(ADDON_RADAR, "payload", lambda what: {"radar_targets": [what], "positions": "mine", "wifi_aps": "mine"})
    a.register_hook(ADDON_WIFI, "payload", lambda what: {"positions": {"wifi_aps": {"device_tracker.a": "ap"}}, "layout": {"access_points": []}}[what])
    sent = sextant._push_payload(hass)
    assert sent["radar_targets"] == ["positions"] and sent["wifi_aps"] == {"device_tracker.a": "ap"} and sent["positions"] == core["positions"]
    assert list(sent) == list(core)
    assert sextant.addon_payload("layout") == {**empty, "wifi": {**empty["wifi"], "aps": {}}, "access_points": []}
    for bad in (lambda what: 1 / 0, lambda what: [1]):
        a.register_hook(ADDON_RADAR, "payload", bad)
        assert sextant._push_payload(hass)["radar_targets"] == []
    assert "payload" in caplog.text
    remove()
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant.addon_payload("positions") == {}


class _Raises(dict):
    def __contains__(self, _name):
        raise RuntimeError("no")

    __iter__ = keys = __getitem__ = __contains__


@pytest.mark.parametrize("bad", [None, 5, object(), {"a": 1}, [object()]])
def test_a_bad_value_costs_its_own_field_of_the_payload_and_one_warning(hass, caplog, bad):
    _own(hass, ADDON_RADAR, ADDON_WIFI)
    a, wifi = api.get(hass), {"candidates": {"x": 1}}
    a.register_hook(ADDON_RADAR, "payload", lambda what: {"radar_targets": bad})
    remove = a.register_hook(ADDON_WIFI, "payload", lambda what: {"wifi_aps": {"a": "ap"}, "wifi": wifi, "access_points": object()})
    for _ in range(3):
        assert sextant.addon_payload("positions") == {"radar_targets": [], "wifi_aps": {"a": "ap"}}
        assert sextant.addon_payload("layout") == {"wifi": wifi, "access_points": None}
    assert caplog.text.count("radar_targets") == caplog.text.count("access_points") == 1 and len(caplog.records) == 2
    remove()
    assert not [key for key in api._failing if ADDON_WIFI in key], "a new registration's failure is said again"


def test_a_payload_that_raises_as_it_is_read_costs_only_its_own_fields(hass):
    _own(hass, ADDON_RADAR, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_RADAR, "payload", lambda what: _Raises(radar_targets=[1]))
    api.get(hass).register_hook(ADDON_WIFI, "payload", lambda what: {"wifi_aps": {"a": "ap"}})
    assert sextant.addon_payload("positions") == {"radar_targets": [], "wifi_aps": {"a": "ap"}}


def test_a_layout_payload_that_goes_on_failing_is_warned_of_once(hass, caplog):
    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "payload", lambda what: {"wifi_aps": {}} if what == "positions" else 1 / 0)
    for _ in range(3):
        sextant.addon_payload("layout")
        sextant.addon_payload("positions")
    assert len(caplog.records) == 1


def test_the_layout_answer_has_the_add_on_s_fields(hass):
    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "payload", lambda what: {"access_points": [{"mac": "a"}]})
    conn = _Conn()
    asyncio.run(ws.ws_layout_get(hass, conn, {"id": 1, "type": "sextant/layout/get"}))
    assert conn.results[0][1]["access_points"] == [{"mac": "a"}]


def test_a_push_reaches_the_pages(hass):
    got = []
    sextant.async_dispatcher_connect(hass, sextant.SIGNAL_BPS_UPDATE, got.append)
    a = api.get(hass)
    a.push()
    a.push(radar_targets=[{"id": 1}])
    assert set(got[0]) == set(sextant._push_payload(hass))
    assert got[1].pop("stamp") > 0 and got[1] == {"radar": True, "radar_targets": [{"id": 1}]}


# --- commands -------------------------------------------------------------------

HANDLERS = {name: getattr(ws, "ws_" + name.removeprefix("sextant/").replace("/", "_")) for name in GROUP_COMMANDS}


def _call(hass, name, **msg):
    conn = _Conn()
    asyncio.run(HANDLERS[name](hass, conn, {"id": 1, "type": name, **msg}))
    return conn


def test_a_group_s_commands_go_to_its_add_on_while_it_has_an_entry(hass):
    assert set(GROUP_COMMANDS.values()) == {*GROUPS, ADDON_LAB} - {ADDON_PEOPLE_APPLE, ADDON_PETS} and set(HANDLERS.values()) <= set(ws.COMMANDS)

    async def answer(_hass, msg):
        return {"asked": msg["type"]}

    removers = [api.get(hass).register_command(name, answer) for name in GROUP_COMMANDS]
    assert _call(hass, "sextant/wifi/heat/clear").results != [(1, {"asked": "sextant/wifi/heat/clear"})], "no entry: the core's own"
    _own(hass, *GROUPS, ADDON_LAB)
    for name in GROUP_COMMANDS:
        assert _call(hass, name).results == [(1, {"asked": name})]
    for remove in removers:
        remove()
    for name, addon in GROUP_COMMANDS.items():
        conn = _call(hass, name)
        assert conn.results == [] and conn.errors == [(1, "sextant_error", f"{ADDON_NAMES[addon]} is not installed, or not running")]


# --- recorder taps --------------------------------------------------------------


def test_an_add_on_s_reads_and_ticks_are_recorded_under_the_group_s_names(hass, monkeypatch):
    for table in ("READERS", "TICKS", "PUSHES"):
        monkeypatch.setattr(world, table, dict(getattr(world, table)))
    a, lines = api.get(hass), []

    def robot_map(hass, vacuum):
        return f"map of {vacuum}"

    async def robot(hass):
        return a.tap("reads", "registry.robot_map", robot_map)(hass, "rocky")

    def tick():
        return asyncio.run(a.tap("tick", "robot", robot)(hass))

    class Sink:
        tick = staticmethod(lambda i, name, t, m: lines.append(("tick", name)))
        read = staticmethod(lambda i, name, args, value, *late: lines.append(("read", name, args, value)))

    assert tick() == "map of rocky" and lines == []
    assert a.tap("tick", "robot", robot) is a.tap("tick", "robot", robot), "made once"
    assert world.TICKS["robot"] is robot
    world.record(Sink())
    try:
        assert tick() == "map of rocky"
    finally:
        world.off()
    assert lines == [("tick", "robot"), ("read", "registry.robot_map", ("rocky",), "map of rocky")]
    with pytest.raises(ValueError):
        a.tap("cycle", "robot", robot)
    with pytest.raises(ValueError):
        a.tap("tick", "cycle", robot)   # not a group's, and not under the name of an add-on
    a.tap("tick", f"{ADDON_VACUUMS}.trail", robot)


def test_a_state_is_read_through_the_recorder(hass, monkeypatch):
    monkeypatch.setattr(world, "state", lambda hass, entity_id: f"state of {entity_id}")
    assert api.get(hass).state("vacuum.rocky") == "state of vacuum.rocky"


# --- setup, install and removal -------------------------------------------------


def test_an_install_stops_the_group_s_loops_and_a_removal_starts_them(tmp_path, monkeypatch):
    async def register_panel(_hass, **_kw):
        pass

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    hass = _full_hass(tmp_path, entry := _Entry())
    owned, reloads = {}, []
    before = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain=None: owned[domain] if domain in owned else before(domain)
    hass.config_entries.async_schedule_reload = reloads.append

    def changed(change, domain):
        if change == "ADDED":
            owned[domain] = [types.SimpleNamespace(entry_id=domain, domain=domain, state=ConfigEntryState.NOT_LOADED, disabled_by=None)]
        else:
            owned.pop(domain)
        sextant.async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change],
                                      types.SimpleNamespace(entry_id=domain, domain=domain, state=ConfigEntryState.NOT_LOADED))

    def unload():
        asyncio.run(sextant.async_unload_entry(hass, entry))
        while entry.on_unload:
            entry.on_unload.pop()()

    asyncio.run(sextant.async_setup_entry(hass, entry))
    radar = hass.data["sextant_radar_task"]
    changed("ADDED", ADDON_VACUUMS)
    assert hass.data["sextant_radar_task"] is radar and not radar.cancelled
    hass.data["sextant_radar_rooms"] = {("F", "Den"): {"count": 1, "held": 0}}
    changed("ADDED", ADDON_RADAR)
    assert "sextant_radar_task" not in hass.data and radar.cancelled
    assert hass.data["sextant_radar_rooms"] == {}, "or the room stays occupied until the add-on says otherwise"
    assert _owners()["adjust_fix"] == [] and hooks.things(sextant._engine.hooks, LAYOUT) == {"vacuum_rocky": False}

    unload()
    asyncio.run(sextant.async_setup_entry(hass, entry))   # a restart with both installed
    assert "sextant_radar_task" not in hass.data

    changed("REMOVED", ADDON_VACUUMS)
    changed("REMOVED", ADDON_RADAR)
    assert _owners()["adjust_fix"] == ["radar"] and reloads == ["entry-1", "entry-1"]
    unload()
    asyncio.run(sextant.async_setup_entry(hass, entry))   # the reload it asked for
    assert "sextant_radar_task" in hass.data
    unload()


@pytest.mark.parametrize("change", ["ADDED", "REMOVED"])
def test_an_entry_that_comes_or_goes_while_the_core_starts_is_not_missed(tmp_path, monkeypatch, change):
    """Before the core listens for entries, and after it has looked: only possible in a reload."""
    async def register_panel(_hass, **_kw):
        pass

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    hass = _full_hass(tmp_path, entry := _Entry())
    entries = [types.SimpleNamespace(entry_id="r", domain=ADDON_RADAR, state=ConfigEntryState.NOT_LOADED, disabled_by=None)]
    owned, reloads = {ADDON_RADAR: entries if change == "REMOVED" else []}, []
    before, start = hass.config_entries.async_entries, sextant._start_engine
    hass.config_entries.async_entries = lambda domain=None: owned[domain] if domain in owned else before(domain)
    hass.config_entries.async_schedule_reload = reloads.append

    async def and_then(hass):
        await start(hass)
        owned[ADDON_RADAR] = entries if change == "ADDED" else []

    monkeypatch.setattr(sextant, "_start_engine", and_then)
    asyncio.run(sextant.async_setup_entry(hass, entry))
    if change == "ADDED":
        assert "sextant_radar_task" not in hass.data and _owners()["adjust_fix"] == []
    else:
        assert "sextant_radar_task" in hass.data and _owners()["adjust_fix"] == ["radar"]
    assert reloads == []
    asyncio.run(sextant.async_unload_entry(hass, entry))


@pytest.mark.parametrize("state", ["disabled", "failed"])
def test_a_disabled_or_failed_add_on_keeps_its_group_and_nothing_is_deleted(tmp_path, monkeypatch, state):
    async def register_panel(_hass, **_kw):
        pass

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    hass = _full_hass(tmp_path, entry := _Entry())
    add_on = types.SimpleNamespace(entry_id="v", domain=ADDON_VACUUMS, state=ConfigEntryState.LOADED, disabled_by=None)
    before = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain=None: [add_on] if domain == ADDON_VACUUMS else before(domain)
    asyncio.run(sextant.async_setup_entry(hass, entry))
    remove = api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"rocky": True}
    remove()   # what it does when it unloads, or its setup fails
    add_on.state = ConfigEntryState.NOT_LOADED if state == "disabled" else ConfigEntryState.SETUP_ERROR
    add_on.disabled_by = "user" if state == "disabled" else None
    sextant.async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, add_on)
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"vacuum_rocky": False}
    again = api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})   # enabled, or its next try
    assert hooks.things(sextant._engine.hooks, LAYOUT) == {"rocky": True}
    again()
    asyncio.run(sextant.async_unload_entry(hass, entry))


def test_a_code_reload_leaves_no_data_of_the_core_s_radar_behind(hass):
    """Its keys begin as the add-on's own do, which stay."""
    hass.data.update({"sextant_radar_rooms": {("F", "Kitchen"): {}}, "sextant_radar_state": "the add-on's"})
    asyncio.run(sextant._reset_runtime_state(hass))
    assert "sextant_radar_rooms" not in hass.data and hass.data["sextant_radar_state"] == "the add-on's"


def test_every_tap_of_a_group_may_be_an_add_on_s():
    package = Path(sextant.__file__).parent
    found = {name for path in package.glob("group_*.py") for name in re.findall(r'^@world\.\w+\("([^"]+)"', path.read_text(), re.M)}
    others = {"store.wifi_heat", "adverts.worn_now", "adverts.in_use_now"}   # tapped in files of their own
    vacuums = package.parents[1] / "addons/sextant_vacuums/custom_components/sextant_vacuums/vacuums.py"   # the core has none of theirs
    found |= set(re.findall(r'\.tap\(\s*"\w+", "([^"]+)"', vacuums.read_text()))
    assert found | others == GROUP_TAPS and others <= set(world.READERS)


def test_the_groups_add_ons_are_of_the_family():
    assert set(GROUPS) <= set(FAMILY) and set(sextant._GROUPS) == set(GROUPS) - const.DROPPED and set(ADDON_SECTIONS) <= set(GROUPS)
    assert "thing_ids" not in SHARED_SECTIONS and _reloaded_api().INTERFACE == 1


def test_wifi_removed_while_the_core_is_starting_leaves_the_map_the_core_s(tmp_path, monkeypatch):
    """Nobody listens yet, so no reload comes: the setup itself must read the map again, or it is never saved."""
    hass = _full_hass(tmp_path, entry := _Entry())
    wifi = [types.SimpleNamespace(entry_id=ADDON_WIFI, state=ConfigEntryState.LOADED)]
    core = hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain: wifi if domain == ADDON_WIFI else core(domain)
    monkeypatch.setattr(group_wifi, "_map_is_current", True)
    start = sextant._start_engine

    async def removed_meanwhile(hass):
        await start(hass)
        wifi.clear()

    monkeypatch.setattr(sextant, "_start_engine", removed_meanwhile)
    asyncio.run(sextant.async_setup_entry(hass, entry))
    assert group_wifi._map_is_current and list(sextant._engine.hooks["presence"]) == ["wifi"]


# --- things an add-on places itself -----------------------------------------------


def _box(name, x0, x1, **extra):
    return {"entity_id": name, "poly": True, "cords": [{"x": x, "y": y} for x, y in ((x0, 0), (x1, 0), (x1, 500), (x0, 500))], **extra}


@pytest.fixture
def placing(tmp_path, monkeypatch):
    """(hass, api, the sensors' states, the history): Sextant: Vacuums runs, with rocky lined up and dusty not."""
    hass = make_hass(tmp_path)
    layout = {**copy.deepcopy(LAYOUT), "position_timeout": 20, "robots": {"vacuum.rocky": {"floor": "F"}, "vacuum.dusty": {}},
              "floor": [{"name": "F", "scale": 100.0, "receivers": [],
                         "zones": [_box("Den", 0, 500), _box("Hall", 600, 1000), _box("Void", 500, 600, no_go=True)],
                         "subzones": [_box("Dock", 0, 100, zone="Den")]}]}
    hass.data["sextant"] = {"layout": layout}
    hass.data["sextant"]["api"] = api.SextantApi(hass)
    hass.config_entries = _Entries()
    monkeypatch.setattr(sextant, "apitricords", [{"ent": "phone", "cords": [1.0, 1.0], "zone": "Den", "updated": NOW, "note": SECRET}])
    monkeypatch.setattr(sextant, "_presence_published", {})
    monkeypatch.setattr(sextant, "_last_seen", {})
    monkeypatch.setattr(sextant.time, "time", lambda: NOW)
    sensors, points = {}, []
    monkeypatch.setattr(sextant, "update_sextant_sensor_state", lambda _h, entity_id, state, attrs=None: sensors.update({entity_id: (state, attrs)}))
    history = types.SimpleNamespace(
        cfg={"min_interval": 2.0}, last_ts=lambda ent: None, record=lambda *a: None,
        mark_gap=lambda ent: points.append((ent, "gap")), record_path=lambda *a: points.append(a))
    monkeypatch.setattr(sextant, "get_position_history", lambda _h: history)
    _own(hass, ADDON_VACUUMS)
    a = api.get(hass)
    a.register_hook(ADDON_VACUUMS, "things", lambda layout: {"vacuum_rocky": True, "vacuum_dusty": False})
    return hass, a, sensors, points


NOW = 1_800_000_000.0


def _place(a, thing="vacuum_rocky", x=50, y=50, at=NOW, rms_m=0.3, row=None, location=None, addon=ADDON_VACUUMS):
    return asyncio.run(a.place_thing(addon, thing, "F", x, y, at, estimator="robot", rms_m=rms_m,
                                     row={"robot": "vacuum.rocky", "robot_state": "cleaning"} if row is None else row,
                                     location={"vacuum_state": "cleaning", "trail_d": "M 1 2"} if location is None else location))


def test_an_add_on_places_its_thing_and_reads_its_row_back(placing):
    hass, a, sensors, _points = placing
    _place(a)
    assert sensors["sensor.vacuum_rocky_sextant_room"][0] == "Den" and sensors["sensor.vacuum_rocky_sextant_spot"][0] == "Dock"
    assert sensors["sensor.vacuum_rocky_sextant_location"][1]["trail_d"] == "M 1 2"
    assert a.placed(ADDON_VACUUMS) == {"vacuum_rocky": {
        "cords": [50.0, 50.0], "raw": [50.0, 50.0], "zone": "Den", "sub_zone": "Dock", "floor": "F", "updated": NOW,
        "robot": "vacuum.rocky", "robot_state": "cleaning"}}
    assert SECRET not in repr((a.placed(ADDON_VACUUMS), sensors)), "nor the row of a thing it does not place"
    a.placed(ADDON_VACUUMS)["vacuum_rocky"]["cords"].append(1)
    assert a.placed(ADDON_VACUUMS)["vacuum_rocky"]["cords"] == [50.0, 50.0], "a copy"
    a.touch_thing(ADDON_VACUUMS, "vacuum_rocky", NOW + 5)
    assert a.placed(ADDON_VACUUMS)["vacuum_rocky"]["updated"] == NOW + 5
    asyncio.run(a.drop_thing(ADDON_VACUUMS, "vacuum_rocky"))
    assert a.placed(ADDON_VACUUMS) == {} and [r["ent"] for r in sextant.apitricords] == ["phone"]


@pytest.mark.parametrize("wrong", [
    {"thing": "phone"}, {"thing": "vacuum_dusty"}, {"x": float("nan")}, {"y": "1"}, {"at": float("inf")}, {"rms_m": float("nan")},
    {"row": {"ent": "phone"}}, {"row": {"robot": 3}}, {"row": {}}, {"row": {"robot": "vacuum.rocky"}}, {"location": {"area_id": "attic"}}, {"addon": ADDON_RADAR}, {"addon": "sextant"}])
def test_what_an_add_on_may_not_place_is_refused(placing, wrong):
    _hass, a, sensors, _points = placing
    before = copy.deepcopy(sextant.apitricords)
    with pytest.raises(ValueError):
        _place(a, **wrong)
    assert sextant.apitricords == before and sensors == {}


def test_an_add_on_neither_touches_nor_drops_a_thing_of_somebody_else(placing):
    _hass, a, _sensors, _points = placing
    a.touch_thing(ADDON_VACUUMS, "phone", NOW + 5)
    asyncio.run(a.drop_thing(ADDON_VACUUMS, "phone"))
    assert [(r["ent"], r["updated"]) for r in sextant.apitricords] == [("phone", NOW)]


@pytest.mark.parametrize("act", [
    lambda a: a.touch_thing(ADDON_VACUUMS, "phone", NOW + 5),
    lambda a: asyncio.run(a.drop_thing(ADDON_VACUUMS, "phone")),
    lambda a: _place(a, thing="phone"),
    lambda a: a.record_path(ADDON_VACUUMS, "phone", "F", [(50, 50)], NOW - 30, NOW)], ids=["touch", "drop", "place", "line"])
def test_an_add_on_whose_hook_names_somebody_elses_thing_does_not_get_it(placing, act):
    """The layout says which vacuums there are, not the add-on: a faulty hook must not move or drop a phone."""
    _hass, a, sensors, points = placing
    a.register_hook(ADDON_VACUUMS, "things", lambda layout: {"vacuum_rocky": True, "phone": True})
    sextant.apitricords[0].update(robot="vacuum.rocky", robot_state="cleaning")   # as if it had placed it before
    before = copy.deepcopy(sextant.apitricords)
    try:
        act(a)   # a touch or a drop is passed over, the others are refused
    except ValueError as err:
        assert "not a thing" in str(err)
    assert sextant.apitricords == before and sensors == {} and points == []


def test_a_new_vacuum_is_placed_as_soon_as_its_first_line_up_is_saved(placing):
    hass, a, _sensors, _points = placing
    del hass.data["sextant"]["layout"]["robots"]
    a.register_hook(ADDON_VACUUMS, "things", lambda layout: {thing: True for thing in ("vacuum_rocky",) if layout.get("robots")})
    with pytest.raises(ValueError):
        _place(a)
    asyncio.run(a.edit_sections(ADDON_VACUUMS, lambda own: own.update(robots={"vacuum.rocky": {"floor": "F"}})))
    _place(a)
    assert "vacuum_rocky" in a.placed(ADDON_VACUUMS)


def test_the_refusal_of_a_malformed_point_does_not_say_where_it_is(placing):
    _hass, a, _sensors, _points = placing
    with pytest.raises(ValueError, match="point") as refused:
        a.record_path(ADDON_VACUUMS, "vacuum_rocky", "F", [(4321, 8765, 1)], NOW - 30, NOW)
    assert "4321" not in str(refused.value) and "8765" not in str(refused.value)


@pytest.mark.parametrize("why", ["stopped", "entry gone"])
def test_an_add_on_that_has_stopped_places_nothing(placing, why):
    """A read that comes back after its unload, or one whose entry is gone with a hook of it left behind."""
    hass, a, _sensors, _points = placing
    (hass.data[api.REGISTERED]["hooks"] if why == "stopped" else hass.config_entries.by_domain).clear()
    sextant._sync_addons(hass)
    with pytest.raises(ValueError):
        _place(a)


@pytest.mark.parametrize("why", ["stopped", "entry gone", "removed", "not lined up"])
def test_a_row_that_is_no_longer_the_add_on_s_is_neither_touched_nor_dropped(placing, why):
    """It stays for its time, as any thing nobody hears."""
    hass, a, _sensors, _points = placing
    _place(a)
    if why in ("stopped", "entry gone"):
        (hass.data[api.REGISTERED]["hooks"] if why == "stopped" else hass.config_entries.by_domain).clear()
        sextant._sync_addons(hass)
        assert a.placed(ADDON_VACUUMS) == {}
    else:
        a.register_hook(ADDON_VACUUMS, "things", lambda layout: {} if why == "removed" else {"vacuum_rocky": False})
    a.touch_thing(ADDON_VACUUMS, "vacuum_rocky", NOW + 5)
    asyncio.run(a.drop_thing(ADDON_VACUUMS, "vacuum_rocky"))
    assert [r["updated"] for r in sextant.apitricords if r["ent"] == "vacuum_rocky"] == [NOW]


def test_a_drawn_line_is_kept_with_the_rooms_and_spots_of_a_placement(placing):
    _hass, a, _sensors, points = placing
    a.record_path(ADDON_VACUUMS, "vacuum_rocky", "F", [(50, 50), (300, 50), None, (510, 50), (700, 50)], NOW - 12, NOW, new=True)
    at = [NOW - 12 + 10 * n / 4 for n in (1, 2, 3, 4)]   # ends one min_interval early, or the placement at NOW is not kept
    assert points == [("vacuum_rocky", "gap"),
                      ("vacuum_rocky", at[0], 0.5, 0.5, "F", 100.0, "Den", "Dock"),
                      ("vacuum_rocky", at[1], 3.0, 0.5, "F", 100.0, "Den", "unknown"),
                      ("vacuum_rocky", "gap"),
                      ("vacuum_rocky", at[2], 5.1, 0.5, "F", 100.0, "Den", "unknown"),   # out of the no-go area, into the room it was in
                      ("vacuum_rocky", at[3], 7.0, 0.5, "F", 100.0, "Hall", "unknown")]


def test_a_drawn_line_starts_after_what_is_kept_and_only_of_a_thing_of_its_own(placing, monkeypatch):
    hass, a, _sensors, points = placing
    monkeypatch.setattr(sextant.get_position_history(hass), "last_ts", lambda ent: NOW - 4)
    a.record_path(ADDON_VACUUMS, "vacuum_rocky", "F", [(50, 50), (60, 50)], NOW - 30, NOW)
    assert [p[1] for p in points] == [NOW - 3, NOW - 2]
    for thing, line in (("phone", [(1, 1)]), ("vacuum_rocky", [(1, float("nan"))]), ("vacuum_rocky", [(1, 1, 1)])):
        with pytest.raises(ValueError):
            a.record_path(ADDON_VACUUMS, thing, "F", line, NOW - 30, NOW)
    assert len(points) == 2


def test_a_things_hook_that_answers_nothing_is_an_add_on_that_is_not_there(placing, monkeypatch):
    _hass, a, _sensors, _points = placing
    monkeypatch.setitem(sextant._engine.hooks["things"], ADDON_VACUUMS, lambda layout: None)
    assert a.placed(ADDON_VACUUMS) == {}
    with pytest.raises(ValueError, match="places now"):
        _place(a)


def test_how_long_a_vacuums_position_counts(placing):
    _hass, a, _sensors, _points = placing
    assert a.robot_timeout() == 50.0   # robot_poll_secs' 30 and two passes, over the house's 20


# --- an add-on that is not running --------------------------------------------------


def test_an_add_on_that_is_not_running_stops_no_clean_up(placing):
    """Unknown things hold back every deletion in the house; the vacuums are in the layout all the same."""
    hass, _a, _sensors, _points = placing
    hass.data[api.REGISTERED]["hooks"].clear()
    sextant._sync_addons(hass)
    layout = storage.get_layout(hass)
    layout["robots"]["vacuum.rocky"]["fit"] = {"transform": {"scale": 1}}
    assert hooks.things(sextant._engine.hooks, layout) == {"vacuum_rocky": True, "vacuum_dusty": False}

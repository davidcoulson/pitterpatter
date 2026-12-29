"""A group in const.DROPPED is no longer the core's, with an add-on or without one; a house that used it is told where it went."""
import json
import time
import types
from pathlib import Path
from string import Formatter

import pytest

import sextant
from sextant import api, const, sensor, storage as st
from sextant.const import ADDON_LAB, ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_PETS, ADDON_RADAR, ADDON_VACUUMS, ADDON_WIFI

from test_addon_notice import _to, _with_addon
from test_api_groups import BLOCKS, GROUPS, _call, _core_as_it_was, _own, _owners, hass  # noqa: F401 - the fixtures
from test_person_cycle import PERSON
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import run

TEXTS = json.loads((Path(sextant.__file__).parent / "translations/en.json").read_text(encoding="utf-8"))["issues"]
ALL = frozenset({*GROUPS, ADDON_LAB})
FLOOR = {"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}
OWNED = {"floor": [FLOOR], "thing_owners": {"robin_phone": "person.robin"}, "thing_classes": {"robin_phone": "phone"}}
PET = {"floor": [FLOOR], "thing_owners": {"meg": "person.meg"}, "thing_classes": {"meg": "cat"}}
HEAT = {"cells": {"F|1|2": {"t": 1.0, "aps": {"aa|5": [1.0, -50.0, 0.0, 1.0]}}}}
# addon -> the layouts of houses that used its group
USED = {ADDON_VACUUMS: [{"floor": [FLOOR], "robots": {"vacuum.rocky": {"floor": "F"}}}],
        ADDON_RADAR: [{"floor": [FLOOR, {**FLOOR, "name": "G", "radars": [{"radar_id": "r", "device_id": "d", "cords": {"x": 1, "y": 2}}]}]}],
        ADDON_WIFI: [{"floor": [FLOOR], "person_wifi": {PERSON: ["device_tracker.p"]}}, {"floor": [FLOOR], "wifi_ignored": ["device_tracker.p"]},
                     {"floor": [{**FLOOR, "access_points": [{"ap_id": "a", "mac": "m", "cords": {"x": 1, "y": 2}}]}]}],
        ADDON_PEOPLE: [OWNED, {"floor": [FLOOR], "person_trackers": {PERSON: ["device_tracker.p"]}}],
        ADDON_PEOPLE_APPLE: [OWNED], ADDON_PETS: [PET], ADDON_LAB: [{"floor": [FLOOR]}]}


@pytest.fixture
def drop(monkeypatch):
    return lambda *addons: monkeypatch.setattr(api, "DROPPED", frozenset(addons))


def test_a_dropped_group_is_yielded_with_no_entry_too(hass, drop):  # noqa: F811
    assert const.DROPPED <= const.HANDED_OVER
    drop()
    assert not any(api.yields(hass, addon) for addon in ALL)
    drop(ADDON_RADAR)
    assert [addon for addon in ALL if api.yields(hass, addon)] == [ADDON_RADAR]
    assert not api.addon_owns(hass, ADDON_RADAR)


# --- the notices ----------------------------------------------------------------- #

def _setup(house, layout, addon=None):  # noqa: F811
    run(st.save_layout(house.hass, layout))
    if addon == ADDON_LAB:
        house.hass._store_backing[st.STORAGE_KEY_KPI] = {"before": {"t": 1.0}}
    house.private_ble = [types.SimpleNamespace(entry_id="p", domain="private_ble_device", state=None, data={})] if addon == ADDON_PEOPLE_APPLE else []
    entries = house.hass.config_entries.async_entries
    house.hass.config_entries.async_entries = lambda domain: house.private_ble if domain == "private_ble_device" else entries(domain)
    run(sextant.async_setup_entry(house.hass, house.entry))


def _notices(house):  # noqa: F811
    return {issue[len("moved_"):]: row for (_, issue), row in issues(house.hass).items() if issue[len("moved_"):] in ALL}


@pytest.mark.parametrize("addon, layout", [(addon, layout) for addon, layouts in USED.items() for layout in layouts])
def test_a_house_that_used_a_dropped_group_is_told_where_it_went(house, monkeypatch, drop, addon, layout):  # noqa: F811
    drop(addon)
    _with_addon(house, monkeypatch, addon)
    added = house.addons.pop()
    _setup(house, layout, addon)
    notice = _notices(house)[addon]
    assert set(_notices(house)) == {addon} and notice["severity"] == "warning" and notice["is_fixable"] is False
    url = "https://github.com/davidcoulson/" + addon.replace("_", "-")
    assert notice["learn_more_url"] == url and notice["translation_key"] == "moved_" + addon
    text = TEXTS["moved_" + addon]
    assert {name for part in text.values() for _, name, _, _ in Formatter().parse(part) if name} == notice["translation_placeholders"].keys()
    assert notice["translation_placeholders"] == {"url": url}

    house.addons.append(added)
    _to(house, "NOT_LOADED", change="ADDED", entry=added)
    assert _notices(house) == {}
    house.addons.clear()
    _to(house, "NOT_LOADED", change="REMOVED", entry=added)
    assert set(_notices(house)) == {addon}, "and removing it says so again"


def _heat_store(house):  # noqa: F811
    return st.Store(house.hass, st.STORAGE_VERSION, st.STORAGE_KEY_WIFI_HEAT)


def test_a_signal_map_alone_is_a_use_of_wi_fi(house, drop):  # noqa: F811
    drop(ADDON_WIFI)
    run(_heat_store(house).async_save(HEAT))
    _setup(house, {"floor": [FLOOR]})
    assert set(_notices(house)) == {ADDON_WIFI}


def test_a_house_that_used_none_of_it_is_told_nothing(house, drop):  # noqa: F811
    drop(*ALL)
    run(_heat_store(house).async_save({"cells": {}}))
    _setup(house, {"floor": [{**FLOOR, "radars": [], "access_points": []}], "robots": {}, "thing_classes": {"bag": "bag"}})
    assert _notices(house) == {}


def test_a_fresh_install_is_told_nothing(house, drop, caplog):  # noqa: F811
    drop(*ALL)
    run(sextant.async_setup_entry(house.hass, house.entry))
    assert _notices(house) == {} and "has moved to" not in caplog.text


def test_a_house_of_pets_alone_is_not_told_of_people(house, drop):  # noqa: F811
    drop(ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_PETS)
    _setup(house, PET, ADDON_PEOPLE_APPLE)
    assert set(_notices(house)) == {ADDON_PETS}


def test_an_owned_phone_with_no_private_ble_device_is_no_use_of_apple_devices(house, drop):  # noqa: F811
    drop(ADDON_PEOPLE_APPLE)
    _setup(house, OWNED)
    assert _notices(house) == {}


@pytest.mark.parametrize("addon", ALL)
def test_a_house_with_the_add_on_is_told_nothing_even_when_it_is_disabled(house, monkeypatch, drop, addon):  # noqa: F811
    drop(addon)
    _with_addon(house, monkeypatch, addon).addons[0].disabled_by = "user"
    _setup(house, USED[addon][0], addon)
    assert _notices(house) == {}


@pytest.mark.parametrize("addon", ALL)
def test_a_group_that_is_still_the_core_s_has_no_notice(house, drop, addon):  # noqa: F811
    drop()
    _setup(house, USED[addon][0], addon)
    assert _notices(house) == {}


def test_a_notice_that_stands_is_not_deleted_first(house, monkeypatch, drop):  # noqa: F811
    """Home Assistant forgets with the notice that the user ignored it."""
    drop(ADDON_PETS)
    _setup(house, PET)
    gone = []
    monkeypatch.setattr(sextant.ir, "async_delete_issue", lambda _hass, _domain, issue: gone.append(issue))
    run(sextant._check_moved_groups(house.hass))
    assert "moved_" + ADDON_PETS not in gone


def test_a_store_that_cannot_be_read_fails_no_setup_and_changes_no_notice(house, monkeypatch, drop, caplog):  # noqa: F811
    drop(ADDON_LAB, ADDON_PETS)

    async def broken(_hass):
        raise ValueError("unreadable")
    monkeypatch.setattr(sextant, "load_kpi_baselines", broken)
    _setup(house, PET)
    assert house.hass.data.get("sextant_initialized") and set(_notices(house)) == {ADDON_PETS}
    assert "Sextant: Lab" in caplog.text


def test_a_signal_map_that_cannot_be_read_changes_no_notice(house, monkeypatch, drop):  # noqa: F811
    drop(ADDON_WIFI)
    run(st._wifi_heat_store(house.hass).async_save(HEAT))
    _setup(house, {"floor": [FLOOR]})

    async def broken():
        raise OSError("unreadable")
    monkeypatch.setattr(st._wifi_heat_store(house.hass), "async_load", broken)
    run(sextant._check_moved_groups(house.hass))
    assert set(_notices(house)) == {ADDON_WIFI}


def test_every_group_has_a_notice_text_of_its_own():
    assert set(sextant._MOVED) == ALL
    for addon in sextant._MOVED:
        text, name = TEXTS["moved_" + addon], const.ADDON_NAMES[addon]
        assert set(text) == {"title", "description"} and name in text["title"] and f"[{name}]({{url}})" in text["description"]
        assert "Nothing stored is lost" in text["description"] and "Marketplace" in text["description"] and "Devices & services" in text["description"]
        assert "receiver" not in str(text).lower()


# --- the engine without the group -------------------------------------------------- #

@pytest.mark.parametrize("addons", [*[(addon,) for addon in GROUPS], tuple(GROUPS)], ids=lambda a: a[0] if len(a) == 1 else "all")
def test_without_the_add_on_the_hooks_are_those_of_one_that_serves_nothing(hass, drop, addons):  # noqa: F811
    spec = dict(sextant.TUNING_SPEC)
    drop(*addons)
    _own(hass, *addons)
    late = _owners()
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    # Without an entry nobody is coming: the pets are nobody's, and People says so.
    assert _owners() == {**late, "pets": [] if ADDON_PETS in addons else late["pets"], "people": [ADDON_PEOPLE] if ADDON_PEOPLE in addons else late["people"]}
    assert sextant._engine.hooks == sextant._hooks_with((), frozenset(addons)), "what a replay runs with"
    assert sextant.TUNING_SPEC == spec, "nothing declared or undeclared by an entry going"


def test_an_add_on_whose_entry_is_gone_serves_nothing_any_more(hass, drop):  # noqa: F811
    """Its unload failed, so what it registered is still there. No setting of the vacuums stays declared, and Radar's
    are the core's to declare only while Radar has an entry."""
    drop(ADDON_VACUUMS, ADDON_RADAR)
    _own(hass, ADDON_VACUUMS, ADDON_RADAR)
    api.get(hass).register_hook(ADDON_VACUUMS, "things", lambda layout: {"rocky": True})
    api.get(hass).register_tuning(ADDON_VACUUMS, BLOCKS)
    api.get(hass).room_presence(ADDON_RADAR, {("F", "Den"): {"count": 1, "held": 0}})
    assert _owners()["things"] == [ADDON_VACUUMS] and sextant.TUNING_SPEC["robot_poll_secs"][0] == 45.0
    assert "mmwave_fusion" in sextant.TUNING_SPEC
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert _owners()["things"] == ["vacuums"] and not {"robot_poll_secs", "mmwave_fusion"} & set(sextant.TUNING_SPEC)
    with pytest.raises(ValueError, match="does not have the radar group"):
        api.get(hass).room_presence(ADDON_RADAR, {("F", "Den"): {"count": 1, "held": 0}})


def test_the_pets_of_an_add_on_that_is_late_wait_and_of_none_do_not(hass, drop):  # noqa: F811
    drop(ADDON_PETS)
    sextant._sync_addons(hass)
    assert sextant._pets(sextant._engine).outside() is None
    _own(hass, ADDON_PETS)
    assert sextant._pets(sextant._engine).outside() == api.UNREAD


def test_what_the_devices_last_said_is_held_for_an_add_on_that_is_late_and_not_for_none(hass, drop, monkeypatch):  # noqa: F811
    drop(ADDON_PEOPLE_APPLE)
    monkeypatch.setattr(sextant, "_adverts_held", {("worn", "watch", 60): (False, time.time())})
    _own(hass, ADDON_PEOPLE_APPLE)
    assert sextant._advert(sextant._engine, "worn", hass, "watch", 60) is False
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant._advert(sextant._engine, "worn", hass, "watch", 60) is None


def test_the_last_word_of_wi_fi_and_gps_is_held_for_an_add_on_that_is_late_and_not_for_none(hass, drop, monkeypatch):  # noqa: F811
    drop(ADDON_WIFI, ADDON_PEOPLE)
    monkeypatch.setattr(sextant, "_wifi_held", {PERSON: ({"home": True}, time.time())})
    monkeypatch.setattr(sextant, "_gps_held", {PERSON: ({"sources": []}, time.time())})
    _own(hass, ADDON_WIFI, ADDON_PEOPLE)
    assert sextant._wifi_held and sextant._gps_held
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert not sextant._wifi_held and not sextant._gps_held


def test_the_slept_in_sensor_is_not_the_core_s_without_the_add_on(hass, drop):  # noqa: F811
    drop(ADDON_PEOPLE)
    sextant._sync_addons(hass)
    assert "sextant_person_sleep" not in [kind[0] for kind in sensor._person_kinds()]


def test_the_commands_of_a_dropped_group_say_that_it_is_not_installed(hass, drop):  # noqa: F811
    drop(*ALL)
    for command, addon in const.GROUP_COMMANDS.items():
        assert f"{const.ADDON_NAMES[addon]} is not installed, or not running" in str(_call(hass, command).errors), command


@pytest.mark.parametrize("addons", [(ADDON_PEOPLE_APPLE,), tuple(ALL)], ids=lambda a: a[0] if len(a) == 1 else "all")
def test_the_loops_of_a_dropped_group_do_not_start(house, drop, monkeypatch, addons):  # noqa: F811
    monkeypatch.setattr(sextant.group_apple, "setup", lambda _hass: lambda: None)
    drop(*addons)
    _setup(house, OWNED)
    running = {ADDON_PEOPLE_APPLE: "sextant_watch_log_stop"}
    assert {addon for addon, key in running.items() if key not in house.hass.data} == set(running) & set(addons)

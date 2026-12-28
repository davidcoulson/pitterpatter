"""The add-on's setup: the two it waits for, what it hands Sextant, and that it takes all of it back."""
import asyncio
import json
import sys
import types

import pytest

import sextant_people_apple
from homeassistant.exceptions import ConfigEntryNotReady
from house import WATCH_AT, WORN, House
from sextant_people_apple import engine
from sextant_people_apple.config_flow import PeopleAppleConfigFlow
from sextant_people_apple.const import DOMAIN, PARENT, PEOPLE


class Api:
    interface, release = 1, "2026.12.29.1"

    def __init__(self):
        self.registered = {}

    def register_hook(self, addon, kind, source):
        assert addon == DOMAIN and kind not in self.registered
        self.registered[kind] = source
        return lambda: self.registered.pop(kind, None)

    def tap(self, kind, name, fn, **how):
        return fn


@pytest.fixture
def house(tmp_path, monkeypatch):
    house = House(tmp_path, monkeypatch, sextant_people_apple)
    house.api = Api()
    house.hass.data["sextant"] = {"api": house.api}
    yield house
    engine.reset()


def _on_disk(house, domain, version):
    folder = house.hass.config.path(f"custom_components/{domain}")
    import os  # noqa: PLC0415
    os.makedirs(folder)
    with open(f"{folder}/manifest.json", "w", encoding="utf-8") as file:
        json.dump({"version": version}, file)


def _waits(house):
    with pytest.raises(ConfigEntryNotReady):
        house.up()
    assert house.api.registered == {} and house.bluetooth.listeners == [] and DOMAIN not in house.hass.data


def _serving(house):
    assert (list(house.api.registered) == ["adverts"]) == (len(house.bluetooth.listeners) == 1), "both or neither"
    return bool(house.api.registered)


def test_it_serves_and_logs_and_an_unload_takes_both_back(house):
    house.up()
    assert _serving(house) and house.api.registered["adverts"] is sextant_people_apple.SOURCE and house.issues() == {}
    house.bluetooth.hear(WATCH_AT, WORN)
    assert house.logged() == [] and len(house.timers) == 1
    house.down()
    assert not _serving(house) and house.bluetooth.followers == []
    assert len(house.logged()) == 1 and house.timers == [], "written and closed"
    assert not [key for key in house.hass.data if key.startswith(DOMAIN)]


@pytest.mark.parametrize("state", ["SETUP_RETRY", "SETUP_ERROR", "MIGRATION_ERROR", "FAILED_UNLOAD"])
def test_people_that_does_not_run_is_said_and_waited_for(house, state):
    house.entries[PEOPLE][0].state = type(house.entries[PEOPLE][0].state)[state]
    _waits(house)
    assert house.issues() == {"needs_sextant_people": "needs_not_running"}


@pytest.mark.parametrize("state", ["NOT_LOADED", "SETUP_IN_PROGRESS", "UNLOAD_IN_PROGRESS"])
def test_people_on_its_way_is_waited_for_without_a_word(house, state):
    house.entries[PEOPLE][0].state = type(house.entries[PEOPLE][0].state)[state]
    _waits(house)
    assert house.issues() == {}


@pytest.mark.parametrize("how", ["no entry", "disabled"])
def test_without_people_it_waits_and_says_so_until_people_is_there(house, how):
    people = house.entries[PEOPLE][0]
    if how == "disabled":
        people.disabled_by = "user"
    else:
        house.entries[PEOPLE] = []
    _waits(house)
    assert house.issues() == {"needs_sextant_people": "needs_missing"}
    assert house.hass.data["issues"][DOMAIN, "needs_sextant_people"]["translation_placeholders"]["name"] == "Sextant People"
    people.disabled_by, house.entries[PEOPLE] = None, [people]
    house.up()   # Home Assistant's next try
    assert _serving(house) and house.issues() == {}


@pytest.mark.parametrize("on_disk, said", [(None, "needs_too_old"), ("2026.12.28.1", "needs_too_old"), ("2026.12.29.1", "needs_not_loaded")])
def test_a_people_that_runs_older_code_than_it_needs(house, monkeypatch, on_disk, said):
    monkeypatch.setitem(sys.modules, PEOPLE, types.SimpleNamespace(_CODE_VERSION="2026.12.28.1"))
    if on_disk:
        _on_disk(house, PEOPLE, on_disk)
    _waits(house)
    assert house.issues() == {"needs_sextant_people": said}


@pytest.mark.parametrize("missing", ["register_hook", "tap"])
def test_a_sextant_without_what_it_asks_for_is_too_old(house, missing):
    setattr(house.api, missing, None)
    _waits(house)
    assert house.issues() == {"needs_sextant": "needs_too_old"}


def test_a_sextant_that_is_missing_or_starting(house):
    house.entries[PARENT][0].state = type(house.entries[PARENT][0].state).SETUP_IN_PROGRESS
    _waits(house)
    assert house.issues() == {}
    house.entries[PARENT] = []
    _waits(house)
    assert house.issues() == {"needs_sextant": "needs_missing"}


def test_it_stops_as_people_unloads_and_starts_as_people_loads(house):
    house.up()
    house.tell(PEOPLE, "UNLOAD_IN_PROGRESS")
    assert not _serving(house) and house.reloads == []
    house.tell(PEOPLE, "NOT_LOADED")
    house.tell(PEOPLE, "SETUP_IN_PROGRESS")
    assert not _serving(house) and house.reloads == [] and house.issues() == {}, "an ordinary reload is no news"
    house.tell(PEOPLE, "LOADED")
    assert house.reloads == [DOMAIN]
    house.down()
    house.up()
    assert _serving(house)
    house.tell(PEOPLE, "LOADED")
    assert _serving(house) and house.reloads == [DOMAIN], "nothing to do"


@pytest.mark.parametrize("how, said", [("removed", "needs_missing"), ("disabled", "needs_missing"), ("fails", "needs_not_running")])
def test_people_gone_for_good_is_said_and_the_entry_waits(house, how, said):
    house.up()
    house.tell(PEOPLE, "UNLOAD_IN_PROGRESS")
    house.tell(PEOPLE, "NOT_LOADED")
    if how == "disabled":
        house.entries[PEOPLE][0].disabled_by = "user"
    house.tell(PEOPLE, "SETUP_ERROR" if how == "fails" else None, "REMOVED" if how == "removed" else "UPDATED")
    assert not _serving(house) and house.issues() == {"needs_sextant_people": said}
    assert house.reloads == [DOMAIN]
    house.down()
    _waits(house)


def test_a_reload_of_sextant_leaves_it_serving_and_its_removal_does_not(house):
    house.up()
    for state in ("UNLOAD_IN_PROGRESS", "NOT_LOADED", "SETUP_IN_PROGRESS", "LOADED"):
        house.tell(PARENT, state)
    assert _serving(house) and house.reloads == []
    house.tell(PARENT, "NOT_LOADED", "REMOVED")
    assert house.reloads == [DOMAIN] and house.issues() == {"needs_sextant": "needs_missing"}


@pytest.mark.parametrize("what", ["hook", "log"])
def test_a_setup_that_fails_leaves_nothing_behind(house, monkeypatch, what):
    def refuse(*args):
        raise ValueError("no luck")

    monkeypatch.setattr(*((house.api, "register_hook") if what == "hook" else (sextant_people_apple.watch_adverts, "setup")), refuse)
    with pytest.raises(ValueError):
        house.up()
    assert not _serving(house) and DOMAIN not in house.hass.data


def test_without_bluetooth_it_serves_and_only_the_log_is_missing(house, monkeypatch):
    monkeypatch.setattr(sextant_people_apple.watch_adverts, "setup", lambda hass: None)
    house.up()
    assert list(house.api.registered) == ["adverts"]
    house.down()
    assert house.api.registered == {}


def test_a_removal_while_it_waits_takes_its_notices_along(house):
    house.entries[PEOPLE] = []
    _waits(house)
    house.entries[PARENT] = []
    _waits(house)
    assert set(house.issues()) == {"needs_sextant", "needs_sextant_people"}
    asyncio.run(sextant_people_apple.async_remove_entry(house.hass, house.entry))
    assert house.issues() == {}


def test_every_notice_has_its_text():
    from pathlib import Path  # noqa: PLC0415
    texts = json.loads((Path(sextant_people_apple.__file__).parent / "translations/en.json").read_text())["issues"]
    assert set(texts) == {f"needs_{state}" for state in ("missing", "too_old", "not_loaded", "too_new", "not_running")}
    for text in texts.values():
        shown = (text["title"] + text["description"]).format(name="N", installed="1", minimum="2", url="U")
        assert "Sextant People: Apple" in text["title"] and "receiver" not in shown


def test_the_config_flow_asks_once():
    flow = PeopleAppleConfigFlow()
    flow.async_show_form = lambda **kw: kw
    flow.async_create_entry = lambda **kw: kw
    assert asyncio.run(flow.async_step_user())["step_id"] == "user"
    assert asyncio.run(flow.async_step_user({}))["title"] == "Sextant People: Apple"

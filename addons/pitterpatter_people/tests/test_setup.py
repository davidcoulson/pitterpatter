"""The add-on's setup: what it waits for, what it hands PitterPatter, and that it takes all of it back."""
import asyncio
import json
import string
import types
from pathlib import Path

import pytest

import pitterpatter_people
from conftest import make_hass
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from house import PERSON, SLEEP, Api, Entry, Platform, with_platform
from pitterpatter_people import engine
from pitterpatter_people.config_flow import PeopleConfigFlow
from pitterpatter_people.const import DOMAIN, MIN_PITTERPATTER

REGISTERED = {"tuning", "people", "pitterpatter/person/trackers/set"}
NOTICE = (DOMAIN, "needs_pitterpatter")
HOME, GONE = {"arrived": 5.0, "departed": None, "via": "ble"}, {"arrived": None, "departed": 9.0, "via": None}


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["pitterpatter"] = {"api": api}
    core = types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED, disabled_by=None)
    platform = Platform(hass, DOMAIN, "people")
    entries, reloads, listeners = {"pitterpatter": [core]}, [], {}
    with_platform(hass, platform, entries)
    hass.config_entries.async_schedule_reload = reloads.append
    hass.bus.async_listen = lambda event, target: (listeners.update({event: target}), lambda: listeners.pop(event))[1]
    dr.async_get(hass).add({("pitterpatter", "person_robin")})
    yield types.SimpleNamespace(hass=hass, api=api, platform=platform, core=core, entry=Entry(), entries=entries, reloads=reloads, listeners=listeners)
    engine.nights = None
    engine.reset()


def _up(house):
    return asyncio.run(pitterpatter_people.async_setup_entry(house.hass, house.entry))


def test_it_hands_pitterpatter_everything_and_takes_it_back(house):
    assert _up(house) is True
    assert set(house.api.registered) == REGISTERED and house.api.registered["tuning"] == engine.TUNING
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)
    assert [e.entity_id for e in house.platform.live] == [SLEEP]
    assert asyncio.run(pitterpatter_people.async_unload_entry(house.hass, house.entry)) is True
    house.entry.unload()
    assert house.api.registered == {} and house.platform.live == [] and engine.nights is None
    assert not [key for key in house.hass.data if key.startswith(DOMAIN) and key != f"{DOMAIN}_static_paths"]


@pytest.mark.parametrize("missing", ["register_hook", "release_entities"])
def test_a_pitterpatter_without_what_it_asks_for_is_too_old(house, missing):
    house.api.release = "2027.1.1.1"
    setattr(house.api, missing, None)
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {} and house.hass.data["issues"][(DOMAIN, "needs_pitterpatter")]["translation_key"] == "needs_too_old"


def _notice(house):
    """What Repairs says once it did not set up."""
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {}
    return house.hass.data.get("issues", {}).get(NOTICE, {}).get("translation_key")


def test_what_repairs_says_of_the_pitterpatter_it_finds(house, tmp_path):
    house.core.state = ConfigEntryState.SETUP_IN_PROGRESS
    assert _notice(house) is None, "no verdict on one that is starting"
    house.core.state, house.api.interface = ConfigEntryState.LOADED, 2
    assert _notice(house) == "needs_too_new"
    house.api.interface, house.api.release = 1, "2026.12.1.1"
    assert _notice(house) == "needs_too_old"
    manifest = tmp_path / "custom_components/pitterpatter/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"version": MIN_PITTERPATTER}))
    assert _notice(house) == "needs_not_loaded"
    house.entries.clear()
    assert _notice(house) == "needs_missing"
    house.entries["pitterpatter"], house.api.release = [house.core], MIN_PITTERPATTER
    assert _up(house) is True and NOTICE not in house.hass.data["issues"]


def test_every_notice_has_a_text_that_uses_only_what_is_filled_in():
    issues = json.loads((Path(pitterpatter_people.__file__).parent / "translations/en.json").read_text())["issues"]
    assert set(issues) == {"needs_missing", "needs_too_old", "needs_not_loaded", "needs_too_new"}
    assert {field for issue in issues.values() for text in issue.values() for _t, field, _s, _c in string.Formatter().parse(text) if field} \
        <= {"name", "installed", "minimum", "url"}


def test_a_pitterpatter_that_goes_or_no_longer_does_makes_it_wait_again(house):
    def changed(change="UPDATED", entry=None):
        async_dispatcher_send(house.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change], entry or house.core)

    def hot_reload(domain="pitterpatter"):
        house.listeners["hot_reload"](types.SimpleNamespace(data={"domain": domain}))

    _up(house)
    house.api.release = "2026.12.1.1"
    changed(entry=types.SimpleNamespace(domain="bermuda", state=ConfigEntryState.LOADED, disabled_by=None)), hot_reload("bermuda")
    for state in ("UNLOAD_IN_PROGRESS", "SETUP_IN_PROGRESS"):   # a reload of it is no verdict
        house.core.state = ConfigEntryState[state]
        changed(), hot_reload()
    assert house.reloads == []
    house.core.state = ConfigEntryState.LOADED
    changed()
    hot_reload()
    assert house.reloads == ["people"] * 2
    house.entries.clear()
    changed("REMOVED")
    assert house.reloads == ["people"] * 3
    house.entry.unload()
    changed("REMOVED")
    assert house.reloads == ["people"] * 3 and house.listeners == {}


def test_a_pitterpatter_that_goes_while_the_sensors_are_moved_makes_it_wait(house, monkeypatch):
    async def take_over(hass, entry):
        del hass.data["pitterpatter"]["api"]

    monkeypatch.setattr(pitterpatter_people.handover, "take_over", take_over)
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert DOMAIN not in house.hass.data


def test_it_clears_the_restart_notice_of_the_version_that_runs(house, monkeypatch):
    monkeypatch.setattr(pitterpatter_people, "_CODE_VERSION", "2026.12.25.1")
    notices = {("marketplace", f"restart_required_1_tags/2026.12.25.{n}"): types.SimpleNamespace(issue_domain=domain)
               for n, domain in ((1, DOMAIN), (2, DOMAIN))}
    house.hass.data["issues"] = dict(notices)
    _up(house)
    assert list(house.hass.data["issues"]) == [("marketplace", "restart_required_1_tags/2026.12.25.2")]


def test_removed_while_it_waits_it_takes_its_notice_along(house):
    house.api.release = "2026.12.1.1"
    assert _notice(house)
    asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    assert house.hass.data["issues"] == {}


def test_pitterpatter_can_ask_what_was_told_and_have_it_forgotten(house):
    _up(house)
    source = house.api.registered["people"]
    source.begin(house.hass, {}, {PERSON: []}, {PERSON: HOME}, 1.0)
    source.events(house.hass, {PERSON: GONE}, {}, set(), 10.0)
    assert source.told(PERSON) == GONE and len(house.hass.events) == 2
    source.unknown(PERSON)
    assert source.told(PERSON) is None
    source.events(house.hass, {PERSON: HOME}, {}, set(), 20.0)
    assert len(house.hass.events) == 2, "no event for someone it knows nothing of"


def test_a_setup_that_fails_leaves_nothing_behind(house):
    def refuse(addon, kind, fn):
        raise ValueError("taken")

    house.api.register_hook = refuse
    with pytest.raises(ValueError):
        _up(house)
    assert house.api.registered == {} and DOMAIN not in house.hass.data and f"{DOMAIN}_sensors" not in house.hass.data


def test_sensors_that_could_not_be_set_up_make_it_wait(house):
    async def forward(entry, platforms):
        pass   # Home Assistant only logs what the platform raised

    house.hass.config_entries.async_forward_entry_setups = forward
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {}


def test_sensors_that_cannot_be_moved_make_it_wait(house):
    er.async_get(house.hass).add(SLEEP, "pitterpatter", "pitterpatter_person_sleep_robin")
    er.async_get(house.hass).states[SLEEP] = {"value": "Den"}   # loaded still
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {} and house.api.released == [[SLEEP, "sensor.robin_pitterpatter_pet_sleep"]]


def test_a_removal_after_an_unload_that_failed_still_gives_the_sensors_back(house):
    _up(house)
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)

    async def refuse(entry, platforms):
        return False

    house.hass.config_entries.async_unload_platforms = refuse
    assert asyncio.run(pitterpatter_people.async_unload_entry(house.hass, house.entry)) is False
    assert set(house.api.registered) == REGISTERED
    asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    entry = er.async_get(house.hass).entities[SLEEP]
    assert (entry.platform, entry.config_entry_id) == ("pitterpatter", "core") and house.api.registered == {}


@pytest.mark.parametrize("fails", ["a remover", "a sensor"])
def test_a_removal_where_a_step_fails_still_gives_the_sensors_back(house, fails):
    def broken(*args):
        raise RuntimeError(fails)

    _up(house)
    for person in (PERSON, "person.jo"):
        dr.async_get(house.hass).add({("pitterpatter", f"person_{person[7:]}")})
        engine.rest(house.hass, {}, person, ("Den", "Up"), False, 1_800_000_000.0)
    first, second = house.platform.live
    if fails == "a remover":
        house.hass.data[DOMAIN]["removers"].insert(0, broken)
    else:
        first.async_remove = broken
    try:
        asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    except ValueError:   # from the registry: one that could not be taken off is loaded still, and only that one stays
        assert fails == "a sensor"
    platforms = {e.entity_id: e.platform for e in er.async_get(house.hass).entities.values()}
    assert platforms == {first.entity_id: DOMAIN if fails == "a sensor" else "pitterpatter", second.entity_id: "pitterpatter"}
    assert engine.nights is None and engine.state() == {"sleep": {}, "asked": {}}


def test_a_disabled_sensor_is_no_trouble_at_the_removal(house, caplog):
    _up(house)
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)
    house.platform.live[0].hass = None   # never added, so it has no state
    er.async_get(house.hass).states.clear()
    house.platform.live[0].async_remove = None   # nor can it be taken off
    house.hass.config_entries.async_unload_platforms = None   # not reached: the unload had failed
    asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    assert not caplog.records


def test_with_pitterpatter_removed_first_the_removal_leaves_the_entries(house, caplog):
    _up(house)
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)
    house.entries.clear()
    asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    assert [e.platform for e in er.async_get(house.hass).entities.values()] == [DOMAIN] and not caplog.records


def test_its_module_is_loaded_until_it_goes_and_its_folder_served_once(house, monkeypatch):
    loaded, served = [], []

    async def serve(configs):
        served.extend(config.url_path for config in configs)

    house.hass.http.async_register_static_paths = serve
    monkeypatch.setattr(pitterpatter_people.resources, "add_extra_js_url", lambda hass, url: loaded.append(url))
    monkeypatch.setattr(pitterpatter_people.resources, "remove_extra_js_url", lambda hass, url: loaded.remove(url))
    path = f"/{DOMAIN}/{pitterpatter_people._CODE_VERSION}"
    for _ in range(2):
        _up(house)
        assert loaded == [f"{path}/pitterpatter-people.js"]
        assert asyncio.run(pitterpatter_people.async_unload_entry(house.hass, house.entry)) is True
        house.entry.unload()
        assert loaded == [] and served == [path], "Home Assistant cannot take a path back"


def test_the_config_flow_asks_once():
    flow = PeopleConfigFlow()
    flow.async_show_form = lambda **kw: kw
    flow.async_create_entry = lambda **kw: kw
    assert asyncio.run(flow.async_step_user())["step_id"] == "user"
    assert asyncio.run(flow.async_step_user({}))["title"] == "PitterPatter: People"

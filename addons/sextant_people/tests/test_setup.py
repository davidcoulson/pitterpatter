"""The add-on's setup: what it waits for, what it hands Sextant, and that it takes all of it back."""
import asyncio
import types

import pytest

import sextant_people
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from house import PERSON, SLEEP, Api, Entry, Platform, with_platform
from sextant_people import engine
from sextant_people.config_flow import PeopleConfigFlow
from sextant_people.const import DOMAIN

REGISTERED = {"tuning", "people", "sextant/person/trackers/set"}


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["sextant"] = {"api": api}
    core = types.SimpleNamespace(entry_id="core", domain="sextant", state=ConfigEntryState.LOADED, disabled_by=None)
    platform = Platform(hass, DOMAIN, "people")
    with_platform(hass, platform, {"sextant": [core]})
    dr.async_get(hass).add({("sextant", "person_robin")})
    yield types.SimpleNamespace(hass=hass, api=api, platform=platform, core=core, entry=Entry())
    engine.nights = None
    engine.reset()


def _up(house):
    return asyncio.run(sextant_people.async_setup_entry(house.hass, house.entry))


def test_it_hands_sextant_everything_and_takes_it_back(house):
    assert _up(house) is True
    assert set(house.api.registered) == REGISTERED and house.api.registered["tuning"] == engine.TUNING
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)
    assert [e.entity_id for e in house.platform.live] == [SLEEP]
    assert asyncio.run(sextant_people.async_unload_entry(house.hass, house.entry)) is True
    house.entry.unload()
    assert house.api.registered == {} and house.platform.live == [] and engine.nights is None
    assert not [key for key in house.hass.data if key.startswith(DOMAIN) and key != f"{DOMAIN}_static_paths"]


@pytest.mark.parametrize("missing", ["register_hook", "release_entities"])
def test_a_sextant_without_what_it_asks_for_is_too_old(house, missing):
    house.api.release = "2027.1.1.1"
    setattr(house.api, missing, None)
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {} and house.hass.data["issues"][(DOMAIN, "needs_sextant")]["translation_key"] == "needs_too_old"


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
    er.async_get(house.hass).add(SLEEP, "sextant", "sextant_person_sleep_robin")
    er.async_get(house.hass).states[SLEEP] = {"value": "Den"}   # loaded still
    with pytest.raises(ConfigEntryNotReady):
        _up(house)
    assert house.api.registered == {} and house.api.released == [[SLEEP, "sensor.robin_sextant_pet_sleep"]]


def test_a_removal_after_an_unload_that_failed_still_gives_the_sensors_back(house):
    _up(house)
    engine.rest(house.hass, {}, PERSON, ("Den", "Up"), False, 1_800_000_000.0)

    async def refuse(entry, platforms):
        return False

    house.hass.config_entries.async_unload_platforms = refuse
    assert asyncio.run(sextant_people.async_unload_entry(house.hass, house.entry)) is False
    assert set(house.api.registered) == REGISTERED
    asyncio.run(sextant_people.async_remove_entry(house.hass, house.entry))
    entry = er.async_get(house.hass).entities[SLEEP]
    assert (entry.platform, entry.config_entry_id) == ("sextant", "core") and house.api.registered == {}


def test_the_config_flow_asks_once():
    flow = PeopleConfigFlow()
    flow.async_show_form = lambda **kw: kw
    flow.async_create_entry = lambda **kw: kw
    assert asyncio.run(flow.async_step_user())["step_id"] == "user"
    assert asyncio.run(flow.async_step_user({}))["title"] == "Sextant People"

"""The add-on's setup: what it waits for, what it hands PitterPatter, and that it takes all of it back."""
import asyncio
import types

import pytest

import pitterpatter_wifi
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from house import Api
from pitterpatter_wifi import engine
from pitterpatter_wifi.config_flow import WifiConfigFlow
from pitterpatter_wifi.const import DOMAIN

REGISTERED = {"tuning", "floor_factors", "floor_moved", "floor_renamed", "floor_cells", "presence", "payload",
              "pitterpatter/person/wifi/set", "pitterpatter/wifi/heat", "pitterpatter/wifi/heat/clear"}


class _Entry:
    entry_id = "wifi"

    def __init__(self):
        self.on_unload = []

    def async_on_unload(self, stop):
        self.on_unload.append(stop)

    def async_create_background_task(self, hass, coro, name):
        asyncio.run(coro)

    def unload(self):
        for stop in self.on_unload:
            stop()


def _house(tmp_path, api):
    hass = make_hass(tmp_path)
    core = types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED, disabled_by=None)
    if api is not None:
        hass.data["pitterpatter"] = {"api": api}

    async def serve(configs):
        pass

    hass.http = types.SimpleNamespace(async_register_static_paths=serve)
    hass.config_entries = types.SimpleNamespace(
        async_entries=lambda domain, include_ignore=True, include_disabled=True: [core] if domain == "pitterpatter" else [])
    hass.bus.async_listen = lambda event, target: (lambda: None)
    return hass


def test_it_hands_pitterpatter_everything_and_takes_it_back(tmp_path):
    api, entry = Api(), _Entry()
    hass = _house(tmp_path, api)
    assert asyncio.run(pitterpatter_wifi.async_setup_entry(hass, entry)) is True
    assert set(api.registered) == REGISTERED and api.registered["tuning"] == engine.TUNING
    assert asyncio.run(pitterpatter_wifi.async_unload_entry(hass, entry)) is True
    entry.unload()
    assert api.registered == {}


@pytest.mark.parametrize("missing", ["register_hook", "edit_sections"])
def test_a_pitterpatter_without_what_it_asks_for_is_too_old(tmp_path, missing):
    api = Api()
    api.release = "2027.1.1.1"
    setattr(api, missing, None)
    hass, entry = _house(tmp_path, api), _Entry()
    with pytest.raises(ConfigEntryNotReady):
        asyncio.run(pitterpatter_wifi.async_setup_entry(hass, entry))
    assert api.registered == {} and hass.data["issues"][(DOMAIN, "needs_pitterpatter")]["translation_key"] == "needs_too_old"


def test_a_setup_that_fails_leaves_nothing_registered(tmp_path):
    api = Api()

    def refuse(kind, handler):
        raise ValueError("taken")

    api.register_command = refuse
    with pytest.raises(ValueError):
        asyncio.run(pitterpatter_wifi.async_setup_entry(_house(tmp_path, api), _Entry()))
    assert api.registered == {}


def test_the_config_flow_asks_once():
    flow = WifiConfigFlow()
    flow.async_show_form = lambda **kw: kw
    flow.async_create_entry = lambda **kw: kw
    assert asyncio.run(flow.async_step_user())["step_id"] == "user"
    assert asyncio.run(flow.async_step_user({}))["title"] == "PitterPatter: Wi-Fi"


def test_a_map_that_cannot_be_read_makes_setup_wait(tmp_path):
    """Else the next save would put an empty map over the stored one."""
    api = Api()
    hass = _house(tmp_path, api)
    hass._store_raise_on_load = {"pitterpatter_wifi_heat"}
    with pytest.raises(ConfigEntryNotReady):
        asyncio.run(pitterpatter_wifi.async_setup_entry(hass, _Entry()))
    assert api.registered == {}

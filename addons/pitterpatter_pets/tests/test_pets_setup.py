"""The add-on's setup: what it waits for, what it hands PitterPatter, and that it takes all of it back.

Not named test_setup: test_handover.py also runs the core's test files, which import their own by that name."""
import asyncio
import json
import string
import types
from pathlib import Path

import pytest

import pitterpatter_pets
from conftest import make_hass
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send
from house import House
from pitterpatter_pets import engine
from pitterpatter_pets.config_flow import PetsConfigFlow
from pitterpatter_pets.const import DOMAIN, MIN_PITTERPATTER

NOTICE = (DOMAIN, "needs_pitterpatter")


class Api:
    interface, release = 1, MIN_PITTERPATTER

    async def take_over(self, domain, entry):
        """An install from before the rename: none here."""

    def __init__(self):
        self.registered = {}

    def _keep(self, addon, kind, value):
        assert addon == DOMAIN and kind not in self.registered
        self.registered[kind] = value
        return lambda: self.registered.pop(kind, None)

    def register_tuning(self, addon, blocks):
        return self._keep(addon, "tuning", blocks)

    def register_hook(self, addon, kind, source):
        return self._keep(addon, kind, source)

    def tuning(self, name):
        return None

    def state(self, entity_id):
        return None


@pytest.fixture
def house(tmp_path):
    house = House(make_hass(tmp_path))
    house.api = Api()
    house.hass.data["pitterpatter"] = {"api": house.api}
    return house


def _notice(house):
    """What Repairs says once it did not set up."""
    with pytest.raises(ConfigEntryNotReady):
        house.up()
    assert house.api.registered == {} and DOMAIN not in house.hass.data
    return house.hass.data.get("issues", {}).get(NOTICE, {}).get("translation_key")


def test_it_hands_pitterpatter_both_and_takes_them_back(house):
    for _ in range(2):
        house.up()
        assert house.api.registered == {"tuning": engine.TUNING, "pets": engine.SOURCE}
        house.down()
        assert house.api.registered == {} and house.listeners == {}
        assert not [key for key in house.hass.data if key.startswith(DOMAIN)]


@pytest.mark.parametrize("missing", ["tuning", "state", "register_hook", "register_tuning"])
def test_a_pitterpatter_without_what_it_asks_for_is_too_old(house, missing):
    setattr(house.api, missing, None)
    assert _notice(house) == "needs_too_old"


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
    house.core.disabled_by = "user"
    assert _notice(house) == "needs_missing"
    house.core.disabled_by, house.api.release = None, MIN_PITTERPATTER
    house.up()
    assert NOTICE not in house.hass.data["issues"]


def test_every_notice_has_a_text_that_uses_only_what_is_filled_in():
    issues = json.loads((Path(pitterpatter_pets.__file__).parent / "translations/en.json").read_text())["issues"]
    assert set(issues) == {"needs_missing", "needs_too_old", "needs_not_loaded", "needs_too_new"}
    assert {field for issue in issues.values() for text in issue.values() for _t, field, _s, _c in string.Formatter().parse(text) if field} \
        <= {"name", "installed", "minimum", "url"}


def test_a_pitterpatter_that_goes_or_no_longer_does_makes_it_wait_again(house):
    def changed(change="UPDATED", entry=None):
        async_dispatcher_send(house.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change], entry or house.core)

    def hot_reload(domain="pitterpatter"):
        house.listeners["hot_reload"](types.SimpleNamespace(data={"domain": domain}))

    house.up()
    house.api.release = "2026.12.1.1"
    changed(entry=types.SimpleNamespace(domain="bermuda", state=ConfigEntryState.LOADED, disabled_by=None)), hot_reload("bermuda")
    for state in ("UNLOAD_IN_PROGRESS", "SETUP_IN_PROGRESS"):   # a reload of it is no verdict
        house.core.state = ConfigEntryState[state]
        changed(), hot_reload()
    assert house.reloads == []
    house.core.state = ConfigEntryState.LOADED
    changed(), hot_reload()
    assert house.reloads == ["pets"] * 2
    house.entries.clear()
    changed("REMOVED")
    assert house.reloads == ["pets"] * 3
    house.down()
    changed("REMOVED")
    assert house.reloads == ["pets"] * 3 and house.listeners == {}


def test_it_clears_the_restart_notice_of_the_version_that_runs(house, monkeypatch):
    monkeypatch.setattr(pitterpatter_pets, "_CODE_VERSION", "2026.12.25.1")
    house.hass.data["issues"] = {("marketplace", f"restart_required_1_tags/2026.12.25.{n}"): types.SimpleNamespace(issue_domain=DOMAIN) for n in (1, 2)}
    house.up()
    assert list(house.hass.data["issues"]) == [("marketplace", "restart_required_1_tags/2026.12.25.2")]


def test_removed_while_it_waits_it_takes_its_notice_along(house):
    house.api.release = "2026.12.1.1"
    assert _notice(house)
    asyncio.run(pitterpatter_pets.async_remove_entry(house.hass, house.entry))
    assert house.hass.data["issues"] == {}


def test_a_setup_that_fails_leaves_nothing_behind(house):
    def refuse(addon, kind, source):
        raise ValueError("taken")

    house.api.register_hook = refuse
    with pytest.raises(ValueError):
        house.up()
    assert house.api.registered == {} and DOMAIN not in house.hass.data


def test_one_that_cannot_be_taken_back_does_not_keep_the_other(house):
    def broken():
        raise RuntimeError("broken")

    house.up()
    house.hass.data[DOMAIN][0] = broken
    with pytest.raises(RuntimeError):
        asyncio.run(pitterpatter_pets.async_unload_entry(house.hass, house.entry))
    assert "pets" not in house.api.registered


def test_the_config_flow_asks_once():
    flow = PetsConfigFlow()
    flow.async_show_form = lambda **kw: kw
    flow.async_create_entry = lambda **kw: kw
    assert asyncio.run(flow.async_step_user())["step_id"] == "user"
    assert asyncio.run(flow.async_step_user({})) == {"title": "PitterPatter: Pets", "data": {}}

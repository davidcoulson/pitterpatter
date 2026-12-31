"""The People card's command, on the section of the layout PitterPatter keeps."""
import asyncio

import pytest

from conftest import make_hass
from house import APP, OTHER, PERSON, Api
from pitterpatter_people import commands, link


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["pitterpatter"] = {"api": api}
    link.bind(hass)
    return hass, api


def _set(hass, trackers, person=PERSON):
    return asyncio.run(commands.trackers_set(hass, {"person": person, "trackers": trackers}))


def test_trackers_are_saved_in_their_order_and_cleared(house):
    hass, api = house
    assert _set(hass, [OTHER, APP, OTHER, "sensor.x", 5]) == {"person": PERSON, "trackers": [OTHER, APP]}
    assert _set(hass, [APP], "person.meg") and api.layout["person_trackers"] == {PERSON: [OTHER, APP], "person.meg": [APP]}
    assert _set(hass, [])["trackers"] == [] and api.layout["person_trackers"] == {"person.meg": [APP]}
    _set(hass, [], "person.meg")
    assert api.layout == {"floor": []}


def test_the_refusals_are_the_core_s(house, monkeypatch):
    hass, api = house
    with pytest.raises(ValueError, match=r"^person must be a person\.\* entity$"):
        _set(hass, [], "device_tracker.x")
    with pytest.raises(ValueError, match="^At most 20 trackers per person$"):
        _set(hass, [f"device_tracker.t{i}" for i in range(21)])

    async def refuse(addon, change):
        change({})
        raise ValueError("The layout is too large")

    monkeypatch.setattr(api, "edit_sections", refuse)
    with pytest.raises(ValueError, match="^The layout is too large$"):
        _set(hass, [APP])
    monkeypatch.undo()
    api.layout = {}
    with pytest.raises(ValueError, match="^No layout yet$"):
        _set(hass, [APP])
    assert api.saved == 0


def test_a_pitterpatter_that_stops_meanwhile_is_a_refusal(house):
    hass, _api = house
    hass.data["pitterpatter"] = {}
    with pytest.raises(ValueError, match="^PitterPatter is not running$"):
        _set(hass, [APP])

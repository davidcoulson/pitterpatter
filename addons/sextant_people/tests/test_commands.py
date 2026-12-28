"""The People card's command, on the section of the layout Sextant keeps."""
import asyncio

import pytest

from conftest import make_hass
from house import APP, OTHER, PERSON, Api
from sextant_people import commands, link


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["sextant"] = {"api": api}
    link.bind(hass)
    return hass, api


def _set(hass, trackers, person=PERSON):
    return asyncio.run(commands.trackers_set(hass, {"person": person, "trackers": trackers}))


def test_trackers_are_saved_in_their_order_and_cleared(house):
    hass, api = house
    assert _set(hass, [OTHER, APP, OTHER, "sensor.x"]) == {"person": PERSON, "trackers": [OTHER, APP]}
    assert _set(hass, [APP], "person.meg") and api.layout["person_trackers"] == {PERSON: [OTHER, APP], "person.meg": [APP]}
    assert _set(hass, [])["trackers"] == [] and api.layout["person_trackers"] == {"person.meg": [APP]}
    _set(hass, [], "person.meg")
    assert api.layout == {"floor": []}


def test_the_refusals_are_the_core_s(house):
    hass, api = house
    with pytest.raises(ValueError, match=r"^person must be a person\.\* entity$"):
        _set(hass, [], "device_tracker.x")
    with pytest.raises(ValueError, match="^At most 20 trackers per person$"):
        _set(hass, [f"device_tracker.t{i}" for i in range(21)])
    api.layout = {}
    with pytest.raises(ValueError, match="^No layout yet$"):
        _set(hass, [APP])
    assert api.saved == 0

"""The "Slept In" sensors: made as people come, renamed with them, gone when they own nothing."""
import types

import pytest

from conftest import make_hass
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from house import PERSON, PET, PET_SLEEP, SLEEP, Api, Platform
from pitterpatter_people import link, sensor
from pitterpatter_people.const import DOMAIN

DEN = "Den", {"night": "2026-12-28", "floor": "Up", "tonight": True, "minutes": {"Den": 60}}


@pytest.fixture
def house(tmp_path):
    hass, api = make_hass(tmp_path), Api()
    hass.data["pitterpatter"] = {"api": api}
    api.states = {PET: types.SimpleNamespace(state="home", attributes={"friendly_name": "Meg"})}
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain, **_: [types.SimpleNamespace(entry_id="core")])
    link.bind(hass)
    platform = Platform(hass, DOMAIN, "people")
    return hass, platform, sensor.Nights(hass, platform.add)


def _device(hass, slug):
    return dr.async_get(hass).add({("pitterpatter", f"person_{slug}")})


def _written(hass):
    return {e: s.get("value") for e, s in er.async_get(hass).states.items()}


def test_one_is_made_on_the_device_pitterpatter_has_and_waits_for_it(house):
    hass, platform, nights = house
    nights.show(PET, True, *DEN)
    assert platform.live == []
    device = _device(hass, "meg")
    nights.show(PET, True, *DEN)
    nights.show(PET, True, *DEN)
    (made,) = platform.live
    assert (made.entity_id, made.unique_id, made._attr_name) == (PET_SLEEP, "pitterpatter_person_sleep_meg", "Meg Slept In")
    assert er.async_get(hass).entities[PET_SLEEP].device_id == device.id and _written(hass) == {PET_SLEEP: "Den"}


def test_it_writes_only_changes(house, monkeypatch):
    hass, platform, nights = house
    _device(hass, "robin")
    nights.show(PERSON, False, *DEN)
    writes = []
    monkeypatch.setattr(platform.live[0], "async_write_ha_state", lambda: writes.append(platform.live[0]._attr_native_value))
    nights.show(PERSON, False, *DEN)
    nights.show(PERSON, False, "Office", DEN[1])
    assert writes == ["Office"]


def test_a_person_who_turns_out_to_be_a_pet_keeps_the_entry_and_a_name_of_the_user_s_stays(house):
    hass, _platform, nights = house
    _device(hass, "meg")
    nights.show(PET, False, *DEN)
    registry = er.async_get(hass)
    entry = registry.entities["sensor.meg_pitterpatter_person_sleep"]
    nights.show(PET, True, *DEN)
    assert registry.entities == {PET_SLEEP: entry}
    registry.async_update_entity(PET_SLEEP, new_entity_id="sensor.cat_nap")
    registry.states.clear()   # the ids it had are free
    nights.show(PET, False, *DEN)
    assert list(registry.entities) == ["sensor.cat_nap"]


def test_an_id_that_is_taken_leaves_the_sensor_its_own(house):
    hass, _platform, nights = house
    _device(hass, "meg")
    nights.show(PET, False, *DEN)
    er.async_get(hass).add(PET_SLEEP, "template", "other")
    nights.show(PET, True, "Office", DEN[1])
    assert _written(hass) == {"sensor.meg_pitterpatter_person_sleep": "Office"}


def test_someone_who_owns_nothing_any_more_loses_it_also_one_from_before_this_start(house):
    hass, _platform, nights = house
    registry = er.async_get(hass)
    for slug, entity_id in (("robin", SLEEP), ("meg", PET_SLEEP), ("jo", "sensor.jo_pitterpatter_person_sleep")):
        registry.add(entity_id, DOMAIN, f"pitterpatter_person_sleep_{slug}", _device(hass, slug).id)
    registry.add("sensor.jo_pitterpatter_person_room", "pitterpatter", "pitterpatter_person_room_jo", registry.entities["sensor.jo_pitterpatter_person_sleep"].device_id)
    registry.add("sensor.not_ours", "template", "pitterpatter_person_sleep_sam")
    nights.owners({PERSON: []})
    assert set(registry.entities) == {SLEEP, "sensor.jo_pitterpatter_person_room", "sensor.not_ours"}
    assert {next(iter(d.identifiers))[1] for d in dr.async_get(hass).devices.values()} == {"person_robin", "person_jo"}, "not one still in use"


def test_the_registry_is_read_when_the_owners_change_and_not_every_cycle(house, monkeypatch):
    _hass, _platform, nights = house
    asked = []
    monkeypatch.setattr(sensor.handover, "registered", lambda *args: asked.append(args) or [])
    for owners in ({PERSON: []}, {PERSON: ["phone"]}, {PERSON: [], PET: []}):
        nights.owners(owners)
    assert len(asked) == 2


def test_a_removal_that_failed_is_tried_again(house, monkeypatch):
    hass, _platform, nights = house
    _device(hass, "robin")
    nights.show(PERSON, False, *DEN)
    with monkeypatch.context() as patch:
        patch.setattr(er.async_get(hass), "async_remove", lambda entity_id: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            nights.owners({})
    nights.owners({})
    assert SLEEP not in er.async_get(hass).entities


def test_what_the_cycle_says_stands_over_the_last_state(house):
    hass, platform, _nights = house
    made = sensor.SleptInSensor("robin", "Robin", False)
    made.device_entry = _device(hass, "robin")
    made._test_last_state = types.SimpleNamespace(state="Office", attributes={})
    made.show(*DEN)
    platform.add([made])
    assert made._attr_native_value == "Den"


@pytest.mark.parametrize("last, expected", [("Den", "Den"), ("unavailable", "unknown")])
def test_it_comes_back_with_its_last_state(house, last, expected):
    hass, platform, _nights = house
    made = sensor.SleptInSensor("robin", "Robin", False)
    made.device_entry = _device(hass, "robin")
    made._test_last_state = types.SimpleNamespace(state=last, attributes={**DEN[1], "friendly_name": "Robin Slept In"})
    platform.add([made])
    assert made._attr_native_value == expected and made._attr_extra_state_attributes == (DEN[1] if expected == "Den" else {})

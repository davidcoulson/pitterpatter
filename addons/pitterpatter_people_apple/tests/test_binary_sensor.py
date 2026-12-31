"""What an Apple device says of itself, as an entity on its PitterPatter device."""
import time
import types

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er

import pitterpatter_people_apple
from house import IN_USE, IPAD, IPAD_AT, LOCKED, WATCH, WATCH_AT, WORN, House
from pitterpatter_people_apple import SOURCE, engine, watch_adverts
from test_setup import Api

IDLE = bytes.fromhex("1005081daabbcc")   # the same iPad, its 0x40 clear
IN_USE_ID, UNLOCKED_ID = f"binary_sensor.{IPAD}_pitterpatter_in_use", f"binary_sensor.{WATCH}_pitterpatter_unlocked"


@pytest.fixture
def house(tmp_path, monkeypatch):
    house = House(tmp_path, monkeypatch, pitterpatter_people_apple)
    house.hass.data["pitterpatter"] = {"api": Api()}
    house.clock = {"t": 1000.0, "wall": 1_798_639_200.0}
    monkeypatch.setattr(time, "monotonic", lambda: house.clock["t"])
    monkeypatch.setattr(time, "time", lambda: house.clock["wall"])
    for thing in (WATCH, IPAD):
        dr.async_get(house.hass).add({("pitterpatter", thing)}, device_id=thing)
    yield house
    engine.reset()
    watch_adverts._heard.clear()


def _asks(house, *calls):
    """PitterPatter's cycle, which asks about each person's things."""
    for call, *args in calls or (("worn", WATCH, 45.0), ("in_use", IPAD, 120.0)):
        getattr(SOURCE, call)(house.hass, *args)


def _up(house):
    house.up()
    _asks(house)
    house.tick()


def _pass(house, seconds):
    house.clock["t"] += seconds
    house.clock["wall"] += seconds
    house.tick()


def test_a_device_gets_its_sensor_once_its_bit_was_seen_set(house):
    house.bluetooth.hear(IPAD_AT, IDLE)
    _up(house)
    assert house.sensors == {}, "one whose model never sets it would be off for good"
    house.bluetooth.hear(IPAD_AT, IN_USE)
    house.bluetooth.hear(WATCH_AT, WORN)
    house.tick()
    assert set(house.sensors) == {IN_USE_ID, UNLOCKED_ID}
    sensor = house.sensors[IN_USE_ID]
    assert sensor.is_on is True and sensor.device_entry.id == IPAD and sensor._attr_unique_id == f"{IPAD}_in_use"
    assert sensor.extra_state_attributes == {"status_byte": "0x48", "flags_byte": "0x1d", "last_heard": "2026-12-30T14:00:00+00:00"}
    house.tick()
    assert len(house.sensors) == 2


def test_it_is_written_when_it_changes_and_only_then(house):
    house.bluetooth.hear(IPAD_AT, IN_USE)
    house.bluetooth.hear(WATCH_AT, WORN)
    _up(house)
    phone, watch = house.sensors[IN_USE_ID], house.sensors[UNLOCKED_ID]
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _pass(house, 5)
    assert len(phone.written) == len(watch.written) == 1
    house.bluetooth.hear(IPAD_AT, IDLE)
    house.bluetooth.hear(WATCH_AT, LOCKED)
    _pass(house, 5)
    assert [on for on, _ in phone.written] == [on for on, _ in watch.written] == [True, False]
    assert phone.written[-1][1]["status_byte"] == "0x08" and watch.written[-1][1]["flags_byte"] == "0x18"


def test_it_is_unknown_once_the_device_was_not_heard_for_two_minutes(house):
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    _pass(house, 119)
    assert house.sensors[IN_USE_ID].is_on is True
    _pass(house, 2)
    assert house.sensors[IN_USE_ID].is_on is None and len(house.sensors[IN_USE_ID].written) == 2
    assert house.sensors[IN_USE_ID].extra_state_attributes["last_heard"] == "2026-12-30T14:00:00+00:00", "when that was"


def test_after_a_restart_it_is_back_before_the_device_is_heard(house):
    house.kept = [types.SimpleNamespace(unique_id=f"{IPAD}_in_use"), types.SimpleNamespace(unique_id=f"{WATCH}_unlocked"),
                  types.SimpleNamespace(unique_id="gone_in_use"), types.SimpleNamespace(unique_id="something else")]
    house.up()
    assert set(house.sensors) == {IN_USE_ID, UNLOCKED_ID}, "none for a thing PitterPatter has no device for"
    assert [s.is_on for s in house.sensors.values()] == [None, None] and house.sensors[IN_USE_ID].extra_state_attributes == {}
    house.bluetooth.hear(IPAD_AT, IDLE)
    house.tick()
    assert house.sensors[IN_USE_ID].is_on is None, "PitterPatter may not ask about it any more"
    _asks(house)
    house.tick()
    assert house.sensors[IN_USE_ID].is_on is False, "off counts now: it has been on before"


def test_after_a_restart_one_whose_device_comes_later_is_back_then(house):
    house.kept = [types.SimpleNamespace(unique_id=f"{WATCH}_unlocked")]
    dr.async_get(house.hass).devices.pop(WATCH)
    house.bluetooth.hear(WATCH_AT, LOCKED)
    _up(house)
    assert house.sensors == {}
    dr.async_get(house.hass).add({("pitterpatter", WATCH)}, device_id=WATCH)
    house.tick()
    assert house.sensors[UNLOCKED_ID].is_on is False, "though its bit is not set"


def test_it_is_unknown_once_pitterpatter_no_longer_asks_about_the_thing(house):
    """Its owner was taken off it, or its class changed: the device it was read from is another's now."""
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    for on in [True] * 15 + [None]:   # a phone that is heard and not placed just then is not asked about either
        house.bluetooth.hear(IPAD_AT, IN_USE)
        _pass(house, 60)
        assert house.sensors[IN_USE_ID].is_on is on
    _asks(house)
    house.tick()
    assert house.sensors[IN_USE_ID].is_on is True


def test_one_disabled_while_it_runs_is_not_written(house):
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    sensor = house.sensors[IN_USE_ID]
    sensor.enabled = False   # Home Assistant took it out, and leaves its hass
    house.bluetooth.hear(IPAD_AT, IDLE)
    house.tick()
    assert len(sensor.written) == 1


def test_a_thing_not_named_after_its_tracker_is_read_at_the_one_pitterpatter_gives(house):
    dr.async_get(house.hass).add({("pitterpatter", "robin_macbook")}, device_id="mac")
    house.up()
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _asks(house, ("in_use", "robin_macbook", 120.0, f"device_tracker.{IPAD}"))
    house.tick()
    assert list(house.sensors) == ["binary_sensor.robin_macbook_pitterpatter_in_use"]


def test_one_waits_for_its_device_and_one_disabled_is_left_alone(house):
    dr.async_get(house.hass).devices.pop(IPAD)
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    assert house.sensors == {}
    dr.async_get(house.hass).add({("pitterpatter", IPAD)}, device_id=IPAD)
    house.tick()
    sensor = house.sensors[IN_USE_ID]
    sensor.hass = None   # Home Assistant did not add it, as somebody disabled it
    house.bluetooth.hear(IPAD_AT, IDLE)
    house.tick()
    assert len(sensor.written) == 1 and len(house.sensors) == 1


def test_a_thing_pitterpatter_dropped_and_took_back_gets_its_sensor_again(house):
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    dr.async_get(house.hass).devices.pop(IPAD)   # PitterPatter takes the sensor with the thing's device
    er.async_get(house.hass).async_remove(IN_USE_ID)
    gone = house.sensors.pop(IN_USE_ID)
    house.tick()
    assert house.sensors == {}
    dr.async_get(house.hass).add({("pitterpatter", IPAD)}, device_id=IPAD)
    house.tick()
    assert house.sensors[IN_USE_ID] is not gone


def test_an_unload_takes_the_sensors_and_the_timer(house):
    house.bluetooth.hear(IPAD_AT, IN_USE)
    _up(house)
    house.down()
    assert house.sensors == {} and house.intervals == [] and engine.asked == {}


def test_a_platform_that_will_not_unload_leaves_the_add_on_serving(house, monkeypatch):
    house.up()

    async def stays(entry, platforms):
        return False

    monkeypatch.setattr(house.hass.config_entries, "async_unload_platforms", stays)
    import asyncio
    assert asyncio.run(pitterpatter_people_apple.async_unload_entry(house.hass, house.entry)) is False
    assert "pitterpatter_people_apple" in house.hass.data


def test_each_kind_has_its_words():
    import json
    from pathlib import Path
    from pitterpatter_people_apple import binary_sensor
    texts = json.loads((Path(pitterpatter_people_apple.__file__).parent / "translations/en.json").read_text())["entity"]["binary_sensor"]
    assert set(texts) == set(binary_sensor.KINDS) and all(set(t) == {"name", "state", "state_attributes"} for t in texts.values())


def test_a_setup_that_fails_at_its_sensors_leaves_nothing_behind(house, monkeypatch):
    unloaded = []

    async def broken(entry, platforms):
        raise ImportError("no such platform")

    async def unload(entry, platforms):
        unloaded.extend(platforms)
        raise ValueError("never set up")

    monkeypatch.setattr(house.hass.config_entries, "async_forward_entry_setups", broken)
    monkeypatch.setattr(house.hass.config_entries, "async_unload_platforms", unload)
    with pytest.raises(ImportError):
        house.up()
    assert unloaded == ["binary_sensor"] and "pitterpatter_people_apple" not in house.hass.data and house.hass.data["pitterpatter"]["api"].registered == {}

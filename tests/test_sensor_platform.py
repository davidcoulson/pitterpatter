"""The sensor platform: setup creates a room/floor/nearest-room/spot sensor per
tracked device plus the accuracy diagnostic, migrates pre-3.8 names, drops
legacy duplicated-name entities and stale entries, and picks up things that
appear later through the state bus or Bermuda's coordinator."""
import asyncio
import types

import pytest

import pitterpatter  # noqa: F401
from pitterpatter import sensor as sn
from pitterpatter import storage as st
from pitterpatter import world
from pitterpatter.const import ACCURACY_ENTITY_ID, ADDON_TOYBOX, GLOBAL_ENTITY_IDS, TOYBOX_ENTITY_IDS, SHADOW_ANSWERS_ENTITY_ID, UNTRACKED_ENTITY_ID

from conftest import make_hass
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

MADE = GLOBAL_ENTITY_IDS - {UNTRACKED_ENTITY_ID, SHADOW_ANSWERS_ENTITY_ID}   # PitterPatter: Radar's, and there while the shadow is on


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class _States:
    def __init__(self):
        self.states = {}

    def async_all(self, domain=None):
        return [types.SimpleNamespace(entity_id=e) for e in self.states]

    def async_remove(self, entity_id):
        self.states.pop(entity_id, None)


class _Bus:
    def __init__(self):
        self.listeners = {}

    def async_listen(self, event, cb):
        self.listeners[event] = cb
        return lambda: self.listeners.pop(event, None)


def _hass(tmp_path, tracked=None):
    hass = make_hass(tmp_path)
    hass.states = _States()
    hass.bus = _Bus()
    hass._tracked = tracked
    return hass


def _patch_bermuda(monkeypatch, hass, subscribe=None):
    monkeypatch.setattr(sn.bermuda_source, "async_get_tracked_device_prefixes", lambda h: h._tracked)
    monkeypatch.setattr(sn.bermuda_source, "async_subscribe", subscribe or (lambda h, cb: None))


def _added():
    calls = []

    def add(entities, update_before_add=False):
        calls.extend(entities)
    return calls, add


def test_setup_creates_sensors_and_the_accuracy_diagnostic(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat", "watch"})
    _patch_bermuda(monkeypatch, hass)
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    ids = sorted(e.entity_id for e in added)
    assert ids == sorted(list(MADE) + [f"sensor.{t}_{k}" for t in ("cat", "watch") for k, _ in sn.SENSOR_KINDS])
    cat_room = hass.data["pitterpatter_sensors"]["sensor.cat_pitterpatter_room"]
    assert cat_room.name == "cat PitterPatter Room" and cat_room.unique_id == "pitterpatter_room_cat"
    assert cat_room.state == "unknown" and cat_room.extra_state_attributes == {"area_id": None}
    assert cat_room._attr_device_info["identifiers"] == {("pitterpatter", "cat")}
    acc = hass.data["pitterpatter_sensors"][ACCURACY_ENTITY_ID]
    assert acc.native_value is None and acc.extra_state_attributes == {}
    assert hass.data["pitterpatter_add_entities"] is add
    # Second setup: nothing is created twice, the old listener is replaced.
    run(sn.async_setup_entry(hass, None, add))
    # One per kind per thing, plus the global sensors but the untracked people, which PitterPatter: Radar makes.
    # Derived rather than counted, so adding a kind does not fail here.
    assert len(added) == 2 * len(sn.SENSOR_KINDS) + len(MADE) and "state_changed" in hass.bus.listeners


SHADOWED = {"floor": [], "thing_classes": {"cat": "cat", "purse": "purse"}, "tuning": {"shadow_model": "3d"}}
RAW, TIE = "sensor.cat_pitterpatter_raw_3d_floor", "sensor.cat_pitterpatter_tie_breaker_floor"


def _extra(hass):
    return {e for e in hass.data["pitterpatter_sensors"] if e not in GLOBAL_ENTITY_IDS and not e.endswith(tuple(k for k, _ in sn.SENSOR_KINDS))}


def test_the_shadows_two_floor_sensors_are_there_for_its_classes_while_it_is_on(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat", "purse"})
    _patch_bermuda(monkeypatch, hass)
    layout = {**SHADOWED, "tuning": {}}
    monkeypatch.setattr(sn, "get_layout", lambda _hass: layout)
    reg = er.async_get(hass)
    _made, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert _extra(hass) == set()
    layout = SHADOWED   # turned on while it runs
    sn.ensure_sensors_for_things(hass, ["cat", "purse"])
    assert _extra(hass) == {RAW, TIE}
    assert hass.data["pitterpatter_sensors"][RAW].name == "cat PitterPatter Raw 3D Floor"
    fit = hass.data["pitterpatter_sensors"][TIE]   # called what the pages call it; its ids are from before, and stay
    assert (fit.name, fit.entity_id, fit.unique_id) == ("cat PitterPatter 3D Fit Floor", TIE, "pitterpatter_tie_breaker_floor_cat")
    made = hass.data["pitterpatter_sensors"]
    assert [e for e, s in made.items() if getattr(s, "_attr_entity_registry_enabled_default", True) is False] == [RAW], "only the raw floor waits to be enabled"
    for entity_id, kind in ((RAW, "raw_3d_floor"), (TIE, "tie_breaker_floor")):
        reg.add(entity_id, unique_id=f"pitterpatter_{kind}_cat")
        assert sn.thing_of_unique_id(f"pitterpatter_{kind}_cat") == "cat"
    hass.data["pitterpatter_sensors"].clear()   # a restart: they are made at once, heard or not
    run(sn.async_setup_entry(hass, None, add))
    assert _extra(hass) == {RAW, TIE} and reg.async_get(RAW) is not None
    layout = {**SHADOWED, "tuning": {"shadow_model": "3d", "shadow_classes": ["dog"]}}
    sn.drop_unset_floor_sensors(hass)
    assert _extra(hass) == set() and reg.async_get(RAW) is reg.async_get(TIE) is None


def test_the_barometer_floor_sensor_needs_both_pressure_sensors_and_not_the_shadow(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat", "purse"})
    _patch_bermuda(monkeypatch, hass)
    layout = {"floor": [], "thing_pressure_entity": {"purse": "sensor.purse_pressure"}, "tuning": {"pressure_reference": "sensor.house_pressure"}}
    monkeypatch.setattr(sn, "get_layout", lambda _hass: layout)
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert _extra(hass) == {"sensor.purse_pitterpatter_barometer_floor"}
    layout = {**layout, "tuning": {}}
    sn.drop_unset_floor_sensors(hass)
    assert _extra(hass) == set()


def test_off_at_a_restart_the_shadows_sensors_are_gone(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    er.async_get(hass).add(RAW, unique_id="pitterpatter_raw_3d_floor_cat")
    er.async_get(hass).add("sensor.renamed_counts", unique_id="pitterpatter_shadow_answers")
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert not {"pitterpatter_raw_3d_floor_cat", "pitterpatter_shadow_answers"} & {e.unique_id for e in er.async_get(hass).entities.values()} and _extra(hass) == set()


def test_the_counts_of_the_answers_are_there_while_the_shadow_is_on(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    layout = {**SHADOWED, "tuning": {}}
    monkeypatch.setattr(sn, "get_layout", lambda _hass: layout)
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert SHADOW_ANSWERS_ENTITY_ID not in hass.data["pitterpatter_sensors"]
    layout = SHADOWED
    sn.ensure_sensors_for_things(hass, ["cat"])
    assert SHADOW_ANSWERS_ENTITY_ID in hass.data["pitterpatter_sensors"]
    layout = {**SHADOWED, "tuning": {}}
    sn.drop_unset_floor_sensors(hass)
    assert SHADOW_ANSWERS_ENTITY_ID not in hass.data["pitterpatter_sensors"]


def test_a_floor_sensor_that_was_renamed_is_pitterpatters_and_one_of_its_old_name_is_not(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    layout = SHADOWED
    monkeypatch.setattr(sn, "get_layout", lambda _hass: layout)
    reg = er.async_get(hass)
    run(sn.async_setup_entry(hass, None, _added()[1]))
    reg.add("sensor.my_tie", unique_id="pitterpatter_tie_breaker_floor_cat")
    reg.add(TIE, platform="template", unique_id="theirs")
    layout = {**SHADOWED, "tuning": {}}
    sn.drop_unset_floor_sensors(hass)
    assert reg.async_get("sensor.my_tie") is None and reg.async_get(TIE).platform == "template"


def test_a_renamed_floor_sensor_keeps_its_registry_entry_over_a_restart(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    monkeypatch.setattr(sn, "get_layout", lambda _hass: SHADOWED)
    entry = er.async_get(hass).add("sensor.my_tie", unique_id="pitterpatter_tie_breaker_floor_cat")
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert er.async_get(hass).async_get(TIE) is entry


def test_a_floor_sensor_starts_unknown_and_not_where_it_was_before_the_restart(tmp_path, monkeypatch):
    async def last_state(_sensor):
        return types.SimpleNamespace(state="Up", attributes={})
    monkeypatch.setattr(sn.world, "last_state", last_state)
    for suffix, label in (*sn.FLOOR_KINDS, sn.SENSOR_KINDS[0]):
        sensor = sn.CustomDistanceSensor(f"cat {label}", f"{suffix}_cat", f"sensor.cat_{suffix}", "cat", None)
        run(sensor.async_added_to_hass())
        assert sensor.state == ("Up" if suffix == sn.SENSOR_KINDS[0][0] else "unknown")


def test_setup_nests_under_the_bermuda_device_when_it_can_find_one(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    dev = dr.async_get(hass).add({("other", "x"), ("bermuda", "aa:bb")})
    er.async_get(hass).add("sensor.cat_distance_to_kitchen", platform="bermuda", device_id=dev.id)
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert hass.data["pitterpatter_sensors"]["sensor.cat_pitterpatter_floor"]._attr_device_info["via_device_id"] == dev.id
    assert sn.find_bermuda_via_device(hass, "dog") is None


def test_device_info_is_never_changed_after_it_is_made(monkeypatch):
    # Home Assistant's DeviceInfo is a dataclass; setting an item on it stops working in 2027.12.
    class Frozen(dict):
        def __setitem__(self, key, value):
            raise AssertionError(f"set {key} on a DeviceInfo")
    monkeypatch.setattr(sn, "DeviceInfo", Frozen)
    make = lambda via: sn.CustomDistanceSensor("n", "u", "sensor.n", "cat", via)._attr_device_info
    assert make("dev1")["via_device_id"] == "dev1"
    assert "via_device_id" not in make(None), "None would undo a link Home Assistant already has"


def test_robot_sensors_link_to_the_original_vacuum_at_setup_and_later(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    run(st.save_layout(hass, {"robots": {
        "vacuum.rocky": {"floor": "G", "fit": {"transform": {"scale": 1}}},
        "vacuum.missing": {"floor": "G", "fit": {"transform": {"scale": 1}}},
    }}))
    dev = dr.async_get(hass).add({("roborock", "rocky")})
    reg = er.async_get(hass)
    reg.add("vacuum.rocky", platform="roborock", device_id=dev.id)
    reg.add("sensor.vacuum_rocky_pitterpatter_room", unique_id="pitterpatter_room_vacuum_rocky")
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    sensors = hass.data["pitterpatter_sensors"]
    assert "sensor.vacuum_rocky_pitterpatter_room" in reg.entities
    assert all(sensors[f"sensor.vacuum_rocky_{kind}"]._attr_device_info["via_device_id"] == dev.id
               for kind, _ in sn.SENSOR_KINDS)
    assert "sensor.vacuum_missing_pitterpatter_room" not in sensors, "a vacuum Home Assistant does not know gets none"
    assert "via_device_id" not in sensors["sensor.cat_pitterpatter_room"]._attr_device_info

    for kind, _ in sn.SENSOR_KINDS:
        sensors.pop(f"sensor.vacuum_rocky_{kind}")
    sn.ensure_sensors_for_things(hass, ["vacuum_rocky"])
    assert sensors["sensor.vacuum_rocky_pitterpatter_floor"]._attr_device_info["via_device_id"] == dev.id


def test_setup_migrates_renamed_kinds_and_removes_legacy_and_stale_entries(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    reg.add("sensor.cat_pitterpatter_zone", unique_id="pitterpatter_zone_cat")  # pre-3.8 name
    reg.add("sensor.cat_pitterpatter_sub_zone", unique_id="pitterpatter_sub_zone_cat")
    reg.add("sensor.cat_pitterpatter_room", unique_id="pitterpatter_room_cat")  # blocks the zone rename
    reg.add("sensor.cat_cat_pitterpatter_floor")  # legacy duplicated-name id
    hass.states.states["sensor.cat_cat_pitterpatter_floor"] = "x"
    reg.add("sensor.gone_pitterpatter_floor", unique_id="pitterpatter_floor_gone")  # no longer tracked
    reg.add("sensor.cat_pitterpatter_floor_2", unique_id="pitterpatter_floor_cat")  # wrong entity_id for its unique_id
    reg.add(ACCURACY_ENTITY_ID, unique_id="pitterpatter_position_accuracy")
    reg.add("sensor.someone_else", platform="other", unique_id="pitterpatter_zone_other")
    reg.add("binary_sensor.kitchen_pitterpatter_occupancy", unique_id="pitterpatter_room_occupancy_ground_floor_kitchen")  # a room's, not a thing's
    reg.add("device_tracker.alex_pitterpatter", unique_id="pitterpatter_person_tracker_alex")  # a person's tracker
    reg.add("sensor.alex_pitterpatter_person_sleep", unique_id="pitterpatter_person_sleep_alex")  # for PitterPatter: People to take over
    reg.add("switch.kitchen_pitterpatter_force_occupied", unique_id="pitterpatter_room_force_ground_floor_kitchen")  # a room's force switch
    reg.add("switch.stray_pitterpatter", unique_id="pitterpatter_room_occupancy_ground_floor_stray")  # a room prefix on a switch is not a room's sensor
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    ids = set(reg.entities)
    assert "binary_sensor.kitchen_pitterpatter_occupancy" in ids and "device_tracker.alex_pitterpatter" in ids
    assert "sensor.alex_pitterpatter_person_sleep" in ids
    assert "switch.kitchen_pitterpatter_force_occupied" in ids and "switch.stray_pitterpatter" not in ids
    assert "sensor.cat_pitterpatter_spot" in ids and "sensor.cat_pitterpatter_sub_zone" not in ids
    assert "sensor.cat_pitterpatter_zone" not in ids  # rename blocked -> removed
    assert "sensor.cat_cat_pitterpatter_floor" not in ids and "sensor.cat_cat_pitterpatter_floor" not in hass.states.states
    assert "sensor.gone_pitterpatter_floor" not in ids
    assert "sensor.cat_pitterpatter_floor" in ids and "sensor.cat_pitterpatter_floor_2" not in ids
    assert ACCURACY_ENTITY_ID in ids and "sensor.someone_else" in ids


def test_legacy_entity_id_detection():
    assert sn.is_legacy_pitterpatter_entity_id("sensor.cat_cat_pitterpatter_floor")
    assert sn.is_legacy_pitterpatter_entity_id("sensor.my_watch_my_watch_pitterpatter_zone")
    assert not sn.is_legacy_pitterpatter_entity_id("sensor.cat_pitterpatter_floor")
    assert not sn.is_legacy_pitterpatter_entity_id("sensor.cat_dog_pitterpatter_floor")
    assert not sn.is_legacy_pitterpatter_entity_id("sensor.cat_cat_pitterpatter_spot")
    assert not sn.is_legacy_pitterpatter_entity_id("binary_sensor.cat_cat_pitterpatter_floor")
    assert not sn.is_legacy_pitterpatter_entity_id("sensor.cat_cat_other")


def test_filtered_entities_fall_back_to_bermuda_distance_states(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked=None)
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    reg.add("sensor.cat_distance_to_kitchen", platform="bermuda")
    reg.add("sensor.mmwave_distance_to_detection_object", platform="esphome")
    for e in ("sensor.cat_distance_to_kitchen", "sensor.cat_distance_to_hall", "sensor.mmwave_distance_to_detection_object", "sensor.unrelated"):
        hass.states.states[e] = "1"
    assert sn.get_filtered_entities(hass) == ["cat"]
    hass._tracked = {"b", "a"}
    assert sn.get_filtered_entities(hass) == ["a", "b"]


def test_new_distance_entity_and_bermuda_updates_create_sensors_later(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked=None)
    subs = []

    def subscribe(h, cb):
        subs.append(cb)
        return lambda: subs.clear()

    _patch_bermuda(monkeypatch, hass, subscribe)
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert sorted(e.entity_id for e in added) == sorted(MADE)

    # A brand-new Bermuda distance entity appears on the state bus.
    er.async_get(hass).add("sensor.dog_distance_to_hall", platform="bermuda")
    hass.states.states["sensor.dog_distance_to_hall"] = "2"
    listener = hass.bus.listeners["state_changed"]
    listener(types.SimpleNamespace(data={"entity_id": "sensor.dog_distance_to_hall", "old_state": "1"}))  # an update: ignored
    assert len(added) == len(MADE)
    listener(types.SimpleNamespace(data={"entity_id": "sensor.dog_distance_to_hall", "old_state": None}))
    assert sorted(e.entity_id for e in added if e.entity_id not in GLOBAL_ENTITY_IDS) == sorted(f"sensor.dog_{k}" for k, _ in sn.SENSOR_KINDS)

    # Bermuda's coordinator reports a new tracked set: only the change is acted on.
    hass._tracked = {"dog", "cat"}
    subs[0]()
    assert "sensor.cat_pitterpatter_room" in hass.data["pitterpatter_sensors"]
    n = len(added)
    subs[0]()  # same set: no registry walk, nothing added
    assert len(added) == n

    # Unloading: late events are ignored.
    hass.data["pitterpatter_sensors"] = None
    listener(types.SimpleNamespace(data={"entity_id": "sensor.x_distance_to_y", "old_state": None}))
    subs[0]()
    assert len(added) == n


def test_subscribe_retries_until_bermuda_is_there(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked=set())
    attempts = []
    monkeypatch.setattr(sn.bermuda_source, "async_get_tracked_device_prefixes", lambda h: h._tracked)
    monkeypatch.setattr(sn.bermuda_source, "async_subscribe", lambda h, cb: attempts.append(cb) or (None if len(attempts) < 2 else (lambda: None)))
    scheduled = []
    monkeypatch.setattr(sn, "async_call_later", lambda h, delay, fn: scheduled.append((delay, fn)) or "unsub")
    run(sn.async_setup_entry(hass, None, lambda *a, **k: None))
    assert len(attempts) == 1 and scheduled and scheduled[0][0] == 30
    assert hass.data["pitterpatter_bermuda_retry_unsub"] == "unsub"
    scheduled[0][1]()  # the retry lands: subscribed
    assert len(attempts) == 2 and callable(hass.data["pitterpatter_bermuda_listener_unsub"])


def test_a_never_seen_thing_still_has_usable_location_attributes():
    """
    An entity that has never been published must not report missing attributes.

    A thing added but not yet heard - a FindMy tag with a flat battery, say -
    exists as entities from the moment it is tracked. An automation reading
    state_attr(..., "kind") on one should get the shape it will always get
    rather than None, which is indistinguishable from a bug in its own template.
    """
    loc = sn.CustomDistanceSensor("tag PitterPatter Location", "pitterpatter_location_tag",
                                  "sensor.tag_pitterpatter_location", "tag",
                                  attrs=sn.INITIAL_ATTRS["pitterpatter_location"])
    assert loc.state == "unknown"
    assert loc.extra_state_attributes == {"kind": "room", "room": "unknown", "spot": None, "floor": "unknown",
                                          "area_id": None, "floor_id": None}

    # And the seeded dict must not be shared between sensors.
    other = sn.CustomDistanceSensor("x", "pitterpatter_location_x", "sensor.x_pitterpatter_location", "x",
                                    attrs=sn.INITIAL_ATTRS["pitterpatter_location"])
    other._attrs["room"] = "Kitchen"
    assert loc.extra_state_attributes["room"] == "unknown"
    assert sn.INITIAL_ATTRS["pitterpatter_location"]["room"] == "unknown"


def test_pitterpatter_sensors_are_pushed_not_polled():
    """Polled, Home Assistant wrote each sensor's state every 30 s whatever
    the cycle had decided to write."""
    from pitterpatter import sensor as sensor_mod

    for cls in (sensor_mod.CustomDistanceSensor, sensor_mod.PitterPatterAccuracySensor):
        assert cls._attr_should_poll is False


def test_location_sensor_restores_last_state_over_a_restart():
    """Leela read Unknown for 10 s after every HA restart: the sensor was
    added with its seed state and only the first cycle gave it a room."""

    loc = sn.CustomDistanceSensor("leela PitterPatter Location", "pitterpatter_location_leela",
                                  "sensor.leela_pitterpatter_location", "leela",
                                  attrs=sn.INITIAL_ATTRS["pitterpatter_location"])
    loc._test_last_state = types.SimpleNamespace(state="Box Room", attributes={"kind": "room", "room": "Box Room"})
    asyncio.run(loc.async_added_to_hass())
    assert loc.state == "Box Room"
    assert loc.extra_state_attributes["room"] == "Box Room"

    # A cycle that ran before the add wins over the recorded value, even
    # when it found nothing; an unavailable record is not worth restoring.
    for found in ("Kitchen", "unknown"):
        fresh = sn.CustomDistanceSensor("x", "pitterpatter_location_x", "sensor.x_pitterpatter_location", "x",
                                        attrs=sn.INITIAL_ATTRS["pitterpatter_location"])
        hass = types.SimpleNamespace(data={"pitterpatter_sensors": {"sensor.x_pitterpatter_location": fresh}})
        pitterpatter.update_pitterpatter_sensor_state(hass, "sensor.x_pitterpatter_location", found)
        fresh._test_last_state = types.SimpleNamespace(state="Box Room", attributes={})
        asyncio.run(fresh.async_added_to_hass())
        assert fresh.state == found
    stale = sn.CustomDistanceSensor("y", "pitterpatter_location_y", "sensor.y_pitterpatter_location", "y")
    stale._test_last_state = types.SimpleNamespace(state="unavailable", attributes={})
    asyncio.run(stale.async_added_to_hass())
    assert stale.state == "unknown"


def test_only_an_empty_device_may_be_deleted_from_the_ui(tmp_path):
    hass = _hass(tmp_path, tracked=set())
    empty, used = dr.async_get(hass).add({("pitterpatter", "gone")}), dr.async_get(hass).add({("pitterpatter", "cat")})
    er.async_get(hass).add("sensor.cat_pitterpatter_room", device_id=used.id)
    assert run(pitterpatter.async_remove_config_entry_device(hass, None, empty)) is True
    assert run(pitterpatter.async_remove_config_entry_device(hass, None, used)) is False


def test_person_and_thing_devices_are_named_without_pitterpatter():
    """Neither a person nor a thing device carries "(PitterPatter)" in its name."""
    person = sn.CustomDistanceSensor("Meg Room", "pitterpatter_person_room_meg", "sensor.meg_pitterpatter_pet_room", "person_meg", device_name="Meg")
    thing = sn.CustomDistanceSensor("meg PitterPatter Room", "pitterpatter_room_meg", "sensor.meg_pitterpatter_room", "meg")
    assert person._attr_device_info["name"] == "Meg" and thing._attr_device_info["name"] == "meg"


def test_setup_brings_back_a_battery_sensor_made_before_and_drops_an_untracked_ones(tmp_path, monkeypatch):
    """Made at once, so it restores its last level: a dead collar never sends the advert that would make it."""
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    reg.add("sensor.cat_pitterpatter_battery", unique_id="pitterpatter_battery_cat")
    reg.add("sensor.gone_pitterpatter_battery", unique_id="pitterpatter_battery_gone")
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert "sensor.cat_pitterpatter_battery" in {e.entity_id for e in added}
    assert reg.async_get("sensor.gone_pitterpatter_battery") is None
    assert "sensor.dog_pitterpatter_battery" not in hass.data["pitterpatter_sensors"]


@pytest.mark.parametrize("live, replayed", [(True, False), (False, True)])
def test_a_robot_has_sensors_while_home_assistant_has_the_vacuum_and_a_replay_does_as_recorded(tmp_path, monkeypatch, live, replayed):
    def setup():
        hass = _hass(tmp_path, tracked={"cat"})
        _patch_bermuda(monkeypatch, hass)
        run(st.save_layout(hass, {"robots": {"vacuum.robo": {"floor": "G", "fit": {"transform": {"scale": 1}}}}}))
        if live:
            er.async_get(hass).add("vacuum.robo", platform="roborock")
        run(sn.async_setup_entry(hass, None, _added()[1]))
        return "sensor.vacuum_robo_pitterpatter_room" in hass.data["pitterpatter_sensors"]
    assert setup() is live
    monkeypatch.setattr(world, "mode", "replay")
    monkeypatch.setattr(world, "_source", types.SimpleNamespace(
        answer=lambda i, name, args, default: replayed if (name, args) == ("registry.has", ("vacuum.robo",)) else default))
    assert setup() is replayed


@pytest.mark.parametrize("bermuda, kept", [(set(), True), ({"cat"}, False)])
def test_a_vacuum_does_not_let_setup_delete_sensors_while_bermuda_reports_nothing(tmp_path, monkeypatch, bermuda, kept):
    hass = _hass(tmp_path, tracked=bermuda)
    _patch_bermuda(monkeypatch, hass)
    run(st.save_layout(hass, {"robots": {"vacuum.robo": {"floor": "G", "fit": {"transform": {"scale": 1}}}}}))
    reg = er.async_get(hass)
    reg.add("vacuum.robo", platform="roborock")
    reg.add("sensor.dog_pitterpatter_room", unique_id="pitterpatter_room_dog")
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert "sensor.vacuum_robo_pitterpatter_room" in hass.data["pitterpatter_sensors"]
    assert (reg.async_get("sensor.dog_pitterpatter_room") is not None) is kept


@pytest.mark.parametrize("later", [None, {"cat", "dog"}])
def test_setup_deletes_no_sensors_while_bermuda_cannot_be_asked(tmp_path, monkeypatch, later):
    # Bermuda failed to load: only the distance sensors the user enabled are left to go by, and the dog has none.
    # Nor may a second answer, should it load meanwhile, be held against a list made without it.
    hass = _hass(tmp_path)
    _patch_bermuda(monkeypatch, hass)
    answers = iter([None])
    monkeypatch.setattr(sn.bermuda_source, "async_get_tracked_device_prefixes", lambda h: next(answers, later))
    reg = er.async_get(hass)
    reg.add("sensor.cat_distance_to_den", platform="bermuda")
    hass.states.states["sensor.cat_distance_to_den"] = "1"
    reg.add("sensor.dog_pitterpatter_room", unique_id="pitterpatter_room_dog")
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert "sensor.cat_pitterpatter_room" in hass.data["pitterpatter_sensors"]
    assert reg.async_get("sensor.dog_pitterpatter_room") is not None


def test_a_list_layout_and_a_deleted_vacuum_do_not_break_robot_sensors(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    run(st.save_layout(hass, {"robots": {"vacuum.gone": {"floor": "G", "fit": {"transform": {"scale": 1}}}}}))
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert "sensor.vacuum_gone_pitterpatter_room" not in hass.data["pitterpatter_sensors"], "no sensors for a vacuum HA no longer has"
    st._bucket(hass)["layout"] = [{"floor": []}]            # a legacy list layout
    sn.ensure_sensors_for_entity(hass, "dog", {}, [])        # must not raise


def test_a_vacuum_home_assistant_does_not_have_now_keeps_its_sensors_registry_entries(tmp_path, monkeypatch):
    """Its integration may come back: the names, areas and history belong to these. Taken out of PitterPatter, they go."""
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    reg.add("sensor.vacuum_robo_pitterpatter_room", unique_id="pitterpatter_room_vacuum_robo")
    run(st.save_layout(hass, {"robots": {"vacuum.robo": {"floor": "G", "fit": {"transform": {"scale": 1}}}}}))
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert reg.async_get("sensor.vacuum_robo_pitterpatter_room") is not None
    assert "sensor.vacuum_robo_pitterpatter_room" not in hass.data["pitterpatter_sensors"]
    run(st.save_layout(hass, {"robots": {}}))
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert reg.async_get("sensor.vacuum_robo_pitterpatter_room") is None


@pytest.mark.parametrize("entity_id", ["sensor.vacuum_robo_pitterpatter_room", "sensor.where_robo_is"])
@pytest.mark.parametrize("tracked", [{"cat"}, set()])
def test_an_absent_vacuum_keeps_a_renamed_sensor_too_and_costs_no_other_thing_its_own(tmp_path, monkeypatch, entity_id, tracked):
    """With nothing reported by Bermuda yet, nothing is swept: a vacuum that is away does not change that."""
    hass = _hass(tmp_path, tracked=tracked)
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    reg.add(entity_id, unique_id="pitterpatter_room_vacuum_robo")
    reg.add("sensor.cat_pitterpatter_room", unique_id="pitterpatter_room_cat")
    run(st.save_layout(hass, {"robots": {"vacuum.robo": {"floor": "G", "fit": {"transform": {"scale": 1}}}}}))
    run(sn.async_setup_entry(hass, None, _added()[1]))
    assert reg.async_get(entity_id) is not None and reg.async_get("sensor.cat_pitterpatter_room") is not None


def test_the_battery_sensors_made_before_come_back_in_the_registrys_order_and_in_a_replay_as_recorded(tmp_path, monkeypatch):
    def setup(*things):
        hass = _hass(tmp_path, tracked={"ann", "cat", "dog"})
        _patch_bermuda(monkeypatch, hass)
        for thing in things:
            er.async_get(hass).add(f"sensor.{thing}_pitterpatter_battery", unique_id=f"pitterpatter_battery_{thing}")
        added, add = _added()
        run(sn.async_setup_entry(hass, None, add))
        return [e.entity_id for e in added if e.entity_id.endswith("_pitterpatter_battery")]
    made = ["sensor.dog_pitterpatter_battery", "sensor.ann_pitterpatter_battery"]
    assert setup("dog", "ann") == made
    asked = []
    world.record(types.SimpleNamespace(tick=lambda *a: None, read=lambda i, name, args, answer: asked.append((name, args, answer))))
    try:
        assert setup("dog", "ann") == made
        assert [a for a in asked if a[0] == "registry.battery"] == [
            ("registry.battery", (thing,), entity_id) for thing, entity_id in (("ann", made[1]), ("cat", None), ("dog", made[0]))]
        world.replay(types.SimpleNamespace(
            answer=lambda i, name, args, default: "sensor.cat_pitterpatter_battery" if (name, args) == ("registry.battery", ("cat",)) else default))
        assert setup() == ["sensor.cat_pitterpatter_battery"]
    finally:
        world.off()


@pytest.mark.parametrize("entries", [[], [types.SimpleNamespace(entry_id="toybox", disabled_by=None)]])
def test_the_core_no_longer_creates_either_toybox_sensor_and_never_deletes_its_registry_entry(tmp_path, monkeypatch, entries):
    """PitterPatter: Pets Toybox makes them now, and takes the core's old registry entries over with their history
    (its handover.py finds them on platform pitterpatter), also when it is installed after this core."""
    assert len(TOYBOX_ENTITY_IDS) == 2 and not TOYBOX_ENTITY_IDS & GLOBAL_ENTITY_IDS
    hass = _hass(tmp_path, tracked={"cat"})   # something tracked, so the clean-up runs
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: list(entries) if domain == ADDON_TOYBOX else [])
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    # Renamed since the old core last set up, which gave a renamed one its fixed id back each time: so does this one,
    # or the add-on would take it over under a name its cards do not read.
    renamed = reg.add("sensor.my_cats", unique_id="pitterpatter_cat_activity")
    renamed.name, renamed.area_id = "Mine", "den"
    blocked = reg.add("sensor.my_holiday", unique_id="pitterpatter_holiday")
    theirs = reg.add("sensor.pitterpatter_holiday", platform=ADDON_TOYBOX, unique_id="pitterpatter_holiday")   # the fixed id is taken
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    made = {e.entity_id for e in added}
    assert not TOYBOX_ENTITY_IDS & made and MADE <= made
    assert reg.async_get("sensor.pitterpatter_cat_activity") is renamed and (renamed.name, renamed.area_id) == ("Mine", "den")
    assert reg.async_get("sensor.my_cats") is None
    assert reg.async_get("sensor.my_holiday") is blocked and reg.async_get("sensor.pitterpatter_holiday") is theirs, "never deleted to make room"
    # Nor are they a thing's sensors, for the prune of things no longer tracked (asked twice: it waits for a second look).
    assert [sn.prune_sensors_for_untracked(hass, {"cat"}) for _ in range(2)] == [0, 0]
    assert all(reg.entities.get(e.entity_id) is e for e in (renamed, blocked, theirs))


def test_a_toybox_sensor_stays_renamed_while_a_state_without_an_entry_has_its_fixed_id(tmp_path, monkeypatch):
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    renamed = reg.add("sensor.my_cats", unique_id="pitterpatter_cat_activity")
    reg.states["sensor.pitterpatter_cat_activity"] = {}
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert reg.async_get("sensor.my_cats") is renamed and reg.async_get("sensor.pitterpatter_cat_activity") is None
    assert MADE <= {e.entity_id for e in added}, "and the setup goes on"


def test_the_legacy_clean_up_takes_only_the_core_s_own_old_entries(tmp_path, monkeypatch):
    """It goes by the entity id alone (sensor.<name>_<name>_pitterpatter_room): one of the two sensors renamed to such an
    id, or another integration's entity, was deleted with them."""
    hass = _hass(tmp_path, tracked={"cat"})
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    legacy = reg.add("sensor.cat_cat_pitterpatter_room", unique_id="cat_cat_pitterpatter_room")
    ours = reg.add("sensor.den_den_pitterpatter_room", unique_id="pitterpatter_holiday")
    theirs = reg.add("sensor.cats_cats_pitterpatter_floor", platform=ADDON_TOYBOX, unique_id="pitterpatter_cat_activity")
    other = reg.add("sensor.a_a_pitterpatter_zone", platform="template", unique_id="x")
    hass.states.states.update(dict.fromkeys(["sensor.cat_cat_pitterpatter_room", "sensor.gone_gone_pitterpatter_room",
                                             "sensor.cats_cats_pitterpatter_floor", "sensor.a_a_pitterpatter_zone"], "x"))
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert legacy not in reg.entities.values()
    # The states go with the entries removed, and where there is no entry at all; never the state of one that is kept.
    assert {e for e in hass.states.states if e.endswith(("_room", "_floor", "_zone"))} == {"sensor.cats_cats_pitterpatter_floor", "sensor.a_a_pitterpatter_zone"}
    assert reg.async_get("sensor.pitterpatter_holiday") is ours, "kept, and given its fixed id back"
    assert reg.async_get("sensor.cats_cats_pitterpatter_floor") is theirs and reg.async_get("sensor.a_a_pitterpatter_zone") is other


@pytest.mark.parametrize("tracked", [set(), {"cat"}])
def test_a_global_sensor_the_user_renamed_gets_its_id_back_and_keeps_its_registry_entry(tmp_path, monkeypatch, tracked):
    """Swept instead, the user's name, icon and area for it were gone, and its history with them."""
    hass = _hass(tmp_path, tracked=tracked)
    _patch_bermuda(monkeypatch, hass)
    reg = er.async_get(hass)
    renamed = {}
    for fixed in GLOBAL_ENTITY_IDS - {SHADOW_ANSWERS_ENTITY_ID}:   # that one goes with the shadow
        entry = reg.add(fixed.replace("sensor.pitterpatter_", "sensor.my_"), unique_id=fixed.removeprefix("sensor."))
        entry.name, entry.icon, entry.area_id = "Mine", "mdi:cat", "den"
        renamed[fixed] = entry
    legacy = reg.add("sensor.gone_pitterpatter_room", unique_id="pitterpatter_room_gone")
    alike = reg.add("binary_sensor.old", unique_id="pitterpatter_people_home")   # only a sensor is one of the five
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    for fixed, entry in renamed.items():
        # The core makes no untracked people sensor: its entry is kept as the user left it, for PitterPatter: Radar.
        now = fixed if fixed in MADE else "sensor.my_untracked_people"
        assert reg.async_get(now) is entry and (entry.name, entry.icon, entry.area_id) == ("Mine", "mdi:cat", "den")
    if tracked:   # with nothing tracked the clean-up does not run
        assert legacy not in reg.entities.values() and alike not in reg.entities.values()


def test_every_global_sensors_unique_id_is_its_fixed_id(tmp_path, monkeypatch):
    """The clean-up knows them by that."""
    hass = _hass(tmp_path, tracked=set())
    _patch_bermuda(monkeypatch, hass)
    added, add = _added()
    run(sn.async_setup_entry(hass, None, add))
    assert {f"sensor.{e.unique_id}" for e in added} == MADE

import asyncio
import copy
import hashlib
import json
"""Per-room occupancy (rooms.py) and its binary_sensor platform."""


import types

import pytest
import pitterpatter  # noqa: F401
from pitterpatter import binary_sensor as platform
from pitterpatter import rooms, storage, switch

LAYOUT = {"floor": [
    {"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": "Kitchen", "area_id": "kitchen", "cords": [{"x": 0, "y": 0}] * 3},
        {"entity_id": "Office", "cords": [{"x": 0, "y": 0}] * 3},
        {"entity_id": "Void", "no_go": True, "cords": [{"x": 0, "y": 0}] * 3},
    ]},
    {"name": "Second Floor", "zones": [
        {"entity_id": "Office", "area_id": "office_up", "cords": [{"x": 0, "y": 0}] * 3},
        {"entity_id": "Master Bedroom", "cords": [{"x": 0, "y": 0}] * 3},
    ]},
]}


def test_a_room_without_a_mode_takes_its_floors():
    layout = {"floor": [{"name": "First", "mode_entity": "input_select.first_floor", "zones": [
        {"entity_id": "Den", "cords": []}, {"entity_id": "Theater", "mode_entity": "sensor.theater", "cords": []}]},
        {"name": "Second", "mode_entity": "input_boolean.quiet", "mode_label": " Quiet ", "zones": [{"entity_id": "Bed", "cords": []}]}]}
    den, theater, bed = rooms.room_keys(layout)
    states = {"input_select.first_floor": "Party", "sensor.theater": "Movie", "input_boolean.quiet": "on"}.get
    assert rooms.room_mode(den, states) == "Party" and rooms.room_mode(theater, states) == "Movie" and rooms.room_mode(bed, states) == "Quiet"
    assert rooms.room_mode(theater, {"input_select.first_floor": "Party", "sensor.theater": "none"}.get) is None   # the room's own mode wins, even when it is none
    for no_mode in ("None", "Normal", "off", "unavailable"):
        assert rooms.room_mode(den, {"input_select.first_floor": no_mode}.get) is None
    assert rooms.room_mode(rooms.room_keys({"floor": [{"name": "F", "zones": [{"entity_id": "R", "cords": []}]}]})[0], states) is None


def test_room_keys_skip_no_go_zones_and_keep_the_links():
    keys = rooms.room_keys(LAYOUT)
    assert [(k["floor"], k["room"]) for k in keys] == [
        ("Ground Floor", "Kitchen"), ("Ground Floor", "Office"), ("Second Floor", "Office"), ("Second Floor", "Master Bedroom")]
    assert keys[0]["area_id"] == "kitchen" and keys[0]["floor_id"] == "ground"
    assert keys[1]["area_id"] is None


def test_a_room_name_shared_by_two_floors_gets_the_floor_in_its_entity_id():
    ids = rooms.ids_for(rooms.room_keys(LAYOUT))
    assert ids[("Ground Floor", "Kitchen")]["entity_id"] == "binary_sensor.kitchen_pitterpatter_occupancy"
    assert ids[("Ground Floor", "Office")]["entity_id"] == "binary_sensor.ground_floor_office_pitterpatter_occupancy"
    assert ids[("Second Floor", "Office")]["entity_id"] == "binary_sensor.second_floor_office_pitterpatter_occupancy"
    # The unique id always carries the floor, whatever the entity id shows.
    assert ids[("Ground Floor", "Kitchen")]["unique_id"] == "pitterpatter_room_occupancy_ground_floor_kitchen"
    assert ids[("Ground Floor", "Office")]["name"] == "Office (Ground Floor) PitterPatter Occupancy"
    assert ids[("Second Floor", "Master Bedroom")]["name"] == "Master Bedroom PitterPatter Occupancy"


ROWS = [
    {"ent": "alex_phone", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Peninsula"},
    {"ent": "meg", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "unknown"},
    {"ent": "wallet", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Pantry"},
    {"ent": "fry", "zone": "Office", "floor": "Ground Floor"},
    {"ent": "leela", "zone": "Office", "floor": "Second Floor"},
    {"ent": "lost_tag", "zone": "unknown", "floor": "Ground Floor"},
    {"ent": "gone", "zone": "Kitchen", "floor": "Ground Floor"},
    {"ent": "luggage", "zone": "Master Bedroom", "floor": "Second Floor"},
    {"ent": "vacuum_r2d2", "zone": "Master Bedroom", "floor": "Second Floor", "robot": "vacuum.r2d2"},
]
PRESENCE = {"alex_phone": "here", "meg": "quiet", "fry": "here", "leela": "here", "gone": "away", "wallet": "here", "luggage": "here", "vacuum_r2d2": "here"}
CLASSES = {"meg": "cat", "fry": "cat", "leela": "cat", "alex_phone": "phone", "wallet": "wallet", "luggage": "bag"}
NAMES = {"alex_phone": "Alex Phone", "meg": "Meg", "fry": "Fry", "leela": "Leela", "wallet": "Wallet", "luggage": "Luggage"}


def test_occupancy_counts_the_things_placed_in_each_room():
    keys = rooms.room_keys(LAYOUT)
    out = rooms.occupancy(keys, ROWS, PRESENCE.get, CLASSES, NAMES, {"Alex": ("Ground Floor", "Kitchen")})
    on, kitchen = out[("Ground Floor", "Kitchen")]
    assert on and kitchen["count"] == 2                      # the phone and the cat; not the wallet
    assert kitchen["things"] == ["Alex Phone", "Wallet", "Meg"]   # here before quiet, everything listed
    assert kitchen["pets"] == ["Meg"] and kitchen["people"] == ["Alex"]
    assert kitchen["ids"] == {"Alex Phone": "alex_phone", "Wallet": "wallet", "Meg": "meg"}
    assert kitchen["spots"] == ["Peninsula"] and kitchen["presence"] == "here"   # the wallet's Pantry is not a spot in use
    assert kitchen["area_id"] == "kitchen" and kitchen["floor_id"] == "ground"
    # Two rooms called Office, told apart by floor.
    assert out[("Ground Floor", "Office")][1]["things"] == ["Fry"]
    assert out[("Second Floor", "Office")][1]["things"] == ["Leela"]
    # Luggage and a robot vacuum do not make a bedroom occupied; the luggage is still listed.
    on, bedroom = out[("Second Floor", "Master Bedroom")]
    assert not on and bedroom["count"] == 0 and bedroom["presence"] is None
    assert bedroom["things"] == ["Luggage"]


def test_a_person_placed_in_a_room_makes_it_occupied_even_without_a_counted_thing():
    out = rooms.occupancy(rooms.room_keys(LAYOUT), [], PRESENCE.get, CLASSES, NAMES, {"Guest": ("Second Floor", "Master Bedroom")})
    on, bedroom = out[("Second Floor", "Master Bedroom")]
    assert on and bedroom["people"] == ["Guest"] and bedroom["count"] == 0


def test_a_thing_gone_away_or_not_placed_counts_nowhere():
    out = rooms.occupancy(rooms.room_keys(LAYOUT), ROWS, PRESENCE.get, CLASSES, NAMES)
    things = [t for _on, a in out.values() for t in a["things"]]
    assert "gone" not in things and "lost_tag" not in things


def test_a_thing_outside_is_not_in_its_nearest_room():
    out_row = {"ent": "meg", "zone": "Kitchen", "floor": "Ground Floor", "outside": True}
    on, kitchen = rooms.occupancy(rooms.room_keys(LAYOUT), [out_row], PRESENCE.get, CLASSES, NAMES)[("Ground Floor", "Kitchen")]
    assert not on and kitchen["pets"] == [] and kitchen["things"] == []


def test_a_room_of_only_quiet_things_is_on_but_says_quiet():
    out = rooms.occupancy(rooms.room_keys(LAYOUT), [ROWS[1]], PRESENCE.get, CLASSES, NAMES)
    on, kitchen = out[("Ground Floor", "Kitchen")]
    assert on and kitchen["presence"] == "quiet"


def test_an_owned_thing_counts_only_while_it_speaks_for_its_owner():
    owners = {"alex_phone": "person.alex", "alex_watch": "person.alex", "meg": "person.meg"}
    by_class = lambda ent: ent in ("alex_phone", "alex_watch", "meg", "guest_phone", "wallet") and ent != "wallet"
    counts = rooms.stands_for_someone(owners, {"alex_phone", "meg"}, by_class)
    assert counts("alex_phone") and counts("meg")
    assert not counts("alex_watch")          # on the bedside table; Alex is spoken for by his phone
    assert counts("guest_phone")               # nobody's: its class decides
    assert not counts("wallet")
    # The watch speaks for Alex once he wears it and leaves the phone behind.
    assert rooms.stands_for_someone(owners, {"alex_watch"}, by_class)("alex_watch")


def test_people_home_counts_the_people_heard_and_keeps_the_pets_apart():
    count, attrs = rooms.people_home({"Alex": "here", "Robin": "quiet", "Jamie": "away", "Sam": "here", "Meg": "here", "Willow": "away"}, pets={"Meg", "Willow"})
    assert count == 3 and attrs == {"home": ["Alex", "Robin", "Sam"], "away": ["Jamie"], "pets_home": ["Meg"]}


# --- the platform --------------------------------------------------------------

def _added(hass):
    hass.data["pitterpatter_room_sensors"] = {}
    hass.data["pitterpatter_room_add"] = lambda entities, update_before_add=False: added.extend(entities)
    added = []
    return added


def test_sensors_are_created_once_per_room_and_pruned_with_the_plan(hass):
    added = _added(hass)
    platform.ensure_room_sensors(hass, LAYOUT)
    assert [s.entity_id for s in added if "people" not in s.entity_id] == [
        "binary_sensor.kitchen_pitterpatter_occupancy", "binary_sensor.ground_floor_office_pitterpatter_occupancy",
        "binary_sensor.second_floor_office_pitterpatter_occupancy", "binary_sensor.master_bedroom_pitterpatter_occupancy"]
    assert len(added) == 8                                   # each room has a people-only sensor too
    platform.ensure_room_sensors(hass, LAYOUT)
    assert len(added) == 8                                   # nothing created twice
    # The Kitchen is renamed: its sensor (and empty device) go, the new room's comes.
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    dev = dev_reg.add({("pitterpatter", "room_ground_floor_kitchen")})
    ent_reg.add("binary_sensor.kitchen_pitterpatter_occupancy", unique_id="pitterpatter_room_occupancy_ground_floor_kitchen", device_id=dev.id)
    ent_reg.add("binary_sensor.kitchen_pitterpatter_people_occupancy", unique_id="pitterpatter_room_people_ground_floor_kitchen", device_id=dev.id)
    renamed = {"floor": [{"name": "Ground Floor", "zones": [{"entity_id": "Cook House", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    platform.prune_room_sensors(hass, renamed)
    assert ("Ground Floor", "Kitchen") not in hass.data["pitterpatter_room_sensors"]
    assert ent_reg.async_get("binary_sensor.kitchen_pitterpatter_occupancy") is None
    assert ent_reg.async_get("binary_sensor.kitchen_pitterpatter_people_occupancy") is None
    assert ("Ground Floor", "Kitchen") not in hass.data["pitterpatter_room_people"]
    assert dev.id not in dev_reg.devices


def test_the_room_device_is_put_in_its_area_once_and_never_moved_back(hass):
    _added(hass)
    platform.ensure_room_sensors(hass, LAYOUT)
    assert ("Ground Floor", "Kitchen") in hass.data["pitterpatter_room_unlinked"]
    # Not added to HA yet: waits.
    platform.link_room_areas(hass, LAYOUT)
    assert ("Ground Floor", "Kitchen") in hass.data["pitterpatter_room_unlinked"]
    from homeassistant.helpers import device_registry as dr
    dev_reg = dr.async_get(hass)
    dev = dev_reg.add({("pitterpatter", "room_ground_floor_kitchen")})
    for s in hass.data["pitterpatter_room_sensors"].values():
        s.hass = hass
    platform.link_room_areas(hass, LAYOUT)
    assert dev.area_id == "kitchen"
    # Rooms without an area are done; a linked room whose device is not
    # registered yet keeps waiting for the next cycle.
    assert hass.data["pitterpatter_room_unlinked"] == {("Second Floor", "Office")}
    dev.area_id = "pantry"                                   # the user moved it
    hass.data["pitterpatter_room_unlinked"].add(("Ground Floor", "Kitchen"))
    platform.link_room_areas(hass, LAYOUT)
    assert dev.area_id == "pantry"


def test_set_occupancy_writes_only_on_change(hass):
    _added(hass)
    platform.ensure_room_sensors(hass, LAYOUT)
    sensor = hass.data["pitterpatter_room_sensors"][("Ground Floor", "Kitchen")]
    writes = []
    sensor.hass = hass
    sensor.async_write_ha_state = lambda: writes.append(1)
    attrs = {"room": "Kitchen", "count": 1}
    sensor.set_occupancy(True, attrs)
    sensor.set_occupancy(True, dict(attrs))
    assert len(writes) == 1 and sensor._attr_is_on is True
    sensor.set_occupancy(False, {"room": "Kitchen", "count": 0})
    assert len(writes) == 2 and sensor._attr_is_on is False


def test_two_names_that_slug_the_same_stay_two_sensors():
    layout = {"floor": [{"name": "Ground Floor", "zones": [
        {"entity_id": "Guest Room", "cords": [{"x": 0, "y": 0}] * 3},
        {"entity_id": "Guest-Room", "cords": [{"x": 0, "y": 0}] * 3},
    ]}]}
    ids = rooms.ids_for(rooms.room_keys(layout))
    a, b = ids[("Ground Floor", "Guest Room")], ids[("Ground Floor", "Guest-Room")]
    assert a["entity_id"].startswith("binary_sensor.guest_room_") and b["entity_id"].startswith("binary_sensor.guest_room_")
    assert a["entity_id"] != b["entity_id"] and a["unique_id"] != b["unique_id"]
    # Neither shows the plain slug, so neither depends on which was drawn first...
    assert a["entity_id"] != "binary_sensor.guest_room_pitterpatter_occupancy"
    layout["floor"][0]["zones"].reverse()
    assert rooms.ids_for(rooms.room_keys(layout))[("Ground Floor", "Guest Room")]["entity_id"] == a["entity_id"]
    # ...and alone, a room has its plain slug.
    del layout["floor"][0]["zones"][0]
    assert rooms.ids_for(rooms.room_keys(layout))[("Ground Floor", "Guest Room")]["entity_id"] == "binary_sensor.guest_room_pitterpatter_occupancy"


def test_a_twin_left_alone_takes_the_plain_entity_id_registry_entry_included(hass):
    _added(hass)
    twins = {"floor": [{"name": "Ground Floor", "zones": [
        {"entity_id": "Guest Room", "cords": [{"x": 0, "y": 0}] * 3}, {"entity_id": "Guest-Room", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    platform.ensure_room_sensors(hass, twins)
    sensor = hass.data["pitterpatter_room_sensors"][("Ground Floor", "Guest Room")]
    old_entity_id, old_unique_id = sensor.entity_id, sensor._attr_unique_id
    from homeassistant.helpers import entity_registry as er
    ent_reg = er.async_get(hass)
    ent_reg.add(old_entity_id, unique_id=old_unique_id)
    alone = {"floor": [{"name": "Ground Floor", "zones": [{"entity_id": "Guest Room", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    platform.prune_room_sensors(hass, alone)
    platform.ensure_room_sensors(hass, alone)
    assert sensor.entity_id == "binary_sensor.guest_room_pitterpatter_occupancy"
    assert sensor._attr_unique_id == old_unique_id      # for good
    entry = ent_reg.async_get("binary_sensor.guest_room_pitterpatter_occupancy")
    assert entry is not None and entry.unique_id == sensor._attr_unique_id
    assert ent_reg.async_get(old_entity_id) is None


def test_a_room_that_gains_a_namesake_moves_to_the_floor_qualified_id(hass):
    _added(hass)
    one = {"floor": [{"name": "Ground Floor", "zones": [{"entity_id": "Office", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    platform.ensure_room_sensors(hass, one)
    sensor = hass.data["pitterpatter_room_sensors"][("Ground Floor", "Office")]
    assert sensor.entity_id == "binary_sensor.office_pitterpatter_occupancy"
    from homeassistant.helpers import entity_registry as er
    ent_reg = er.async_get(hass)
    ent_reg.add("binary_sensor.office_pitterpatter_occupancy", unique_id=sensor._attr_unique_id)
    two = {"floor": one["floor"] + [{"name": "Second Floor", "zones": [{"entity_id": "Office", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    platform.ensure_room_sensors(hass, two)
    assert sensor.entity_id == "binary_sensor.ground_floor_office_pitterpatter_occupancy"
    assert sensor._attr_name == "Office (Ground Floor) PitterPatter Occupancy"
    assert ent_reg.async_get("binary_sensor.ground_floor_office_pitterpatter_occupancy") is not None
    assert ent_reg.async_get("binary_sensor.office_pitterpatter_occupancy") is None
    assert hass.data["pitterpatter_room_sensors"][("Second Floor", "Office")].entity_id == "binary_sensor.second_floor_office_pitterpatter_occupancy"


def test_people_home_with_nobody_is_zero():
    assert rooms.people_home({}) == (0, {"home": [], "away": [], "pets_home": []})


def test_settle_holds_extends_and_clears():
    s = rooms.settle(None, True, 100.0, hold_s=60.0, extended_s=300.0)
    assert (s["on"], s["state"], s["since"]) == (True, "occupied", 100.0)
    s = rooms.settle(s, True, 450.0, 60.0, 300.0)
    assert (s["state"], s["since"]) == ("extended", 100.0)
    s = rooms.settle(s, False, 470.0, 60.0, 300.0)             # inside the hold: still on, same stay
    assert (s["on"], s["state"], s["since"]) == (True, "extended", 100.0)
    s = rooms.settle(s, False, 520.0, 60.0, 300.0)             # hold over (last reading at 450)
    assert (s["on"], s["state"], s["since"]) == (False, "clear", 520.0)
    assert rooms.settle(None, False, 5.0)["state"] == "clear"   # no hold, never seen: clear


def test_floor_and_house_occupancy_sum_the_rooms():
    keys = rooms.room_keys(LAYOUT)
    answers = {("Ground Floor", "Kitchen"): (True, {"people": ["Ann"], "pets": [], "count": 1}),
               ("Second Floor", "Master Bedroom"): (False, {"people": [], "pets": ["Meg"], "count": 0})}
    floors, house = rooms.aggregate(keys, answers)
    assert floors["Ground Floor"][0] is True and floors["Ground Floor"][1]["rooms"] == ["Kitchen"]
    assert floors["Second Floor"][0] is False
    assert house[0] is True and house[1]["people"] == ["Ann"] and house[1]["rooms"] == ["Ground Floor: Kitchen"]
    assert rooms.aggregate(keys, {})[1][0] is False
    assert rooms.floor_ids(keys)["Second Floor"]["entity_id"] == "binary_sensor.second_floor_pitterpatter_floor_occupancy"


def test_the_force_switch_sits_beside_its_room_sensor():
    ids = rooms.ids_for(rooms.room_keys(LAYOUT))[("Ground Floor", "Kitchen")]
    sw = rooms.switch_ids(ids)
    assert sw["entity_id"] == "switch.kitchen_pitterpatter_force_occupied" and sw["unique_id"] == "pitterpatter_room_force_ground_floor_kitchen"
    assert sw["name"] == "Kitchen Force Occupied"


def test_publish_rooms_holds_forces_and_sums(hass):
    from pitterpatter import switch as sw_platform
    added = _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(LAYOUT)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, LAYOUT)
    platform.ensure_aggregate_sensors(hass, LAYOUT)
    assert all(s._attr_is_on is None for s in hass.data["pitterpatter_aggregate_sensors"].values())   # unknown until the first cycle
    hass.data["pitterpatter_room_switches"], hass.data["pitterpatter_switch_add"] = {}, lambda e, **k: None
    sw_platform.ensure_room_switches(hass, LAYOUT)
    kitchen = ("Ground Floor", "Kitchen")
    hass.data["pitterpatter_room_answers"] = {kitchen: (False, None)}
    pitterpatter._publish_rooms(hass)
    assert hass.data["pitterpatter_room_sensors"][kitchen]._attr_is_on is False
    hass.data["pitterpatter_room_switches"][kitchen]._attr_is_on = True        # "force occupied"
    pitterpatter._publish_rooms(hass)
    sensor = hass.data["pitterpatter_room_sensors"][kitchen]
    assert sensor._attr_is_on is True and sensor._attr_extra_state_attributes["forced"] is True
    house = hass.data["pitterpatter_aggregate_sensors"][("house", None)]
    assert house._attr_is_on is True
    # forced counts as people; a pet alone does not turn the people roll-ups on
    assert hass.data["pitterpatter_aggregate_sensors"][("house_people", None)]._attr_is_on is True
    hass.data["pitterpatter_room_switches"][kitchen]._attr_is_on = False
    hass.data["pitterpatter_room_answers"] = {kitchen: (True, {"room": "Kitchen", "floor": "Ground Floor", "count": 1, "humans": 0, "people": [],
                                                           "pets": ["Fry"], "things": []})}
    hass.data["pitterpatter_room_sensors"][kitchen].memory = hass.data["pitterpatter_room_people"][kitchen].memory = None
    pitterpatter._publish_rooms(hass)
    assert house._attr_is_on is True
    people = hass.data["pitterpatter_aggregate_sensors"][("house_people", None)]
    assert people._attr_is_on is False and people.entity_id == "binary_sensor.pitterpatter_house_people_occupancy"
    assert hass.data["pitterpatter_aggregate_sensors"][("floor_people", "Ground Floor")].entity_id == "binary_sensor.ground_floor_pitterpatter_floor_people_occupancy"
    assert people._attr_device_info["identifiers"] == house._attr_device_info["identifiers"]


def test_floor_ids_separate_floors_that_slug_the_same():
    keys = rooms.room_keys({"floor": [{"name": "Guest Floor", "zones": [{"entity_id": "A", "cords": [{"x": 0, "y": 0}] * 3}]},
                                      {"name": "Guest-Floor", "zones": [{"entity_id": "B", "cords": [{"x": 0, "y": 0}] * 3}]}]})
    ids = rooms.floor_ids(keys)
    assert len({v["unique_id"] for v in ids.values()}) == 2 and len({v["entity_id"] for v in ids.values()}) == 2


def test_room_options_are_read_safely():
    z = {"entity_id": "X", "room_hold_secs": 45, "room_extended_secs": 5, "inputs": "binary_sensor.m, media_player.tv, junk",
         "door": "binary_sensor.d"}
    o = rooms.room_options(z)
    none = {"keep": [], "witness": [], "mode_entity": None, "mode_label": None, "dark": None, "sleep_entity": None, "sleep_hold_secs": None, "extended_hold_secs": None}
    assert o == {"hold_secs": 45.0, "extended_secs": None, "inputs": ["binary_sensor.m", "media_player.tv"], "door": "binary_sensor.d", **none}
    assert rooms.room_options({"room_hold_secs": True, "inputs": 7, "door": ["x"]}) == {"hold_secs": None, "extended_secs": None, "inputs": [], "door": None, **none}
    o = rooms.room_options({"inputs": "binary_sensor.m", "keep": "media_player.tv, binary_sensor.m, sensor.w>20", "mode_entity": "input_select.scene",
                            "mode_label": " Movie ", "dark": "sensor.lux<20", "sleep_entity": "input_boolean.asleep", "room_sleep_hold_secs": 1800})
    assert o["keep"] == ["media_player.tv", "sensor.w>20"] and o["mode_entity"] == "input_select.scene" and o["mode_label"] == "Movie"
    assert o["dark"] == "sensor.lux<20" and o["sleep_entity"] == "input_boolean.asleep" and o["sleep_hold_secs"] == 1800.0


def test_mode_dark_and_the_hold_that_applies():
    assert rooms.mode_of("Movie") == "Movie" and rooms.mode_of("on", "Guests") == "Guests" and rooms.mode_of("playing") == "on"
    assert rooms.mode_of("Idle", option=True) == "Idle" and rooms.mode_of("Home", "x", True) == "Home" and rooms.mode_of("unknown", option=True) is None
    assert rooms.mode_of("off") is None and rooms.mode_of("unavailable") is None and rooms.mode_of(None) is None
    states = {"sensor.lux": "12", "sun.sun": "above_horizon"}
    assert rooms.is_dark("sensor.lux<20", states.get) is True and rooms.is_dark(None, states.get) is False
    assert rooms.is_dark("sensor.gone<20", states.get) is None and rooms.is_dark(None, {}.get) is None
    assert rooms.hold_for(False, False, 60, 1800, 300) == 60 and rooms.hold_for(True, True, 60, 1800, 300) == 1800
    assert rooms.hold_for(False, True, 60, 1800, 300) == 300 and rooms.hold_for(True, True, 60, -1, None) == 60


def test_publish_rooms_keep_sleep_mode_event_and_force_auto_off(hass, monkeypatch):
    layout = {"tuning": {"room_force_max_secs": 60}, "floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": "Den", "inputs": "binary_sensor.den_motion", "keep": "media_player.den_tv", "mode_entity": "input_select.den",
         "sleep_entity": "input_boolean.den_asleep", "room_sleep_hold_secs": 900, "cords": [{"x": 0, "y": 0}] * 3}]}]}
    from pitterpatter import switch as sw_platform
    _added(hass)
    monkeypatch.setattr(pitterpatter, "get_layout", lambda h: layout)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"], hass.data["pitterpatter_switch_add"] = {}, lambda e, **k: None
    sw_platform.ensure_room_switches(hass, layout)
    key = ("Ground Floor", "Den")
    states = {"binary_sensor.den_motion": "off", "media_player.den_tv": "playing", "input_select.den": "Movie", "input_boolean.den_asleep": "off"}
    hass.states = type("S", (), {"get": staticmethod(lambda e: type("St", (), {"state": states[e]})() if e in states else None)})()
    fired = hass.events
    hass.data["pitterpatter_room_answers"] = {key: (False, None)}
    clock = [1000.0]
    monkeypatch.setattr(pitterpatter.time, "time", lambda: clock[0])
    monkeypatch.setattr(pitterpatter, "_rooms_from", 1.0)      # long past the settle after a start, when no room event fires
    sensor = hass.data["pitterpatter_room_sensors"][key]
    pitterpatter._publish_rooms(hass)
    assert sensor._attr_is_on is False and not fired                 # the TV alone never starts a stay
    states["binary_sensor.den_motion"] = "on"
    pitterpatter._publish_rooms(hass)
    attrs = sensor._attr_extra_state_attributes
    assert sensor._attr_is_on is True and attrs["mode"] == "Movie" and attrs["asleep"] is False
    assert fired[-1][0] == "pitterpatter_room_occupancy_changed" and fired[-1][1]["state"] == "occupied" and fired[-1][1]["previous"] == "clear"
    states["binary_sensor.den_motion"] = "off"
    pitterpatter._publish_rooms(hass)
    attrs = sensor._attr_extra_state_attributes
    assert sensor._attr_is_on is True and "keep" in attrs["sources"] and attrs["hold_over"] is False   # the TV keeps it
    states["media_player.den_tv"], states["input_boolean.den_asleep"] = "off", "on"
    clock[0] += 600
    pitterpatter._publish_rooms(hass)
    assert sensor._attr_is_on is True and sensor._attr_extra_state_attributes["hold_over"] is True      # asleep: 900 s, not 0
    states["input_boolean.den_asleep"] = "off"
    pitterpatter._publish_rooms(hass)
    assert sensor._attr_is_on is False and [d["state"] for _n, d in fired] == ["occupied", "extended", "clear"]
    switch = hass.data["pitterpatter_room_switches"][key]
    switch._attr_is_on, switch.on_since, switch.async_write_ha_state = True, clock[0], lambda: None
    pitterpatter._publish_rooms(hass)
    assert sensor._attr_is_on is True
    clock[0] += 61
    pitterpatter._publish_rooms(hass)
    assert switch._attr_is_on is False and sensor._attr_is_on is False                                   # the force switch timed out


def _sleepy_bedroom(hass, monkeypatch):
    # The asleep entity stays on throughout (a bed sensor, or a helper that has not caught up).
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": "Bedroom", "sleep_entity": "binary_sensor.bedroom_asleep", "room_sleep_hold_secs": 7200, "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    monkeypatch.setattr(pitterpatter, "get_layout", lambda h: layout)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    hass.states = type("S", (), {"get": staticmethod(lambda e: type("St", (), {"state": "on"})())})()
    clock = [1000.0]
    monkeypatch.setattr(pitterpatter.time, "time", lambda: clock[0])
    key = ("Ground Floor", "Bedroom")
    sensors = (hass.data["pitterpatter_room_sensors"][key], hass.data["pitterpatter_room_people"][key])
    here = {"room": "Bedroom", "floor": "Ground Floor", "pets": []}

    def cycle(bedroom=(), kitchen=(), anonymous=0, after=60):
        clock[0] += after
        n = len(bedroom) + anonymous
        hass.data["pitterpatter_room_answers"] = {key: (n > 0, {**here, "count": n, "humans": n, "people": list(bedroom)}),
                                             ("Ground Floor", "Kitchen"): (bool(kitchen), {"people": list(kitchen)})}
        pitterpatter._publish_rooms(hass)
        return tuple(s._attr_is_on for s in sensors)
    return cycle, sensors


def test_the_sleep_hold_ends_when_its_people_are_seen_in_another_room(hass, monkeypatch):
    # The house's asleep helper is "night and the room is on", so a sleep hold that kept the
    # room on after everyone got up kept the helper on, and so itself, for hours.
    cycle, (anyone, _who) = _sleepy_bedroom(hass, monkeypatch)
    assert cycle(["David", "Michelle"]) == (True, True)
    assert cycle(after=600) == (True, True) and anyone._attr_extra_state_attributes["hold_over"] is True   # seen nowhere: held
    assert cycle(kitchen=["David"]) == (True, True)                      # one is up: the other may still be asleep
    assert cycle(kitchen=["David", "Michelle"]) == (False, False)        # both are up: the usual clear-after (none here)
    assert anyone._attr_extra_state_attributes["asleep"] is True        # the attribute still follows the entity
    assert cycle() == (False, False)                                     # seen nowhere again: an old reading brings nothing back


def test_the_sleep_hold_keeps_a_sleeper_whose_phone_went_quiet_first(hass, monkeypatch):
    cycle, _sensors = _sleepy_bedroom(hass, monkeypatch)
    assert cycle(["David", "Michelle"]) == (True, True)
    assert cycle(["Michelle"]) == (True, True)                           # David's phone goes flat
    assert cycle(kitchen=["Michelle"]) == (True, True)                   # Michelle gets up: David is still held for
    assert cycle(kitchen=["Michelle", "David"]) == (False, False)
    # A later stay nobody is named in is not let go because the last one's people are in the kitchen.
    assert cycle(anonymous=1, kitchen=["Michelle", "David"]) == (True, True)
    assert cycle(kitchen=["Michelle", "David"]) == (True, True)


def test_someone_who_walked_out_earlier_is_not_held_for(hass, monkeypatch):
    cycle, _sensors = _sleepy_bedroom(hass, monkeypatch)
    assert cycle(["David", "Guest"]) == (True, True)
    assert cycle(["David"], kitchen=["Guest"]) == (True, True)           # the guest walks out; David stays
    assert cycle(kitchen=["David"]) == (False, False)                    # the guest has gone home: David alone was held for


def test_a_longer_clear_after_never_brings_back_a_room_that_has_cleared():
    # A clear-after raised from 0 to 300 s (or the sleep one coming into force) must not
    # turn a room that cleared two minutes ago back on from its last reading.
    m = rooms.settle(None, True, 1000.0, hold_s=0)
    m = rooms.settle(m, False, 1060.0, hold_s=0)
    assert m["on"] is False
    assert rooms.settle(m, False, 1120.0, hold_s=300)["on"] is False
    held = rooms.settle(rooms.settle(None, True, 1000.0, hold_s=300), False, 1120.0, hold_s=300)
    assert held["on"] is True                                            # while it is still on, the hold keeps it


def test_inputs_on_and_door_closed():
    states = {"binary_sensor.m": "on", "media_player.tv": "paused", "binary_sensor.n": "unavailable"}
    assert rooms.inputs_on(list(states), states.get) == ["binary_sensor.m"]
    assert [rooms.door_closed(s) for s in ("off", "closed", "on", "open", "unavailable", None)] == [True, True, False, False, None, None]


def test_a_number_past_a_threshold_is_an_input():
    z = {"entity_id": "X", "inputs": "sensor.tv_power>20, sensor.lux<5 sensor.p>= sensor.pitterpatter_x_occupancy>1 binary_sensor.d>3", "door": "binary_sensor.d"}
    assert rooms.room_options(z)["inputs"] == ["sensor.tv_power>20", "sensor.lux<5"]
    states = {"sensor.tv_power": "85.5", "sensor.lux": "12", "sensor.dead": "unavailable", "sensor.nan": "nan"}
    specs = ["sensor.tv_power>20", "sensor.lux<5", "sensor.lux<=12", "sensor.dead>1", "sensor.nan>1", "sensor.gone<9", "sensor.tv_power>=85.5"]
    assert rooms.inputs_on(specs, states.get) == ["sensor.tv_power>20", "sensor.lux<=12", "sensor.tv_power>=85.5"]
    assert rooms.room_options({"inputs": "sensor.p >= -20, sensor.q  <  5"})["inputs"] == ["sensor.p>=-20", "sensor.q<5"]
    assert rooms.inputs_on(["sensor.p<" + "9" * 400], {"sensor.p": "3"}.get) == [], "an infinite limit is no test"


def _st(state, hours_ago, now=1_000_000.0):
    from datetime import datetime, timezone
    return types.SimpleNamespace(state=state, last_changed=datetime.fromtimestamp(now - hours_ago * 3600, timezone.utc))


def test_sensor_problems_name_missing_gone_and_stuck_sensors_once():
    now = 1_000_000.0
    keys = [{"floor": "G", "room": "Office", "inputs": ["binary_sensor.mm", "sensor.power>20", "binary_sensor.ok", "media_player.tv", "binary_sensor.typo", "sensor.p>1", "sensor.p<9"], "door": "binary_sensor.door"},
            {"floor": "G", "room": "Den", "inputs": ["binary_sensor.mm"], "door": None}]
    states = {"binary_sensor.mm": _st("on", 30), "sensor.power": _st("90", 100), "binary_sensor.ok": _st("on", 2),
              "media_player.tv": _st("playing", 90), "binary_sensor.door": _st("unavailable", 7)}
    bad = {"binary_sensor.typo": now - 7 * 3600, "sensor.p": now - 7 * 3600}
    found = rooms.sensor_problems(keys, states.get, now, 24 * 3600, 6 * 3600, bad)
    assert found == {"binary_sensor.mm": {"kind": "stuck", "age": 30 * 3600.0, "rooms": ["Office (G)", "Den (G)"]},
                     "binary_sensor.typo": {"kind": "missing", "age": 7 * 3600.0, "rooms": ["Office (G)"]},
                     "sensor.p": {"kind": "missing", "age": 7 * 3600.0, "rooms": ["Office (G)"]},
                     "binary_sensor.door": {"kind": "gone", "age": 7 * 3600.0, "rooms": ["Office (G)"]}}
    states["binary_sensor.door"] = _st("off", 100)   # a door shut for days is normal
    assert "binary_sensor.door" not in rooms.sensor_problems(keys, states.get, now, 24 * 3600, 6 * 3600, bad)
    states["binary_sensor.door"] = _st("unavailable", 1)   # a blip is not a repair
    assert "binary_sensor.door" not in rooms.sensor_problems(keys, states.get, now, 24 * 3600, 6 * 3600, bad)


def test_missing_needs_time_and_unavailable_then_unknown_keeps_counting():
    now, keys = 1_000_000.0, [{"floor": "G", "room": "R", "inputs": ["binary_sensor.late"], "door": None}]
    states, bad = {}, {}
    assert rooms.sensor_problems(keys, states.get, now, 99, 6 * 3600, bad) == {}, "first seen missing: the clock starts"
    assert "binary_sensor.late" in rooms.sensor_problems(keys, states.get, now + 7 * 3600, 99, 6 * 3600, bad)
    states["binary_sensor.late"] = _st("on", 0, now + 7 * 3600)   # it came up: clock forgotten
    assert rooms.sensor_problems(keys, states.get, now + 7 * 3600, 99 * 3600, 6 * 3600, bad) == {} and not bad
    states["binary_sensor.late"] = _st("unavailable", 7, now)
    rooms.sensor_problems(keys, states.get, now - 7 * 3600, 99, 6 * 3600, bad)   # unavailable since 7 h ago
    states["binary_sensor.late"] = _st("unknown", 0, now)                         # flips to unknown just now
    assert rooms.sensor_problems(keys, states.get, now, 99, 6 * 3600, bad)["binary_sensor.late"]["kind"] == "gone"


def test_a_media_player_that_is_unavailable_is_not_gone_but_a_missing_one_is():
    now, keys = 1_000_000.0, [{"floor": "G", "room": "R", "inputs": ["media_player.tv", "media_player.typo"], "door": None}]
    states, bad = {"media_player.tv": _st("unavailable", 48, now), "media_player.old": _st("unknown", 48, now)}, {"media_player.typo": now - 7 * 3600}
    assert rooms.sensor_problems(keys, states.get, now, 99, 6 * 3600, bad) == {"media_player.typo": {"kind": "missing", "age": 7 * 3600.0, "rooms": ["R (G)"]}}
    keys = [{"floor": "G", "room": "R", "inputs": ["media_player.tv"], "door": None}]
    bad = {"media_player.tv": now - 7 * 3600}                      # it was missing for 7 h, then came back as unknown
    assert rooms.sensor_problems(keys, states.get, now, 99, 6 * 3600, bad) == {} and not bad, "no stale clock is kept"
    states.clear()                                                 # and goes missing again: a fresh grace period
    assert rooms.sensor_problems(keys, states.get, now, 99, 6 * 3600, bad) == {} and bad == {"media_player.tv": now}


def test_a_closed_door_holds_someone_who_stays_but_not_someone_who_left():
    # shut in: still reading in the room 90 s after the door closed, then gone quiet
    s = rooms.settle(None, True, 0.0, door=False)
    s = rooms.settle(s, True, 10.0, door=True)
    assert not s["door_hold"]
    s = rooms.settle(s, True, 100.0, door=True)
    assert s["door_hold"]
    s = rooms.settle(s, False, 5000.0, door=True)               # asleep, BLE quiet
    assert s["on"] is True and s["state"] != "clear"
    s = rooms.settle(s, False, 5010.0, door=False)              # the door opens: back to the hold rules
    assert s["on"] is False
    # shut the door on the way out: stops reading before the wait is up
    s = rooms.settle(None, True, 0.0, door=False)
    s = rooms.settle(s, True, 10.0, door=True)
    s = rooms.settle(s, False, 40.0, door=True)
    s = rooms.settle(s, True, 200.0, door=True)                  # a stray reading later does not shut them in
    assert not s["door_hold"] and s["on"]
    s = rooms.settle(s, False, 210.0, door=True)
    assert s["on"] is False
    # a door that never opens lets go after door_max_s
    s = rooms.settle(None, True, 0.0, door=True, door_max_s=1000.0)
    s = rooms.settle(s, True, 100.0, door=True, door_max_s=1000.0)
    s = rooms.settle(s, False, 500.0, door=True, door_max_s=1000.0)
    assert s["on"]
    s = rooms.settle(s, False, 1200.0, door=True, door_max_s=1000.0)
    assert not s["on"]
    # an unknown door does nothing
    assert rooms.settle(rooms.settle(None, True, 0.0, door=None), False, 500.0, door=None)["on"] is False


def test_publish_rooms_uses_a_rooms_own_timing_inputs_and_door(hass):
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": "Kitchen", "room_hold_secs": 600, "inputs": "binary_sensor.kitchen_motion", "door": "binary_sensor.kitchen_door",
         "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    key = ("Ground Floor", "Kitchen")
    states = {"binary_sensor.kitchen_motion": "on", "binary_sensor.kitchen_door": "off"}
    hass.states = type("S", (), {"get": staticmethod(lambda e: type("St", (), {"state": states[e]})() if e in states else None)})()
    hass.data["pitterpatter_room_answers"] = {key: (False, None)}
    pitterpatter._publish_rooms(hass)
    sensor = hass.data["pitterpatter_room_sensors"][key]
    assert sensor._attr_is_on is True                               # nothing BLE here: the motion sensor is the evidence
    assert sensor._attr_extra_state_attributes["inputs"] == ["binary_sensor.kitchen_motion"]
    states["binary_sensor.kitchen_motion"] = "off"
    pitterpatter._publish_rooms(hass)
    attrs = sensor._attr_extra_state_attributes
    assert sensor._attr_is_on is True and attrs["hold_over"] is True   # its own 600 s hold, the global is 0


def test_people_sensor_ignores_a_pets_tag_but_not_a_person_or_a_sensor(hass):
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": "Kitchen", "inputs": "binary_sensor.kitchen_motion", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    key = ("Ground Floor", "Kitchen")
    states = {"binary_sensor.kitchen_motion": "off"}
    hass.states = type("S", (), {"get": staticmethod(lambda e: type("St", (), {"state": states[e]})() if e in states else None)})()
    anyone, people = hass.data["pitterpatter_room_sensors"][key], hass.data["pitterpatter_room_people"][key]
    assert (anyone.icon, people.icon) == ("mdi:map-marker-radius-outline", "mdi:account-outline")
    assert people.entity_id == "binary_sensor.kitchen_pitterpatter_people_occupancy"
    assert people._attr_unique_id == "pitterpatter_room_people_" + anyone._attr_unique_id[len("pitterpatter_room_occupancy_"):]

    def answer(humans, count):
        hass.data["pitterpatter_room_answers"] = {key: (count > 0, {"room": "Kitchen", "floor": "Ground Floor", "count": count, "humans": humans,
                                                              "people": [], "pets": ["Fry"], "things": []})}
        pitterpatter._publish_rooms(hass)
    answer(0, 1)                                                    # only the cat's tag
    assert anyone._attr_is_on is True and people._attr_is_on is False
    answer(1, 2)
    assert people._attr_is_on is True
    answer(0, 1)
    people.memory = None
    states["binary_sensor.kitchen_motion"] = "on"                   # a motion sensor cannot tell: it counts as people
    answer(0, 1)
    assert people._attr_is_on is True
    states["binary_sensor.kitchen_motion"] = "off"                  # evidence gone, no hold set: it clears, the cat does not keep it on
    answer(0, 1)
    assert people._attr_is_on is False and anyone._attr_is_on is True
    answer(0, 2)                                                    # a named person with no tag row yet still counts
    hass.data["pitterpatter_room_answers"][key][1]["people"] = ["David"]
    pitterpatter._publish_rooms(hass)
    assert people._attr_is_on is True


def test_a_room_that_was_on_stays_on_over_a_restart_until_the_grace_runs_out(hass):
    import asyncio
    import types
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [{"entity_id": "Kitchen", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    key = ("Ground Floor", "Kitchen")
    for s in (hass.data["pitterpatter_room_sensors"][key], hass.data["pitterpatter_room_people"][key]):
        s.hass = hass
        s.async_write_ha_state = lambda: None
        s._test_last_state = types.SimpleNamespace(state="on", attributes={})
        asyncio.run(s.async_added_to_hass())
    anyone, people = hass.data["pitterpatter_room_sensors"][key], hass.data["pitterpatter_room_people"][key]
    assert anyone._attr_is_on and people._attr_is_on        # carried over, nothing placed yet
    assert anyone._attr_extra_state_attributes["sources"] == ["restored"]
    hass.states = type("S", (), {"get": staticmethod(lambda e: None)})()
    hass.data["pitterpatter_room_answers"] = {}
    pitterpatter._publish_rooms(hass)
    assert anyone._attr_is_on is True and people._attr_is_on is True
    anyone.restore_until = people.restore_until = 1.0       # grace over
    pitterpatter._publish_rooms(hass)
    assert anyone._attr_is_on is False and people._attr_is_on is False
    # a reload after the deadline gets no new grace; the sensors' own memory was never fed by it
    hass.data["pitterpatter_restore_deadline"] = 1.0
    anyone._attr_is_on = False
    anyone._test_last_state = types.SimpleNamespace(state="on", attributes={})
    asyncio.run(anyone.async_added_to_hass())
    assert anyone._attr_is_on is False and not getattr(anyone, "restore_until", 0)


def test_a_door_hold_survives_a_restart_and_lets_go_when_the_door_opens(hass):
    import asyncio
    import types
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [{"entity_id": "Bedroom", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    key = ("Ground Floor", "Bedroom")
    anyone = hass.data["pitterpatter_room_sensors"][key]
    anyone.hass = hass
    anyone.async_write_ha_state = lambda: None
    anyone._test_last_state = types.SimpleNamespace(state="on", attributes={"door_hold": True})
    asyncio.run(anyone.async_added_to_hass())
    hass.states = type("S", (), {"get": staticmethod(lambda e: None)})()
    hass.data["pitterpatter_room_answers"] = {}
    pitterpatter._publish_rooms(hass)
    assert anyone.memory["door_hold"] is True and anyone.memory["on"] is True
    anyone.restore_until = 1.0                              # grace over: the door hold still keeps the room on
    pitterpatter._publish_rooms(hass)
    assert anyone._attr_is_on is True and anyone._attr_extra_state_attributes["sources"] == ["door"]


def _restart_bedroom(hass, attrs, door_state=None, answers=None):
    import asyncio
    import types
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [{"entity_id": "Bedroom", "cords": [{"x": 0, "y": 0}] * 3}]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_room_keys"][0]["door"] = "binary_sensor.door" if door_state else None
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    key = ("Ground Floor", "Bedroom")
    anyone = hass.data["pitterpatter_room_sensors"][key]
    anyone.hass = hass
    anyone.async_write_ha_state = lambda: None
    anyone._test_last_state = types.SimpleNamespace(state="on", attributes=attrs)
    asyncio.run(anyone.async_added_to_hass())
    st = types.SimpleNamespace(state=door_state)
    hass.states = type("S", (), {"get": staticmethod(lambda e: st if door_state else None)})()
    hass.data["pitterpatter_room_answers"] = answers or {}
    anyone.restore_until = 1.0
    return anyone, key


def test_a_restart_does_not_renew_the_door_hold_timeout(hass):
    import time
    anyone, _ = _restart_bedroom(hass, {"door_hold": True, "door_at": time.time() - 10 ** 6})
    pitterpatter._publish_rooms(hass)
    assert anyone.memory["door_hold"] is False and anyone._attr_is_on is False


def test_an_open_door_after_a_restart_ends_the_door_hold(hass):
    anyone, _ = _restart_bedroom(hass, {"door_hold": True}, door_state="on")
    pitterpatter._publish_rooms(hass)
    assert anyone.memory["door_hold"] is False and anyone._attr_is_on is False


def test_a_restored_door_hold_lets_go_when_its_people_are_elsewhere(hass):
    anyone, key = _restart_bedroom(hass, {"door_hold": True, "door_people": ["David"]}, door_state="off",
                                   answers={("Ground Floor", "Kitchen"): (True, {"people": ["David"]})})
    pitterpatter._publish_rooms(hass)
    assert anyone.memory["door_hold"] is False and anyone._attr_is_on is False


def test_sources_say_why_a_room_is_on():
    assert rooms.sources(True, False, [], False, False, False, False) == ["bluetooth"]
    assert rooms.sources(False, False, ["media_player.tv", "binary_sensor.m"], False, False, False, False) == ["media_player", "sensor"]
    assert rooms.sources(False, True, [], True, True, True, True) == ["radar", "forced", "door", "restored", "hold"]
    assert rooms.sources(False, False, [], False, False, False, False) == []


def test_inputs_never_include_our_own_sensors_or_the_door():
    o = rooms.room_options({"inputs": "binary_sensor.kitchen_pitterpatter_occupancy, binary_sensor.door, binary_sensor.m", "door": "binary_sensor.door"})
    assert o["inputs"] == ["binary_sensor.m"]


def test_an_unavailable_door_keeps_a_hold_and_a_departure_releases_it():
    s = rooms.settle(None, True, 0.0, door=True)
    s = rooms.settle(s, True, 100.0, door=True)
    assert s["door_hold"]
    s = rooms.settle(s, False, 200.0, door=None)                 # contact sensor flaps unavailable
    assert s["door_hold"] and s["on"]
    assert rooms.release_if_elsewhere(s, ["Eilee"], {"Eilee", "Jack"}) and not s["door_hold"]
    assert not rooms.settle(s, False, 300.0, door=True)["on"]    # and it does not take hold again
    s = rooms.settle(None, True, 0.0, door=True)
    s = rooms.settle(s, True, 100.0, door=True)
    assert not rooms.release_if_elsewhere(s, ["Eilee", "Jack"], {"Eilee"})   # one of them is still unaccounted for


def test_review_two_fixes_in_rooms():
    # a hold whose contact sensor went unavailable still ends at door_max_s
    s = rooms.settle(None, True, 0.0, door=True)
    s = rooms.settle(s, True, 100.0, door=True)
    assert rooms.settle(s, False, 200.0, door=None)["door_hold"]
    assert not rooms.settle(s, False, 100.0 + 29000.0, door=None)["door_hold"]
    # no PitterPatter occupancy sensor (room, floor or house) and no malformed id is an input
    o = rooms.room_options({"inputs": "binary_sensor.pitterpatter_house_occupancy, binary_sensor.a_pitterpatter_floor_occupancy, binary_sensor._motion, binary_sensor.ok"})
    assert o["inputs"] == ["binary_sensor.ok"]


def test_room_inputs_drop_suffixed_pitterpatter_occupancy_entities():
    zone = {"inputs": ["binary_sensor.den_pitterpatter_people_occupancy_2", "binary_sensor.motion"]}
    assert rooms.room_options(zone)["inputs"] == ["binary_sensor.motion"]


def test_household_floor_names_a_floor_only_when_everyone_home_is_on_it():
    assert rooms.household_floor(["Alex", "Robin"], {"Alex": "Up", "Robin": "Up"}) == ("Up", {"floors": {"Up": ["Alex", "Robin"]}, "unplaced": []})
    assert rooms.household_floor(["Alex", "Robin"], {"Alex": "Up", "Robin": "Down"})[0] == "mixed"
    # Robin is home but on no floor (lost, outside, Wi-Fi only): not "everyone is Up".
    assert rooms.household_floor(["Alex", "Robin"], {"Alex": "Up"}) == ("unknown", {"floors": {"Up": ["Alex"]}, "unplaced": ["Robin"]})
    # Someone placed but not home (a pet, a stale row) has no say.
    assert rooms.household_floor(["Alex"], {"Alex": "Up", "Meg": "Down"})[0] == "Up"
    assert rooms.household_floor([], {}) == ("away", {"floors": {}, "unplaced": []})


def test_sensor_clocks_outlive_a_restart():
    """last_changed starts again with Home Assistant; the saved clocks do not."""
    from datetime import datetime, timezone
    from pitterpatter import runtime
    now = 1_000_000.0
    keys = [{"floor": "G", "room": "R", "inputs": ["binary_sensor.mm", "binary_sensor.dead"], "door": None}]
    bad, on = {}, {}
    states = {"binary_sensor.mm": _st("on", 30), "binary_sensor.dead": _st("unavailable", 0)}
    rooms.sensor_problems(keys, states.get, now - 7 * 3600, 24 * 3600, 6 * 3600, bad, on)
    saved = json.loads(json.dumps(runtime.snapshot(now - 60, sensors={"bad": bad, "on": {e: v[0] for e, v in on.items()}})))
    back = runtime.restore(saved, now)["sensors"]
    assert back == {"bad": {"binary_sensor.dead": now - 7 * 3600}, "on": {"binary_sensor.mm": now - 30 * 3600}}
    back["on"] = {e: [t, None] for e, t in back["on"].items()}   # as the integration hands them back
    # Restarted a minute ago: unavailable while it starts, then on again with a new last_changed.
    assert rooms.sensor_problems(keys, {"binary_sensor.dead": _st("unavailable", 0)}.get, now, 24 * 3600, 6 * 3600, back["bad"], back["on"]).keys() == {"binary_sensor.dead"}
    found = rooms.sensor_problems(keys, {"binary_sensor.mm": _st("on", 0), "binary_sensor.dead": _st("unknown", 0)}.get, now, 24 * 3600, 6 * 3600, back["bad"], back["on"])
    assert found["binary_sensor.mm"] == {"kind": "stuck", "age": 30 * 3600.0, "rooms": ["R (G)"]} and found["binary_sensor.dead"]["kind"] == "gone"
    # Off and on again between two calls is a new spell, not the old one.
    later = {"binary_sensor.mm": types.SimpleNamespace(state="on", last_changed=datetime.fromtimestamp(now + 50, timezone.utc))}
    assert "binary_sensor.mm" not in rooms.sensor_problems(keys, later.get, now + 60, 24 * 3600, 6 * 3600, back["bad"], back["on"])
    # Off ends the clock; so does a restart too long to vouch for the gap.
    rooms.sensor_problems(keys, {"binary_sensor.mm": _st("off", 0)}.get, now, 24 * 3600, 6 * 3600, back["bad"], back["on"])
    assert back["on"] == {}
    assert runtime.restore(saved, now + 2 * 3600)["sensors"] == {"bad": {}, "on": {}}


def test_a_room_keeps_its_since_over_a_restart(hass):
    import asyncio
    import time
    import types
    from datetime import datetime, timezone
    layout = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
        {"entity_id": n, "cords": [{"x": 0, "y": 0}] * 3} for n in ("Kitchen", "Office", "Hall")]}]}
    _added(hass)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(layout)
    hass.data["pitterpatter_aggregate_sensors"] = {}
    platform.ensure_room_sensors(hass, layout)
    hass.data["pitterpatter_room_switches"] = {}
    then = time.time() - 3600
    iso = datetime.fromtimestamp(then, timezone.utc).isoformat(timespec="seconds")
    was = {"Kitchen": "on", "Office": "on", "Hall": "off"}
    sensors = {n: hass.data["pitterpatter_room_sensors"][("Ground Floor", n)] for n in was}
    for n, s in sensors.items():
        s.hass = hass
        s.async_write_ha_state = lambda: None
        s._test_last_state = types.SimpleNamespace(state=was[n], attributes={"since": iso})
        asyncio.run(s.async_added_to_hass())
    hass.states = type("S", (), {"get": staticmethod(lambda e: None)})()

    def shown(n):
        a = sensors[n]._attr_extra_state_attributes
        return sensors[n]._attr_is_on, a["state"], datetime.fromisoformat(a["since"]).timestamp()
    hass.data["pitterpatter_room_answers"] = {}
    pitterpatter._publish_rooms(hass)                      # nothing placed yet: the restored states show, with their since
    assert shown("Kitchen") == (True, "extended", int(then)) and shown("Hall") == (False, "clear", int(then))
    hass.data["pitterpatter_room_answers"] = {("Ground Floor", "Kitchen"): (True, None)}
    pitterpatter._publish_rooms(hass)                      # the kitchen is confirmed: still the long stay it was
    pitterpatter._publish_rooms(hass)
    assert shown("Kitchen") == (True, "extended", int(then))
    sensors["Office"].restore_until = 1.0             # the office never was: it cleared now, not an hour ago
    pitterpatter._publish_rooms(hass)
    assert shown("Office")[:2] == (False, "clear") and shown("Office")[2] > then + 3000
    assert shown("Hall") == (False, "clear", int(then))


def test_a_dog_whose_collar_says_home_is_a_pet_at_home():
    assert rooms.people_home({"Meg": "gps"}, pets={"Meg"})[1]["pets_home"] == ["Meg"]


def test_settled_confidence_grows_with_the_stay_but_never_reaches_one():
    s = rooms.settled_confidence
    assert s(0.7, 0) == 0.7 and s(0.7, None) == 0.7 and s(None, 600) is None
    assert s(0.7, 3600, presence="quiet") == 0.7          # a last known place is not fresh evidence
    short, long_, forever = s(0.7, 60), s(0.7, 2400), s(0.7, 10 ** 9)
    assert 0.7 < short < long_ < forever
    assert abs(forever - (0.7 + 0.3 * rooms.DWELL_MAX_GAIN)) < 1e-9   # the ceiling: half the gap closed
    assert s(1.0, 2400) == 1.0


def test_settled_conf_of_follows_the_stay_the_popup_shows():
    of = rooms.settled_conf_of
    room = {"conf": 0.7, "since": 0.0, "spot_since": 1800.0, "spot": None, "presence": "here"}
    assert of(room, 600.0) == round(rooms.settled_confidence(0.7, 600.0), 3)
    assert of({**room, "spot": "Desk"}, 600.0) == of(room, 600.0)      # on a spot, still the room's stay
    assert of({**room, "presence": "quiet"}, 600.0) == 0.7
    assert of({**room, "kind": "outside"}, 600.0) is None and of({"presence": "away"}, 600.0) is None
    assert of({**room, "since": None}, 600.0) is None


def test_settled_conf_of_ignores_bad_times_and_clamps_to_arrival():
    of = rooms.settled_conf_of
    room = {"conf": 0.7, "presence": "here", "kind": "room", "since": 0}
    assert of({**room, "since": True}, 600.0) is None
    assert of({**room, "since": "x"}, 600.0) is None
    # A room stay from 0 is a stay, not a missing one.
    assert of({**room, "spot": "Desk", "spot_since": 500.0}, 600.0) == round(rooms.settled_confidence(0.7, 600.0), 3)
    # The tracker was in the room long before the person arrived: only the visit counts.
    assert of({**room, "since": 0.5}, 600.0, floor=590.0) == round(rooms.settled_confidence(0.7, 10.0), 3)


SPOTS = {"floor": [{"name": "Ground Floor", "floor_id": "ground", "zones": [
    {"entity_id": "Kitchen", "zone_id": "z1", "area_id": "kitchen", "cords": [{"x": 0, "y": 0}] * 3},
    {"entity_id": "Void", "zone_id": "z2", "no_go": True, "cords": [{"x": 0, "y": 0}] * 3}],
    "subzones": [{"entity_id": "Peninsula", "parent": "z1"}, {"entity_id": "Pantry", "parent": "Kitchen"},
                 {"entity_id": "Nowhere", "parent": "z2"}, {"entity_id": "Lost", "parent": "gone"}]}]}


def test_spot_keys_find_each_spots_room_and_name_two_sensors():
    keys = rooms.spot_keys(SPOTS)
    assert [(k["floor"], k["room"], k["parent"], k["area_id"]) for k in keys] == [
        ("Ground Floor", "Peninsula", "Kitchen", "kitchen"), ("Ground Floor", "Pantry", "Kitchen", "kitchen")]
    ids = rooms.spot_ids(keys)[("Ground Floor", "Peninsula")]
    assert ids["all"] == {"unique_id": "pitterpatter_spot_occupancy_ground_floor_peninsula", "entity_id": "binary_sensor.peninsula_pitterpatter_spot_occupancy",
                          "name": "Peninsula PitterPatter Spot Occupancy"}
    assert ids["people"]["entity_id"] == "binary_sensor.peninsula_pitterpatter_spot_people_occupancy"
    assert ids["people"]["unique_id"] == "pitterpatter_spot_people_ground_floor_peninsula"


def test_a_spot_switched_off_has_no_sensors_and_gets_the_same_ids_back():
    off = copy.deepcopy(SPOTS)
    off["floor"][0]["subzones"][0]["off"] = True
    assert [k["room"] for k in rooms.spot_keys(off)] == ["Pantry"]
    del off["floor"][0]["subzones"][0]["off"]
    assert rooms.spot_ids(rooms.spot_keys(off)) == rooms.spot_ids(rooms.spot_keys(SPOTS))


def test_spot_sensors_sit_on_their_rooms_device_and_go_with_the_spot(hass):
    added = _added(hass)
    hass.data["pitterpatter_spot_sensors"] = {}
    platform.ensure_spot_sensors(hass, SPOTS)
    assert [s.entity_id for s in added] == [
        "binary_sensor.peninsula_pitterpatter_spot_occupancy", "binary_sensor.peninsula_pitterpatter_spot_people_occupancy",
        "binary_sensor.pantry_pitterpatter_spot_occupancy", "binary_sensor.pantry_pitterpatter_spot_people_occupancy"]
    pen = hass.data["pitterpatter_spot_sensors"][(("Ground Floor", "Peninsula"), "people")]
    assert pen._attr_device_info["identifiers"] == {("pitterpatter", "room_ground_floor_kitchen")} and pen.icon == "mdi:account-outline"
    assert pen._attr_is_on is None                           # unknown, not off, until the first cycle
    platform.ensure_spot_sensors(hass, SPOTS)
    assert len(added) == 4                                   # nothing created twice
    from homeassistant.helpers import entity_registry as er
    ent_reg = er.async_get(hass)
    ent_reg.add("binary_sensor.pantry_pitterpatter_spot_occupancy", unique_id="pitterpatter_spot_occupancy_ground_floor_pantry")
    ent_reg.add("binary_sensor.kitchen_pitterpatter_occupancy", unique_id="pitterpatter_room_occupancy_ground_floor_kitchen")
    fewer = json.loads(json.dumps(SPOTS))
    fewer["floor"][0]["subzones"] = fewer["floor"][0]["subzones"][:1]
    platform.ensure_spot_sensors(hass, fewer)
    assert (("Ground Floor", "Pantry"), "all") not in hass.data["pitterpatter_spot_sensors"]
    assert ent_reg.async_get("binary_sensor.pantry_pitterpatter_spot_occupancy") is None
    assert ent_reg.async_get("binary_sensor.kitchen_pitterpatter_occupancy") is not None   # the room's own sensor stays


def test_spot_sensors_tell_a_person_at_the_peninsula_from_the_cat(hass):
    _added(hass)
    hass.data["pitterpatter_spot_sensors"] = {}
    platform.ensure_spot_sensors(hass, SPOTS)
    keys = rooms.spot_keys(SPOTS)
    rows = [{"ent": "meg", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Peninsula"},
            {"ent": "alex_phone", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Pantry"}]
    at = [{**r, "zone": r["sub_zone"]} for r in rows]
    sensors = hass.data["pitterpatter_spot_sensors"]
    pen, pen_people = sensors[(("Ground Floor", "Peninsula"), "all")], sensors[(("Ground Floor", "Peninsula"), "people")]
    pitterpatter._publish_spots(hass, rooms.occupancy(keys, at, PRESENCE.get, CLASSES, NAMES), keys, 0.0, 1000.0)
    assert pen._attr_is_on is True and pen_people._attr_is_on is False        # only the cat
    assert pen._attr_extra_state_attributes["pets"] == ["Meg"] and pen._attr_extra_state_attributes["room"] == "Kitchen"
    assert sensors[(("Ground Floor", "Pantry"), "people")]._attr_is_on is True   # a phone nobody owns counts by its class
    # Alex's sensor puts Alex at the Peninsula.
    pitterpatter._publish_spots(hass, rooms.occupancy(keys, at, PRESENCE.get, CLASSES, NAMES, {"Alex": ("Ground Floor", "Peninsula")}), keys, 0.0, 1060.0)
    assert pen_people._attr_is_on is True and pen_people._attr_extra_state_attributes["people"] == ["Alex"]
    assert pen_people._attr_extra_state_attributes["pets"] == ["Meg"] and pen_people._attr_extra_state_attributes["since"] == "1970-01-01T00:17:40+00:00"
    assert pen._attr_extra_state_attributes["since"] == "1970-01-01T00:16:40+00:00"   # the cat was there first


def test_class_sensors_count_a_phone_whoever_it_speaks_for(hass):
    added = _added(hass)
    hass.data["pitterpatter_class_sensors"] = {}
    platform.ensure_class_sensors(hass, SPOTS)
    assert [s.entity_id for s in added][:3] == [
        "binary_sensor.kitchen_pitterpatter_phone_occupancy", "binary_sensor.peninsula_pitterpatter_spot_phone_occupancy",
        "binary_sensor.pantry_pitterpatter_spot_phone_occupancy"]
    assert len(added) == 9 and all(s._attr_entity_registry_enabled_default is False for s in added)   # enabled one by one
    sensors = hass.data["pitterpatter_class_sensors"]
    pen = sensors[("spot", ("Ground Floor", "Peninsula"), "phone")]
    assert pen._attr_unique_id == "pitterpatter_class_occupancy_spot_phone_ground_floor_peninsula"
    assert pen._attr_name == "Peninsula PitterPatter Spot Phone Occupancy" and pen.icon == "mdi:cellphone-off"
    assert pen._attr_device_info["identifiers"] == {("pitterpatter", "room_ground_floor_kitchen")}
    platform.ensure_class_sensors(hass, SPOTS)
    assert len(added) == 9                                   # nothing created twice
    # Alex's phone on the Peninsula while the watch speaks for Alex: the spot's own sensors say no one, this one says a phone.
    rows = [{"ent": "alex_phone", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Peninsula"},
            {"ent": "meg", "zone": "Kitchen", "floor": "Ground Floor", "sub_zone": "Pantry"}]
    pitterpatter._publish_classes(hass, rooms.room_keys(SPOTS), rooms.spot_keys(SPOTS), rows, PRESENCE.get, CLASSES, NAMES, 60.0, 1000.0)
    kitchen = sensors[("room", ("Ground Floor", "Kitchen"), "phone")]
    assert pen._attr_is_on is True and kitchen._attr_is_on is True
    assert pen._attr_extra_state_attributes["things"] == ["Alex Phone"] and pen._attr_extra_state_attributes["room"] == "Kitchen"
    assert kitchen._attr_extra_state_attributes["room"] == "Kitchen" and "spot" not in kitchen._attr_extra_state_attributes
    assert sensors[("spot", ("Ground Floor", "Pantry"), "phone")]._attr_is_on is False       # the cat is no phone
    assert sensors[("spot", ("Ground Floor", "Peninsula"), "watch")]._attr_is_on is False
    # Picked up: held for the hold, then off.
    pitterpatter._publish_classes(hass, rooms.room_keys(SPOTS), rooms.spot_keys(SPOTS), rows[1:], PRESENCE.get, CLASSES, NAMES, 60.0, 1030.0)
    assert pen._attr_is_on is True
    pitterpatter._publish_classes(hass, rooms.room_keys(SPOTS), rooms.spot_keys(SPOTS), rows[1:], PRESENCE.get, CLASSES, NAMES, 60.0, 1100.0)
    assert pen._attr_is_on is False
    # A dropped spot takes its class sensors with it; the room's stay.
    from homeassistant.helpers import entity_registry as er
    ent_reg = er.async_get(hass)
    ent_reg.add("binary_sensor.pantry_pitterpatter_spot_phone_occupancy", unique_id="pitterpatter_class_occupancy_spot_phone_ground_floor_pantry")
    ent_reg.add("binary_sensor.kitchen_pitterpatter_phone_occupancy", unique_id="pitterpatter_class_occupancy_room_phone_ground_floor_kitchen")
    fewer = json.loads(json.dumps(SPOTS))
    fewer["floor"][0]["subzones"] = fewer["floor"][0]["subzones"][:1]
    platform.ensure_class_sensors(hass, fewer)
    assert ("spot", ("Ground Floor", "Pantry"), "phone") not in sensors
    assert ent_reg.async_get("binary_sensor.pantry_pitterpatter_spot_phone_occupancy") is None
    assert ent_reg.async_get("binary_sensor.kitchen_pitterpatter_phone_occupancy") is not None


# What Home Assistant 2026.12's slugify makes of these (the stub in conftest gives a name back as it is).
HA_SLUGS = {"Küche": "kuche", "Köche": "koche", "Кухня": "kukhnia", "Спальня": "spalnia", "Первый этаж": "pervyi_etazh",
            "Второй этаж": "vtoroi_etazh", "Третий этаж": "tretii_etazh", "寝室": "qin_shi", "Salle à manger": "salle_a_manger", "🙂": "unknown"}


@pytest.fixture
def ha_slugs(monkeypatch):
    monkeypatch.setattr(rooms, "slugify", HA_SLUGS.__getitem__)    # a KeyError: asked about a name that must not depend on it


def _plan(_spot=None, **floors):
    return {"floor": [{"name": name, "zones": [{"entity_id": r, "cords": [{"x": 0, "y": 0}] * 3} for r in names],
                       **({"subzones": [{"entity_id": _spot, "parent": names[0]}]} if _spot else {})} for name, names in floors.items()]}


def _shown(layout):
    return [i["entity_id"][len("binary_sensor."):-len("_pitterpatter_occupancy")] for i in rooms.ids_for(rooms.room_keys(layout)).values()]


def _code(name):
    return hashlib.sha1(name.encode()).hexdigest()[:6]


def test_a_plain_english_name_keeps_the_ids_it_always_had(ha_slugs):
    ids = rooms.ids_for(rooms.room_keys(_plan(Ground=["Guest's Room", "1,000 Books", "R&D"])))
    assert [(i["entity_id"], i["unique_id"]) for i in ids.values()] == [
        ("binary_sensor.guest_s_room_pitterpatter_occupancy", "pitterpatter_room_occupancy_ground_guest_s_room"),
        ("binary_sensor.1_000_books_pitterpatter_occupancy", "pitterpatter_room_occupancy_ground_1_000_books"),
        ("binary_sensor.r_d_pitterpatter_occupancy", "pitterpatter_room_occupancy_ground_r_d")]
    assert _shown(_plan(Ground=["Hall", "Ground Hall"], First=["Hall"])) == ["ground_hall", "ground_hall", "first_hall"]    # Home Assistant numbers the second


def test_other_alphabets_get_entity_ids_that_read_as_the_name(ha_slugs):
    layout = _plan(Ground=["Küche", "Köche", "Salle à manger", "寝室", "🙂"])
    assert _shown(layout) == ["kuche", "koche", "salle_a_manger", "qin_shi", "room"]
    assert len({i["unique_id"] for i in rooms.ids_for(rooms.room_keys(layout)).values()}) == 5
    assert _shown(_plan(**{"Первый этаж": ["Кухня"], "Второй этаж": ["Спальня"]})) == ["kukhnia", "spalnia"]
    assert _shown(_plan(**CYRILLIC)) == ["pervyi_etazh_spalnia", "vtoroi_etazh_spalnia"]
    floors = rooms.floor_ids(rooms.room_keys(_plan(**CYRILLIC)))
    assert [i["entity_id"] for i in floors.values()] == ["binary_sensor.pervyi_etazh_pitterpatter_floor_occupancy", "binary_sensor.vtoroi_etazh_pitterpatter_floor_occupancy"]


CYRILLIC = {"Первый этаж": ["Спальня"], "Второй этаж": ["Спальня"]}


def _tails(given, *keys):
    return rooms.settle_tails(rooms.room_forms([{"floor": f, "room": r} for f, r in keys]), given)


def test_a_tail_once_given_stays_and_no_two_are_alike():
    a, b, c = ("Ground", "Küche"), ("Ground", "Köche"), ("Ground", "K-che")
    given = {}
    assert _tails(given, a) == {a: "ground_k_che"}
    _tails(given, b, a)                         # drawn later, wherever it stands on the plan
    assert given[a] == "ground_k_che" and given[b] != given[a]
    coded = given[b]
    assert _tails(given, c, b) == {b: coded, c: given[c]}       # alone again it keeps its own...
    assert given[c] not in (coded, "ground_k_che")              # ...and who comes as another goes does not take what that one had


def test_the_first_time_a_room_keeps_the_tail_the_version_before_gave_it():
    hall, up, bang = ("Ground", "Hall"), ("Ground!", "Hall"), ("Ground!", "Hall!")
    expected = {hall: "ground_hall", up: f"ground_hall_{_code('Hall')}", bang: f"ground_hall_{_code('Hall!')}"}
    assert _tails({}, hall, up, bang) == _tails({}, bang, up, hall) == expected
    same = _tails({}, hall, up)                 # it gave these two one tail, and Home Assistant refused the second
    assert same[hall] == "ground_hall" and same[up] == f"ground_hall_{_code('Ground!/Hall')}"


def test_a_coded_tail_that_is_another_names_plain_one_goes_to_only_one_of_them():
    code = _code("Ground")
    floors = [f"Ground {code}", "Ground!", "Ground"]
    tails = rooms.settle_tails(rooms.floor_forms([{"floor": f} for f in floors]))
    assert len(set(tails.values())) == 3 and tails[(floors[0],)] == f"ground_{code}"


def test_a_plan_that_could_not_be_read_forgets_no_tails():
    given = {("Ground", "Hall"): "ground_hall_1"}
    assert _tails(given) == {("Ground", "Hall"): "ground_hall_1"}       # it loads as an empty one


def test_a_name_that_only_changes_its_spelling_keeps_its_tail():
    given = {}
    _tails(given, ("Ground", "Hall"))
    assert _tails(given, ("GROUND", "HALL")) == {("GROUND", "HALL"): "ground_hall"}
    before = dict(_tails(given, ("GROUND", "HALL"), ("GROUND", "HALL!")))
    after = _tails(given, ("Ground", "HALL!"), ("Ground", "HALL"))      # the floor's spelling, and the rooms in another order
    assert {room: tail for (_f, room), tail in after.items()} == {room: tail for (_f, room), tail in before.items()}


def test_of_twins_the_one_whose_own_spelling_stays_keeps_its_tail():
    given = {}
    before = dict(_tails(given, ("Ground", "Hall"), ("Ground", "Hall!")))
    after = _tails(given, ("GROUND", "HALL!"), ("GROUND", "Hall"))      # the floor respelled, one room too, and that one first
    assert after == {("GROUND", "Hall"): before[("Ground", "Hall")], ("GROUND", "HALL!"): before[("Ground", "Hall!")]}


def test_a_file_of_ids_that_cannot_be_read_is_not_written_over(hass, caplog):
    asyncio.run(storage.save_ids(hass, {"rooms": [["Ground", "Hall", "ground_hall"]]}))
    hass._store_raise_on_load.add("pitterpatter_ids")
    assert asyncio.run(storage.load_ids(hass)) is None and "Could not load the room sensors' ids" in caplog.text
    asyncio.run(storage.save_ids(hass, {}))
    hass._store_raise_on_load.clear()
    assert rooms.tails_from(asyncio.run(storage.load_ids(hass))) == {"rooms": {("Ground", "Hall"): "ground_hall"}}
    assert rooms.tails_from(["x"]) == {} and rooms.tails_from({"rooms": [3, [], ["a", 1], ["a"]], "spots": 5}) == {"rooms": {}}


PLATFORMS = ("room_sensors", "room_people", "aggregate_sensors", "spot_sensors", "class_sensors", "room_switches")


class _House:
    """Home Assistant's part, both platforms: it registers what they add, and hands a sensor the entity id its entry has."""

    def __init__(self, hass, monkeypatch):
        from homeassistant.helpers import device_registry as dr
        from homeassistant.helpers import entity_registry as er
        self.hass, self.ent_reg, self.dev_reg, self.saves = hass, er.async_get(hass), dr.async_get(hass), []
        hass.async_create_task = self.saves.append
        for module in (platform, switch):
            monkeypatch.setattr(module, "get_layout", lambda hass: self.layout)

    def add(self, entities, update_before_add=False):
        for s in entities:
            domain = s.entity_id.split(".")[0]
            identifiers = s._attr_device_info["identifiers"]
            device = self.dev_reg.async_get_device(identifiers) or self.dev_reg.add(identifiers)
            entity_id = self.ent_reg.async_get_entity_id(domain, "pitterpatter", s._attr_unique_id)
            assert entity_id is None or (domain, s._attr_unique_id) not in self.loaded, "Home Assistant refuses it: does not generate unique IDs"
            self.loaded.add((domain, s._attr_unique_id))
            if entity_id is None:
                entity_id, n = s.entity_id, 2
                while self.ent_reg.async_get(entity_id):
                    entity_id, n = f"{s.entity_id}_{n}", n + 1
                self.ent_reg.add(entity_id, unique_id=s._attr_unique_id, device_id=device.id)
            if getattr(s, "_attr_entity_registry_enabled_default", True):      # a disabled one never hears its entity id
                s.entity_id = entity_id

    def restart(self, layout):
        self.layout, self.loaded = layout, set()
        for name in PLATFORMS:
            self.hass.data.pop(f"pitterpatter_{name}", None)
        while self.saves:
            asyncio.run(self.saves.pop(0))
        self.hass.data["pitterpatter_id_tails"] = rooms.tails_from(asyncio.run(storage.load_ids(self.hass)))
        asyncio.run(platform.async_setup_entry(self.hass, None, self.add))
        asyncio.run(switch.async_setup_entry(self.hass, None, self.add))
        return self.now()

    def edit(self, layout):
        for ensure in (platform.ensure_class_sensors, platform.ensure_spot_sensors, platform.prune_room_sensors,
                       platform.ensure_room_sensors, platform.ensure_aggregate_sensors, switch.ensure_room_switches):
            ensure(self.hass, layout)
        return self.now()

    def now(self):
        """{what the sensor is of: (its unique id, entity id, device)}: every sensor has an entry, and every entry a sensor."""
        entries = {e.unique_id: (e.unique_id, e.entity_id, e.device_id) for e in self.ent_reg.entities.values()}
        out = {(name, key): entries[s._attr_unique_id] for name in PLATFORMS for key, s in self.hass.data[f"pitterpatter_{name}"].items()}
        assert len({uid for uid, _e, _d in out.values()}) == len(out) == len(entries)
        return out


@pytest.fixture
def house(hass, monkeypatch, ha_slugs):
    return _House(hass, monkeypatch)


def test_the_sensor_two_floors_fought_over_stays_the_firsts_with_its_entity_id(house):
    dev = house.dev_reg.add({("pitterpatter", "room_room_room")})
    old = {"binary_sensor.a": "pitterpatter_room_occupancy_room_room", "binary_sensor.b": "pitterpatter_room_people_room_room",
           "binary_sensor.c": "pitterpatter_class_occupancy_room_phone_room_room", "binary_sensor.d": "pitterpatter_spot_occupancy_room_room",
           "binary_sensor.e": "pitterpatter_spot_people_room_room", "binary_sensor.f": "pitterpatter_class_occupancy_spot_watch_room_room",
           "switch.g": "pitterpatter_room_force_room_room"}
    for entity_id, unique_id in old.items():
        house.ent_reg.add(entity_id, unique_id=unique_id, device_id=dev.id)
    first = house.restart(_plan("寝室", **CYRILLIC))
    assert {(uid, entity_id, dev.id) for entity_id, uid in old.items()} <= set(first.values())
    sensors = house.hass.data["pitterpatter_room_sensors"]
    assert sensors[("Первый этаж", "Спальня")].entity_id == "binary_sensor.a"
    assert sensors[("Второй этаж", "Спальня")].entity_id == "binary_sensor.vtoroi_etazh_spalnia_pitterpatter_occupancy"
    assert house.restart(_plan("寝室", **CYRILLIC)) == first


@pytest.mark.parametrize("spot", [None, "寝室"])
def test_no_edit_or_restart_changes_the_unique_id_or_device_of_a_room_that_stays(house, spot):
    one = {"Первый этаж": ["Спальня"]}
    three = {"Третий этаж": ["Спальня", "Кухня"], **CYRILLIC}
    def kept(before, after):
        return all(after[of][::2] == ids[::2] for of, ids in before.items())      # the entity id may gain a floor
    a = house.restart(_plan(spot, **one))
    b = house.edit(_plan(spot, **CYRILLIC))
    c = house.edit(_plan(spot, **three))
    assert kept(a, b) and kept(b, c) and len(a) < len(b) < len(c)
    assert house.restart(_plan(spot, **three)) == c
    # The first floor goes, the two that read like it stay as they are, over a restart too.
    last = _plan(spot, **{k: v for k, v in three.items() if k != "Первый этаж"})
    d = house.edit(last)
    assert kept(d, c) and {uid for uid, *_ in d.values()} & {uid for uid, *_ in a.values()} == {"pitterpatter_house_occupancy", "pitterpatter_house_people_occupancy"}
    assert house.restart(last) == d


def test_a_restart_with_one_entry_removed_and_the_plan_reordered_moves_no_ids(house):
    before = house.restart(_plan(**CYRILLIC))
    for of in (("room_sensors", ("Первый этаж", "Спальня")), ("room_sensors", ("Второй этаж", "Спальня"))):
        house.ent_reg.async_remove(before[of][1])
    assert house.restart(_plan(**dict(reversed(CYRILLIC.items())))) == before


@pytest.mark.parametrize("spot", [None, "Desk"])
def test_a_respelled_room_keeps_its_sensors(house, spot):
    before = house.restart(_plan(spot, Ground=["Hall", "Den"]))
    sensor = house.hass.data["pitterpatter_room_sensors"][("Ground", "Hall")]
    after = house.edit(_plan(spot and "DESK", GROUND=["HALL", "Den"]))
    assert sorted(after.values()) == sorted(before.values())
    assert house.hass.data["pitterpatter_room_sensors"][("GROUND", "HALL")] is sensor and sensor._attr_name == "HALL PitterPatter Occupancy"
    assert house.hass.data["pitterpatter_room_unlinked"] == {("GROUND", "HALL"), ("GROUND", "Den")}      # its area link was still to come
    assert house.restart(_plan(spot and "DESK", GROUND=["HALL", "Den"])) == after


def test_a_renamed_room_has_its_sensors_at_once_and_reads_as_its_new_name(house):
    house.restart(_plan(**{"Первый этаж": ["Кухня"]}))
    house.edit(_plan(**{"Первый этаж": ["Спальня"]}))
    assert house.hass.data["pitterpatter_room_sensors"][("Первый этаж", "Спальня")].entity_id == "binary_sensor.spalnia_pitterpatter_occupancy"
    house.edit(_plan(**{"Первый этаж": ["Кухня"]}))


def test_a_room_left_alone_takes_the_plain_entity_ids_of_the_one_that_went(house):
    house.restart(_plan(Ground=["Hall"]))
    house.edit(_plan(Ground=["Hall"], First=["Hall"]))
    alone = house.edit(_plan(First=["Hall"]))
    assert not [e for _u, e, _d in alone.values() if "first_hall" in e]


def test_a_room_takes_an_entity_id_that_is_given_up_in_the_same_edit(house):
    house.restart(_plan(Ground=["Hall", "Ground Hall"]))
    house.edit(_plan(Ground=["Hall"], First=["Hall"]))
    for name in ("room_sensors", "room_switches"):
        assert house.hass.data[f"pitterpatter_{name}"][("Ground", "Hall")].entity_id.split(".")[1].startswith("ground_hall_pitterpatter")


def test_an_entity_id_the_user_or_an_older_version_chose_stays(house):
    first = {uid: e for uid, e, _d in house.restart(_plan(Ground=["Küche", "Hall"])).values()}
    phone = "pitterpatter_class_occupancy_room_phone_ground_hall"        # made disabled
    for uid, chosen in (("pitterpatter_room_occupancy_ground_k_che", "binary_sensor.k_che_pitterpatter_occupancy"),
                        ("pitterpatter_room_occupancy_ground_hall", "binary_sensor.mine"), (phone, "binary_sensor.my_phone")):
        house.ent_reg.async_update_entity(first[uid], new_entity_id=chosen)
    house.restart(_plan(Ground=["Küche", "Hall"]))
    after = {uid: e for uid, e, _d in house.edit(_plan(Ground=["Küche", "Köche", "Hall"], First=["Hall"])).values()}
    assert after["pitterpatter_room_occupancy_ground_k_che"] == "binary_sensor.k_che_pitterpatter_occupancy"
    assert after["pitterpatter_room_occupancy_ground_hall"] == "binary_sensor.mine" and after[phone] == "binary_sensor.my_phone"
    assert after["pitterpatter_room_people_ground_hall"] == "binary_sensor.ground_hall_pitterpatter_people_occupancy"    # ours: it follows
    assert house.hass.data["pitterpatter_room_sensors"][("Ground", "Hall")]._attr_name == "Hall (Ground) PitterPatter Occupancy"

"""One occupancy binary sensor per room (rooms.py), and per spot.

``binary_sensor.<room>_pitterpatter_occupancy`` is ``on`` while PitterPatter places any
tracked thing in the room; its attributes name the people, pets and things.
Each sensor sits on its own ``<Room>`` device, which is put in the
room's linked Home Assistant area when the device is first created (and
left alone after that, so moving it in HA sticks).
"""
import logging
from datetime import datetime
import time

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.restore_state import RestoreEntity

from . import world
from .assist import expose
from .rooms import (CLASS_PREFIX, CLASS_SENSORS, HOUSE_ID, class_ids, floor_forms, floor_ids, ids_for, people_aggregate_ids, people_ids,
                    room_forms, room_keys, settle_tails, spot_ids, spot_keys, stored_tails)
from .storage import get_layout, save_ids

PARALLEL_UPDATES = 0  # nothing here is polled

_LOGGER = logging.getLogger(__name__)

UNIQUE_PREFIX = "pitterpatter_room_occupancy_"
PEOPLE_PREFIX = "pitterpatter_room_people_"
SPOT_PREFIXES = ("pitterpatter_spot_occupancy_", "pitterpatter_spot_people_")
FLOOR_PREFIX = "pitterpatter_floor_occupancy_"
RESTORE_GRACE_S = 600.0


def _tails(hass, scope, forms):
    """The unique ids' tails in use (rooms.settle_tails) of the rooms, the spots or the floors. Kept in a file:
    nothing in Home Assistant's registry says which of two that read the same has which."""
    tails = hass.data.setdefault("pitterpatter_id_tails", {})
    given = tails.setdefault(scope, {})
    before = dict(given)
    settle_tails(forms, given)
    if given != before:
        had = {tail: key for key, tail in before.items()}
        for key, tail in given.items():
            if had.get(tail, key) != key:
                _rekey(hass, scope, had[tail], key)
        hass.async_create_task(save_ids(hass, stored_tails(tails)))
    return given


def _rekey(hass, scope, old, new):
    """A name that only changed its spelling: its sensors live on under the new one (Home Assistant refuses a second of the same id)."""
    moves = {"rooms": [("room_sensors", old, new), ("room_people", old, new), ("room_switches", old, new),
                       *(("class_sensors", ("room", old, cls), ("room", new, cls)) for cls in CLASS_SENSORS)],
             "spots": [*(("spot_sensors", (old, kind), (new, kind)) for kind in ("all", "people")),
                       *(("class_sensors", ("spot", old, cls), ("spot", new, cls)) for cls in CLASS_SENSORS)],
             "floors": [("aggregate_sensors", (kind, *old), (kind, *new)) for kind in ("floor", "floor_people")]}
    for name, was, now in moves[scope]:
        cache = hass.data.get(f"pitterpatter_{name}") or {}
        if was in cache:
            cache[now] = cache.pop(was)
    unlinked = hass.data.get("pitterpatter_room_unlinked") or set()
    if scope == "rooms" and old in unlinked:
        unlinked.remove(old)
        unlinked.add(new)


async def keep_both_names(hass, old, new):
    """Before a floor's rename is saved: the file has the unique ids under both names, so that a restart in between
    finds them whichever layout it loads (settle_tails drops the other)."""
    tails = hass.data.get("pitterpatter_id_tails") or {}
    both = {scope: {**given, **{(new, *key[1:]): tail for key, tail in given.items() if key[0] == old}}
            for scope, given in tails.items()}
    if both:
        await save_ids(hass, stored_tails(both))


_CACHES = ("room_sensors", "room_people", "room_switches", "class_sensors", "spot_sensors", "aggregate_sensors")


@callback
def publish_floor(hass, floor):
    """After a rename is saved: the states that name the floor say so now, not at their room's next change."""
    for name in _CACHES:
        for sensor in (hass.data.get(f"pitterpatter_{name}") or {}).values():
            if getattr(sensor, "hass", None) is not None and (getattr(sensor, "_attr_extra_state_attributes", None) or {}).get("floor") == floor:
                try:
                    sensor.async_write_ha_state()
                except Exception:  # noqa: BLE001 - one sensor must not stop the rest, or the saves after
                    _LOGGER.exception("Could not write the state of %s", sensor.entity_id)


@callback
def rename_floor(hass, old, new, layout):
    """The floor's sensors go on under its new name: the same unique ids, and so the same entity ids, history and
    settings. Called before the renamed ``layout`` is saved, so that its listeners find the sensors there."""
    tails = hass.data.get("pitterpatter_id_tails") or {}
    for scope, given in tails.items():
        for key in [key for key in given if key[0] == old]:
            moved = (new, *key[1:])
            given[moved] = given.pop(key)
            _rekey(hass, scope, key, moved)
    for name in _CACHES:
        at = 1 if name == "aggregate_sensors" else 0   # theirs are (kind, floor), every other's start with it
        for sensor in (hass.data.get(f"pitterpatter_{name}") or {}).values():
            if at and sensor.key[1] == old:
                sensor.key = (sensor.key[0], new)
            elif not at and sensor.key[0] == old:
                sensor.key = (new, *sensor.key[1:])
            else:
                continue
            sensor.keep_id = True   # _follow_ids: a rename of the floor renames no entity id
            if "floor" in (getattr(sensor, "_attr_extra_state_attributes", None) or {}):
                sensor._attr_extra_state_attributes = {**sensor._attr_extra_state_attributes, "floor": new}
    devices = dr.async_get(hass)
    for ids in _floor_ids(hass, layout).values():
        if device := _device(hass, devices, ("pitterpatter", ids.get("device_id", ids["unique_id"]))):
            if device.name == old:
                devices.async_update_device(device.id, name=new)


def placed_ids(hass, layout):
    keys = room_keys(layout)
    return ids_for(keys, _tails(hass, "rooms", room_forms(keys)))


def _spot_ids(hass, keys):
    return spot_ids(keys, _tails(hass, "spots", room_forms(keys)))


def _floor_ids(hass, layout):
    keys = room_keys(layout)
    return floor_ids(keys, _tails(hass, "floors", floor_forms(keys)))


class PitterPatterRoomOccupancy(BinarySensorEntity, RestoreEntity):
    """Whether anyone PitterPatter tracks is in one room, and who."""

    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY
    icons = ("mdi:map-marker-radius", "mdi:map-marker-radius-outline")      # on, off: anyone, pets included

    @property
    def icon(self):
        return self.icons[0 if self._attr_is_on else 1] if self.icons else None

    def __init__(self, key, ids):
        self.key = key                      # (floor, room)
        self._attr_name = ids["name"]
        self._attr_unique_id = ids["unique_id"]
        self.entity_id = self.wanted_id = ids["entity_id"]      # wanted_id: see _follow_ids
        self._attr_is_on = False
        self.memory = None                  # rooms.settle's state between readings
        self._attr_extra_state_attributes = {"room": key[1], "floor": key[0], "count": 0, "people": [], "pets": [], "things": []}
        self._attr_device_info = DeviceInfo(
            identifiers={("pitterpatter", f"room_{ids['unique_id'][len(UNIQUE_PREFIX):]}")},
            name=key[1], manufacturer="PitterPatter", model="Room",
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        expose(self.hass, self.entity_id)
        # A restart finds nothing placed yet: a room that was on stays on for RESTORE_GRACE_S unless the cycle says it is occupied (carried over, not cleared).
        last = await world.last_state(self)
        # One deadline per Home Assistant process: a reload or rename must not grant a fresh grace.
        until = self.hass.data.setdefault("pitterpatter_restore_deadline", time.time() + RESTORE_GRACE_S)
        if last is not None and last.state in ("on", "off"):
            # "Occupied since 07:40" must not become "since the restart" (__init__._carry_since).
            try:
                self.restored_since = (datetime.fromisoformat(last.attributes.get("since")).timestamp(), last.state == "on")
            except (TypeError, ValueError, OverflowError):
                pass
        if last is not None and last.state == "on" and time.time() < until:
            self._attr_is_on = True
            self._attr_extra_state_attributes = {**self._attr_extra_state_attributes, "sources": ["restored"],
                                                 **{k: last.attributes[k] for k in ("since", "state") if k in last.attributes}}
            self.restore_until = until
            self.restored_door_hold = bool(last.attributes.get("door_hold"))   # a sleeper's door hold outlives the restart
            at, who = last.attributes.get("door_at"), last.attributes.get("door_people")
            self.restored_door_at = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and at == at and abs(at) != float("inf") else None
            if isinstance(who, list):
                self.door_people = [w for w in who if isinstance(w, str)]
            self.async_write_ha_state()

    def set_occupancy(self, is_on, attrs):
        """Push one cycle's answer; written only when something changed."""
        if is_on == self._attr_is_on and attrs == self._attr_extra_state_attributes:
            return
        self._attr_is_on = is_on
        self._attr_extra_state_attributes = attrs
        if getattr(self, "hass", None) is not None:
            self.async_write_ha_state()


class PitterPatterRoomPeople(PitterPatterRoomOccupancy):
    """The room's sensor for people: on when anyone but a pet's tag is there (lights, not the cats' say). It shares the room's device."""

    icons = ("mdi:account", "mdi:account-outline")

    def __init__(self, key, ids, room_ids):
        super().__init__(key, room_ids)
        self._attr_name = ids["name"]
        self._attr_unique_id = ids["unique_id"]
        self.entity_id = self.wanted_id = ids["entity_id"]      # wanted_id: see _follow_ids


class PitterPatterAggregateOccupancy(PitterPatterRoomOccupancy):
    """Whether anyone is on one floor, or in the house, and who: the rooms' answers summed up."""

    icons = None

    def __init__(self, key, ids, device_name):
        self.key = key
        self._attr_name = ids["name"]
        self._attr_unique_id = ids["unique_id"]
        self.entity_id = self.wanted_id = ids["entity_id"]      # wanted_id: see _follow_ids
        self._attr_is_on = None             # unknown until the first cycle after a restart, not a false "off"
        self._attr_extra_state_attributes = {"rooms": [], "people": [], "pets": [], "count": 0}
        self._attr_device_info = DeviceInfo(identifiers={("pitterpatter", ids.get("device_id", ids["unique_id"]))}, name=device_name,
                                            manufacturer="PitterPatter", model="Occupancy")

    async def async_added_to_hass(self):
        expose(self.hass, self.entity_id)     # computed from the rooms each publish: nothing to restore


class PitterPatterSpotOccupancy(PitterPatterAggregateOccupancy):
    """Whether anyone is at one spot (the Peninsula, a bedside table), and who; ``people`` for the
    people-only one. It sits on its room's device. Not restored (a spot refills within a cycle) and
    not exposed to Assist (the room answers "is anyone in the kitchen")."""

    def __init__(self, key, ids, room_ids, room, people):
        self.key = key                      # (floor, spot)
        self.icons = PitterPatterRoomPeople.icons if people else PitterPatterRoomOccupancy.icons
        self._attr_name = ids["name"]
        self._attr_unique_id = ids["unique_id"]
        self.entity_id = self.wanted_id = ids["entity_id"]      # wanted_id: see _follow_ids
        self._attr_is_on = None             # unknown until the first cycle after a restart, not a false "off"
        self.memory = None
        self._attr_extra_state_attributes = {"spot": key[1], "room": room, "floor": key[0], "count": 0, "people": [], "pets": [], "things": []}
        self._attr_device_info = DeviceInfo(identifiers={("pitterpatter", f"room_{room_ids['unique_id'][len(UNIQUE_PREFIX):]}")},
                                            name=room, manufacturer="PitterPatter", model="Room")

    async def async_added_to_hass(self):
        pass


class PitterPatterClassOccupancy(PitterPatterSpotOccupancy):
    """Whether a thing of one class (a phone, a watch) is in a room or at a spot, whoever it speaks for: a phone on
    the Peninsula keeps its lights on while its owner is placed by his watch. Made disabled: enable the ones you use."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, key, ids, room_ids, room, cls, spot):
        super().__init__(key, ids, room_ids, room, False)
        self.icons = CLASS_ICONS.get(cls)
        place = {"spot": key[1], "room": room} if spot else {"room": key[1]}
        self._attr_extra_state_attributes = {**place, "floor": key[0], "class": cls, "count": 0, "things": []}


CLASS_ICONS = {"phone": ("mdi:cellphone", "mdi:cellphone-off"), "watch": ("mdi:watch", "mdi:watch-off"),
               "headphones": ("mdi:headphones", "mdi:headphones-off")}


def _sweep(ent_reg, prefixes, uids, domain="binary_sensor"):
    """Remove the entries of sensors no longer wanted. Before the others follow: one of them may want a gone one's entity id."""
    for entry in list(ent_reg.entities.values()):
        if (entry.platform == "pitterpatter" and entry.entity_id.startswith(f"{domain}.") and isinstance(entry.unique_id, str)
                and entry.unique_id.startswith(prefixes) and entry.unique_id not in uids):
            ent_reg.async_remove(entry.entity_id)


@callback
def ensure_class_sensors(hass, layout):
    """A sensor per room and per spot for each of CLASS_SENSORS (phone, watch, headphones), made and dropped with the plan's rooms and spots."""
    cache = hass.data.get("pitterpatter_class_sensors")
    add_entities = hass.data.get("pitterpatter_room_add")
    if cache is None or add_entities is None:
        return
    rooms = placed_ids(hass, layout)
    keys = spot_keys(layout)
    parents = {(k["floor"], k["room"]): k["parent"] for k in keys}
    wanted = {}
    for cls in CLASS_SENSORS:
        for key, ids in rooms.items():
            wanted[("room", key, cls)] = (class_ids(ids, cls), ids, key[1])
        for key, both in _spot_ids(hass, keys).items():
            wanted[("spot", key, cls)] = (class_ids(both["all"], cls), rooms[(key[0], parents[key])], parents[key])
    for ck in [c for c in cache if c not in wanted]:
        del cache[ck]
    ent_reg = er.async_get(hass)
    _sweep(ent_reg, CLASS_PREFIX, {ids["unique_id"] for ids, _r, _n in wanted.values()})
    new = []
    for ck, (ids, room_ids, room) in wanted.items():
        if cache.get(ck) is not None:
            _follow_ids(ent_reg, cache[ck], ids)
        else:
            cache[ck] = PitterPatterClassOccupancy(ck[1], ids, room_ids, room, ck[2], ck[0] == "spot")
            new.append(cache[ck])
    if new:
        add_entities(new, update_before_add=False)


@callback
def ensure_spot_sensors(hass, layout):
    """Two sensors per spot (anyone, and people only), made and dropped with the plan's spots."""
    cache = hass.data.get("pitterpatter_spot_sensors")
    add_entities = hass.data.get("pitterpatter_room_add")
    if cache is None or add_entities is None:
        return
    keys = spot_keys(layout)
    parents = {(k["floor"], k["room"]): k["parent"] for k in keys}
    rooms = placed_ids(hass, layout)
    ent_reg = er.async_get(hass)
    wanted = _spot_ids(hass, keys)
    for ck in [c for c in cache if c[0] not in parents]:
        del cache[ck]
    _sweep(ent_reg, SPOT_PREFIXES, {ids["unique_id"] for both in wanted.values() for ids in both.values()})
    # shortcut: a spot keeps the room device it was made on if it is moved to another room, and two spots of one
    # name on a floor are one sensor; key spots by their room too if either shows up.
    new = []
    for key, both in wanted.items():
        for kind, ids in both.items():
            if cache.get((key, kind)) is not None:
                _follow_ids(ent_reg, cache[(key, kind)], ids)
            else:
                cache[(key, kind)] = PitterPatterSpotOccupancy(key, ids, rooms[(key[0], parents[key])], parents[key], kind == "people")
                new.append(cache[(key, kind)])
    if new:
        add_entities(new, update_before_add=False)


@callback
def ensure_aggregate_sensors(hass, layout):
    """A sensor per floor and one for the house, created once, dropped with the floor."""
    cache = hass.data.get("pitterpatter_aggregate_sensors")
    add_entities = hass.data.get("pitterpatter_room_add")
    if cache is None or add_entities is None:
        return
    wanted = {("house", None): (HOUSE_ID, "House"), ("house_people", None): (people_aggregate_ids(HOUSE_ID), "House")}
    for floor, ids in _floor_ids(hass, layout).items():
        wanted[("floor", floor)] = (ids, floor)
        wanted[("floor_people", floor)] = (people_aggregate_ids(ids), floor)
    for key in [k for k in cache if k not in wanted]:
        del cache[key]
    ent_reg = er.async_get(hass)
    _sweep(ent_reg, (FLOOR_PREFIX, "pitterpatter_house_occupancy", "pitterpatter_floor_people_occupancy_", "pitterpatter_house_people_occupancy"),
           {ids["unique_id"] for ids, _d in wanted.values()})
    new = []
    for key, (ids, device) in wanted.items():
        if key in cache:
            _follow_ids(ent_reg, cache[key], ids)
        else:
            cache[key] = PitterPatterAggregateOccupancy(key, ids, device)
            new.append(cache[key])
    if new:
        add_entities(new, update_before_add=False)


def _follow_ids(ent_reg, sensor, ids):
    """A room that gained a namesake on another floor now shows its floor in the
    entity id (and the other way round). The registry entry follows, unless the
    new id is taken; Home Assistant re-adds the entity under the new id by itself.
    An entity id that is not the one we asked for stays: the user renamed it, or it
    is from before other alphabets were spelled out ("k_che")."""
    sensor._attr_name = ids["name"]
    if getattr(sensor, "keep_id", False):   # its floor was renamed: the id it has stays
        sensor.keep_id = False
        sensor.wanted_id = ids["entity_id"]
    if sensor.wanted_id == ids["entity_id"]:
        return
    # By unique id: a disabled sensor never hears that its entity id changed.
    here = world.registered_as(ent_reg, sensor.wanted_id.split(".")[0], sensor._attr_unique_id)
    if (here or sensor.entity_id) != sensor.wanted_id:
        sensor.wanted_id = ids["entity_id"]
    elif not world.in_registry(ent_reg, ids["entity_id"]):     # taken: keep ours, or we would write another entity's state
        if here:
            try:
                ent_reg.async_update_entity(here, new_entity_id=ids["entity_id"])
            except ValueError:      # taken by a state that has no entry
                return
        sensor.entity_id = sensor.wanted_id = ids["entity_id"]


@callback
def ensure_room_sensors(hass, layout):
    """Create the sensors (anyone, and people only) of any room on the plan that has none yet."""
    cache = hass.data.get("pitterpatter_room_sensors")
    add_entities = hass.data.get("pitterpatter_room_add")
    if cache is None or add_entities is None:
        return
    people = hass.data.setdefault("pitterpatter_room_people", {})
    new = []
    ent_reg = er.async_get(hass)
    for key, ids in placed_ids(hass, layout).items():
        if cache.get(key) is not None:
            _follow_ids(ent_reg, cache[key], ids)
        else:
            cache[key] = PitterPatterRoomOccupancy(key, ids)
            new.append(cache[key])
        pids = people_ids(ids)
        if people.get(key) is not None:
            _follow_ids(ent_reg, people[key], pids)
        else:
            people[key] = PitterPatterRoomPeople(key, pids, ids)
            new.append(people[key])
    if new:
        _LOGGER.info("Creating PitterPatter occupancy sensors for %d room sensor(s)", len(new))
        add_entities(new, update_before_add=False)
        # The area link needs the device, which exists once the add has run.
        hass.data.setdefault("pitterpatter_room_unlinked", set()).update(s.key for s in new if not isinstance(s, PitterPatterRoomPeople))


@callback
def prune_room_sensors(hass, layout):
    """Remove the sensors of any room no longer on the plan (renamed rooms too)."""
    keep = placed_ids(hass, layout)
    cache = hass.data.get("pitterpatter_room_sensors") or {}
    people = hass.data.get("pitterpatter_room_people") or {}
    keep_uids = {uid for i in keep.values() for uid in (i["unique_id"], people_ids(i)["unique_id"])}
    for key in [k for k in cache if k not in keep]:
        del cache[key]
    for key in [k for k in people if k not in keep]:
        del people[key]
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for entry in list(ent_reg.entities.values()):
        if entry.platform != "pitterpatter" or not entry.entity_id.startswith("binary_sensor.") or not isinstance(entry.unique_id, str) or not entry.unique_id.startswith((UNIQUE_PREFIX, PEOPLE_PREFIX)):
            continue
        if entry.unique_id in keep_uids:
            continue
        device_id = entry.device_id
        ent_reg.async_remove(entry.entity_id)
        if device_id and not any(e.device_id == device_id for e in ent_reg.entities.values()):
            dev_reg.async_remove_device(device_id)


@callback
def link_room_areas(hass, layout):
    """Put each new room device in the room's linked HA area, once.

    Runs each cycle for the rooms still waiting; a room whose device is not
    registered yet waits for the next cycle, one with no linked area is done.
    A device the user has since moved is never moved back.
    """
    pending = hass.data.get("pitterpatter_room_unlinked")
    if not pending:
        return
    cache = hass.data.get("pitterpatter_room_sensors") or {}
    areas = {(k["floor"], k["room"]): k["area_id"] for k in room_keys(layout)}
    dev_reg = dr.async_get(hass)
    for key in list(pending):
        sensor = cache.get(key)
        if sensor is None or getattr(sensor, "hass", None) is None:
            if sensor is None:
                pending.discard(key)
            continue
        area_id = areas.get(key)
        if not area_id:
            pending.discard(key)
            continue
        info = sensor._attr_device_info
        # A dataclass from HA 2026.11, where item access warns from 2026.12; a dict before
        identifier = next(iter(info.identifiers if hasattr(info, "identifiers") else info["identifiers"]))
        device = _device(hass, dev_reg, identifier)
        if device is None:
            continue
        if device.area_id is None:
            dev_reg.async_update_device(device.id, area_id=area_id)
        pending.discard(key)


def _device(hass, dev_reg, identifier):
    by_identifier = getattr(dev_reg, "async_get_device_by_identifier", None)
    entries = getattr(getattr(hass, "config_entries", None), "async_entries", None)
    if by_identifier is not None and entries is not None:
        for entry in entries("pitterpatter"):
            device = by_identifier(identifier, entry.entry_id)
            if device is not None:
                return device
        return None
    return dev_reg.async_get_device(identifiers={identifier})


@world.tick("platform.binary_sensor")
async def async_setup_entry(hass, config_entry, async_add_entities):
    hass.data.setdefault("pitterpatter_room_sensors", {})
    hass.data.setdefault("pitterpatter_room_people", {})
    hass.data.setdefault("pitterpatter_aggregate_sensors", {})
    hass.data.setdefault("pitterpatter_spot_sensors", {})
    hass.data.setdefault("pitterpatter_class_sensors", {})
    hass.data["pitterpatter_room_add"] = async_add_entities
    layout = get_layout(hass)
    layout = layout if isinstance(layout, dict) else {}
    ensure_spot_sensors(hass, layout)   # before the rooms: a dropped room's device must be empty when it is pruned
    ensure_class_sensors(hass, layout)
    prune_room_sensors(hass, layout)
    ensure_room_sensors(hass, layout)
    ensure_aggregate_sensors(hass, layout)
    return True

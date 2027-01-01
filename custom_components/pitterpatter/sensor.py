from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
import logging

from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from .const import ACCURACY_ENTITY_ID, FIT_ATTRIBUTES, GLOBAL_ENTITY_IDS, HABIT_PAUSES_ENTITY_ID, HOUSEHOLD_FLOOR_ENTITY_ID, PEOPLE_HOME_ENTITY_ID, SHADOW_ANSWERS_ENTITY_ID, TOYBOX_ENTITY_IDS  # single source of truth (shared with __init__)
from . import barometer, bermuda_source, robots, shadow, world
from .storage import get_layout

PARALLEL_UPDATES = 0  # nothing here is polled

_LOGGER = logging.getLogger(__name__)
# Never swept from the registry: the core's own global sensors, and the two it once made that are Pets Toybox's to take over.
_KEPT_ENTITY_IDS = GLOBAL_ENTITY_IDS | TOYBOX_ENTITY_IDS

DOMAIN = "pitterpatter_sensors"

# (entity_id suffix / unique_id prefix, display label) per tracked device.
SENSOR_KINDS = [
    ("pitterpatter_room", "PitterPatter Room"),
    ("pitterpatter_floor", "PitterPatter Floor"),
    ("pitterpatter_nearest_room", "PitterPatter Nearest Room"),
    ("pitterpatter_nearest_proxy", "PitterPatter Nearest Proxy"),
    ("pitterpatter_spot", "PitterPatter Spot"),
    # The one an automation should usually read: the spot when the thing is in
    # one, the room when it is not. Without it every automation that wants "so
    # where is it" has to write the same template over the two sensors above,
    # once per thing, and get the unknown handling right each time.
    ("pitterpatter_location", "PitterPatter Location"),
]
# Only for a thing whose adverts carry its battery level (tag_battery): made the
# first cycle one is read, so a phone or a watch never gets an empty one.
BATTERY_KIND = ("pitterpatter_battery", "PitterPatter Battery")
# Only for the things that have a shadow floor (shadow.runs_for): the floor of the 3D model alone, and the shadow election's.
RAW_FLOOR = "pitterpatter_raw_3d_floor"
SHADOW_KINDS = [(RAW_FLOOR, "PitterPatter Raw 3D Floor"), ("pitterpatter_tie_breaker_floor", "PitterPatter 3D Fit Floor")]
# Only for the things with a pressure sensor, while the house has one to hold it against (barometer.entities).
BAROMETER_KIND = ("pitterpatter_barometer_floor", "PitterPatter Barometer Floor")
FLOOR_KINDS = (*SHADOW_KINDS, BAROMETER_KIND)
EVERY_KIND = (*SENSOR_KINDS, BATTERY_KIND, *FLOOR_KINDS)
# What a sensor's attributes read before it has ever been published, keyed by
# kind. A thing that has never been heard still has its entities, and an
# automation reading state_attr(..., "kind") on one should get the same shape it
# will get later rather than None - "unknown" is an answer, a missing attribute
# is a bug in whatever reads it.
INITIAL_ATTRS = {
    "pitterpatter_location": {"kind": "room", "room": "unknown", "spot": None, "floor": "unknown",
                         "area_id": None, "floor_id": None},
    "pitterpatter_room": {"area_id": None},
    "pitterpatter_spot": {"room": "unknown"},
}

# 3.8.0 renamed zones to rooms and sub-zones to spots in the entity ids too.
# Registry entries with the old unique_id prefixes are moved to the new ones
# (id, name and history follow), so nothing is orphaned by the rename.
RENAMED_KINDS = {
    "pitterpatter_zone": "pitterpatter_room",
    "pitterpatter_nearest_zone": "pitterpatter_nearest_room",
    "pitterpatter_sub_zone": "pitterpatter_spot",
}


def migrate_renamed_sensor_kinds(hass):
    """Move registry entries from the pre-3.8 unique_ids / entity_ids to the new names."""
    entity_registry = er.async_get(hass)
    for entry in list(entity_registry.entities.values()):
        if entry.platform != "pitterpatter" or not entry.unique_id:
            continue
        for old, new in RENAMED_KINDS.items():
            if not entry.unique_id.startswith(old + "_"):
                continue
            entity = entry.unique_id[len(old) + 1:]
            new_uid, new_eid = f"{new}_{entity}", f"sensor.{entity}_{new}"
            _LOGGER.info("Renaming PitterPatter sensor %s -> %s", entry.entity_id, new_eid)
            try:
                entity_registry.async_update_entity(entry.entity_id, new_unique_id=new_uid, new_entity_id=new_eid)
            except ValueError:
                _LOGGER.info("Removing PitterPatter registry entity %s that blocks the rename", entry.entity_id)
                entity_registry.async_remove(entry.entity_id)
            break


def find_bermuda_via_device(hass, entity):
    """Registry id of the Bermuda device that owns this thing's distance_to
    sensors, so the PitterPatter device can nest under it (via_device_id; the
    via_device identifier tuple goes in HA 2027.8). None when it can't be
    resolved (e.g. Bermuda not loaded yet) — the PitterPatter device then just
    stands on its own.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    prefix = f"sensor.{entity}_distance_to_"
    for e in ent_reg.entities.values():
        if e.platform == "bermuda" and e.device_id and e.entity_id.startswith(prefix):
            dev = dev_reg.async_get(e.device_id)
            if dev:
                return dev.id
    return None


def floor_kinds(layout, entity):
    """The sensors ``entity`` has beside SENSOR_KINDS, by what is set now."""
    return [*(SHADOW_KINDS if shadow.runs_for(layout, entity) else []), *([BAROMETER_KIND] if barometer.entities(layout, entity) else [])]


def ensure_sensors_for_entity(hass, entity, sensors_cache, new_sensors):
    """Create any missing PitterPatter sensors for a tracked device.

    Only the in-memory cache decides whether a sensor exists. A registry
    entry without a live entity object is exactly the situation to recover
    from: it survives a reboot whenever the previous shutdown could not run
    the unload cleanly, and skipping creation for it would leave the sensor
    permanently dead (updates are dropped when the cache has no object).
    async_add_entities re-claims the registry entry via unique_id.
    """
    # Resolve the source parent (Bermuda needs a full registry scan) ONLY when a
    # sensor actually needs creating. In steady state every sensor is already
    # cached, so this returns before touching the registry — the old
    # unconditional scan here ran on every state_changed event and stalled HA
    # (issue #51).
    missing = [(suffix, label) for suffix, label in (*SENSOR_KINDS, *floor_kinds(get_layout(hass), entity))
               if f"sensor.{entity}_{suffix}" not in sensors_cache]
    if not missing:
        return
    vacuum = next((vac for vac in robots._robots(get_layout(hass)) if robots.robot_thing(vac) == entity), None)
    entry = er.async_get(hass).async_get(vacuum) if vacuum else None
    via_device = entry.device_id if entry and entry.device_id and dr.async_get(hass).async_get(entry.device_id) else None
    if not via_device and not vacuum:
        via_device = find_bermuda_via_device(hass, entity)
    for suffix, label in missing:
        entity_id = f"sensor.{entity}_{suffix}"
        sensor = CustomDistanceSensor(f"{entity} {label}", f"{suffix}_{entity}", entity_id, entity, via_device,
                                      attrs=INITIAL_ATTRS.get(suffix))
        if suffix == RAW_FLOOR:
            sensor._attr_entity_registry_enabled_default = False   # up to thousands of writes a day: enable the ones you watch
        sensors_cache[entity_id] = sensor
        new_sensors.append(sensor)


def things_with_sensors(hass):
    """The things that have their per-thing sensors now."""
    suffix = "_" + SENSOR_KINDS[0][0]
    return [eid[len("sensor."):-len(suffix)] for eid in (hass.data.get("pitterpatter_sensors") or {})
            if eid.startswith("sensor.") and eid.endswith(suffix)]


def thing_of_unique_id(unique_id):
    """The thing slug behind a per-thing PitterPatter unique_id, else None."""
    # A room's occupancy sensor is pitterpatter_room_occupancy_<floor>_<room>: read
    # as a pitterpatter_room sensor, the prune took 21 rooms for untracked things.
    if not unique_id or unique_id.startswith(("pitterpatter_room_occupancy_", "pitterpatter_room_people_")):
        return None
    if unique_id.startswith("pitterpatter_release_"):    # its Release button (button.py)
        return unique_id[len("pitterpatter_release_"):] or None
    for suffix, _label in EVERY_KIND:
        if unique_id.startswith(suffix + "_"):
            return unique_id[len(suffix) + 1:]
    return None


def _pitterpatter_device(hass, dev_reg, thing):
    """The ``<thing>`` device, looked up the way the running core wants.

    2026.9 deprecates async_get_device(identifiers=...) in favour of the
    per-config-entry lookup; older cores only have the former.
    """
    identifier = ("pitterpatter", thing)
    by_identifier = getattr(dev_reg, "async_get_device_by_identifier", None)
    entries = getattr(getattr(hass, "config_entries", None), "async_entries", None)
    if by_identifier is not None and entries is not None:
        for entry in entries("pitterpatter"):
            device = by_identifier(identifier, entry.entry_id)
            if device is not None:
                return device
        return None
    return dev_reg.async_get_device(identifiers={identifier})


def _remove_pitterpatter_device(hass, thing):
    """Drop the ``<thing>`` device once none of its entities remain."""
    dev_reg = dr.async_get(hass)
    device = _pitterpatter_device(hass, dev_reg, thing)
    if device is None:
        return False
    ent_reg = er.async_get(hass)
    if any(e.device_id == device.id for e in ent_reg.entities.values()):
        return False
    dev_reg.async_remove_device(device.id)
    return True


def _remove_sensor(hass, entity_id, unique_id):
    """Its cache object, registry entry (which may have been renamed) and state. -> whether it had an entry"""
    (hass.data.get("pitterpatter_sensors") or {}).pop(entity_id, None)
    ent_reg, states = er.async_get(hass), getattr(hass, "states", None)
    own = ent_reg.async_get_entity_id("sensor", "pitterpatter", unique_id)
    if own is not None:
        entity_id = own
        ent_reg.async_remove(own)
    elif ent_reg.async_get(entity_id) is not None:
        return False   # another integration's now
    if getattr(states, "get", None) is not None and world.state(hass, entity_id) is not None:
        states.async_remove(entity_id)
    return own is not None


def drop_unset_floor_sensors(hass):
    """Take away the floor sensors (floor_kinds) of a thing that is set to have them no more, and the answers' counts with the shadow.
    Each cycle, whether anything is heard or not."""
    sensors_cache = hass.data.get("pitterpatter_sensors")
    if sensors_cache is None:
        return
    layout = get_layout(hass)
    if SHADOW_ANSWERS_ENTITY_ID in sensors_cache and not shadow.is_on(layout):
        _remove_sensor(hass, SHADOW_ANSWERS_ENTITY_ID, "pitterpatter_shadow_answers")
    for suffix, _label in FLOOR_KINDS:
        for entity_id in [e for e in sensors_cache if e.endswith("_" + suffix)]:
            thing = entity_id[len("sensor."):-len(suffix) - 1]
            if suffix not in dict(floor_kinds(layout, thing)):
                _remove_sensor(hass, entity_id, f"{suffix}_{thing}")


def _ensure_shadow_answers(hass, sensors_cache, new_sensors):
    if SHADOW_ANSWERS_ENTITY_ID not in sensors_cache and shadow.is_on(get_layout(hass)):
        sensors_cache[SHADOW_ANSWERS_ENTITY_ID] = answers = PitterPatterShadowAnswersSensor()
        new_sensors.append(answers)


@callback
def remove_sensors_for_things(hass, things, reason="untracked"):
    """Remove the PitterPatter sensors and device of each thing in ``things``.

    Cache object, registry entry, state and the per-thing device all go.
    Called from the Things page's untrack (ws bermuda/track with ``remove``)
    and from the reconcile below. Removing the registry entry makes HA retire
    the live entity too, so this is the whole cleanup. Returns the number of
    registry entries removed.
    """
    things = [t for t in things if t]
    if not things:
        return 0
    from . import _shadow_floor  # noqa: PLC0415 - it imports this module
    ent_reg = er.async_get(hass)
    removed = 0
    for thing in things:
        _shadow_floor.feedback.forget(thing)   # the next one of that name is not asked about by what was said of this one
        removed += sum(_remove_sensor(hass, f"sensor.{thing}_{suffix}", f"{suffix}_{thing}") for suffix, _label in EVERY_KIND)
        # Its Release button (button.py) goes with it, found by unique_id: it may have been renamed. So does what an add-on has on its device.
        device = _pitterpatter_device(hass, dr.async_get(hass), thing)
        (hass.data.get("pitterpatter_buttons") or {}).pop(thing, None)
        for entry in [e for e in ent_reg.entities.values()
                      if (e.platform == "pitterpatter" and e.unique_id == f"pitterpatter_release_{thing}")
                      or (device is not None and e.device_id == device.id and e.platform.startswith("pitterpatter_"))]:
            ent_reg.async_remove(entry.entity_id)
            removed += 1
        _remove_pitterpatter_device(hass, thing)
    _LOGGER.info("Removed the PitterPatter sensors of %d %s thing(s): %s", len(things), reason, ", ".join(things))
    return removed


@callback
def prune_sensors_for_untracked(hass, tracked):
    """Reconcile PitterPatter's sensors against the set of things Bermuda reports.

    ``tracked`` must be Bermuda's FULL tracked set (never the things heard
    this cycle: a phone that is out for the day is still tracked). Anything
    PitterPatter still carries for a device outside it is an orphan: a device
    untracked while HA was down, or before this reconcile existed, whose
    four sensors would otherwise sit in the registry as ``unavailable``
    forever. Two safety rails: an empty set never prunes (a Bermuda reload
    can report nothing for a moment), and a set has to be reported twice in
    a row before it is acted on, so a single odd answer changes nothing.
    Cheap in steady state: one set comparison per cycle, the registry is
    only scanned when the tracked set changed.
    """
    if not tracked:
        return 0
    tracked = frozenset(tracked)
    if hass.data.get("pitterpatter_pruned_for") == tracked:
        return 0
    seen = hass.data.get("pitterpatter_prune_candidate")
    if seen != tracked:
        hass.data["pitterpatter_prune_candidate"] = tracked
        return 0
    ent_reg = er.async_get(hass)
    stale = set()
    for entry in list(ent_reg.entities.values()):
        if entry.platform != "pitterpatter" or entry.entity_id in GLOBAL_ENTITY_IDS:
            continue
        thing = thing_of_unique_id(entry.unique_id)
        if thing is not None and thing not in tracked:
            stale.add(thing)
    for entity_id, sensor in list((hass.data.get("pitterpatter_sensors") or {}).items()):
        if entity_id in GLOBAL_ENTITY_IDS:
            continue
        thing = thing_of_unique_id(getattr(sensor, "unique_id", None))
        if thing is not None and thing not in tracked:
            stale.add(thing)
    removed = remove_sensors_for_things(hass, sorted(stale), reason="no longer tracked") if stale else 0
    hass.data["pitterpatter_pruned_for"] = tracked
    return removed


def is_legacy_pitterpatter_entity_id(entity_id):
    """Detect old duplicated-name entity IDs like sensor.name_name_pitterpatter_floor."""
    if not entity_id.startswith("sensor.") or "_pitterpatter_" not in entity_id:
        return False

    if not entity_id.endswith(("_pitterpatter_floor", "_pitterpatter_zone", "_pitterpatter_room")):
        return False

    object_id = entity_id.replace("sensor.", "")
    base_name = object_id.rsplit("_pitterpatter_", 1)[0]
    parts = base_name.split("_")

    # Legacy format duplicates the full object id: <name>_<name>
    if len(parts) % 2 != 0:
        return False

    half = len(parts) // 2
    return parts[:half] == parts[half:]

def get_filtered_entities(hass):
    """Tracked-device slugs from Bermuda's per-scanner distance sensors.

    Only entities from the `bermuda` integration count. Other integrations also
    expose `_distance_to_` sensors (e.g. an ESPHome mmWave presence sensor's
    `..._distance_to_detection_object`); those aren't things and must not get
    PitterPatter zone/floor sensors or a device.
    """
    # Prefer what Bermuda says it is TRACKING over what happens to have an
    # entity. Bermuda ships its per-scanner distance entities disabled, so a
    # states scan finds none of them and PitterPatter would create no per-thing
    # sensors at all. The API answer is the same set, minus that dependency.
    tracked = bermuda_source.async_get_tracked_device_prefixes(hass)
    if tracked is not None:
        return sorted(tracked)

    ent_reg = er.async_get(hass)
    filtered = set()
    for eid in world.entity_ids(hass, "sensor", "_distance_to_"):
        entry = ent_reg.async_get(eid)
        if entry is None or entry.platform != "bermuda":
            continue
        filtered.add(eid.replace("sensor.", "").split("_distance_to_")[0])
    return list(filtered)

class CustomDistanceSensor(SensorEntity, RestoreEntity):
    # Pushed by the positioning cycle; there is nothing for Home Assistant to poll.
    _attr_should_poll = False

    # last_heard and the fit quality (rms, confidence, nearest proxy) move
    # every cycle a thing is heard. Left out of the recorder's attribute rows
    # so a day of them does not fill the database with copies of attributes
    # that differ only by a timestamp or a centimetre; presence is kept, it is
    # the one automations and history care about. trail_d is a robot's whole
    # task as path data: tens of KB on a long clean, and a state whose
    # attributes pass ~16 KB makes the recorder drop ALL of them with a
    # warning. The dashboard reads it live off the state; nothing needs it
    # written down.
    _unrecorded_attributes = frozenset({"last_heard", "trail_d", *FIT_ATTRIBUTES})

    # Set by update_pitterpatter_sensor_state: "unknown" alone cannot tell a seed
    # state from a cycle that found nothing.
    _updated = False

    """A representation of a custom sensor"""
    def __init__(self, name, unique_id, entity_id, device_key=None, via_device=None, attrs=None, device_name=None, model=None):
        self._name = name
        self._unique_id = unique_id
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._state = "unknown"
        self._attrs = dict(attrs) if attrs else {}
        self.entity_id = entity_id
        # Group each tracked device's PitterPatter sensors under their own device rather
        # than one shared bucket. All four sensors for
        # a tracked device share the same identifier, so they land together, and
        # via_device nests that device under its source device.
        if device_key:
            self._attr_device_info = DeviceInfo(
                identifiers={("pitterpatter", device_key)},
                # A person is only PitterPatter's: just their name, so HA shows "David Coulson Room".
                name=device_name or device_key,
                manufacturer="PitterPatter",
                model=model or "Tracked thing",
                # "Visit" on the device page opens the PitterPatter panel.
                configuration_url="homeassistant://pitterpatter",
                # Left out when unknown: None would undo a link made on an earlier run.
                **({"via_device_id": via_device} if via_device else {}),
            )

    async def async_added_to_hass(self):
        """Keep the last known state over a restart instead of reading
        unknown until the first positioning cycle (about 10 s)."""
        await super().async_added_to_hass()
        if self._updated:
            return  # a cycle already ran while the entity was pending; its result (even unknown) wins
        if self.unique_id.startswith(tuple(suffix for suffix, _label in FLOOR_KINDS)):
            return  # a check says what is so now, or nothing
        last = await world.last_state(self)
        if last is not None and last.state not in ("unknown", "unavailable"):
            self._state = last.state
            self._attrs = dict(last.attributes)

    @property
    def name(self):
        return self._name

    @property
    def unique_id(self):
        return self._unique_id

    @property
    def state(self):
        return self._state

    @property
    def extra_state_attributes(self):
        # Used by the spot sensor to carry "room"; empty for the rest.
        return self._attrs

class PitterPatterBatterySensor(CustomDistanceSensor):
    """A tag's battery level from its adverts (tag_battery), on the thing's device."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        try:
            return int(float(self._state))
        except (TypeError, ValueError):   # unknown until read, or restored as such
            return None

    @property
    def state(self):
        return self.native_value


@world.reads("registry.battery")
def _registered_battery(hass, thing):
    """The entity id of a thing's battery sensor made on an earlier run, or None. Asked per thing, so that a recording
    names none that is tracked no more."""
    return er.async_get(hass).async_get_entity_id("sensor", "pitterpatter", f"{BATTERY_KIND[0]}_{thing}")


def _battery_sensor(hass, thing):
    return PitterPatterBatterySensor(f"{thing} {BATTERY_KIND[1]}", f"{BATTERY_KIND[0]}_{thing}",
                                f"sensor.{thing}_{BATTERY_KIND[0]}", thing, find_bermuda_via_device(hass, thing))


@callback
def publish_tag_batteries(hass, levels):
    """Write each thing's battery level ({slug: %}), making its sensor the first time."""
    sensors_cache = hass.data.get("pitterpatter_sensors")
    add_entities = hass.data.get("pitterpatter_add_entities")
    if sensors_cache is None:
        return
    new = []
    for thing, pct in levels.items():
        entity_id = f"sensor.{thing}_{BATTERY_KIND[0]}"
        if entity_id not in sensors_cache and add_entities is not None:
            sensor = _battery_sensor(hass, thing)
            sensor._state, sensor._updated = pct, True   # fresher than whatever it would restore
            sensors_cache[entity_id] = sensor
            new.append(sensor)
        else:
            from . import update_pitterpatter_sensor_state  # noqa: PLC0415 - the package imports this platform
            update_pitterpatter_sensor_state(hass, entity_id, pct)
    if new:
        add_entities(new)


class PitterPatterPeopleHomeSensor(SensorEntity):
    # Pushed by the positioning cycle; there is nothing for Home Assistant to poll.
    _attr_should_poll = False

    """How many people PitterPatter hears in the house: those whose things are
    here or quiet (rooms.people_home). ``home`` and ``away`` list them."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:home-account"

    def __init__(self):
        self._attr_name = "People Home"
        self._attr_unique_id = "pitterpatter_people_home"
        self.entity_id = PEOPLE_HOME_ENTITY_ID
        self._state = None
        self._attrs = {"home": [], "away": []}
        self._attr_device_info = DeviceInfo(
            identifiers={("pitterpatter", "pitterpatter_system")},
            name="PitterPatter",
            manufacturer="PitterPatter",
            model="System",
        )

    @property
    def native_value(self):
        return self._state

    @property
    def extra_state_attributes(self):
        return self._attrs


class PitterPatterHouseholdFloorSensor(PitterPatterPeopleHomeSensor):
    """The one floor everyone at home is on, else ``mixed``, ``unknown`` or
    ``away`` (rooms.household_floor): "everyone has gone upstairs"."""

    _attr_state_class = None
    _attr_icon = "mdi:home-floor-a"

    def __init__(self):
        super().__init__()
        self._attr_name = "Household Floor"
        self._attr_unique_id = "pitterpatter_household_floor"
        self.entity_id = HOUSEHOLD_FLOOR_ENTITY_ID
        self._attrs = {"floors": {}, "unplaced": []}


class PitterPatterHabitPausesSensor(PitterPatterPeopleHomeSensor):
    """How many habit pauses are running (pitterpatter.pause_habits); ``pauses`` lists each
    one's end and what it covers, ``until`` is when the last one ends."""

    _attr_icon = "mdi:calendar-remove"

    def __init__(self):
        super().__init__()
        self._attr_name = "Habit Pauses"
        self._attr_unique_id = "pitterpatter_habit_pauses"
        self.entity_id = HABIT_PAUSES_ENTITY_ID
        self._attrs = {"pauses": [], "until": None}


class PitterPatterShadowAnswersSensor(PitterPatterPeopleHomeSensor):
    """How often the shadow floor asked (pitterpatter_shadow_disagrees); the attributes count the answers by who was right."""

    _attr_icon = "mdi:scale-balance"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self):
        super().__init__()
        self._attr_name = "Shadow Answers"
        self._attr_unique_id = "pitterpatter_shadow_answers"
        self.entity_id = SHADOW_ANSWERS_ENTITY_ID
        self._attrs = {}


class PitterPatterAccuracySensor(SensorEntity):
    # Pushed by the positioning cycle; there is nothing for Home Assistant to poll.
    _attr_should_poll = False

    """Receiver self-localization accuracy (CEP95 in metres), a global diagnostic.

    Its value is pushed by the backend loop (update_pitterpatter_sensor_state sets
    ``_state`` -> native_value); None reads as "unknown" until the first solve.
    """

    _attr_native_unit_of_measurement = "m"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:target"

    def __init__(self):
        self._attr_name = "Position Accuracy"
        self._attr_unique_id = "pitterpatter_position_accuracy"
        self.entity_id = ACCURACY_ENTITY_ID
        self._state = None
        self._attrs = {}
        self._attr_device_info = DeviceInfo(
            identifiers={("pitterpatter", "pitterpatter_system")},
            name="PitterPatter",
            manufacturer="PitterPatter",
            model="System",
        )

    @property
    def native_value(self):
        return self._state

    @property
    def extra_state_attributes(self):
        return self._attrs


@callback
def ensure_sensors_for_things(hass, things):
    """Create the sensors of any thing in ``things`` that has none yet.

    Called from the positioning loop with the things Bermuda reports, so
    a device added to Bermuda after setup gets its zone/floor sensors on the
    next cycle. O(things) dictionary lookups in steady state; the registry
    is only touched when something is actually missing.
    """
    sensors_cache = hass.data.get("pitterpatter_sensors")
    add_entities = hass.data.get("pitterpatter_add_entities")
    if sensors_cache is None or add_entities is None:
        return
    new_sensors = []
    for entity in things:
        ensure_sensors_for_entity(hass, entity, sensors_cache, new_sensors)
    _ensure_shadow_answers(hass, sensors_cache, new_sensors)
    from .button import ensure_release_buttons  # noqa: PLC0415
    ensure_release_buttons(hass, things)
    if new_sensors:
        _LOGGER.info("Creating PitterPatter sensors for %d thing(s) added since setup", len(new_sensors) // len(SENSOR_KINDS) or 1)
        add_entities(new_sensors, update_before_add=True)
        normalize_pitterpatter_registry_entity_ids_from_cache(hass)


@callback
def ensure_person_sensors(hass, people, pets=()):
    """Create the location sensors of any owner (a person.* entity) that has none yet.

    sensor.<person>_pitterpatter_person_location / _room / _floor (a pet's are
    sensor.<pet>_pitterpatter_pet_location / _room / _floor), grouped under a
    PitterPatter device for the person. "_person_" keeps them apart from a thing
    that shares the person's name (Meg the cat is person.meg and her tag meg).
    The device is named for them ("Meg") and ``pets`` - the person
    ids that are pets - get a pet's model rather than a person's.
    """
    from .persons import PERSON_SENSOR_KINDS, device_model, sensor_entity_id  # noqa: PLC0415

    sensors_cache = hass.data.get("pitterpatter_sensors")
    add_entities = hass.data.get("pitterpatter_add_entities")
    if sensors_cache is None or add_entities is None:
        return
    new_sensors = []
    for person in people:
        slug = person.split(".", 1)[1]
        for suffix, label in PERSON_SENSOR_KINDS:
            entity_id = sensor_entity_id(slug, suffix, person in pets)
            if entity_id in sensors_cache:
                continue
            other = sensor_entity_id(slug, suffix, person not in pets)
            if other in sensors_cache:
                # Was a person's, now a pet's (or back): same sensor, new id.
                sensor = sensors_cache.pop(other)
                try:
                    er.async_get(hass).async_update_entity(other, new_entity_id=entity_id)
                except ValueError:
                    continue
                sensors_cache[entity_id] = sensor
                continue
            name = (world.state(hass, person).attributes.get("friendly_name") if world.state(hass, person) else None) or slug
            sensor = CustomDistanceSensor(f"{name} {label}", f"{suffix}_{slug}", entity_id, f"person_{slug}",
                                          attrs={"via": None}, device_name=name, model=device_model(person in pets))
            sensors_cache[entity_id] = sensor
            new_sensors.append(sensor)
    if new_sensors:
        _LOGGER.info("Creating PitterPatter location sensors for %d person(s)", len(new_sensors) // len(PERSON_SENSOR_KINDS) or 1)
        add_entities(new_sensors, update_before_add=True)
        # An existing registry entry keeps its old id (sensor.fry_pitterpatter_person_*): move a pet's.
        normalize_pitterpatter_registry_entity_ids_from_cache(hass)


@callback
def prune_person_sensors(hass, people):
    """Remove the location sensors of anyone who no longer owns a thing.

    ``people`` are the person.* entity ids that still own something. Cache
    object, registry entry, state and the person's PitterPatter device all go,
    the same way a thing's do in remove_sensors_for_things.
    """
    from .persons import PERSON_SENSOR_KINDS  # noqa: PLC0415

    keep = {p.split(".", 1)[1] for p in people}
    sensors_cache = hass.data.get("pitterpatter_sensors") or {}
    ent_reg = er.async_get(hass)
    gone = set()
    for entry in list(ent_reg.entities.values()):
        if entry.platform != "pitterpatter" or not isinstance(entry.unique_id, str):
            continue
        # A Slept In sensor here was handed back by the add-on that made it, and waits for that one while its owner is there.
        for suffix in (*(suffix for suffix, _label in PERSON_SENSOR_KINDS), "pitterpatter_person_sleep"):
            if entry.unique_id.startswith(suffix + "_") and entry.unique_id[len(suffix) + 1:] not in keep:
                gone.add(entry.unique_id[len(suffix) + 1:])
                sensors_cache.pop(entry.entity_id, None)
                ent_reg.async_remove(entry.entity_id)
    for slug in gone:
        _remove_pitterpatter_device(hass, f"person_{slug}")
    if gone:
        _LOGGER.info("Removed the PitterPatter location sensors of %d person(s) who own nothing now", len(gone))
    return len(gone)


def cleanup_legacy_pitterpatter_entities(hass):
    """Remove old duplicated-name PitterPatter entities from entity registry."""
    entity_registry = er.async_get(hass)
    stale_entities = [
        entry.entity_id
        for entry in entity_registry.entities.values()
        # By its id alone it also took another integration's entity, and a kept sensor the user had renamed so.
        if is_legacy_pitterpatter_entity_id(entry.entity_id) and entry.platform == "pitterpatter"
        and f"sensor.{entry.unique_id}" not in _KEPT_ENTITY_IDS
    ]

    for entity_id in stale_entities:
        _LOGGER.info("Removing legacy PitterPatter entity: %s", entity_id)
        entity_registry.async_remove(entity_id)

    cleanup_legacy_pitterpatter_states(hass)


def cleanup_legacy_pitterpatter_states(hass):
    """Remove lingering legacy states from the state machine."""
    legacy_state_ids = [
        entity_id
        for entity_id in world.entity_ids(hass, "sensor", "_pitterpatter_")
        # One still in the registry is an entry the clean-up above keeps: its state is not ours to remove.
        if is_legacy_pitterpatter_entity_id(entity_id) and er.async_get(hass).async_get(entity_id) is None
    ]
    for entity_id in legacy_state_ids:
        _LOGGER.info("Removing legacy PitterPatter state: %s", entity_id)
        hass.states.async_remove(entity_id)


def _rename_registry_entities(hass, expected_by_uid, what):
    """Rename every registry entry whose unique_id maps to another entity_id.
    If the target id is blocked by a stale entry, remove the old one; it is
    recreated under the right id on the next add."""
    if not expected_by_uid:
        return
    entity_registry = er.async_get(hass)
    for entry in list(entity_registry.entities.values()):
        expected_entity_id = expected_by_uid.get(entry.unique_id) if entry.entity_id.startswith("sensor.") else None   # a binary_sensor may share a unique id
        if expected_entity_id and entry.entity_id != expected_entity_id:
            _LOGGER.info("%s of PitterPatter entity_id from %s to %s", what, entry.entity_id, expected_entity_id)
            try:
                entity_registry.async_update_entity(entry.entity_id, new_entity_id=expected_entity_id)
            except ValueError:
                _LOGGER.info("Removing conflicting PitterPatter registry entity: %s", entry.entity_id)
                entity_registry.async_remove(entry.entity_id)


def restore_toybox_entity_ids(hass):
    """Give a renamed registry entry the core once made for one of Pets Toybox's sensors its fixed id back, as every
    setup did while the core made them: the add-on takes the entry over as it is, and its cards read the fixed ids.
    Never at another entry's cost: with the fixed id taken it stays renamed."""
    entity_registry = er.async_get(hass)
    for fixed in TOYBOX_ENTITY_IDS:
        entity_id = entity_registry.async_get_entity_id("sensor", "pitterpatter", fixed.removeprefix("sensor."))
        if entity_id and entity_id != fixed and entity_registry.async_get(fixed) is None:
            try:
                entity_registry.async_update_entity(entity_id, new_entity_id=fixed)
                _LOGGER.info("PitterPatter entity_id %s is %s again, for PitterPatter: Pets Toybox", entity_id, fixed)
            except ValueError as err:   # a state of that id without a registry entry
                _LOGGER.info("%s keeps its id, %s is not free: %s", entity_id, fixed, err)


def normalize_pitterpatter_registry_entity_ids(hass, entities):
    """Ensure PitterPatter registry entries use stable non-legacy entity_id by unique_id."""
    expected_by_uid = {}
    for entity in entities:
        for suffix, _label in (*SENSOR_KINDS, *FLOOR_KINDS):
            expected_by_uid[f"{suffix}_{entity}"] = f"sensor.{entity}_{suffix}"
    _rename_registry_entities(hass, expected_by_uid, "Migration")


def normalize_pitterpatter_registry_entity_ids_from_cache(hass):
    """Normalize PitterPatter entity_ids using the in-memory sensor cache unique_ids."""
    expected_by_uid = {}
    for expected_entity_id, sensor in hass.data.get("pitterpatter_sensors", {}).items():
        uid = getattr(sensor, "unique_id", None)
        if uid and expected_entity_id.startswith("sensor."):
            expected_by_uid[uid] = expected_entity_id
    _rename_registry_entities(hass, expected_by_uid, "Post-add migration")

@world.pushes("bermuda_updated")
def _bermuda_updated(hass):
    """Bermuda has new readings: give a newly tracked device its sensors."""
    sensors_cache = hass.data.get("pitterpatter_sensors")
    if sensors_cache is None:
        return  # unloading/reloading
    # Cheap guard: only do the (registry-walking) discovery when the set of
    # tracked devices has actually changed.
    tracked = bermuda_source.async_get_tracked_device_prefixes(hass)
    if tracked is None or tracked == hass.data.get("pitterpatter_known_things"):
        return
    hass.data["pitterpatter_known_things"] = set(tracked)

    new_sensors = []
    for entity in sorted(tracked):
        ensure_sensors_for_entity(hass, entity, sensors_cache, new_sensors)
    from .button import ensure_release_buttons  # noqa: PLC0415
    ensure_release_buttons(hass, sorted(tracked))
    if new_sensors:
        hass.data["pitterpatter_add_entities"](new_sensors, update_before_add=True)
        normalize_pitterpatter_registry_entity_ids_from_cache(hass)


@world.tick("platform.sensor")
async def async_setup_entry(hass, config_entry, async_add_entities):
    """Set dynamic sensors based on the filtered entities"""
    _LOGGER.info("async_setup_entry in sensor.py has been called")
    
    if "pitterpatter_sensors" not in hass.data:
        hass.data["pitterpatter_sensors"] = {}

    cleanup_legacy_pitterpatter_entities(hass)
    restore_toybox_entity_ids(hass)
    migrate_renamed_sensor_kinds(hass)

    known = bermuda_source.async_get_tracked_device_prefixes(hass)   # once: what is made and what is cleaned up go by one answer
    entities = sorted(set(get_filtered_entities(hass) if known is None else known) | {t for t, vac in robots.robot_vacuums(get_layout(hass)) if world.in_registry(er.async_get(hass), vac)})
    _LOGGER.info(f"Creating sensors for entities: {entities}")
    normalize_pitterpatter_registry_entity_ids(hass, entities)

    expected_entity_ids = set()
    for entity in entities:
        for suffix, _label in (*SENSOR_KINDS, BATTERY_KIND, *floor_kinds(get_layout(hass), entity)):
            expected_entity_ids.add(f"sensor.{entity}_{suffix}")

    # Remove stale PitterPatter registry entries that are no longer expected.
    # A person's sensors are not a thing's and are pruned by
    # prune_person_sensors; swept here, every setup deleted them and the
    # user's name, area and disabled flag with them.
    from .persons import PERSON_SENSOR_KINDS  # noqa: PLC0415
    # Not a thing's: the people's sensors and trackers, and the rooms' occupancy. The nights' sensors are PitterPatter: People's
    # and PitterPatter: Pets', which take over the entries they find here.
    person_prefixes = tuple(f"{suffix}_" for suffix, _label in PERSON_SENSOR_KINDS) + ("pitterpatter_person_sleep_", "pitterpatter_person_tracker_")
    room_prefixes = ("pitterpatter_room_occupancy_", "pitterpatter_room_people_", "pitterpatter_spot_occupancy_", "pitterpatter_spot_people_", "pitterpatter_class_occupancy_","pitterpatter_floor_occupancy_", "pitterpatter_floor_people_occupancy_", "pitterpatter_house_occupancy", "pitterpatter_house_people_occupancy")
    force_prefix = "pitterpatter_room_force_"     # the rooms' force switches (switch.py)
    # The things' Release buttons (button.py), renamed or not; an untracked thing's goes in prune_sensors_for_untracked.
    release_prefix = "pitterpatter_release_"
    entity_registry = er.async_get(hass)
    # A vacuum lined up with a floor that Home Assistant does not have now gets no sensors, but keeps their
    # registry entries, renamed or not, with what the user set on them. Not one whose lining up has no fit now.
    away = set(robots.robot_things(get_layout(hass))) - set(entities)
    kept = _KEPT_ENTITY_IDS if shadow.is_on(get_layout(hass)) else _KEPT_ENTITY_IDS - {SHADOW_ANSWERS_ENTITY_ID}
    # Bermuda's own answer: it reports nothing for a moment while it reloads, and None when it could not load.
    if known:
        stale_pitterpatter_ids = [
            entry.entity_id
            for entry in entity_registry.entities.values()
            if entry.platform == "pitterpatter" and entry.entity_id not in expected_entity_ids
            and entry.entity_id not in kept  # keep the global sensors
            and not (away and thing_of_unique_id(entry.unique_id) in away)
            # One the user renamed: a global one gets its fixed id back below, with everything set on its registry entry.
            and not (entry.entity_id.startswith("sensor.") and f"sensor.{entry.unique_id}" in kept)
            and not (isinstance(entry.unique_id, str) and (
                entry.unique_id.startswith(person_prefixes)
                or (entry.unique_id.startswith(room_prefixes) and entry.entity_id.startswith("binary_sensor."))
                or (entry.unique_id.startswith(force_prefix) and entry.entity_id.startswith("switch."))
                or (entry.unique_id.startswith(release_prefix) and entry.entity_id.startswith("button."))
                # Once the core's own: PitterPatter: Calibration takes the entry over, with what the user set on it.
                or (entry.unique_id == "pitterpatter_calibrating" and entry.entity_id.startswith("binary_sensor."))))
        ]
        for entity_id in stale_pitterpatter_ids:
            _LOGGER.info("Removing stale PitterPatter registry entity: %s", entity_id)
            entity_registry.async_remove(entity_id)

    # Kept so the positioning loop can create sensors for a thing that
    # appears AFTER setup (a device added in Bermuda while HA runs): with
    # Bermuda's distance entities disabled, the state listener below never
    # sees such a device, and it would be positioned but have no sensors
    # until the next restart.
    hass.data["pitterpatter_add_entities"] = async_add_entities

    new_sensors = []
    # The global accuracy diagnostic (once), before the per-thing sensors.
    if ACCURACY_ENTITY_ID not in hass.data["pitterpatter_sensors"]:
        accuracy = PitterPatterAccuracySensor()
        hass.data["pitterpatter_sensors"][ACCURACY_ENTITY_ID] = accuracy
        new_sensors.append(accuracy)
    if PEOPLE_HOME_ENTITY_ID not in hass.data["pitterpatter_sensors"]:
        people_home = PitterPatterPeopleHomeSensor()
        hass.data["pitterpatter_sensors"][PEOPLE_HOME_ENTITY_ID] = people_home
        new_sensors.append(people_home)
    if HOUSEHOLD_FLOOR_ENTITY_ID not in hass.data["pitterpatter_sensors"]:
        household = PitterPatterHouseholdFloorSensor()
        hass.data["pitterpatter_sensors"][HOUSEHOLD_FLOOR_ENTITY_ID] = household
        new_sensors.append(household)
    if HABIT_PAUSES_ENTITY_ID not in hass.data["pitterpatter_sensors"]:
        pauses = PitterPatterHabitPausesSensor()
        hass.data["pitterpatter_sensors"][HABIT_PAUSES_ENTITY_ID] = pauses
        new_sensors.append(pauses)
    _ensure_shadow_answers(hass, hass.data["pitterpatter_sensors"], new_sensors)
    for entity in entities:
        ensure_sensors_for_entity(hass, entity, hass.data["pitterpatter_sensors"], new_sensors)
    # A battery sensor already made comes back now, with its last level, not at the tag's next advert:
    # a dead tag never sends one.
    batteries = {entity_id: thing for thing in entities if (entity_id := _registered_battery(hass, thing))}
    # In the registry's order; a replay has no registry, only the answers.
    for entity_id in [e for e in entity_registry.entities if e in batteries] or batteries:
        if entity_id not in hass.data["pitterpatter_sensors"]:
            sensor = _battery_sensor(hass, batteries[entity_id])
            hass.data["pitterpatter_sensors"][sensor.entity_id] = sensor
            new_sensors.append(sensor)

    if new_sensors:
        async_add_entities(new_sensors, update_before_add=True)
        normalize_pitterpatter_registry_entity_ids_from_cache(hass)

    from . import note_exit_door  # noqa: PLC0415 - the package imports this platform

    @callback
    def state_changed_listener(event):
        """Create PitterPatter sensors when a NEW distance sensor appears.

        This is bound to the GLOBAL state bus, so it fires for every entity's
        every state change in all of HA (the busiest event there is). It must be
        O(1) for the overwhelming majority of those events. Only a newly-ADDED
        ``sensor.*_distance_to_*`` entity (``old_state`` is None) can introduce a
        new thing; the constant value-updates of existing distance sensors and
        every unrelated entity are skipped cheaply. Without this filter the
        handler ran a full states + entity-registry scan on every state change
        and stalled the event loop (issue #51).
        """
        sensors_cache = hass.data.get("pitterpatter_sensors")
        if sensors_cache is None:
            # Integration is unloading/reloading; ignore late state events.
            return

        entity_id = event.data.get("entity_id") or ""
        note_exit_door(entity_id, event.data.get("new_state"))   # a set lookup for all but outside doors
        if "_distance_to_" not in entity_id or event.data.get("old_state") is not None:
            return

        new_entities = get_filtered_entities(hass)
        new_sensors = []

        for entity in new_entities:
            ensure_sensors_for_entity(hass, entity, sensors_cache, new_sensors)

        if new_sensors:
            async_add_entities(new_sensors, update_before_add=True)
            normalize_pitterpatter_registry_entity_ids_from_cache(hass)

    old_unsub = hass.data.pop("pitterpatter_state_listener_unsub", None)
    if old_unsub:
        old_unsub()
    hass.data["pitterpatter_state_listener_unsub"] = hass.bus.async_listen("state_changed", state_changed_listener)

    # The state_changed hook above can only spot a new thing when a distance
    # ENTITY appears. With those entities disabled none ever appears, so a
    # device newly tracked in Bermuda would never get PitterPatter sensors. Subscribe to
    # Bermuda's coordinator as well - it is a plain DataUpdateCoordinator, so
    # this is its supported listener, not a bespoke event, and nothing crosses
    # the websocket.
    @callback
    def bermuda_updated():
        _bermuda_updated(hass)

    old_berm_unsub = hass.data.pop("pitterpatter_bermuda_listener_unsub", None)
    if old_berm_unsub:
        old_berm_unsub()
    old_retry_unsub = hass.data.pop("pitterpatter_bermuda_retry_unsub", None)
    if old_retry_unsub:
        old_retry_unsub()  # a pending retry from before a reload would subscribe twice

    @callback  # without it async_call_later runs the retry on a worker thread
    def _try_subscribe(_now=None):
        """Attach to Bermuda's coordinator, retrying until it exists.

        PitterPatter and Bermuda both load at startup and the order is not guaranteed.
        If Bermuda's config entry is not ready when this platform sets up,
        async_subscribe returns None - and without a retry PitterPatter would sit with
        no per-thing sensors forever, because the state_changed hook it used
        to rely on never fires for disabled distance entities.
        """
        hass.data.pop("pitterpatter_bermuda_retry_unsub", None)
        if hass.data.get("pitterpatter_sensors") is None:
            return  # unloading/reloading; stop retrying
        unsub = bermuda_source.async_subscribe(hass, bermuda_updated)
        if unsub is None:
            hass.data["pitterpatter_bermuda_retry_unsub"] = async_call_later(hass, 30, _try_subscribe)
            return
        hass.data["pitterpatter_bermuda_listener_unsub"] = unsub
        # Deliberately NOT calling bermuda_updated() here. It ends in
        # async_add_entities, which must run on the event loop, and this
        # function can be reached from a non-loop context - doing so raised
        # "RuntimeError: loop ... is not the running loop" and left the
        # sensors uncreated. Bermuda's coordinator fires roughly once a
        # second, and that callback *is* on the loop, so the first discovery
        # pass happens a moment later through the normal path.

    _try_subscribe()


"""The one module that talks to Sextant's core, through hass.data["sextant"]["api"], fetched anew each time.

The names are those of the lift-radar plan: fit them to api.py here and nowhere else."""
from .const import PARENT

# What api.py must have. A core without it keeps doing radar itself and the add-on waits.
NEEDS = ("radar_floors", "room_polygons", "room_at", "in_no_go", "tuning", "fixes", "floor_frame", "state", "tick", "reads",
         "register_fix_adjuster", "on_forget", "on_floor_moved", "room_presence", "live_source", "push_live", "add_pin",
         "register_command", "release_entities")


def core(hass):
    """Sextant's interface while it is set up, else None."""
    return (hass.data.get(PARENT) or {}).get("api")


def usable(api) -> bool:
    return all(hasattr(api, name) for name in NEEDS)


def floors(hass):
    return core(hass).radar_floors()


def room_polygons(hass, floor):
    return core(hass).room_polygons(floor)


def room_at(hass, floor, x, y):
    return core(hass).room_at(floor, x, y)


def in_no_go(hass, floor, x, y):
    return core(hass).in_no_go(floor, x, y)


def tuning(hass, name):
    return core(hass).tuning(name)


def fixes(hass):
    return core(hass).fixes()


def floor_frame(hass, floor):
    return core(hass).floor_frame(floor)


def state(hass, entity_id):
    return core(hass).state(entity_id)


def room_presence(hass, rooms):
    # Also called while unloading, when Sextant may have been reloaded into a release without it.
    if (api := core(hass)) is not None and usable(api):
        api.room_presence(rooms)


def push_live(hass, payload):
    core(hass).push_live(payload)


async def add_pin(hass, entity, floor, x, y, **pin):
    return await core(hass).add_pin(entity, floor, x, y, **pin)


async def release_entities(hass, entity_ids):
    await core(hass).release_entities(entity_ids)


def register(api, keep, *, adjust_fix, forget, floor_moved, radar_targets, commands) -> None:
    """Give the core what it calls; ``keep`` takes each remover."""
    keep(api.register_fix_adjuster(adjust_fix))
    keep(api.on_forget(forget))
    keep(api.on_floor_moved(floor_moved))
    keep(api.live_source("radar_targets", radar_targets))
    for name, handler in commands.items():
        keep(api.register_command(name, handler))

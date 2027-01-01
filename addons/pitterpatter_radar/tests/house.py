"""A house for the add-on's tests: a stand-in for PitterPatter's interface, answered by the core's own functions, so the
add-on is tried against its real geometry and tuning. test_family.py holds it to api.py's signatures."""
import asyncio
import copy
import types

from shapely.geometry import Point

import pitterpatter
from conftest import make_hass
from pitterpatter_radar import engine
from pitterpatter_radar.const import MIN_PITTERPATTER

SPEC = {"name": "Office Presence", "range_entity": None, "targets": [
    {"x": "sensor.t1x", "y": "sensor.t1y", "speed": "sensor.t1s", "active": "binary_sensor.t1a"},
    {"x": "sensor.t2x", "y": "sensor.t2y", "speed": None, "active": None}]}
ROOM = [{"x": 0, "y": 0}, {"x": 1000, "y": 0}, {"x": 1000, "y": 1000}, {"x": 0, "y": 1000}]


def run(coro):
    return asyncio.run(coro)


def state(value, unit=None):
    return types.SimpleNamespace(state=str(value), attributes={"unit_of_measurement": unit} if unit else {})


class FakeCore:
    interface = 1
    release = MIN_PITTERPATTER

    async def take_over(self, domain, entry):
        """An install from before the rename: none here."""

    def __init__(self, hass, layout):
        self.hass, self.layout, self.version = hass, layout, 0
        self.tuned = {"mmwave_verify_s": 0.0}   # counted at once
        self.rows, self.frames, self.rooms, self.pushed, self.pins, self.released = [], {}, [], [], [], []
        self.adjusters, self.forgets, self.moves, self.commands, self.payloads = [], [], [], {}, []

    def sections(self, *names):
        return {} if self.layout is None else {n: copy.deepcopy(self.layout[n]) for n in names if n in self.layout}

    def layout_version(self):
        self.version += 1   # a new one each time: the tests change the layout in place
        return self.version

    def _polys(self, floor):
        return pitterpatter._floor_zone_polygons(self.hass, [{"entity": "_r", "data": self.layout}], "_r", floor)

    def room_polygons(self, floor):
        return [(name, poly, no_go) for name, poly, _buffer, no_go in self._polys(floor)]

    def room_at(self, floor, x, y):
        return pitterpatter.find_zone_for_point(self.hass, [{"entity": "_r", "data": self.layout}], "_r", floor, Point(x, y))

    def tuning(self, name):
        return self.tuned[name] if name in self.tuned else pitterpatter._tuning(self.layout, name)

    def fixes(self):
        return [dict(r) for r in self.rows]

    def floor_frame(self, floor):
        return self.frames.get(floor, 0), 0.0

    def state(self, entity_id):
        return self.hass.states.get(entity_id)

    def tap(self, kind, name, fn, **how):
        return fn

    def room_presence(self, addon, rooms):
        assert addon == "pitterpatter_radar"
        self.rooms.append(rooms)

    def push(self, *, radar_targets=None):
        self.pushed.append(radar_targets)

    async def add_pin(self, addon, entity, floor, x, y, *, source, since, frame):
        assert addon == "pitterpatter_radar"
        self.pins.append({"entity": entity, "floor": floor, "x": x, "y": y, "source": source, "since": since, "frame": frame})
        return True

    async def release_entities(self, entity_ids):
        self.released.append(list(entity_ids))

    def _keep(self, table, key, value):
        table[key] = value
        return lambda: table.pop(key, None) and None

    def register_hook(self, addon, kind, function):
        table = {"adjust_fix": self.adjusters, "forget": self.forgets, "floor_moved": self.moves, "floor_renamed": [], "payload": self.payloads}[kind]
        table.append(function)
        return lambda: table.remove(function) if function in table else None

    def register_command(self, name, handler):
        return self._keep(self.commands, name, handler)


def office(**floor):
    return {"floor": [{"name": "Office Floor", "scale": 100.0,
                       "zones": [{"entity_id": "Office", "poly": True, "cords": ROOM}],
                       "radars": [{"radar_id": "r1", "device_id": "dev1", "cords": {"x": 500.0, "y": 900.0}, "heading": 0.0}],
                       **floor}]}


def house(tmp_path, layout=None):
    """(hass, core, states): one radar at the foot of a 10 m office, with someone 1 m ahead of it, at (500, 800)."""
    hass = make_hass(tmp_path)
    states = {"sensor.t1x": state(0, "in"), "sensor.t1y": state(39.37, "in"), "sensor.t1s": state(0, "mph"),
              "binary_sensor.t1a": state("on")}
    hass.states = types.SimpleNamespace(get=states.get)
    core = FakeCore(hass, office() if layout is None else layout)
    hass.data["pitterpatter"] = {"api": core}
    engine.reset()
    engine._radar_specs_cache.update(at=10**12, specs={"dev1": dict(SPEC)})
    return hass, core, states


def fix(ent, raw, speed=0.0, robot=False, at=None, cls="phone", floor="Office Floor"):
    import time
    return {"ent": ent, "floor": floor, "raw": list(raw), "cords": list(raw), "updated": at or time.time(), "speed": speed,
            "robot": robot, "class": cls}



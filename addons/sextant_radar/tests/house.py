"""A house for the add-on's tests: Sextant's interface as plans/2026-12-27-lift-radar.md asks for it, answered by the
core's own functions where the core has them, so the add-on is tried against the core's real geometry and tuning."""
import asyncio
import types

from shapely.geometry import Point

import sextant
from conftest import make_hass
from sextant_radar import engine
from sextant_radar.const import MIN_SEXTANT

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
    release = MIN_SEXTANT

    def __init__(self, hass, layout):
        self.hass, self.layout = hass, layout
        self.tuned = {"mmwave_verify_s": 0.0}   # counted at once
        self.rows, self.frames, self.rooms, self.pushed, self.pins, self.released = [], {}, [], [], [], []
        self.adjusters, self.forgets, self.moves, self.commands, self.live = [], [], [], {}, {}

    def radar_floors(self):
        if self.layout is None:
            return None
        return [{"name": f["name"], "scale": f.get("scale"), "radars": [dict(r) for r in f.get("radars", [])],
                 "rooms": [{"name": z.get("entity_id"), "no_go": bool(z.get("no_go")), "hold_s": z.get("hold_s"),
                            "presence_entity": z.get("presence_entity")} for z in f.get("zones", [])]}
                for f in self.layout["floor"]]

    def _polys(self, floor):
        return sextant._floor_zone_polygons(self.hass, [{"entity": "_r", "data": self.layout}], "_r", floor)

    def room_polygons(self, floor):
        return [(name, poly, no_go) for name, poly, _buffer, no_go in self._polys(floor)]

    def room_at(self, floor, x, y):
        return sextant.find_zone_for_point(self.hass, [{"entity": "_r", "data": self.layout}], "_r", floor, Point(x, y))

    def in_no_go(self, floor, x, y):
        return sextant._point_in_no_go((x, y), self._polys(floor))

    def tuning(self, name):
        return self.tuned[name] if name in self.tuned else sextant._tuning(self.layout, name)

    def fixes(self):
        return [dict(r) for r in self.rows]

    def floor_frame(self, floor):
        return self.frames.get(floor, 0)

    def state(self, entity_id):
        return self.hass.states.get(entity_id)

    def tick(self, name, fn):
        return fn

    def reads(self, name, fn, default=None):
        return fn

    def room_presence(self, rooms):
        self.rooms.append(rooms)

    def push_live(self, payload):
        self.pushed.append(payload)

    async def add_pin(self, entity, floor, x, y, *, source, since, frame):
        self.pins.append({"entity": entity, "floor": floor, "x": x, "y": y, "source": source, "since": since, "frame": frame})
        return True

    async def release_entities(self, entity_ids):
        self.released.append(list(entity_ids))

    def _keep(self, table, key, value):
        table[key] = value
        return lambda: table.pop(key, None) and None

    def _add(self, callbacks, cb):
        callbacks.append(cb)
        return lambda: callbacks.remove(cb) if cb in callbacks else None

    def register_fix_adjuster(self, cb):
        return self._add(self.adjusters, cb)

    def on_forget(self, cb):
        return self._add(self.forgets, cb)

    def on_floor_moved(self, cb):
        return self._add(self.moves, cb)

    def live_source(self, name, snapshot):
        return self._keep(self.live, name, snapshot)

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
    hass.data["sextant"] = {"api": core}
    engine.reset()
    engine._radar_specs_cache.update(at=10**12, specs={"dev1": dict(SPEC)})
    return hass, core, states


def fix(ent, raw, speed=0.0, robot=False, at=None, cls="phone", floor="Office Floor"):
    import time
    return {"ent": ent, "floor": floor, "raw": list(raw), "cords": list(raw), "updated": at or time.time(), "speed": speed,
            "robot": robot, "class": cls}



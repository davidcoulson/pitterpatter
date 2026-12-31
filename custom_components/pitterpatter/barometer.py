"""The floor a thing's own pressure sensor says it is on: a phone's barometer less one indoor sensor that never moves.

It has no part in where PitterPatter places a thing: it is a check on that, for the things given a pressure
sensor (``thing_pressure_entity``) while the house has a reference (tuning ``pressure_reference``). The
difference of the two is a level for each floor plus an offset of the pair, which is learned. Which level is
which floor is taken from the published floors, and only once these agree about two floors; from then on the
offset follows the levels alone, so that a published floor that is wrong does not move it.
"""
from __future__ import annotations

from collections import Counter, deque
import math
import statistics
import time

from homeassistant.const import UnitOfPressure
from homeassistant.util.unit_conversion import PressureConverter

from . import registration, world

PA_PER_M = 11.8          # what the air's pressure falls by on the way up
STALE_SECS = 180         # a reading says nothing after this long
NEAR_PA = 10             # this close to a floor's level is on it
SETTLE_SECS = 30         # that long on it before it counts
SAMPLE_SECS = 60         # the offset is learned from one difference a minute,
KEEP_SAMPLES = 1440      # of the last day's worth
NAME_SAMPLES, NAME_FLOORS, NAME_SHARE = 60, 10, 0.8   # to name the levels: so many (a whole day to name them anew), so many on each of two floors, this share agreeing
LEVEL_SAMPLES = 30       # to move the offset with the levels
SAME_PA = 16             # of one level, when the offset is learned
STORE_PA = 1.0           # a smaller move of the offset is not worth a write


def entities(layout, thing):
    """(its pressure sensor, the house's reference), None unless both are set."""
    from . import _tuning  # noqa: PLC0415 - the package imports this module
    if not isinstance(layout, dict):
        return None
    own, reference = (layout.get("thing_pressure_entity") or {}).get(thing), _tuning(layout, "pressure_reference")
    return (own, reference) if isinstance(own, str) and own and reference else None


def _reading(hass, entity_id):
    """(Pa, when it was read) of a pressure sensor, None without a number in a unit of pressure."""
    state = world.state(hass, entity_id)
    unit = state.attributes.get("unit_of_measurement") if state is not None else None
    if unit not in PressureConverter.VALID_UNITS:
        return None
    try:
        value = PressureConverter.convert(float(state.state), unit, UnitOfPressure.PA)
    except ValueError:
        return None
    # shortcut: a value that is read again unchanged keeps its first time; last_reported once the recordings have it.
    return (value, state.last_updated.timestamp()) if math.isfinite(value) else None


def _levels(layout):
    return {floor["name"]: -PA_PER_M * registration.elevation(floor) for floor in layout.get("floor") or [] if floor.get("name")}


def _learn(samples, levels, offset):
    """The offset that ``samples`` [(difference, published floor)] say, ``offset`` when they say none."""
    named = [(d - levels[floor], floor) for d, floor in samples if floor in levels]
    if len(named) >= (NAME_SAMPLES if offset is None else KEEP_SAMPLES):   # an hour of a published floor one out does not undo a good offset
        middle = statistics.median(d for d, _floor in named)
        agree = Counter(floor for d, floor in named if abs(d - middle) <= NEAR_PA)
        seen = [levels[floor] for floor, n in agree.items() if n >= NAME_FLOORS]
        # Two levels one difference cannot both be near, else a phone that never moved could name them.
        if (seen and (len(levels) == 1 or max(seen) - min(seen) > 2 * NEAR_PA) and agree.total() >= NAME_SHARE * len(named)
                and (offset is None or abs(middle - offset) > SAME_PA)):
            return middle
    if offset is None:
        return None
    off = [min((d - offset - level for level in levels.values()), key=abs) for d, _floor in samples]
    off = [d for d in off if abs(d) <= SAME_PA]
    return offset + statistics.median(off) if len(off) >= LEVEL_SAMPLES else offset


class _Thing:
    def __init__(self, of, offset=None):
        self.of, self.offset = of, offset       # the two sensors, and what their difference is on a floor of height 0
        self.kept = offset                      # the offset as it was last given to be stored
        self.samples, self.sampled = deque(maxlen=KEEP_SAMPLES), 0.0
        self.floor, self.since = None, 0.0      # the level it is at, and since which reading
        self.read = 0.0                         # when it last had two good readings


class Barometer:
    def __init__(self):
        self.things = {}
        self.changed = False   # an offset is new or has moved: to be stored

    def load(self, stored):
        """The offsets kept before a restart; one learned since stays."""
        for thing, kept in stored.items() if isinstance(stored, dict) else ():
            offset, of = (kept.get("offset"), kept.get("of")) if isinstance(kept, dict) else (None, None)
            if (isinstance(offset, (int, float)) and math.isfinite(offset) and isinstance(of, list) and len(of) == 2
                    and (thing not in self.things or self.things[thing].offset is None)):
                self.things[thing] = _Thing(tuple(of), float(offset))

    def stored(self):
        return {thing: {"offset": round(own.offset, 1), "of": list(own.of)} for thing, own in self.things.items() if own.offset is not None}

    def read(self, hass, layout, thing, published, now=None):
        """{"floor": the one it is settled on, "pa": the difference less the offset, "offset"}, each None while not known;
        None for a thing without the two sensors. ``published`` is the floor PitterPatter shows, None when it shows none."""
        of, own = entities(layout, thing), self.things.get(thing)
        if of is None:
            if own is not None:
                own.floor = None
            return None
        now = time.time() if now is None else now
        if own is None or own.of != of:
            own = self.things[thing] = _Thing(of)
        readings = [_reading(hass, entity_id) for entity_id in of]
        silent = any(r is None or now - r[1] > STALE_SECS for r in readings)
        if silent or now - own.read > STALE_SECS:
            own.floor = None   # it settles anew
        if silent:
            return {"floor": None, "pa": None, "offset": own.offset and round(own.offset, 1)}
        own.read = now
        difference, levels = readings[0][0] - readings[1][0], _levels(layout)
        if published in levels and now - own.sampled >= SAMPLE_SECS:
            own.sampled = now
            own.samples.append((difference, published))
            own.offset = _learn(own.samples, levels, own.offset)
            if own.offset is not None and (own.kept is None or abs(own.offset - own.kept) >= STORE_PA):
                own.kept, self.changed = own.offset, True
        if own.offset is None:
            return {"floor": None, "pa": None, "offset": None}
        pa = difference - own.offset
        near = [floor for floor, level in levels.items() if abs(pa - level) <= NEAR_PA]
        floor = near[0] if len(near) == 1 else None
        if floor != own.floor:
            own.floor, own.since = floor, max(r[1] for r in readings)
        return {"floor": floor if now - own.since >= SETTLE_SECS else None, "pa": round(pa, 1), "offset": round(own.offset, 1)}

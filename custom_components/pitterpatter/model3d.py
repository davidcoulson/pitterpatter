"""One placement over every proxy in the house, in three dimensions.

The live engine fits each floor on its own and then elects one. This asks the
question the other way round: from which spot in the whole house would every
proxy read what it reads now? A spot is a place on a floor's plan at the thing's
height, and all the proxies count at their own height, on every floor, whether
or not they vote for a floor.

What a proxy should read from a spot is a curve of reading against distance (a
Bluetooth range is squeezed into about 2 to 7 m), a longer one where a storey's
floor lies between, and that proxy's own offset for that place, learned from the
proxies hearing each other's beacons (the fingerprint reference vectors). How
strongly the thing itself sends is not known, so each spot is judged after taking
out the mean difference, up to a factor of 2.5.

That alone cannot tell a weak signal near by from a far one: readings that are all
alike fit a far corner best, from where every proxy is about as far away. So a spot
also costs more when most of the proxies that should hear it best are silent. Some
of them silent say nothing: a tag may lie on its other side.

``Model(layout, vectors).solve(raw)`` answers ``{floor: (cost, x, y, room)}``, x
and y in house metres (registration.py): the lower the cost, the better that
floor's best spot explains the readings. Building one takes long enough, and each
answer too, that both belong in the executor. It imports only numpy and registration.
"""
import math
from itertools import pairwise

import numpy as np

from . import registration

# shortcut: the medians of one house's truth marks (2026-12-29); fit them per house before this decides anything elsewhere.
CURVE_LN_M = np.log([0.5, 1.5, 3.0, 5.0, 7.3, 12.0])      # true distance
SAME_STOREY = np.log([1.8, 2.0, 3.1, 4.4, 5.3, 6.7])      # what is read there
THROUGH_SLAB = np.log([4.2, 4.2, 4.9, 5.5, 6.1, 7.0])     # and with a storey's floor between
GRID_M, FINE_M = 1.0, 0.25
MAX_FLOOR_M2 = 10_000    # a larger plan has the wrong scale, and its spots would fill the memory
ROOM_MARGIN_M = 0.5      # a spot may be this far outside the rooms: walls, and a plan drawn a little off
MIN_DISTANCE_M = 0.3
FAR_M = 6.0              # a reading beyond this weighs less, by the square
SOFT = 0.5               # ln: misses beyond this count in proportion, not squared
LEVEL_CLIP = 0.92        # ln: how far a thing's own signal level may be from the usual (2.5 times)
KERNEL_M, PRIOR = 3.0, 0.5
# shortcut: from one house of 134 placed proxies (2026-12-31), where 10 to 25 of them and 0.2 or 0.4 did much the same; a third for a small one is a guess.
NEAREST, NEAREST_SHARE = 25, 3   # how many proxies should hear a spot best: this many, or one in three of a smaller house's
FEWEST = 5               # with fewer than this, one or two silent ones would be most of them: silence says nothing
MOST, SILENT = 0.6, 0.2  # the share of them that may be silent for nothing, and the cost a share above it adds
SPREAD = 0.45            # ln: the usual spread of a proxy's readings
BANDS_M = (0, 1, 2, 4, 6, 9, 14, 99)
MIN_BAND_PAIRS, MIN_FLOOR_PAIRS, MIN_SPREAD_PAIRS = 30, 10, 8
MIN_READINGS = 3
PROXY_HEIGHT_M = 1.0
_STEPS = np.arange(-0.75, 0.76, FINE_M)
_FINE = np.array([(a, b) for a in _STEPS for b in _STEPS])


def _cost(miss, w):
    """Soft-L1 of each row's misses, after taking out the row's own mean."""
    total = w.sum()
    miss = miss - np.clip((miss @ w) / total, -LEVEL_CLIP, LEVEL_CLIP)[:, None]
    return (2 * SOFT * SOFT * (np.sqrt(1 + (miss / SOFT) ** 2) - 1)) @ w / total


class _Floor:
    """A floor's rooms in house metres, and the spots a thing may be at on it."""

    def __init__(self, name, elevation, rooms):
        self.name, self.elevation = name, elevation
        self.rooms = [room for room, _corners in rooms]
        self._a = np.concatenate([c for _r, c in rooms])
        self._b = np.concatenate([np.roll(c, -1, axis=0) for _r, c in rooms])
        self._starts = np.cumsum([0] + [len(c) for _r, c in rooms[:-1]])
        (x0, y0), (x1, y1) = self._a.min(axis=0) - ROOM_MARGIN_M, self._a.max(axis=0) + ROOM_MARGIN_M
        if not (x1 - x0) * (y1 - y0) <= MAX_FLOOR_M2:
            raise ValueError(f"{name} is {x1 - x0:.0f} by {y1 - y0:.0f} m by its scale")
        gx, gy = np.meshgrid(np.arange(x0, x1 + GRID_M, GRID_M), np.arange(y0, y1 + GRID_M, GRID_M))
        spots = np.c_[gx.ravel(), gy.ravel()]
        self.grid = spots[self._distances(spots).min(axis=1) < ROOM_MARGIN_M]

    def _distances(self, points):
        """Metres from each point to each room, 0 inside it."""
        p, a, ab = points[:, None, :], self._a[None], (self._b - self._a)[None]
        above = a[..., 1] > p[..., 1]
        crosses = above != (self._b[None, :, 1] > p[..., 1])
        rise = np.where(ab[..., 1] == 0, 1.0, ab[..., 1])   # a level edge is never crossed
        left = p[..., 0] < a[..., 0] + ab[..., 0] * (p[..., 1] - a[..., 1]) / rise
        inside = np.add.reduceat(crosses & left, self._starts, axis=1, dtype=int) % 2 == 1
        along = np.clip(((p - a) * ab).sum(-1) / np.maximum((ab ** 2).sum(-1), 1e-12), 0.0, 1.0)
        away = np.sqrt(((p - a - along[..., None] * ab) ** 2).sum(-1))
        return np.where(inside, 0.0, np.minimum.reduceat(away, self._starts, axis=1))

    def room(self, x, y):
        """The room (x, y) is in, else the nearest."""
        return self.rooms[int(self._distances(np.array([[x, y]]))[0].argmin())]


def _rooms_of(floor, frame):
    rooms = []
    for zone in floor.get("zones") or []:
        cords = zone.get("cords") or []
        if len(cords) < 3 or zone.get("no_go"):
            continue
        if not zone.get("poly") and len(cords) == 4:   # an old rectangle, its corners in scan order (_zone_polygon)
            cx, cy = (sum(c[k] for c in cords) / 4 for k in ("x", "y"))
            cords = sorted(cords, key=lambda c: math.atan2(c["y"] - cy, c["x"] - cx))
        rooms.append((zone.get("entity_id"), np.array([registration.to_house(frame, c["x"], c["y"]) for c in cords])))
    return rooms


class Model:
    """The house as one layout has it, and what its proxies' own beacons teach about each proxy."""

    def __init__(self, layout, vectors, heights=(), fade=(True, 1.0, 2.5)):
        """``vectors``: {beacon's address: {listening proxy's address: metres}}; ``heights``: the things' heights to get
        ready for; ``fade``: _close_fade_params(layout)."""
        self._fade = fade
        frames = registration.solve(layout)["floors"]
        self.floors, elevations, placed = [], [], {}
        for floor in layout.get("floor") or []:
            frame = frames.get(floor.get("name"))
            if not frame or not frame.get("ok"):
                continue
            elevation = registration.elevation(floor)
            level, rooms = len(elevations), _rooms_of(floor, frame)
            elevations.append(elevation)
            if rooms and len((spots := _Floor(floor["name"], elevation, rooms)).grid):
                spots.level = level
                self.floors.append(spots)
            for proxy in floor.get("receivers") or []:
                cords = proxy.get("cords") or {}
                x, y, height = (registration._number(v) for v in (cords.get("x"), cords.get("y"), proxy.get("height")))
                key = (proxy.get("address") or "").lower() or proxy.get("entity_id")
                if x is None or y is None or not key:
                    continue
                correction, near = (registration._number(proxy.get(k)) or 0.0 for k in ("correction", "near_only_m"))
                placed[key] = ((*registration.to_house(frame, x, y), elevation + (height if height is not None and 0 <= height <= 10 else PROXY_HEIGHT_M)),
                               correction if correction > 0 else 1.0, near if near > 0 else math.inf, level,
                               proxy.get("solve") is not False and near <= 0)
        self._slabs = sorted(elevations)[1:]
        self.index = {key: n for n, key in enumerate(placed)}   # a proxy placed twice is where it was placed last
        self._at = np.array([p[0] for p in placed.values()]).reshape(-1, 3)
        self._correction = np.array([p[1] for p in placed.values()])
        self._near = np.array([p[2] for p in placed.values()])
        self._level = np.array([p[3] for p in placed.values()], dtype=int)
        self._expected = {}
        self.learned = self._learn(vectors, len(elevations))
        # The proxies whose silence counts: used in positioning, at any distance, and known to be listening (it hears beacons).
        self._counted = np.flatnonzero(np.array([p[4] for p in placed.values()], dtype=bool) & np.isfinite(self.learned[0]).any(axis=0))
        for height in heights:
            for floor in self.floors:
                self._expect(floor, height)

    def corrected(self, raw, quality=None, factor=1.0):
        """(proxy numbers, metres, weights) of the readings of placed proxies, each proxy's correction applied."""
        quality = quality or {}
        rows = [(n, d, quality.get(key, 1.0)) for key, value in raw.items()
                if (n := self.index.get(key)) is not None and (d := registration._number(value)) and d > 0]
        if not rows:
            return np.empty(0, dtype=int), np.empty(0), np.empty(0)
        n, d, w = (np.array(column) for column in zip(*rows, strict=True))
        correction = self._correction[n]
        on, near, far = self._fade
        if on:   # as _close_range_correction: a stretch counts for nothing up close
            correction = np.where(correction > 1.0, correction ** np.clip((d - near) / (far - near), 0.0, 1.0), correction)
        with np.errstate(over="ignore"):
            d = d * correction * factor
        w = w * np.minimum(1.0, (FAR_M / d) ** 2)
        return tuple(column[np.isfinite(d) & (w > 0)] for column in (n, d, w))

    def _geometry(self, points, to):
        """(ln metres, whether a storey's floor lies between) from each point to each of `to`."""
        away = np.sqrt(((points[:, None, :] - to[None]) ** 2).sum(-1))
        slab = np.zeros(away.shape, dtype=bool)
        for z in self._slabs:   # a proxy in the slab itself, as a ceiling light may be, has it between it and neither storey
            slab |= (points[:, 2:3] - z) * (to[None, :, 2] - z) < 0
        return np.log(np.maximum(away, MIN_DISTANCE_M)), slab

    def _learn(self, vectors, levels):
        """(residuals [beacon, listener], offsets [listener, storey], weights [listener]): how far each proxy's readings
        sit from the usual of its floor. All nothing until enough proxies hear each other."""
        count = len(self._at)
        residual, offset, weight = np.full((count, count), np.nan), np.zeros((count, levels)), np.ones(count)
        read = np.full((count, count), np.nan)
        for beacon, heard in vectors.items():
            b = self.index.get(beacon)
            if b is not None:
                n, d, _w = self.corrected({k: m for k, m in heard.items() if m < self._near[self.index.get(k, b)]})
                read[b, n] = np.log(d)
                read[b, b] = np.nan
        if not count:
            return residual, offset, weight
        ln_m, slab = self._geometry(self._at, self._at)
        heard, metres, curve = np.isfinite(read), np.exp(ln_m), []
        for low, high in pairwise(BANDS_M):
            band = heard & ~slab & (metres >= low) & (metres < high)
            if band.sum() >= MIN_BAND_PAIRS:
                curve.append((np.median(ln_m[band]), np.median(read[band])))
        if not curve:
            return residual, offset, weight
        residual = read - np.interp(ln_m, *zip(*curve, strict=True))
        usual = np.zeros((levels, levels))   # [listener's storey, beacon's storey]
        for lf in range(levels):
            for bf in range(levels):
                block = residual[np.ix_(self._level == bf, self._level == lf)]
                block = block[np.isfinite(block)]
                if len(block) >= MIN_FLOOR_PAIRS:
                    usual[lf, bf] = np.median(block)
        residual -= usual[self._level][:, self._level].T
        for n in range(count):
            misses = []
            for bf in range(levels):
                own = residual[self._level == bf, n]
                own = own[np.isfinite(own)]
                if len(own):
                    offset[n, bf] = len(own) * np.median(own) / (len(own) + 3)
                    misses.extend(own - offset[n, bf])
            if len(misses) >= MIN_SPREAD_PAIRS:
                spread = max(0.2, 1.4826 * float(np.median(np.abs(misses))))
                weight[n] = min(max((SPREAD / spread) ** 2, 0.25), 2.0)
        return residual, offset, weight

    def _expect(self, floor, height):
        """(what every proxy should read, ln metres to it, the proxies that should hear it best) from every spot of a floor's
        grid; worked out once."""
        key = (floor.level, round(height, 3))
        if key not in self._expected:
            residual, offset, _weight = self.learned
            over = floor.elevation + max(height, 0.001)   # a thing lies on its floor, never in it
            ln_m, slab = self._geometry(np.c_[floor.grid, np.full(len(floor.grid), over)], self._at)
            beacons = np.flatnonzero(self._level == floor.level)
            near = np.exp(-((floor.grid[:, None] - self._at[None, beacons, :2]) ** 2).sum(-1) / (2 * KERNEL_M ** 2))
            known = np.isfinite(residual[beacons])
            own = (near @ np.where(known, residual[beacons], 0.0) + PRIOR * offset[:, floor.level]) / (near @ known + PRIOR)
            curve = np.where(slab, np.interp(ln_m, CURVE_LN_M, THROUGH_SLAB), np.interp(ln_m, CURVE_LN_M, SAME_STOREY))
            expected, most = curve + own, min(NEAREST, len(self._counted) // NEAREST_SHARE)
            if most < FEWEST:
                nearest = np.empty((len(expected), 0), dtype=int)
            else:
                nearest = self._counted[np.argpartition(expected[:, self._counted], most, axis=1)[:, :most]]
            self._expected[key] = expected, ln_m, nearest
        return self._expected[key]

    def solve(self, raw, quality=None, factor=1.0, height=1.0):
        """{floor: (cost, x, y, room)} of each floor's best spot for these readings ({proxy key: metres as read, before
        its correction}); {} under three. ``factor``: what the thing's ranges are multiplied by."""
        n, metres, w = self.corrected(raw, quality, factor)
        if len(n) < MIN_READINGS:
            return {}
        read, w, at, out = np.log(metres), w * self.learned[2][n], self._at[n], {}
        silent = np.ones(len(self._at))
        silent[n] = 0.0
        for floor in self.floors:
            expected, ln_m, nearest = self._expect(floor, height)
            unheard = SILENT * np.maximum(0.0, silent[nearest].sum(axis=1) / max(1, nearest.shape[1]) - MOST)
            best = int((_cost(read - expected[:, n], w) + unheard).argmin())
            unheard = unheard[best]
            fine = floor.grid[best] + _FINE
            fine_m, _slab = self._geometry(np.c_[fine, np.full(len(fine), floor.elevation + height)], at)
            # Close by, only the distance changes: what the slab and the place add is the coarse spot's.
            added = expected[best, n] - np.interp(ln_m[best, n], CURVE_LN_M, SAME_STOREY)
            cost = _cost(read - np.interp(fine_m, CURVE_LN_M, SAME_STOREY) - added, w)
            best = int(cost.argmin())
            x, y = map(float, fine[best])
            out[floor.name] = (float(cost[best] + unheard), x, y, floor.room(x, y))
        return out

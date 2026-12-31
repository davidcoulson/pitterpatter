"""Activity points for PitterPatter: Pets Toybox's cat leaderboard, which reads them through api.pet_activity.

A point is a minute a collar's Shake slot was heard; a minute of its Fall slot (fast) is FAST_WEIGHT
points. Kept in hourly buckets for KEEP_S, so a day and a week are sums of buckets.
"""

import math

FAST_WEIGHT = 4      # David, 2026-12-01: fast counts four times regular moving
BUCKET_S = 3600
KEEP_S = 7 * 86400
MAX_STEP_S = 30.0    # a gap between framed cycles counts this much at most: a collar out of earshot earns nothing


def can_be_earned(points, before, now) -> bool:
    """Whether motion from ``before`` (None: not heard before) to now can have earned this: None, or no more than fast motion."""
    if points is None:
        return True
    dt = 0.0 if before is None else min(max(0.0, now - before), MAX_STEP_S)
    most = FAST_WEIGHT * dt / 60.0 * (1 + 1e-9)   # the same sum in another order may round up
    return type(points) in (int, float) and 0 <= points <= most   # NaN is not


def add(store, entity, now, points):
    """Add what a stretch of motion earned to the hour it ends in, and drop the hours past KEEP_S."""
    if not points:
        return
    buckets = store.setdefault(entity, {})
    key = str(int(now // BUCKET_S * BUCKET_S))
    buckets[key] = buckets.get(key, 0.0) + points
    for old in [k for k in buckets if float(k) < now - KEEP_S - BUCKET_S]:
        del buckets[old]


def restore(data):
    """The saved buckets, dropping anything malformed."""
    out = {}
    for entity, buckets in (data or {}).items() if isinstance(data, dict) else ():
        kept = {}
        for k, v in buckets.items() if isinstance(buckets, dict) else ():
            try:
                k, v = str(int(float(k))), float(v)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(v) and v > 0:
                kept[k] = v
        if kept:
            out[str(entity)] = kept
    return out

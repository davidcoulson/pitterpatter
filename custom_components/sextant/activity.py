"""Activity points for Sextant Pets Toybox's cat leaderboard, which reads them through api.pet_activity.

A point is a minute a collar's Shake slot was heard; a minute of its Fall slot (fast) is FAST_WEIGHT
points. Kept in hourly buckets for KEEP_S, so a day and a week are sums of buckets.
"""

import math

FAST_WEIGHT = 4      # David, 2026-12-01: fast counts four times regular moving
BUCKET_S = 3600
KEEP_S = 7 * 86400
MAX_STEP_S = 30.0    # a gap between framed cycles counts this much at most: a collar out of earshot earns nothing


def can_be_earned(earned, now) -> bool:
    """Whether one stretch of motion that ends now can have earned this: None, or points by hour (pets.earned)."""
    if earned is None:
        return True
    hours = {str(int(at // BUCKET_S * BUCKET_S)) for at in (now - MAX_STEP_S, now)}
    return (isinstance(earned, dict) and earned.keys() <= hours
            and all(type(points) in (int, float) and points >= 0 for points in earned.values())   # NaN is not
            and sum(earned.values()) <= FAST_WEIGHT * MAX_STEP_S / 60.0 + 1e-9)   # split over the hour, it may round up


def add(store, entity, now, earned):
    """Add what a stretch of motion earned, and drop the hours past KEEP_S."""
    if not earned or not any(earned.values()):
        return
    buckets = store.setdefault(entity, {})
    for hour, points in earned.items():
        buckets[hour] = buckets.get(hour, 0.0) + points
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

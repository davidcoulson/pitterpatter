"""The cat leaderboard's points (activity.py) and how they survive a restart."""
import json

import pytest

from sextant import activity, pets, runtime


def _add(store, thing, before, now, shake, fall):
    activity.add(store, thing, now, pets.earned(before, now, shake, fall))


def test_points_are_moving_minutes_with_fast_counting_four():
    store = {}
    _add(store, "willow", None, 0.0, True, False)        # first framed cycle: nothing to credit yet
    _add(store, "willow", 0.0, 30.0, True, False)        # 30 s moving
    _add(store, "willow", 30.0, 60.0, False, True)       # 30 s fast: 4x
    _add(store, "willow", 60.0, 90.0, False, False)      # still earns nothing
    _add(store, "willow", 90.0, 990.0, True, False)      # out of earshot 15 min: 30 s at most
    assert store == {"willow": {"0": 0.5 + 2.0 + 0.5}}   # the board over these is Sextant: Pets Toybox's (its test_board.py)
    assert not {"points", "board", "DAY_S", "WEEK_S"} & set(vars(activity))


def test_old_buckets_are_dropped_after_a_week():
    store = {}
    _add(store, "leela", 0.0, 30.0, True, False)
    later = activity.KEEP_S + 2 * activity.BUCKET_S
    _add(store, "leela", later, later + 30.0, True, False)
    assert list(store["leela"]) == [str(int((later + 30.0) // 3600 * 3600))]


def test_the_points_come_back_whatever_the_gap():
    snap = runtime.snapshot(1000.0, activity={"leela": {"0": 2.5}, "fry": {}})
    assert snap["activity"] == {"leela": {"0": 2.5}}
    back = runtime.restore(json.loads(json.dumps(snap)), 1000.0 + 5 * 86400)
    assert back["activity"] == {"leela": {"0": 2.5}}
    damaged = {"leela": {"0": "lots", "3600": 1.5, "7200": "inf"}, "fry": [1]}
    assert runtime.restore({**snap, "activity": damaged}, 1000.0)["activity"] == {"leela": {"3600": 1.5}}


def test_a_stretch_over_the_hour_is_all_in_the_hour_it_ends_in():
    store = {}
    _add(store, "leela", 3590.0, 3610.0, True, False)
    assert store == {"leela": {"3600": 20 / 60}}


def test_nothing_earned_makes_no_entry():
    assert pets.earned(3590.0, 3610.0, False, False) is None and pets.earned(5.0, 5.0, True, False) is None
    store = {}
    for nothing in (None, 0, 0.0):
        activity.add(store, "leela", 10.0, nothing)
    assert store == {}


class _Float(float):
    pass


@pytest.mark.parametrize("before, points, good", [
    (3600.0, None, True), (3600.0, 0, True), (3600.0, 40 / 60, True), (0.0, 2, True), (0.0, 2.0, True), (None, 0, True), (None, None, True),
    (3600.0, 0.67, False), (0.0, 2.001, False), (None, 0.001, False), (3610.0, 0.001, False), (3700.0, 0.001, False),
    (0.0, -0.1, False), (0.0, float("nan"), False), (0.0, float("inf"), False), (0.0, 10 ** 400, False),
    (0.0, True, False), (0.0, _Float(1.0), False), (0.0, "1", False), (0.0, {"3600": 1.0}, False), (0.0, [], False),
])
def test_what_a_stretch_can_have_earned(before, points, good):
    assert activity.can_be_earned(points, before, 3610.0) is good


def test_fast_motion_all_the_way_is_never_too_much():
    for n in range(1, 40000):
        now = 1.8e9 + n * 0.7013
        step = n % 997 / 31   # up to past MAX_STEP_S
        assert activity.can_be_earned(pets.earned(now - step, now, True, True), now - step, now)
        assert activity.can_be_earned(sum([min(now - (now - step), 30.0) * 4 / 60 / 3] * 3), now - step, now), "rounded another way"

"""The cat leaderboard's points (activity.py) and how they survive a restart."""
import json

import pytest

from pitterpatter import activity, runtime


def test_old_buckets_are_dropped_after_a_week():
    store = {}
    activity.add(store, "leela", 30.0, 0.5)
    later = activity.KEEP_S + 2 * activity.BUCKET_S
    activity.add(store, "leela", later + 30.0, 0.5)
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
    activity.add(store, "leela", 3590.0, 1.0)
    activity.add(store, "leela", 3610.0, 20 / 60)
    activity.add(store, "leela", 3620.0, 0.5)
    assert store == {"leela": {"0": 1.0, "3600": 20 / 60 + 0.5}}


def test_nothing_earned_makes_no_entry():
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

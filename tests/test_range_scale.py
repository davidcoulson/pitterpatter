"""The learned per-thing range scale (_range_ratio / _learn_range_scale)."""
import math

import pytest

import pitterpatter

SCALE = 50.0  # px per metre
PROXIES = [(0, 0), (10, 0), (10, 10), (0, 10), (5, 5), (2, 8)]
THING = (4.0, 6.0)


@pytest.fixture(autouse=True)
def _clean():
    pitterpatter._range_scale.clear()
    yield
    pitterpatter._range_scale.clear()


def _weighted(error, applied):
    out = []
    for px, py in PROXIES:
        r = math.hypot(px - THING[0], py - THING[1]) * error * applied * SCALE
        out.append((px * SCALE, py * SCALE, r, 1.0, r))
    return out


def _run(error, apply, cycles=400):
    for _ in range(cycles):
        applied = pitterpatter._range_scale.get("tag", 1.0) if apply else 1.0
        weighted = _weighted(error, applied)
        fix = pitterpatter.trilaterate(weighted)
        pitterpatter._learn_range_scale("tag", pitterpatter._range_ratio(fix, weighted, SCALE), 1.0, applied)
    return pitterpatter._range_scale.get("tag", 1.0)


@pytest.mark.parametrize("error", [1.4, 0.75])
def test_applied_scale_walks_off_a_uniform_range_error(error):
    assert _run(error, apply=True) == pytest.approx(1.0 / error, rel=0.05)


def test_unapplied_scale_still_reports_the_error_direction():
    assert _run(1.4, apply=False) < 0.9


def test_true_ranges_leave_the_scale_alone():
    assert _run(1.0, apply=True) == pytest.approx(1.0, abs=0.01)


def test_scale_is_clamped_and_needs_four_readings():
    assert _run(3.0, apply=True) == pitterpatter.RANGE_SCALE_MIN
    weighted = _weighted(1.4, 1.0)[:3]
    assert pitterpatter._range_ratio(pitterpatter.trilaterate(weighted), weighted, SCALE) is None


def test_off_by_default_and_saved_with_the_gains():
    pitterpatter._range_scale["tag"] = 0.8
    assert pitterpatter._applied_range_scale({}, "tag") == 1.0
    assert pitterpatter._applied_range_scale({"tuning": {"range_auto_scale": True}}, "tag") == 0.8
    assert pitterpatter._fp_gain_snapshot()["range_scale"] == {"tag": 0.8}
    pitterpatter._range_scale.clear()
    pitterpatter._restore_fp_gains({"range_scale": {"tag": 0.8, "wild": 9, "bad": "x"}})
    assert pitterpatter._range_scale == {"tag": 0.8, "wild": pitterpatter.RANGE_SCALE_MAX}

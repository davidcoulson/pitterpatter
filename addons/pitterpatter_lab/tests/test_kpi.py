"""The stability figures (pitterpatter_lab/kpi.py).

The metric code is duplicated from tools/flap_kpi.py on purpose (see the
module docstring); tests/test_flap_kpi.py covers that copy, this covers the
add-on's. The restart case is the one that matters: a day with three
restarts used to read as a fleet-wide flap.
"""
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pitterpatter_lab import kpi

T0 = datetime(2026, 9, 24, 10, 0, tzinfo=timezone.utc)


def _rows(*items):
    return [{"state": s, "last_changed": (T0 + timedelta(seconds=sec)).isoformat()} for sec, s in items]


def test_a_restart_is_not_a_change():
    """Kitchen, unavailable, unknown, Kitchen: the sensor went away and came
    back where it was. Zero changes, and the dead rows counted separately."""
    m = kpi.compute_metrics(_rows((0, "Kitchen"), (100, "unavailable"), (101, "unknown"), (102, "Kitchen")), window_hours=1)
    assert m["changes"] == 0
    assert m["flips"] == 0
    assert m["dead"] == 2
    assert m["states"] == 1
    assert m["top_pairs"] == []


def test_a_move_across_a_restart_is_one_change():
    m = kpi.compute_metrics(_rows((0, "Kitchen"), (100, "unavailable"), (102, "Office")), window_hours=1)
    assert m["changes"] == 1
    assert m["dead"] == 1
    assert m["top_pairs"] == [{"pair": ["Kitchen", "Office"], "count": 1}]


def test_three_restarts_on_a_stationary_thing_score_zero():
    """What today looked like: three restarts, the wallet never moved. It used
    to read as 6 changes with a median dwell of a few seconds."""
    rows = [(0, "Kitchen")]
    for t in (3600, 7200, 10800):
        rows += [(t, "unavailable"), (t + 20, "unknown"), (t + 21, "Kitchen")]
    m = kpi.compute_metrics(_rows(*rows), window_hours=4)
    assert m["changes"] == 0
    assert m["changes_per_hour"] == 0
    assert m["dead"] == 6
    assert m["median_dwell_s"] is None


def test_a_flip_around_a_restart_still_counts():
    """Kitchen, Office, restart, Kitchen: the flip is real, the restart is not."""
    m = kpi.compute_metrics(_rows((0, "Kitchen"), (30, "Office"), (60, "unavailable"), (70, "Kitchen")), window_hours=1)
    assert m["changes"] == 2
    assert m["flips"] == 1
    assert m["dead"] == 1
    # The dwell in Office runs to when Kitchen came back, not to the restart.
    assert m["median_dwell_s"] == 35.0


def test_a_window_that_opens_dead_starts_at_the_first_live_state():
    m = kpi.compute_metrics(_rows((0, "unavailable"), (5, "Kitchen"), (65, "Office")), window_hours=1)
    assert m["changes"] == 1
    assert m["dead"] == 1


def test_summary_rolls_up_the_live_changes_only():
    per = {
        "sensor.a_pitterpatter_room": kpi.compute_metrics(_rows((0, "Kitchen"), (100, "unavailable"), (102, "Kitchen")), window_hours=1),
        "sensor.b_pitterpatter_room": kpi.compute_metrics(_rows((0, "Kitchen"), (100, "Office")), window_hours=1),
    }
    s = kpi.summarise(per)["pitterpatter_room"]
    assert s["changes"] == 1
    assert s["changes_per_thing_hour"] == 0.5


def _layout():
    """One floor, 100 px/m: Kitchen and Foyer touch, the Office is 4 m from both; a Basement room downstairs."""
    def rect(x0, y0, x1, y1):
        return [{"x": x0 * 100, "y": y0 * 100}, {"x": x1 * 100, "y": y0 * 100}, {"x": x1 * 100, "y": y1 * 100}, {"x": x0 * 100, "y": y1 * 100}]
    return {"floor": [
        {"name": "Ground", "scale": 100.0, "zones": [
            {"entity_id": "Kitchen", "cords": rect(0, 0, 5, 5)},
            {"entity_id": "Foyer", "cords": rect(5, 0, 7, 5)},   # shares a wall with the Kitchen
            {"entity_id": "Office", "cords": rect(11, 0, 15, 5)},  # 4 m beyond the Foyer
            {"entity_id": "Dot", "cords": [{"x": 0, "y": 0}]},     # not a polygon: ignored
        ]},
        {"name": "Basement", "scale": 100.0, "zones": [{"entity_id": "Basement", "cords": rect(0, 0, 5, 5)}]},
    ]}


def test_room_neighbours_are_rooms_within_reach_on_the_same_floor():
    n = kpi.room_neighbours(_layout())
    assert n["floor"] == {"Kitchen": "Ground", "Foyer": "Ground", "Office": "Ground", "Basement": "Basement"}
    assert n["pairs"] == {frozenset(("Kitchen", "Foyer"))}
    # A wider reach makes the Office a neighbour of the Foyer (4 m) but not of the Kitchen (6 m).
    assert kpi.room_neighbours(_layout(), reach_m=4.5)["pairs"] == {frozenset(("Kitchen", "Foyer")), frozenset(("Foyer", "Office"))}


def test_far_moves_are_same_floor_moves_between_non_neighbours():
    n = kpi.room_neighbours(_layout())
    rows = _rows((0, "Kitchen"), (100, "Foyer"), (200, "Office"), (300, "Kitchen"), (400, "Basement"), (500, "Kitchen"), (600, "Attic"))
    m = kpi.compute_metrics(rows, window_hours=12, neighbours=n)
    # Kitchen->Foyer: neighbours. Foyer->Office: far. Office->Kitchen: far.
    # Kitchen->Basement and back: floor changes, not far moves. ->Attic: not on the plan.
    assert m["changes"] == 6
    assert m["far_moves"] == 2
    assert m["far_moves_per_day"] == 4.0
    assert m["far_move_ratio"] == round(2 / 6, 3)
    # Without the plan the fields stay None, so the command-line tool's output matches.
    assert kpi.compute_metrics(rows, window_hours=12)["far_moves"] is None


def test_summary_rolls_far_moves_up_per_thing_day():
    n = kpi.room_neighbours(_layout())
    a = kpi.compute_metrics(_rows((0, "Kitchen"), (100, "Office")), window_hours=24, neighbours=n)
    b = kpi.compute_metrics(_rows((0, "Kitchen"), (100, "Foyer")), window_hours=24, neighbours=n)
    f = kpi.compute_metrics(_rows((0, "Ground"), (100, "Basement")), window_hours=24)
    s = kpi.summarise({"sensor.a_pitterpatter_room": a, "sensor.b_pitterpatter_room": b, "sensor.a_pitterpatter_floor": f})
    assert s["pitterpatter_room"]["far_moves"] == 1
    assert s["pitterpatter_room"]["far_moves_per_thing_day"] == 0.5  # 1 far move over two thing-days
    assert s["pitterpatter_floor"]["far_moves"] is None
    d = kpi.deltas({"entities": {"sensor.a_pitterpatter_room": a}, "summary": s},
                   {"entities": {"sensor.a_pitterpatter_room": {**a, "far_moves_per_day": 3.0}}, "summary": {"pitterpatter_room": {**s["pitterpatter_room"], "far_moves_per_thing_day": 2.5}}})
    assert d["entities"]["sensor.a_pitterpatter_room"]["far_moves_per_day"] == -2.0
    assert d["summary"]["pitterpatter_room"]["far_moves_per_thing_day"] == -2.0


def test_kpi_metrics_match_the_command_line_tool():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
    import flap_kpi
    rows = [{"state": s, "last_changed": f"2026-09-17T05:{m:02d}:00+00:00"}
            for m, s in enumerate(["Kitchen", "Kitchen", "Office", "Kitchen", "unknown", "Office"])]
    assert kpi.compute_metrics(rows, 1.0) == flap_kpi.compute_metrics(rows, 1.0)
    per = {"sensor.a_sextant_zone": kpi.compute_metrics(rows, 1.0)}
    assert kpi.summarise(per) == flap_kpi.summarise(per)
    # Recorder rows come as objects or minimal dicts; both feed the metrics.
    objs = [types.SimpleNamespace(state="A", last_changed=datetime(2026, 9, 17, tzinfo=timezone.utc)), {"state": "B", "last_changed": "2026-09-17T00:10:00+00:00"}]
    assert kpi.compute_metrics(kpi.rows_from_recorder(objs), 1.0)["changes"] == 1


def test_kpi_deltas_compare_entities_and_summaries_present_on_both_sides():
    current = {"entities": {"sensor.a_sextant_zone": {"changes_per_hour": 4.0, "flip_ratio": 0.2, "median_dwell_s": 300.0, "dead": 0},
                            "sensor.new_sextant_zone": {"changes_per_hour": 1.0}},
               "summary": {"sextant_zone": {"changes_per_thing_hour": 5.0, "flip_ratio": 0.3, "median_of_median_dwell_s": 200.0}}}
    baseline = {"entities": {"sensor.a_sextant_zone": {"changes_per_hour": 10.0, "flip_ratio": 0.5, "median_dwell_s": 100.0, "dead": 1}},
                "summary": {"sextant_zone": {"changes_per_thing_hour": 8.0, "flip_ratio": 0.4, "median_of_median_dwell_s": 150.0}}}
    d = kpi.deltas(current, baseline)
    # keys come back under the current names, whatever the recording called them
    assert d["entities"] == {"sensor.a_pitterpatter_room": {"changes_per_hour": -6.0, "flip_ratio": -0.3, "median_dwell_s": 200.0, "dead": -1}}
    assert d["summary"] == {"pitterpatter_room": {"changes_per_thing_hour": -3.0, "flip_ratio": -0.1, "median_of_median_dwell_s": 50.0}}
    assert kpi.deltas({}, None) == {"entities": {}, "summary": {}}


def test_a_sensor_recorded_under_the_name_before_pitterpatter_is_the_same_sensor():
    """Saved baselines keep the entity ids of their day: Sextant's, and Sextant's from before zones became rooms."""
    for old, new in (("sensor.pepper_sextant_room", "sensor.pepper_pitterpatter_room"), ("sensor.pepper_sextant_zone", "sensor.pepper_pitterpatter_room"),
                     ("sensor.pepper_sextant_floor", "sensor.pepper_pitterpatter_floor"), ("sensor.pepper_bps_zone", "sensor.pepper_pitterpatter_room"),
                     ("sensor.pepper_pitterpatter_room", "sensor.pepper_pitterpatter_room"), ("sensor.my_sextant_zone_light", "sensor.my_sextant_zone_light")):
        assert kpi.canonical(old) == new, old

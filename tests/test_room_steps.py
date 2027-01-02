"""The room election's named steps, and the door rules their order keeps."""
from copy import deepcopy

import numpy as np
import pytest
import pitterpatter
from pitterpatter import engine_state
import people_addon
import pets_addon
from shapely.geometry import Point, Polygon

HALL, OFFICE = 250, 450   # a point's x (px) in the middle of each room


def _rooms():
    box = lambda a, b: Polygon([(a, 0), (b, 0), (b, 100), (a, 100)])
    return [("Kitchen", box(0, 100), 5.0, False), ("Hall", box(100, 400), 5.0, False), ("Office", box(400, 500), 5.0, False)]


@pytest.fixture
def state():
    return engine_state.EngineState()


def _elect(state, t, x, entity="x", kind=None, tuning=None, kf=None, **given):
    """The room published for a thing whose fix is at ``x``, with no smoothing or warm-up, and 600 s to a lock, unless ``tuning`` says so."""
    layout = {"thing_classes": {entity: kind} if kind else {},
              "tuning": {"zone_lock_warmup_secs": 0.0, "zone_prob_smoothing": 0.0, "stationary_secs": 600.0, **(tuning or {})}}
    instant = "Kitchen" if x < 100 else "Hall" if x < 400 else "Office"
    return pitterpatter._elect_zone(state, entity, "F", instant, Point(x, 50), kf, _rooms(), 100.0, layout, now=float(t), **given)[0]


def test_the_room_steps_and_their_order():
    assert [step.__name__ for step in pitterpatter.ROOM_STEPS] == [
        "_room_evidence", "_room_shut_in_ends", "_room_pet_out", "_room_phone_out", "_room_shut_in",
        "_room_barred", "_room_let_in", "_room_best", "_room_first_pick", "_room_put_down",
        "_room_anchor", "_room_clear", "_room_agree", "_room_left", "_room_habits", "_room_settled", "_room_still", "_room_lock", "_room_parked",
        "_room_unlock", "_room_challenge"]


def test_a_pet_let_out_is_not_shut_in_again_the_same_cycle(state, monkeypatch):
    """Its door is still shut on the cycle that lets it out, and it was still published inside until then."""
    pets_addon.declare(monkeypatch)
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    state.tag_activity["x"] = "shake"
    _elect(state, 0, HALL, kind="cat")
    t = 10
    _elect(state, t, HALL, kind="cat", **shut)
    assert state.shut_in["x"] == ("F", "Hall", 5.0)
    while "x" in state.shut_in and t < 1000:
        t += 10
        # Back inside for a cycle now and then, so no lead lasts door_leave_secs.
        got = _elect(state, t, HALL if t % 250 == 0 else OFFICE, kind="cat", **shut)
    assert 600 <= t < 1000 and got == "Office"
    assert "x" not in state.shut_in and state.let_out["x"] == ("F", "Hall", 5.0)
    _elect(state, t + 10, HALL, kind="cat", **shut)
    assert "x" not in state.shut_in   # nor by the same shutting later


def test_a_door_that_opened_and_shut_between_cycles_starts_a_new_shutting(state):
    _elect(state, 0, HALL)
    _elect(state, 10, HALL, closed={"Hall"}, doors_shut={"Hall": 5.0})
    assert state.shut_in["x"] == ("F", "Hall", 5.0)
    state.away_since["x"] = 10.0
    state.door_out["x"] = (state.shut_in["x"], 10.0, [])   # what was seen of the first shutting
    assert _elect(state, 20, HALL, closed={"Hall"}, doors_shut={"Hall": 15.0}) == "Hall"
    assert state.shut_in["x"] == ("F", "Hall", 15.0)
    assert "x" not in state.door_out and "x" not in state.away_since


def test_a_phone_with_no_room_yet_is_let_in_before_the_first_pick(state):
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    got = [_elect(state, t, HALL, kind="phone", new_floor=t == 10, **shut) for t in range(10, 620, 10)]
    assert got == ["unknown"] * 60 + ["Hall"]   # door_let_in_secs (600 s) after the first


def test_a_phone_wrongly_let_out_is_let_back_in_when_it_has_no_other_room(state):
    """A phone, 2026-12-29: the floor below scored a hair higher for 40 s as the door shut, so it was let out;
    back from a floor blip it read "unknown" for 9 h with its fix in the room."""
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    state.let_out["x"] = ("F", "Hall", 5.0)
    got = [_elect(state, t, HALL, kind="phone", new_floor=t == 10, **shut) for t in range(10, 620, 10)]
    assert got == ["unknown"] * 60 + ["Hall"]   # door_let_in_secs (600 s) after the first
    assert "x" not in state.let_out   # it never went out: that shutting holds it again
    _elect(state, 620, HALL, kind="phone", **shut)
    assert state.shut_in["x"] == ("F", "Hall", 5.0)


def test_a_phone_let_out_into_another_room_is_not_let_back_in(state):
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    _elect(state, 0, OFFICE, kind="phone")
    state.let_out["x"] = ("F", "Hall", 5.0)
    assert {_elect(state, t, HALL, kind="phone", **shut) for t in range(10, 1210, 10)} == {"Office"}
    assert state.let_out["x"] == ("F", "Hall", 5.0)


SHUT = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}


def _cat_put_outside(state, kind="cat", entity="x", **given):
    """Shut in the Hall, then placed in the Office on a long lead and read there past DOOR_BACK_S: the next cycle's time."""
    _elect(state, 0, HALL, entity, kind)
    for t in range(10, 1010, 10):
        got = _elect(state, t, OFFICE, entity, kind, **{**SHUT, **given})
    assert got == "Office" and entity not in state.shut_in
    return 1010


def test_a_pet_wrongly_put_outside_a_shut_door_is_let_back_in(state):
    """Meg, 2027-01-02: shut in a bedroom all night, his collar read weakly for some minutes and he was placed
    on the landing; his dot was back in the room an hour later, and he was published outside until morning."""
    t0 = _cat_put_outside(state)
    got = [_elect(state, t, HALL, kind="cat", **SHUT) for t in range(t0, t0 + 620, 10)]
    assert got == ["Office"] * 60 + ["Hall"] * 2   # door_let_in_secs (600 s) after the first
    assert state.shut_in["x"] == ("F", "Hall", 5.0) and "x" not in state.let_out   # and that shutting holds it again


def test_a_pet_a_shut_door_never_held_is_not_let_in(state):
    """One outside it, read through the wall."""
    _elect(state, 0, OFFICE, kind="cat")
    assert {_elect(state, t, HALL, kind="cat", **SHUT) for t in range(10, 1510, 10)} == {"Office"}


def test_a_pet_put_outside_is_not_let_in_by_another_shutting(state):
    t0 = _cat_put_outside(state)
    later = {"closed": {"Hall"}, "doors_shut": {"Hall": 1005.0}}   # opened and shut again meanwhile: it may have walked out
    assert {_elect(state, t, HALL, kind="cat", **later) for t in range(t0, t0 + 1500, 10)} == {"Office"}


def test_a_shutting_nobody_saw_holds_a_pet_that_came_back(state):
    """Any later one reads the same, so "that one let it out" is never kept of it."""
    unseen = {"closed": {"Hall"}, "doors_shut": {"Hall": False}}
    t0 = _cat_put_outside(state, **unseen)
    assert [_elect(state, t, HALL, kind="cat", **unseen) for t in range(t0, t0 + 400, 10)][-1] == "Hall"
    assert state.shut_in["x"] == ("F", "Hall", None)


def test_a_pet_is_not_let_back_in_by_a_shutting_nobody_saw(state):
    """The walking-pet rule may let one out of such a shutting; a later one reads the same, and it may have left in between."""
    unseen = {"closed": {"Hall"}, "doors_shut": {"Hall": False}, "tuning": {"door_let_in_secs": 100.0}}
    _elect(state, 0, OFFICE, kind="cat")
    state.let_out["x"] = ("F", "Hall", None)
    assert {_elect(state, t, HALL, kind="cat", **unseen) for t in range(10, 290, 10)} == {"Office"}   # before door_leave_secs, which lets anything in


def test_a_phone_placed_outside_a_shut_room_still_comes_back(state):
    t0 = _cat_put_outside(state, kind="phone")
    assert _elect(state, t0, HALL, kind="phone", **SHUT) == "Office" and "x" not in state.let_out
    assert [_elect(state, t, HALL, kind="phone", **SHUT) for t in range(t0 + 10, t0 + 610, 10)][-1] == "Hall"


def test_the_room_it_is_shut_in_is_never_barred_to_it(state):
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    _elect(state, 0, HALL)
    assert {_elect(state, t, HALL, **shut) for t in range(10, 100, 10)} == {"Hall"}
    # Out on a long clear lead (door_leave_secs), then back: its own room still takes it.
    assert [_elect(state, t, OFFICE, **shut) for t in (100, 390, 400)] == ["Hall", "Hall", "Office"]
    assert [_elect(state, t, HALL, **shut) for t in (410, 420, 430, 440)][-1] == "Hall"
    assert "x" not in state.held_out


def test_a_room_it_was_held_out_of_is_barred_without_the_entry_grace(state):
    _elect(state, 0, OFFICE)
    for t in range(10, 140, 10):   # read inside, held at its shut door
        assert _elect(state, t, HALL, closed={"Hall"}, doors_shut={"Hall": 5.0}) == "Office"
    # Opened and shut again: in the entry grace the caller does not call it closed.
    assert {_elect(state, t, HALL, closed=set(), doors_shut={"Hall": 135.0}) for t in range(140, 300, 10)} == {"Office"}


def test_the_cycle_that_lets_a_phone_in_does_not_count_as_held_out(state):
    """Being let in is decided before the best room is noted as one it is kept out of."""
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    _elect(state, 0, OFFICE, kind="phone")
    got = [_elect(state, t, HALL, kind="phone", **shut) for t in range(10, 620, 10)]
    assert got == ["Office"] * 60 + ["Hall"]
    assert state.held_out["x"] == ["F", "Hall", 10.0, 600.0]   # not 610, when it was let in


# Rooms 1 m wide leave 0.5 m of inset; no smoothed lead switches within these tests.
CLEAR = {"zone_clear_inset_m": 0.3, "zone_switch_secs": 600.0}


def _put_down(state, t, x, **given):
    """A put-down thing's cycle: not moving (the filter's speed is 0), locked after 30 s, its share smoothed."""
    kf = {"floor": "F", "P": np.diag([1.0] * 4), "x": np.array([x, 50.0, 0.0, 0.0])}
    return _elect(state, t, x, kf=kf, parks=True, tuning={**CLEAR, "stationary_secs": 30.0, "zone_prob_smoothing": 0.9}, **given)


def test_a_thing_locked_this_cycle_is_not_parked_until_the_next(state):
    for t in (10, 20, 30):
        _put_down(state, t, OFFICE)
    st = state.zone_state["x"]
    assert not st["locked"]
    # 1.5 m out of the Office, whose smoothed share still leads: it locks, and only the unlock path sets away_since.
    assert _put_down(state, 40, HALL) == "Office"
    assert st["locked"] and st["away_since"] == 40.0
    # Parked from the next cycle on: the unlock path would have cleared it back inside.
    assert _put_down(state, 50, OFFICE) == "Office"
    assert st["locked"] and st["away_since"] == 40.0


def test_a_tags_own_motion_unparks_before_the_clear_move_is_read(state):
    for t in (10, 20, 30, 40):
        _put_down(state, t, OFFICE)
    st = state.zone_state["x"]
    assert st["locked"]
    _put_down(state, 50, HALL)
    assert st["locked"] and st["clear"] is None   # parked: no clear-move shortcut
    _put_down(state, 60, HALL, slot="shake")
    assert not st["locked"] and st["clear"] == ("Hall", 60.0)
    assert st["park"] is None and st["park_away"] is None


def test_an_anchor_wins_over_a_clear_fix_in_another_room(state):
    got = {}
    for entity, anchor in (("clear", None), ("both", Point(HALL, 50))):
        assert _elect(state, 0, 50, entity=entity, tuning=CLEAR) == "Kitchen"
        assert _elect(state, 10, OFFICE, entity=entity, tuning=CLEAR) == "Kitchen"
        got[entity] = _elect(state, 20, OFFICE, entity=entity, tuning=CLEAR, anchor_point=anchor)
    assert got == {"clear": "Office", "both": "Hall"}


def test_the_room_left_by_an_anchor_learns_nothing(state):
    for t in (0, 10, 20):
        _elect(state, t, HALL)
    assert state.habits_step["x"][0] == 20.0   # the Hall, sure of itself, learns
    learned = deepcopy(state.habits["x"])
    assert _elect(state, 30, HALL, anchor_point=Point(OFFICE, 50)) == "Office"
    assert state.habits_step["x"][0] == 20.0 and state.habits_last["x"] == 30.0
    assert state.habits["x"] == learned


@pytest.mark.parametrize("rule, given", [("zone_clear_secs", {}), ("zone_agree_secs", {"near_point": Point(OFFICE, 50)})])
def test_the_room_left_by_a_clear_or_agreed_move_learns_nothing(state, monkeypatch, rule, given):
    """Its smoothed share still says the Hall, for sure, on the cycle that moves it."""
    people_addon.declare(monkeypatch)
    tuning = {**CLEAR, "zone_prob_smoothing": 0.95, "zone_clear_secs": 0.0, "zone_agree_secs": 0.0, rule: 10.0}
    for t, x in ((0, HALL), (10, HALL), (20, OFFICE)):
        assert _elect(state, t, x, tuning=tuning, **given) == "Hall"
    assert state.habits_step["x"][0] == 20.0
    learned = deepcopy(state.habits["x"])
    assert _elect(state, 30, OFFICE, tuning=tuning, **given) == "Office"
    assert state.habits_step["x"][0] == 20.0 and state.habits_last["x"] == 30.0
    assert state.habits["x"] == learned


def test_a_shake_on_the_cycle_of_the_first_pick_does_not_restart_the_still_clock(state):
    _put_down(state, 10, OFFICE, slot="shake")
    for t in (20, 30):
        _put_down(state, t, OFFICE)
    assert not state.zone_state["x"]["locked"]
    _put_down(state, 40, OFFICE)
    assert state.zone_state["x"]["locked"]   # 30 s after the first pick


CLOCKS = {"zone_switch_secs": 10.0, "zone_clear_secs": 5.0, "far_move_margin": 0.0, "far_move_secs": 0.0}


def _left_the_office(state, slot=None, xs=(95, 105), since=0, until=60, tuning=None, **given):
    """(seconds, room) of the room change after the dot leaves the Office, None without one: every 4 s it is at the
    next of ``xs``, by default either side of the Kitchen wall, 3 m out of the Office."""
    how = {"tuning": {**CLOCKS, **(tuning or {})}, **given}
    for t in (-8, -4):
        assert _elect(state, since + t, OFFICE, **how) == "Office"
    for i, t in enumerate(range(0, until, 4)):
        if (room := _elect(state, since + t, xs[i % len(xs)], slot=slot, **how)) != "Office":
            return t, room
    return None


def test_a_moving_collar_well_out_of_its_room_changes_it_though_no_other_room_leads(state):
    """Fry, 2026-12-27 22:56: well out of the Sewing Room, on the line between Kitchen and Morning Room, shown in it 47 s."""
    assert _left_the_office(state, "shake") == (8, "Kitchen")


def test_it_waits_the_full_dwell_with_the_clear_move_off(state):
    assert _left_the_office(state, "shake", tuning={"zone_clear_secs": 0.0}) == (12, "Hall")


def test_a_thing_that_says_nothing_about_motion_waits_for_a_room_to_lead(state):
    assert _left_the_office(state, until=24) is None


@pytest.mark.parametrize("given", [
    {"slot": "still", "still": True},    # the collar has not moved
    {"hold": True},                      # a floor change is being decided
    {"unattended": True},                # a put-down thing nobody is with
    {"xs": (395, 95)},                   # 5 cm over the wall every other cycle: never clearly out
    {"doors_shut": {"Office": -100.0}},  # shut in: door_leave_secs
])
def test_what_keeps_a_room_still_does(state, given):
    assert _left_the_office(state, until=24, **{"slot": "shake", **given}) is None


def test_a_dot_that_came_back_starts_again(state):
    assert _left_the_office(state, "shake", until=4) is None
    assert _left_the_office(state, "shake", since=16) == (8, "Kitchen")


def test_a_silence_is_not_time_spent_out_of_the_room(state):
    assert _left_the_office(state, "shake", until=4) is None
    assert _elect(state, 60, 105, slot="shake", tuning=CLOCKS) == "Office"


@pytest.fixture
def every_minute():
    """The panel's 60 s refresh, over a configured one of a few seconds."""
    pitterpatter.set_interval_override(60, now=0.0)
    yield
    pitterpatter.set_interval_override(None)


def test_a_moving_collar_leaves_its_room_at_the_panels_slowest_refresh(state, every_minute):
    # The next cycle, one missed, and more than that: a silence.
    for entity, then, room in (("next", 120, "Hall"), ("missed", 180, "Hall"), ("silent", 181, "Office")):
        steps = ((0, OFFICE), (60, 95), (then, 105))
        assert [_elect(state, t, x, entity=entity, slot="shake", tuning=CLOCKS) for t, x in steps] == ["Office", "Office", room]


def test_a_clock_set_back_starts_the_time_out_of_the_room_again(state):
    assert _left_the_office(state, "shake", until=4) is None
    assert [_elect(state, t, x, slot="shake", tuning=CLOCKS) for t, x in ((-3600, 95), (-3596, 105), (-3592, 95))] == ["Office", "Office", "Kitchen"]


def test_a_far_room_waits_the_far_dwell(state):
    assert _left_the_office(state, "shake", tuning={"far_move_secs": 45.0}) == (12, "Hall")   # not the Kitchen at 8 s


def test_a_far_room_waits_its_own_time_not_the_time_since_the_room_was_left(state):
    """Kitchen and a barred Hall by turns, then the Kitchen for good at 52 s: 45 s from there, not at once."""
    got = _left_the_office(state, "shake", xs=(95, 105) * 6 + (105,) + (95,) * 20, until=130, closed={"Hall"}, tuning={"far_move_secs": 45.0})
    assert got == (100, "Kitchen")


def test_a_shut_room_is_not_the_one_it_went_to(state):
    assert _left_the_office(state, "shake", closed={"Kitchen"}) == (12, "Hall")


def test_only_the_room_the_fix_is_in_is_taken(state):
    """The fix is in the shut Kitchen; a sliver of its ellipse in the Hall is no reason to say Hall."""
    kf = {"floor": "F", "x": [95.0, 50.0, 0, 0], "P": pitterpatter.np.diag([400.0, 1.0, 1.0, 1.0])}
    for t in (-8, -4):
        _elect(state, t, OFFICE, tuning=CLOCKS)
    for t in range(0, 24, 4):
        assert _elect(state, t, 95, slot="shake", kf=kf, closed={"Kitchen"}, tuning={**CLOCKS, "zone_prob_smoothing": 0.95}) == "Office"


def test_time_out_of_the_room_is_not_saved(state):
    assert _left_the_office(state, "shake", until=4) is None
    assert "out" in state.zone_state["x"]
    assert "out" not in pitterpatter.runtime_mod.snapshot(0.0, zones=state.zone_state)["things"]["x"]["zone"]


def test_a_lock_gives_way_to_a_moving_collar(state):
    _elect(state, -20, OFFICE)
    state.zone_state["x"]["locked"] = True
    assert _left_the_office(state, "shake") == (8, "Kitchen")


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("slot, x, gone", [
    ("shake", 390, True),    # 2.9 m off the bed and moving
    (None, 390, False),      # nobody says it moved: it waits the dwell
    ("shake", 250, False),   # 1.5 m off: a dot's ordinary wander, moving or not
    ("still", 390, False),   # the collar says it never got up
])
def test_a_moving_collar_off_its_spot_drops_it_at_once(state, slot, x, gone, locked):
    """With the smoothing a house runs, locked or not, and with another spot under the dot."""
    layout = {"tuning": {"subzone_switch_secs": 20.0}}
    square = lambda a, b: Polygon([(a, 0), (b, 0), (b, 100), (a, 100)])
    spots = [("Bed", "Hall", square(0, 100), frozenset()), ("Couch", "Hall", square(360, 400), frozenset())]
    spot = lambda t, at, lock=False: pitterpatter._elect_subzone(state, "x", "F", "Hall", lock, Point(at, 50), None, spots, 100.0, layout, now=float(t), slot=slot)[0]
    for t in range(0, 120, 4):
        spot(t, 50)
    assert spot(120, 50) == "Bed"
    assert spot(124, x, locked) == ("unknown" if gone else "Bed")


def test_dropping_a_spot_does_not_restart_the_wait_of_the_next(state):
    """On the Couch from 4 s, and past 2.5 m from the Bed only at 20 s: the Couch at 24 s, not at 44 s."""
    layout = {"tuning": {"subzone_switch_secs": 20.0, "zone_prob_smoothing": 0.0}}
    square = lambda a, b: Polygon([(a, 0), (b, 0), (b, 100), (a, 100)])
    spots = [("Bed", "Hall", square(0, 100), frozenset()), ("Couch", "Hall", square(250, 400), frozenset())]
    spot = lambda t, at: pitterpatter._elect_subzone(state, "x", "F", "Hall", False, Point(at, 50), None, spots, 100.0, layout, now=float(t), slot="shake")[0]
    for t in range(-80, 4, 4):
        spot(t, 50)
    assert [spot(t, 300 if t < 20 else 390) for t in range(4, 28, 4)] == ["Bed"] * 4 + ["unknown", "Couch"]


def _let_in(state, start, step, new_floor=True):
    """Seconds from the first cycle until a phone kept out of the shut Hall it sits in is let in."""
    for t in range(start, start + 1200, step):
        if _elect(state, t, HALL, kind="phone", new_floor=new_floor and t == start, closed={"Hall"}, doors_shut={"Hall": 5.0}) == "Hall":
            return t - start


def _let_out(state, start, step):
    """Seconds from the first cycle outside until a walking cat is let out of the Hall it is shut in."""
    for t in range(start, start + 1200, step):
        _elect(state, t, OFFICE, kind="cat", closed={"Hall"}, tuning={"door_leave_secs": 3600.0})
        if "x" in state.let_out:
            return t - start


@pytest.fixture
def cat_in_the_hall(state, monkeypatch):
    pets_addon.declare(monkeypatch)
    state.tag_activity["x"] = "shake"
    for t in (0, 10):
        _elect(state, t, HALL, kind="cat", closed={"Hall"} if t else set())
    assert state.shut_in["x"] == ("F", "Hall", None)


def test_a_shut_door_lets_a_phone_in_at_the_panels_slowest_refresh(state, every_minute):
    assert _let_in(state, 10, 62) == 620   # the first cycle past 600 s; a cycle's own work puts them over 60 s apart


def test_a_shut_door_lets_a_walking_pet_out_at_the_panels_slowest_refresh(state, every_minute, cat_in_the_hall):
    assert _let_out(state, 72, 62) == 620


def test_a_clock_set_back_starts_the_time_inside_a_shut_room_again(state):
    assert _elect(state, 5000, HALL, kind="phone", new_floor=True, closed={"Hall"}, doors_shut={"Hall": 5.0}) == "unknown"
    assert _let_in(state, 10, 10, new_floor=False) == 600


def test_a_clock_set_back_starts_the_time_outside_a_shut_room_again(state, cat_in_the_hall):
    assert _elect(state, 5000, OFFICE, kind="cat", closed={"Hall"}, tuning={"door_leave_secs": 3600.0}) == "Hall"
    assert _let_out(state, 20, 10) == 600


KITCHEN = 50
SETTLED = {"motion_settled_move_secs": 120.0}


def _after_a_walk(state, every=5, moved=0.0, until=300, skip=(), **given):
    """A pet whose collar last said moving at ``moved`` and still since, published in the Kitchen at 0 and read in the Hall
    every 4 s but for one cycle in ``every``: when it was first published in the Hall, or None."""
    state.last_moving["x"] = moved
    given = {"kind": "cat", "tuning": SETTLED, "still": True, "cycle": 4.0, **given}
    for i in range(until // 4 + 1):
        if 4 * i in skip:
            continue
        if _elect(state, 4 * i, HALL if i % every else KITCHEN, **given) == "Hall":
            return 4 * i
    return None


def test_a_pet_just_settled_follows_the_room_it_is_mostly_read_in(state):
    """A pet lay down in the next room: single reads of the old one kept breaking the unbroken lead motion_hold_secs asks for."""
    assert _after_a_walk(state) == 116   # the first cycle with four reads in five, once the two minutes are (nearly) watched
    # It counts from here: what was read before it was put in this room does not take it back.
    got = [_elect(state, t, KITCHEN, kind="cat", tuning=SETTLED, still=True, cycle=4.0) for t in range(120, 232, 4)]
    assert got == ["Hall"] * 26 + ["Kitchen"] * 2


@pytest.mark.parametrize("case", [
    {"every": 4},                                       # three reads in four
    {"moved": -301.0},                                  # its collar went still longer ago than five minutes
    {"still": False},                                   # its collar does not say still
    {"kind": "phone"}, {"kind": "bag"},                 # no pet
    {"tuning": {"motion_settled_move_secs": 0.0}},      # off
    {"closed": {"Hall"}, "doors_shut": {"Hall": -60.0}},   # that room's door is shut
    {"hold": True},                                     # a floor change is running
    {"skip": range(60, 120, 4), "until": 160},          # unheard for a minute: the two minutes start again
])
def test_a_pet_stays_put_without_four_reads_in_five_just_after_settling(state, case):
    assert _after_a_walk(state, **case) is None


def test_a_settled_pet_is_not_taken_out_of_the_room_it_is_shut_in(state):
    shut = {"closed": {"Kitchen"}, "doors_shut": {"Kitchen": 1.0}}
    assert _after_a_walk(state, **shut) is None
    assert state.shut_in["x"] == ("F", "Kitchen", 1.0)


@pytest.mark.parametrize("cycle", [1.0, 15.1, 30.1, 60.5])
def test_a_settled_pet_moves_whatever_the_update_interval(state, cycle):
    state.last_moving["x"] = -60.0
    _elect(state, 0, KITCHEN, kind="cat", tuning=SETTLED, still=True, cycle=cycle)
    got = [_elect(state, i * cycle, HALL, kind="cat", tuning={**SETTLED, "motion_hold_secs": 3600.0}, still=True, cycle=cycle)
           for i in range(1, int(250 / cycle))]
    assert got[-1] == "Hall"


def test_reads_from_before_the_clock_was_set_back_do_not_count(state):
    state.last_moving["x"] = 0.0
    for t in range(200, 260, 4):
        _elect(state, t, KITCHEN, kind="cat", tuning=SETTLED, still=True, cycle=4.0)
    _elect(state, 100, KITCHEN, kind="cat", tuning=SETTLED, still=True, cycle=4.0)
    assert [t for t, _room in state.zone_state["x"]["recent"]] == [100.0]

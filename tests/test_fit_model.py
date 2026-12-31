"""A thing whose published fit is the 3D model's (thing_fit_models), and its shadow, which is then the standard one."""
import asyncio
import copy
import math

import pytest

import pitterpatter
from conftest import make_hass
from pitterpatter import engine_state, feedback, fingerprint, shadow
from test_shadow import HOUSE, LAYOUT, UP, _placed, clock  # noqa: F401 - the clock is a fixture

ON = {**HOUSE, "thing_classes": {"x": "cat"}, "thing_fit_models": {"x": "3d"}, "tuning": {"shadow_model": "3d", "shadow_classes": ["cat"]}}
FRAMES = {f: {"ok": True, "theta": 0.0, "tx": 0.0, "ty": 0.0, "scale": 100.0} for f in ("F", "Up")}


class _Model:
    def solve(self, *_a):
        return dict(UP)


@pytest.fixture
def running(clock, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pitterpatter, "_raw_readings", lambda _layout: ({}, {}))
    runner, state = shadow.Shadow(), engine_state.EngineState()
    runner.model, runner.frames = _Model(), FRAMES
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    return runner, state, clock


def _live(running, layout=ON, answer="ask", step=10.0, fp=None, **scores):
    """One cycle of "x" as update_trilateration_and_zone runs it. -> (its case, the fix published)."""
    runner, state, clock = running  # noqa: F811
    clock["t"] += step
    runner.switch(state, layout, "x")
    incumbent = state.last_floor.get("x")
    question = runner.question(state, layout, "x", incumbent, None)
    if answer == "ask":
        answer = question and question()
    hass, data = make_hass(), [{"entity": "x", "data": layout}]
    solved = {f: {"fix": (100.0, 100.0), "conf": conf, "scale": 100.0, "bounds": None, "weighted": [], "fp": fp, "fp_spec": {"matched": fp, "weight": 0.5},
                  "zone_polys": pitterpatter._floor_zone_polygons(hass, data, "x", f)} for f, conf in scores.items()}
    case = pitterpatter._FloorCase(state, hass, "x", layout, [{"name": f, "nearest_m": 3.0} for f in scores], solved, None, incumbent)
    runner.fit(case, answer)
    (floor,) = pitterpatter._run_steps(pitterpatter.FLOOR_STEPS, case)
    fix = runner.spot(case, floor) or solved[floor]["fix"]
    runner.elect(case, answer)
    at, polys = pitterpatter.Point(*map(float, pitterpatter._kalman_position_update(state, "x", floor, fix, 100.0, None))), solved[floor]["zone_polys"]
    pitterpatter._room_this_cycle(state, hass, layout, "x", floor, pitterpatter.find_zone_for_point(hass, data, "x", floor, at), at, state.kf_position_state["x"],
                             polys, 100.0, clock["t"], None, [], challenge=None, new_floor=False)
    runner.place(case, data, {})
    return case, fix


def _until_settled(running, **kw):
    for _ in range(30):
        case, fix = _live(running, F=0.5, Up=0.48, **kw)
    return case, fix


def test_a_thing_on_3d_is_on_the_leaned_floor_at_the_models_spot_and_its_shadow_is_the_standard_model(running):
    case, fix = _until_settled(running)
    own = running[1].shadow["x"]
    assert (case.floor, fix, case.model, case.why) == ("Up", (UP["Up"][1] * 100, UP["Up"][2] * 100), "3d", None)
    assert own.floor == "F" and own.at == ("F", pytest.approx(100.0), pytest.approx(100.0))
    assert case.floor_cands["F"]["score"] == pytest.approx(case.standard["F"] * case.floor_cands["F"]["lean"], abs=1e-3) and case.floor_cands["Up"]["lean"] == 1.0


def test_a_thing_on_standard_is_untouched_by_the_setting_of_another(running):
    case, fix = _until_settled(running, layout={**ON, "thing_fit_models": {"y": "3d"}})
    assert (case.floor, fix, case.model, case.why) == ("F", (100.0, 100.0), None, None)
    assert running[1].shadow["x"].floor == "Up" and "lean" not in case.floor_cands["F"] and case.scores is case.standard


def test_the_match_is_blended_into_the_models_spot_as_the_tie_breaker_does(running, monkeypatch):
    monkeypatch.setattr(pitterpatter, "_fuse_fingerprint", lambda spec, fix, conf: ((fix[0] + spec["match"]["add"], fix[1]), conf, None))
    _case, fix = _live(running, fp={"add": 7.0, "conf": 0.9}, Up=0.9)
    assert fix == (UP["Up"][1] * 100 + 7.0, UP["Up"][2] * 100)


def _match(conf, ratio=1.0):
    return {"x": 0.0, "y": 0.0, "conf": conf, "score": 1.0, "refs": [], "ratio": ratio}


def _pulled(conf, ratio=1.0, weight=0.5, **tuning):
    """How far of the way from the model's spot to the match the blended one is."""
    m = _match(conf, ratio)
    solved = {"fp": m, "conf": 0.5, "fp_spec": {"mode": "fused", "weight": weight, "floor_weight": 0.5, "matched": m}}
    x, y = shadow._fix(solved, {"ok": True, "theta": 0.0, "tx": 0.0, "ty": 0.0, "scale": 1.0}, (0.1, 1.0, 1.0, None), {"tuning": tuning})
    assert x == pytest.approx(y)
    return pytest.approx(1 - x)


@pytest.mark.parametrize(("conf", "share"), [(0.52, 0.0), (0.6, 0.0), (0.675, 0.375), (0.75, 0.75), (0.83, 0.75)])
def test_a_match_pulls_the_models_spot_as_far_as_it_is_good(conf, share):
    assert _pulled(conf) == share


def test_the_matchs_pull_keeps_to_the_blends_own_rules():
    assert _pulled(0.9, weight=0.9) == 1.0, "never past the match"
    assert _pulled(0.9, weight=0.0) == 0.0
    assert _pulled(0.9, ratio=1.2) == 0.75 * fingerprint.trust(1.2), "one of another scale is trusted less"


def test_the_matchs_pull_can_be_set_and_turned_off():
    assert _pulled(0.52, fingerprint_3d_conf=0.0) == 0.5 and _pulled(0.9, fingerprint_3d_conf=0.0) == 0.5, "0: as in the standard blend"
    assert _pulled(0.52, fingerprint_3d_conf=0.5) == 0.75


BROKEN = {"F": (math.nan, 1.0, 1.0, None), "Up": (math.nan, 1.0, 1.0, None)}


@pytest.mark.parametrize(("answer", "why"), [({}, "no_spot"), (ValueError("no"), "error"), (BROKEN, "error"), ({"F": None, "Up": None}, "error"),
                                             ({"F": (0.1, math.nan, 1.0, None), "Up": (0.1, 1.0, 1.0, None)}, "no_spot")])
def test_without_a_usable_answer_the_cycle_is_the_standard_one(running, answer, why):
    case, fix = _live(running, answer=answer, F=0.5, Up=0.48)
    assert (case.floor, fix, case.model, case.why) == ("F", (100.0, 100.0), None, why)
    assert ("x" in running[0].quiet) == (why == "error")


def test_a_floor_that_is_not_lined_up_has_the_standard_fix(running):
    running[0].frames = {"Up": FRAMES["Up"]}
    case, fix = _live(running, F=0.9)
    assert (fix, case.model, case.why) == ((100.0, 100.0), None, "no_spot")


@pytest.mark.parametrize("why", ["off", "class", "building", "error"])
def test_why_there_is_no_3d_fit(running, why):
    layout = {**ON, "tuning": {**ON["tuning"], **({"shadow_model": "off"} if why == "off" else {"shadow_classes": ["dog"]} if why == "class" else {})}}
    if why == "building":
        running[0].model = None
    if why == "error":
        running[0].quiet.add("x")
    case, fix = _live(running, layout=layout, F=0.5, Up=0.48)
    assert (fix, case.model, case.why) == ((100.0, 100.0), None, why)


HALL = {**UP, "F": (0.1, 7.0, 1.0, "Hall"), "Up": (0.3, 1.0, 1.0, "Office")}   # the model has it in the Hall, where the standard fit says Kitchen
STANDARD = {**ON, "thing_fit_models": {}}
BAGS = {"thing_classes": {"x": "backpack"}, "tuning": {"shadow_model": "3d", "shadow_classes": ["backpack"]}}   # put down, and parked


def _held(state):
    """What the election of ``x`` stands on: its floor, and all that is kept of its position and room."""
    return {table: copy.deepcopy(getattr(state, table).get("x")) for table in shadow.HANDED}


def _apart_in_rooms(running, layout, cycles=30, **kw):
    """Both models sure of the floor, and of another room on it, until each has locked its own."""
    for _ in range(cycles):
        _live(running, layout=layout, answer=HALL, F=0.9, **kw)


@pytest.mark.parametrize("to_3d", [True, False])
def test_each_model_keeps_its_own_answer_when_the_fit_model_is_switched(running, to_3d):
    """The room it had elected and locked, its parking clocks and its filter: the published side takes them over, and the shadow the other's."""
    before, after = (STANDARD, ON) if to_3d else (ON, STANDARD)
    before, after = {**before, **BAGS}, {**after, **BAGS}
    _apart_in_rooms(running, before)
    runner, state, _clock = running
    live, beside = _held(state), _held(runner.beside)
    published, other = ("Kitchen", "Hall") if to_3d else ("Hall", "Kitchen")
    assert (live["zone_state"]["zone"], live["zone_state"]["locked"]) == (published, True)
    assert (beside["zone_state"]["zone"], beside["zone_state"]["locked"]) == (other, True)
    runner.switch(state, after, "x")
    assert str(_held(state)) == str(beside) and str(_held(runner.beside)) == str(live)
    assert state.shadow["x"].leads is to_3d and state.shadow["x"].room == published
    for _ in range(3):
        case, _fix = _live(running, layout=after, answer=HALL, F=0.9)
        assert (state.zone_state["x"]["zone"], state.shadow["x"].room) == (other, published)
    assert case.model == ("3d" if to_3d else None)


@pytest.mark.parametrize("to_3d", [True, False])
def test_the_floor_goes_with_the_model_too(running, to_3d):
    before, after = (STANDARD, ON) if to_3d else (ON, STANDARD)
    _until_settled(running, layout=before)
    runner, state, _clock = running
    own = state.shadow["x"]
    had = (state.last_floor["x"], state.floor_since["x"], dict(state.floor_probability["x"]))
    other = (own.floor, own.since, dict(own.floor_probability["x"]))
    assert {had[0], other[0]} == {"F", "Up"}
    case, _fix = _live(running, layout=after, F=0.5, Up=0.48)
    assert (case.floor, case.came_from) == (other[0], other[0]), "no arrival from another floor"
    assert state.floor_since["x"] == other[1] and case.probs == pytest.approx(other[2], abs=0.05)
    assert (own.floor, own.since) == had[:2] and own.floor_probability["x"] == pytest.approx(had[2], abs=0.05)
    assert state.shadow["x"] is own


@pytest.mark.parametrize("to_3d", [True, False])
def test_without_a_shadow_the_lock_of_the_model_before_does_not_hold_the_new_one(running, to_3d):
    """Its room is where the other model had it, but a parked thing's lock would keep it there for good."""
    before, after = {**STANDARD, **BAGS}, {**ON, **BAGS}
    no_bags = {**BAGS, "tuning": {**BAGS["tuning"], "shadow_classes": ["cat"]}}
    if to_3d:
        before = {**before, **no_bags}
    else:
        before, after = after, {**before, **no_bags}
    _apart_in_rooms(running, before)
    runner, state, _clock = running
    if not to_3d:
        state.shadow.pop("x")
    st = state.zone_state["x"]
    assert st["locked"] and st["park"] and st["zone"] == ("Kitchen" if to_3d else "Hall")
    _live(running, layout=after, answer=HALL, F=0.9)
    assert not state.zone_state["x"]["locked"]
    if to_3d:
        assert runner.beside.zone_state["x"]["locked"], "the standard model's own, in the shadow now"
    _apart_in_rooms(running, after, cycles=6)
    assert state.zone_state["x"]["zone"] == ("Hall" if to_3d else "Kitchen")


def test_a_lock_the_shadow_was_only_lent_does_not_hold_it_once_it_is_published(running):
    """A shadow starts with the live lock. Published a minute later that is still the other model's word, not its own."""
    before, after = {**STANDARD, **BAGS}, {**ON, **BAGS}
    _apart_in_rooms(running, {**before, "tuning": {**BAGS["tuning"], "shadow_classes": ["cat"]}})
    _apart_in_rooms(running, before, cycles=2)
    runner, state, _clock = running
    assert runner.beside.zone_state["x"]["locked"] and runner.beside.zone_state["x"]["zone"] == "Kitchen"
    _live(running, layout=after, answer=HALL, F=0.9)
    assert not state.zone_state["x"]["locked"] and runner.beside.zone_state["x"]["locked"]


def test_nothing_changes_hands_while_the_setting_does_not_or_after_a_restart(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    runner, state, _clock = running
    kept, own = state.zone_state["x"], state.shadow["x"]
    runner.switch(state, layout, "x")
    assert state.zone_state["x"] is kept and state.shadow["x"] is own
    fresh = shadow.Shadow()
    fresh.model, fresh.frames = runner.model, runner.frames
    state.shadow.clear()
    fresh.switch(state, layout, "x")
    assert state.zone_state["x"] is kept and kept["locked"]


def test_the_standard_state_stays_published_until_there_is_a_model_to_publish(running):
    before, after = {**STANDARD, **BAGS}, {**ON, **BAGS}
    _apart_in_rooms(running, before)
    runner, state, _clock = running
    model, runner.model = runner.model, None
    assert _live(running, layout=after, answer=None, F=0.9)[0].why == "building"
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Kitchen", True)
    runner.model = model
    _live(running, layout=after, answer=HALL, F=0.9)
    assert (state.zone_state["x"]["zone"], runner.beside.zone_state["x"]["zone"]) == ("Hall", "Kitchen")


def test_taken_off_the_shadows_classes_a_thing_on_3d_gets_the_standard_state_back(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    _runner, state, _clock = running
    case, _fix = _live(running, layout={**layout, "tuning": {**BAGS["tuning"], "shadow_classes": ["cat"]}}, answer=None, F=0.9)
    assert case.why == "class" and (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Kitchen", True)


def test_a_model_that_fails_does_not_leave_its_lock_on_the_standard_fit(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    runner, state, _clock = running
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Hall", True)
    assert _live(running, layout=layout, answer=ValueError("no"), F=0.9)[0].why == "error"
    _live(running, layout=layout, answer=None, F=0.9)
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Kitchen", False)
    kept = state.zone_state["x"]
    state.still_spot["x"] = {"floor": "F"}
    _live(running, layout={**layout, "thing_fit_models": {}}, answer=None, F=0.9)
    assert state.zone_state["x"] is kept, "once"


def test_what_the_standard_fit_locked_while_the_model_was_first_built_does_not_hold_the_model(running):
    """Nothing was restored, so what there is by then is the standard model's; after a restart it is the 3D model's, and is kept."""
    layout = {**ON, **BAGS}
    runner, state, _clock = running
    model, runner.model = runner.model, None
    _apart_in_rooms(running, layout)
    assert state.zone_state["x"]["locked"] and state.zone_state["x"]["zone"] == "Kitchen"
    state.still_spot["x"] = {"floor": "F"}   # the other model's spot is no measure of whether it moves
    runner.model = model
    _live(running, layout=layout, answer={}, F=0.9)
    assert state.zone_state["x"]["locked"], "and stays while the model has no spot"
    _live(running, layout=layout, answer=HALL, F=0.9)
    assert (state.zone_state["x"]["zone"], runner.beside.zone_state["x"]["zone"], runner.beside.zone_state["x"]["locked"]) == ("Hall", "Kitchen", True)
    assert "x" not in state.still_spot and "x" in runner.beside.still_spot


def test_a_restored_lock_is_the_models_the_thing_is_set_to(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    runner, state, _clock = running
    kept, runner.led = state.zone_state["x"], {}
    state.shadow.clear()
    model, runner.model = runner.model, None
    _live(running, layout=layout, answer=None, F=0.9)
    runner.model = model
    _live(running, layout=layout, answer=HALL, F=0.9)
    assert state.zone_state["x"] is kept and kept["locked"]


def test_a_restored_lock_of_a_model_that_then_fails_is_not_the_standard_fits(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    runner, state, _clock = running
    runner.led = {}
    state.shadow.clear()
    _live(running, layout=layout, answer=ValueError("no"), F=0.9)
    _live(running, layout=layout, answer=None, F=0.9)
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Kitchen", False)


def test_a_lock_the_standard_model_took_along_is_its_own_when_it_is_published_again(running):
    before = {**STANDARD, **BAGS, "tuning": {**BAGS["tuning"], "shadow_classes": ["cat"]}}
    _apart_in_rooms(running, before)
    runner, state, _clock = running
    _live(running, layout={**ON, **BAGS}, answer=HALL, F=0.9)
    park = runner.beside.zone_state["x"]["park"]
    runner.switch(state, {**STANDARD, **BAGS}, "x")
    assert state.zone_state["x"]["locked"] and state.zone_state["x"]["park"] is park


def test_a_thing_let_go_of_starts_with_no_models_state(running, monkeypatch):
    """What the standard fit makes of it before the model has a spot again is not the 3D model's."""
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    state = running[1]
    monkeypatch.setattr(pitterpatter, "_engine", state)
    pitterpatter._forget_thing_state("x", keep_sighting=True)
    for _ in range(30):
        _live(running, layout=layout, answer={}, F=0.9)
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Kitchen", True)
    _live(running, layout=layout, answer=HALL, F=0.9)
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Hall", False)


def test_a_shadow_that_never_had_a_spot_of_the_model_is_not_published(running):
    """It was placed by the standard fit too, so its lock is that one's."""
    runner, state, _clock = running
    for _ in range(30):
        _live(running, layout={**STANDARD, **BAGS}, answer={}, F=0.9)
    assert (runner.beside.zone_state["x"]["zone"], runner.beside.zone_state["x"]["locked"]) == ("Kitchen", True)
    _live(running, layout={**ON, **BAGS}, answer=HALL, F=0.9)
    assert (state.zone_state["x"]["zone"], state.zone_state["x"]["locked"]) == ("Hall", False)
    assert (runner.beside.zone_state["x"]["zone"], runner.beside.zone_state["x"]["locked"]) == ("Kitchen", True)


def test_while_the_model_cannot_be_made_the_standard_state_is_published(running):
    layout = {**ON, **BAGS}
    _apart_in_rooms(running, layout)
    runner, state, _clock = running
    kept, model = runner.beside.zone_state["x"], runner.model
    runner.model, runner._failed = None, True
    _live(running, layout=layout, answer=None, F=0.9)
    assert state.zone_state["x"] is kept and kept["zone"] == "Kitchen" and "x" not in state.shadow
    runner.model, runner._failed = model, False
    _live(running, layout=layout, answer=HALL, F=0.9)
    assert (state.zone_state["x"]["zone"], state.shadow["x"].leads) == ("Hall", True)


def test_a_shadow_of_before_its_class_was_taken_off_is_not_published(running):
    """Also with the model gone meanwhile (it could not be made again)."""
    before = {**STANDARD, **BAGS}
    _apart_in_rooms(running, before)
    runner, state, _clock = running
    runner.model = None
    runner.switch(state, {**before, "tuning": {**BAGS["tuning"], "shadow_classes": ["cat"]}}, "x")   # unheard: no more of the cycle runs
    assert "x" not in state.shadow


def test_a_shadow_starts_with_how_long_the_floor_has_been_dark(running):
    runner, state, _clock = running
    state.last_floor["x"], state.floor_dark_cycles["x"] = "F", 960.0
    runner.enter(state, "x", "F", True)
    assert state.shadow["x"].dark_since == 960.0


def test_what_goes_wrong_at_a_switch_costs_the_thing_no_position(running, monkeypatch):
    _until_settled(running, layout=STANDARD)
    monkeypatch.setattr(shadow, "_exchange", lambda *_a: 1 / 0)
    case, fix = _live(running, F=0.5, Up=0.48)
    assert fix == (100.0, 100.0) and case.why == "error" and "x" in running[0].quiet


def test_the_standard_solve_starts_from_where_the_standard_model_had_it(running):
    runner, state, _clock = running
    _until_settled(running)
    assert runner.started(state, ON, "x") is runner.beside.kf_position_state["x"] is not state.kf_position_state["x"]
    runner.model = None   # the plan was moved: neither filter is the standard model's there
    assert runner.started(state, ON, "x") is None
    assert runner.started(state, ON, "y") is None


# --- What is said and kept ---

def _publish(running, case, hass=None, floor="Up", room="Office"):
    runner, state, clock = running  # noqa: F811
    said = runner.publish(hass or make_hass(), state, "x", floor, room, None, case.model)
    runner.show_card(state, "x", clock["t"], floor, room, said, None, case.model, case.why)
    return said


def test_what_is_said_names_the_model_that_was_published(running):
    case, _fix = _until_settled(running)
    said = _publish(running, case)
    now = running[0].feedback.now["x"]
    assert said["floor"] == "F" and now["model"] == "3d" and "why" not in now
    assert now["said"] == {"published": {"floor": "Up", "room": "Office"}, "shadow": {"floor": "F", "room": "Kitchen"}, "raw": {"floor": "Up", "room": UP["Up"][3]}}
    assert running[0].said["x"]["model"] == "3d"


def test_a_cycle_fitted_the_standard_way_has_no_shadow_and_says_why(running):
    _until_settled(running)
    case, _fix = _live(running, answer={}, F=0.5, Up=0.48)
    assert _publish(running, case) is None
    now = running[0].feedback.now["x"]
    assert set(now["said"]) == {"published"} and now["why"] == "no_spot" and "model" not in now


def test_a_question_and_its_answer_name_the_model(running):
    runner, _state, _clock = running
    hass = make_hass()
    hass.async_create_task = lambda coro: asyncio.run(coro)
    case, _fix = _until_settled(running)
    for _ in range(40):
        case, _fix = _live(running, F=0.5, Up=0.48)
        _publish(running, case, hass)
    (_name, event), = hass.events
    assert event["model"] == "3d" and event["published_floor"] == "Up" and event["shadow_floor"] == "F"
    asyncio.run(runner.answered(hass, "x", "published", event["question"]))
    assert runner.answers.answers[0]["model"] == "3d"
    counts = runner.answers.counts()
    assert (counts["published_right"], counts["tie_breaker_right"], counts["standard_right"]) == (1, 1, 0)


def test_answers_are_counted_per_model_and_old_ones_are_of_the_standard_model():
    kept, two = shadow.Answers(), {"published": {"floor": "F"}, "shadow": {"floor": "Up"}}
    kept.load({"answers": [{**two, "answer": "published"}, {**two, "answer": "shadow"}, {**two, "answer": "shadow"},
                           {**two, "answer": "shadow", "model": "3d"}, {**two, "answer": "published", "model": "3d", "source": "barometer"}]})
    counts = kept.counts()
    assert (counts["published_right"], counts["shadow_right"]) == (1, 3)
    assert (counts["standard_right"], counts["tie_breaker_right"]) == (2, 2)
    assert (counts["barometer_standard_right"], counts["barometer_tie_breaker_right"]) == (0, 1)


def test_the_cards_answers_are_counted_per_model():
    kept, foyer, office = feedback.Feedback(), {"floor": "F", "room": "Foyer"}, {"floor": "Up", "room": "Office"}
    said, truth = {"published": foyer, "shadow": office}, {**foyer, "none": False}
    kept.add("x", 1.0, said, truth, 1.0)
    answer, _none = kept.add("x", 2.0, said, truth, 2.0, model="3d")
    assert answer["model"] == "3d" and "model" not in kept.answers[0]
    of = lambda name: (kept.tally[name]["room_right"], kept.tally[name]["room_wrong"])
    assert (of("published"), of("shadow"), of("standard"), of("tie_breaker")) == ((2, 0), (0, 2), (1, 1), (1, 1))
    again = feedback.Feedback()
    again.load(kept.answers)
    assert again.tally == kept.tally


# --- What the published model must not be told, or keep ---

def test_a_proxy_kept_out_of_positioning_is_kept_out_of_the_published_model(running, monkeypatch):
    """The shadow reads every proxy; what is published heeds the proxy's own switch."""
    asked = []
    monkeypatch.setattr(_Model, "solve", lambda _self, raw, quality, *_a: asked.append((dict(raw), quality)) or dict(UP))
    monkeypatch.setattr(pitterpatter, "_raw_readings", lambda _layout: ({"in": 1.0, "out": 0.5}, {"out": 0.5}))
    house = {**ON, "floor": [*ON["floor"], {"name": "G", "receivers": [{"entity_id": "in"}, {"entity_id": "out", "solve": False}]}]}
    _live(running, layout=house, F=0.9)
    _live(running, layout={**house, "thing_fit_models": {}}, F=0.9)
    assert [sorted(raw) for raw, _quality in asked] == [["in"], ["in", "out"]]


def test_after_a_restart_the_standard_solve_does_not_start_from_the_3d_models_spot(running):
    runner, state, _clock = running
    _until_settled(running)
    state.shadow.clear()   # not kept over a restart; the live filter is
    assert state.kf_position_state["x"] and runner.started(state, ON, "x") is None
    assert runner.started(state, {**ON, "thing_fit_models": {}}, "x") is state.kf_position_state["x"]
    _live(running, F=0.5, Up=0.48)
    assert tuple(map(float, runner.beside.kf_position_state["x"]["x"][:2])) == (100.0, 100.0), "its shadow comes from there"


def test_where_the_standard_fit_was_published_the_standard_solve_starts_from_there(running):
    """With the model off, say: nothing is the 3D model's then, and starting afresh each cycle costs three solves for one."""
    runner, state, _clock = running
    state.kf_position_state["x"] = {"floor": "F", "x": [1.0, 2.0, 0.0, 0.0]}
    said = {"t": 1.0, "said": {}}
    runner.feedback.now["x"] = {**said, "why": "off"}
    assert runner.started(state, ON, "x") is state.kf_position_state["x"]
    runner.feedback.now["x"] = {**said, "model": "3d"}
    assert runner.started(state, ON, "x") is None


def test_the_floor_the_standard_model_holds_is_solved_beside_the_published_ones(running):
    runner, state, _clock = running
    _until_settled(running)
    assert (state.last_floor["x"], runner.beside_floor(state, ON, "x")) == ("Up", "F")
    assert runner.beside_floor(state, {**ON, "thing_fit_models": {}}, "x") is None is runner.beside_floor(state, ON, "y")
    near = [{"name": f, "cords": [0] * 3, "nearest_m": m} for m, f in enumerate(("A", "B", "C", "Up", "F", "D"))]
    solved = lambda *a: [c["name"] for c in pitterpatter._floors_to_solve(near, *a)]   # noqa: E731
    assert solved("Up", set()) == ["A", "B", "C", "Up"]
    assert solved("Up", set(), "F") == ["A", "B", "C", "Up", "F"]
    assert solved("Up", set(), "A") == solved("Up", set(), "gone") == ["A", "B", "C", "Up"]


def test_a_thing_released_while_the_model_was_asked_is_not_given_up_on(running):
    runner, state, _clock = running
    monkey = runner.question
    runner.question = lambda *a: (monkey(*a), state.shadow.pop("x"))[0]
    case, fix = _live(running, F=0.5, Up=0.48)
    assert (fix, case.model, case.why) == ((100.0, 100.0), None, "building") and not runner.quiet
    runner.question = monkey
    assert _live(running, F=0.5, Up=0.48)[0].model == "3d"


def test_a_spot_that_is_no_place_is_none_even_where_the_match_alone_places(running, monkeypatch):
    monkeypatch.setattr(pitterpatter, "_fuse_fingerprint", lambda *_a: ((5.0, 5.0), 0.5, None))
    case, fix = _live(running, answer={"F": (0.1, math.nan, 1.0, None), "Up": (0.5, 1.0, 1.0, None)}, fp={"add": 0, "conf": 0.9}, F=0.5, Up=0.48)
    assert "F" not in case.fixes and "F" not in case.answer


def test_the_match_shown_has_the_spot_it_was_blended_with(running):
    fp = {"fix": [1.0, 1.0], "geo": [100.0, 100.0], "x": 1.0, "y": 1.0}
    case, _fix = _live(running, fp=None, Up=0.9)
    case.solved["Up"]["fp"] = fp
    running[0].spot(case, "Up")
    assert case.solved["Up"]["fp"]["geo"] == [UP["Up"][1] * 100, UP["Up"][2] * 100] and fp["geo"] == [100.0, 100.0]


def test_a_cycle_without_a_comparison_ends_the_last_one(running):
    """Else a pin counts against it, and the five minutes the two must differ run on."""
    runner, state, _clock = running
    case, _fix = _until_settled(running)
    _publish(running, case)
    assert runner.said_now("x") and state.shadow["x"].apart
    _publish(running, _live(running, answer={}, F=0.5, Up=0.48)[0])
    assert runner.said_now("x") is None and state.shadow["x"].apart is None
    _publish(running, _until_settled(running)[0])
    runner.model = None
    _publish(running, _live(running, answer=None, F=0.5, Up=0.48)[0])
    assert runner.said_now("x") is None


def test_the_row_of_a_thing_back_on_the_standard_model_does_not_name_the_3d_one():
    rows = pitterpatter.update_or_add_entry([], {"ent": "x", "floor": "F", "model": "3d"})
    assert pitterpatter.update_or_add_entry(rows, {"ent": "x", "floor": "Up"}) == [{"ent": "x", "floor": "Up"}]


def test_a_lean_of_next_to_nothing_is_not_logged_as_nothing(running):
    """Both floors may lie far above one that was not solved: a replay needs which of the two was leaned less."""
    case, _fix = _live(running, answer={"F": (3.0, 1.0, 1.0, None), "Up": (2.7, 1.0, 1.0, None), "Attic": (0.01, 1.0, 1.0, None)}, F=0.5, Up=0.48)
    assert 0 < case.floor_cands["F"]["lean"] < case.floor_cands["Up"]["lean"] < 1e-4
    assert case.floor_cands["Up"]["lean"] == pytest.approx(case.scores["Up"] / case.standard["Up"], rel=1e-6)


def test_switched_there_and_back_and_there_again_the_models_state_is_still_its_own(running):
    _apart_in_rooms(running, {**STANDARD, **BAGS})
    runner, state, _clock = running
    kept = runner.beside.zone_state["x"]
    for layout, table in (({**ON, **BAGS}, state), ({**STANDARD, **BAGS}, runner.beside), ({**ON, **BAGS}, state)):
        _live(running, layout=layout, answer=HALL, F=0.9)
        assert table.zone_state["x"] is kept and kept["locked"]

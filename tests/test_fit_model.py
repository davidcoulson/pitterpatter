"""A thing whose published fit is the 3D model's (thing_fit_models), and its shadow, which is then the standard one."""
import asyncio
import math

import pytest

import sextant
from conftest import make_hass
from sextant import engine_state, feedback, fingerprint, shadow
from test_shadow import HOUSE, LAYOUT, UP, _placed, clock  # noqa: F401 - the clock is a fixture

ON = {**HOUSE, "thing_classes": {"x": "cat"}, "thing_fit_models": {"x": "3d"}, "tuning": {"shadow_model": "3d", "shadow_classes": ["cat"]}}
FRAMES = {f: {"ok": True, "theta": 0.0, "tx": 0.0, "ty": 0.0, "scale": 100.0} for f in ("F", "Up")}


class _Model:
    def solve(self, *_a):
        return dict(UP)


@pytest.fixture
def running(clock, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sextant, "_raw_readings", lambda _layout: ({}, {}))
    runner, state = shadow.Shadow(), engine_state.EngineState()
    runner.model, runner.frames = _Model(), FRAMES
    monkeypatch.setattr(sextant, "_shadow_floor", runner)
    return runner, state, clock


def _live(running, layout=ON, answer="ask", step=10.0, fp=None, **scores):
    """One cycle of "x" as update_trilateration_and_zone runs it. -> (its case, the fix published)."""
    runner, state, clock = running  # noqa: F811
    clock["t"] += step
    incumbent = state.last_floor.get("x")
    question = runner.question(state, layout, "x", incumbent, None)
    if answer == "ask":
        answer = question and question()
    hass, data = make_hass(), [{"entity": "x", "data": layout}]
    solved = {f: {"fix": (100.0, 100.0), "conf": conf, "scale": 100.0, "bounds": None, "weighted": [], "fp": fp, "fp_spec": {"matched": fp, "weight": 0.5},
                  "zone_polys": sextant._floor_zone_polygons(hass, data, "x", f)} for f, conf in scores.items()}
    case = sextant._FloorCase(state, hass, "x", layout, [{"name": f, "nearest_m": 3.0} for f in scores], solved, None, incumbent)
    runner.fit(case, answer)
    (floor,) = sextant._run_steps(sextant.FLOOR_STEPS, case)
    fix = runner.spot(case, floor) or solved[floor]["fix"]
    runner.elect(case, answer)
    sextant._kalman_position_update(state, "x", floor, fix, 100.0, None)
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
    monkeypatch.setattr(sextant, "_fuse_fingerprint", lambda spec, fix, conf: ((fix[0] + spec["match"]["add"], fix[1]), conf, None))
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


@pytest.mark.parametrize("to_3d", [True, False])
def test_switching_keeps_the_live_state_and_starts_the_shadow_from_it(running, to_3d):
    before, after = (({**ON, "thing_fit_models": {}}), ON)[::1 if to_3d else -1]
    _until_settled(running, layout=before)
    runner, state, _clock = running
    kept, odds, since, own = state.kf_position_state["x"], dict(state.floor_probability["x"]), state.floor_since["x"], state.shadow["x"]
    at, floor = tuple(map(float, kept["x"][:2])), state.last_floor["x"]
    question = runner.question(state, after, "x", floor, None)
    new = state.shadow["x"]
    assert question and new is not own and new.leads is to_3d
    assert (new.floor, new.floor_probability["x"], new.since) == (floor, odds, since)
    assert tuple(map(float, runner.beside.kf_position_state["x"]["x"][:2])) == at
    assert state.kf_position_state["x"] is kept and state.last_floor["x"] == floor
    runner.question(state, after, "x", floor, None)
    assert state.shadow["x"] is new, "made again once"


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
    monkeypatch.setattr(sextant, "_raw_readings", lambda _layout: ({"in": 1.0, "out": 0.5}, {"out": 0.5}))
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
    solved = lambda *a: [c["name"] for c in sextant._floors_to_solve(near, *a)]   # noqa: E731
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
    monkeypatch.setattr(sextant, "_fuse_fingerprint", lambda *_a: ((5.0, 5.0), 0.5, None))
    case, fix = _live(running, answer={"F": (0.1, math.nan, 1.0, None), "Up": (0.5, 1.0, 1.0, None)}, fp={"add": 0, "conf": 0.9}, F=0.5, Up=0.48)
    assert "F" not in case.fixes and "F" not in case.answer


def test_the_match_shown_has_the_spot_it_was_blended_with(running):
    fp = {"fix": [1.0, 1.0], "geo": [100.0, 100.0], "x": 1.0, "y": 1.0}
    case, _fix = _live(running, fp=None, Up=0.9)
    case.solved["Up"]["fp"] = fp
    shadow.Shadow.spot(case, "Up")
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
    rows = sextant.update_or_add_entry([], {"ent": "x", "floor": "F", "model": "3d"})
    assert sextant.update_or_add_entry(rows, {"ent": "x", "floor": "Up"}) == [{"ent": "x", "floor": "Up"}]


def test_a_lean_of_next_to_nothing_is_not_logged_as_nothing(running):
    """Both floors may lie far above one that was not solved: a replay needs which of the two was leaned less."""
    case, _fix = _live(running, answer={"F": (3.0, 1.0, 1.0, None), "Up": (2.7, 1.0, 1.0, None), "Attic": (0.01, 1.0, 1.0, None)}, F=0.5, Up=0.48)
    assert 0 < case.floor_cands["F"]["lean"] < case.floor_cands["Up"]["lean"] < 1e-4
    assert case.floor_cands["Up"]["lean"] == pytest.approx(case.scores["Up"] / case.standard["Up"], rel=1e-6)

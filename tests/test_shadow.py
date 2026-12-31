"""shadow: a second floor election beside the published one, and what people answered when the two differed."""
import asyncio
import math
import random
import types

import pytest

import pitterpatter
import pitterpatter.shadow as shadow
from conftest import make_hass
from pitterpatter import engine_state, storage
from pitterpatter.storage import load_shadow, save_shadow

LAYOUT = {"floor": [{"name": name, "scale": 100.0, "receivers": [], "zones": []} for name in ("F", "Up")],
          "thing_classes": {"x": "cat", "z": "phone", "purse": "purse"}}
EVEN = {"F": (0.1, 1.0, 1.0, "Kitchen"), "Up": (0.1, 1.0, 1.0, "Office")}      # the model says nothing of the floor
UP = {"F": (0.3, 1.0, 1.0, "Kitchen"), "Up": (0.1, 2.0, 1.0, "Office")}        # the model is sure of Up


@pytest.fixture
def clock(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(pitterpatter.time, "time", lambda: clock["t"])
    return clock


def _cycle(runner, state, answer, clock, step=10.0, layout=LAYOUT, **scores):
    """One cycle of "x": the live election and the shadow's, as update_trilateration_and_zone runs them. -> the live floor."""
    clock["t"] += step
    incumbent = state.last_floor.get("x")
    runner.enter(state, "x", incumbent)
    solved = {f: {"fix": (100.0, 100.0), "conf": conf} for f, conf in scores.items()}
    case = pitterpatter._FloorCase(state, make_hass(), "x", layout, [{"name": f, "nearest_m": 3.0} for f in scores], solved, None, incumbent)
    (floor,) = pitterpatter._run_steps(pitterpatter.FLOOR_STEPS, case)
    if floor is not None:
        runner.elect(case, answer)
    return floor


# --- The tie rule ---

def test_a_clear_lead_is_left_as_it_is():
    scores = {"F": 0.5, "Up": 0.39}
    assert shadow.lean(scores, UP) == scores


def test_a_near_tie_is_leaned_to_the_floor_that_explains_the_readings():
    leaned = shadow.lean({"F": 0.5, "Up": 0.4}, UP)
    assert leaned["Up"] == 0.4 and leaned["F"] == pytest.approx(0.5 * math.exp(-0.2 / 0.078))


def test_a_floor_the_model_does_not_know_leaves_the_scores_alone():
    for answer in ({}, {"F": UP["F"]}):
        assert shadow.lean({"F": 0.5, "Up": 0.45}, answer) == {"F": 0.5, "Up": 0.45}
    assert shadow.lean({"F": 0.5}, UP) == {"F": 0.5}
    assert shadow.lean({"F": 0.0, "Up": 0.0}, UP) == {"F": 0.0, "Up": 0.0}


# --- The second election ---

@pytest.mark.parametrize("seed", range(6))
def test_the_shadow_is_the_live_election_when_the_model_says_nothing(clock, seed):
    draw, state, runner = random.Random(seed), engine_state.EngineState(), shadow.Shadow()
    floors, lead = set(), 0.0
    for n in range(600):
        if n % 25 == 0:
            lead = draw.uniform(-0.3, 0.3)
        up = 0.5 + lead + draw.uniform(-0.05, 0.05)
        scores = {"F": 1.0 - up, "Up": up}
        if draw.random() < 0.15:   # a floor goes unsolved, now and then for longer than the grace
            scores.pop(draw.choice(("F", "Up")))
        if n % 100 == 50:
            state.collar_run["x"] = [clock["t"] - 9000, clock["t"] + 200]
        live = _cycle(runner, state, EVEN, clock, step=draw.choice((2.0, 10.0, 40.0)), **scores)
        own = state.shadow["x"]
        assert own.floor == state.last_floor.get("x"), n
        assert own.floor_probability.get("x") == state.floor_probability.get("x"), n
        assert own.since == state.floor_since.get("x") and own.challenge == state.floor_challenge.get("x"), n
        floors.add(live)
    assert floors >= {"F", "Up"}


def test_the_shadow_moves_on_its_own_and_the_live_election_does_not_notice(clock):
    alone, both, runner = engine_state.EngineState(), engine_state.EngineState(), shadow.Shadow()
    start = clock["t"]
    lived = [_cycle(shadow.Shadow(), alone, EVEN, clock, F=0.5, Up=0.45) for _ in range(40)]
    clock["t"] = start
    assert [_cycle(runner, both, UP, clock, F=0.5, Up=0.45) for _ in range(40)] == lived == ["F"] * 40
    assert both.shadow["x"].floor == "Up"
    assert both.floor_probability == alone.floor_probability and both.last_floor == alone.last_floor


def test_it_starts_where_the_live_election_stands(clock):
    state = engine_state.EngineState()
    for _ in range(5):
        _cycle(shadow.Shadow(), state, EVEN, clock, F=0.9, Up=0.1)
    state.shadow.clear()
    shadow.Shadow().enter(state, "x", "F")
    own = state.shadow["x"]
    assert own.floor == "F" and own.since == state.floor_since["x"]
    assert own.floor_probability["x"] == state.floor_probability["x"] and own.floor_probability["x"] is not state.floor_probability["x"]


def test_a_floor_gone_from_the_plan_starts_it_afresh(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    for _ in range(40):
        _cycle(runner, state, UP, clock, F=0.5, Up=0.45)
    assert state.shadow["x"].floor == "Up"
    renamed = {"floor": [{**f, "name": {"Up": "Loft"}.get(f["name"], f["name"])} for f in LAYOUT["floor"]]}
    _cycle(runner, state, {}, clock, layout=renamed, F=0.5, Loft=0.1)
    assert state.shadow["x"].floor == "F" and "Up" not in state.shadow["x"].floor_probability["x"]


def test_a_hold_of_the_live_floor_holds_the_shadow_only_while_it_is_there(clock, monkeypatch):
    seen = []
    elect = pitterpatter._elect_floor
    monkeypatch.setattr(pitterpatter, "_elect_floor", lambda *a, **kw: seen.append((a[1], kw["held"], kw["shut_in"], kw["parked"])) or elect(*a, **kw))
    monkeypatch.setattr(pitterpatter, "_floor_held", lambda *_a: True)
    monkeypatch.setattr(pitterpatter, "_companion_holds_floor", lambda *_a: True)
    state, runner = engine_state.EngineState(), shadow.Shadow()
    _cycle(runner, state, EVEN, clock, F=0.9, Up=0.1)
    _cycle(runner, state, EVEN, clock, F=0.9, Up=0.1)
    assert seen[-1] == seen[-2] == ("F", True, True, False)
    state.shadow["x"].floor = "Up"
    _cycle(runner, state, EVEN, clock, F=0.9, Up=0.1)
    assert seen[-2:] == [("F", True, True, False), ("Up", False, False, False)]
    monkeypatch.setattr(pitterpatter, "_collar_holds_floor", lambda *_a: True)
    state.shadow["x"].floor = "Up"
    _cycle(runner, state, EVEN, clock, F=0.9, Up=0.1)
    assert seen[-1] == ("Up", False, True, False)


# --- Its position and room ---

def _room(name, x):
    return {"entity_id": name, "cords": [{"x": x + a, "y": b} for a, b in ((0, 0), (500, 0), (500, 500), (0, 500))]}


HOUSE = {**LAYOUT, "floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [_room("Kitchen", 0), _room("Hall", 500)]},
                             {"name": "Up", "scale": 100.0, "receivers": [], "zones": [_room("Office", 0)]}]}


def _placed(runner, state, clock, fix, entity="x", shadowed=True, step=5.0, epochs=None, **scores):
    """One cycle of the thing at ``fix`` on every floor, placed by the shadow. -> its shadow election."""
    clock["t"] += step
    runner.model = runner.model or object()
    incumbent = state.last_floor.get(entity)
    if shadowed:
        runner.enter(state, entity, incumbent)
    hass, data = make_hass(), [{"entity": entity, "data": HOUSE}]
    solved = {f: {"fix": fix, "conf": conf, "scale": 100.0, "bounds": None, "weighted": [], "fp": None, "fp_spec": None,
                  "zone_polys": pitterpatter._floor_zone_polygons(hass, data, entity, f)} for f, conf in scores.items()}
    case = pitterpatter._FloorCase(state, hass, entity, HOUSE, [{"name": f, "nearest_m": 3.0} for f in scores], solved, None, incumbent)
    if pitterpatter._run_steps(pitterpatter.FLOOR_STEPS, case)[0] is not None:
        runner.elect(case, {})
        runner.place(case, data, epochs or {})
    assert entity not in runner.quiet
    return state.shadow.get(entity)


def test_the_shadow_places_a_thing_and_the_live_position_and_room_are_not_touched(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    own = _placed(runner, state, clock, (100.0, 100.0), F=0.9)
    assert (own.at, own.room) == (("F", 100.0, 100.0), "Kitchen")
    assert not (state.kf_position_state or state.zone_state or state.still_spot or state.last_moving or state.door_seen)


def test_a_shadow_starts_with_what_is_known_of_the_thing_and_goes_its_own_way(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    state.zone_state["x"] = {"zone": "Hall", "floor": "F"}
    state.let_out["x"], state.last_floor["x"] = ["F", "Hall"], "F"
    runner.model = object()
    runner.enter(state, "x", "F")
    beside = runner.beside
    assert beside.zone_state == state.zone_state and beside.let_out == state.let_out
    beside.zone_state["x"]["zone"] = "Kitchen"
    beside.let_out["x"].append(1)
    assert state.zone_state["x"]["zone"] == "Hall" and state.let_out["x"] == ["F", "Hall"]
    state.shadow.pop("x")               # let go of, live
    state.zone_state.pop("x")
    runner.enter(state, "x", "F")
    assert "x" not in beside.zone_state and beside.let_out["x"] == ["F", "Hall"]


def test_on_another_floor_the_position_and_the_room_start_anew(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    for _ in range(4):
        own = _placed(runner, state, clock, (900.0, 100.0), F=0.9, Up=0.1)
    assert own.room == "Hall" and "x" not in runner.beside.floor_arrived
    while own.floor == "F":
        own = _placed(runner, state, clock, (100.0, 100.0), step=30.0, F=0.1, Up=0.9)
    assert (own.at, own.room) == (("Up", 100.0, 100.0), "Office") and runner.beside.floor_arrived["x"] == clock["t"]


def test_a_floor_held_dark_keeps_the_last_position_and_a_plan_moved_meanwhile_places_nothing(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    _placed(runner, state, clock, (100.0, 100.0), F=0.9, Up=0.1)
    own = _placed(runner, state, clock, (300.0, 300.0), Up=0.1)
    assert (own.floor, own.at, own.room) == ("F", ("F", 100.0, 100.0), "Kitchen")
    own = _placed(runner, state, clock, (300.0, 300.0), epochs={"F": -1}, F=0.9, Up=0.1)
    assert own.at == ("F", 100.0, 100.0)


def test_a_thing_without_a_shadow_is_where_the_live_one_has_it(clock):
    """The rules that ask where a thing's owner's other things are find those too."""
    state, runner = engine_state.EngineState(), shadow.Shadow()
    state.zone_state["purse"], state.last_floor["purse"] = {"zone": "Hall", "floor": "F"}, "F"
    assert _placed(runner, state, clock, (100.0, 100.0), entity="purse", shadowed=False, F=0.9) is None
    assert runner.beside.zone_state["purse"] is state.zone_state["purse"]


def test_a_thing_placed_before_the_first_shadow_is_where_the_live_one_has_it_from_the_start(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    state.zone_state["watch"], state.shut_in["watch"] = {"zone": "Bedroom"}, {"room": "Bedroom"}   # and not solved since
    _placed(runner, state, clock, (100.0, 100.0), F=0.9)
    assert runner.beside.zone_state["watch"] is state.zone_state["watch"]
    assert runner.beside.shut_in["watch"] is state.shut_in["watch"]
    assert runner.beside.zone_state["x"] is not state.zone_state.get("x"), "one with a shadow has its own"


def test_nothing_is_kept_beside_of_a_thing_forgotten_or_with_the_shadow_off(clock, monkeypatch):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    monkeypatch.setattr(pitterpatter, "_engine", state)
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    for forget in (lambda: pitterpatter._forget_thing_state("x", keep_sighting=True), lambda: runner.refresh(make_hass(), state, LAYOUT, 1)):
        _placed(runner, state, clock, (100.0, 100.0), F=0.9)
        assert runner.beside.zone_state and runner.beside.floor_probability
        forget()
        assert not any(getattr(runner.beside, table) for table in (*shadow.OWN, "floor_probability"))


def test_a_dark_cycle_breaks_the_run_that_lets_a_thing_out_of_a_shut_room(clock):
    """As in the live election: only a floor that led in every cycle takes it out."""
    state, runner = engine_state.EngineState(), shadow.Shadow()
    for _ in range(4):
        _placed(runner, state, clock, (100.0, 100.0), F=0.9, Up=0.1)
    _placed(runner, state, clock, (100.0, 100.0), F=0.4, Up=0.5)
    assert runner.beside.behind_since["x"][0] == "F"
    state.last_floor["x"] = "Up"       # the live one has gone up, and F goes dark
    own = _placed(runner, state, clock, (100.0, 100.0), Up=0.5)
    assert own.floor == "F" and "x" not in runner.beside.behind_since


def test_a_look_of_the_shadow_at_a_watch_is_not_kept_for_the_live_elections(clock, monkeypatch):
    runner, source = shadow.Shadow(), types.SimpleNamespace(worn=lambda *_a: True)
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    monkeypatch.setattr(pitterpatter, "_adverts", lambda _engine: source)
    monkeypatch.setattr(pitterpatter, "_adverts_held", {})
    assert pitterpatter._advert(runner.beside, "worn", None, "watch", 60) is True and pitterpatter._adverts_held == {}
    assert pitterpatter._advert(engine_state.EngineState(), "worn", None, "watch", 60) is True and pitterpatter._adverts_held


FRAME = {"ok": True, "origin": [0.0, 0.0]}


def test_a_spot_is_put_on_the_plan_the_model_was_made_of(models, clock, monkeypatch):
    """Not on one whose registration moved while the next model is being built."""
    made = []
    monkeypatch.setattr(shadow.registration, "solve", lambda layout: {"floors": {"F": layout["frame"]}})
    monkeypatch.setattr(shadow.registration, "from_house", lambda frame, x, y: made.append(frame) or (x, y))
    state, runner = engine_state.EngineState(), shadow.Shadow()

    async def build(version):
        hass = types.SimpleNamespace(async_add_executor_job=_now, async_create_background_task=lambda coro, _name: asyncio.ensure_future(coro))
        runner.refresh(hass, state, {**_on(), "frame": f"frame {version}"}, version)
        await runner._task

    async def _now(job, *a):
        return job(*a)

    asyncio.run(build(1))
    ask = lambda: runner.question(state, {**_on(), "frame": "frame 2"}, "x", "F", {"raw": {}})   # noqa: E731
    assert ask() is not None and state.shadow["x"].frames == {"F": "frame 1"}
    asyncio.run(build(2))
    assert state.shadow["x"].frames == {"F": "frame 1"}, "an answer on its way is still the first one's"
    assert ask() is not None and state.shadow["x"].frames == {"F": "frame 2"}


def test_a_plan_moved_to_another_frame_takes_the_places_on_the_old_one_with_it(clock):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    own = _placed(runner, state, clock, (100.0, 100.0), F=0.9)
    runner.feedback.now.update({"x": {"at": {"shadow": {"floor": "F"}, "raw": {"floor": "Up"}}}, "z": {}})
    own.answer, own.frames = {"F": (0.1, 1.0, 1.0, "Kitchen")}, {"F": {"ok": True}}
    runner.moved(state, "F")
    assert own.answer == {} and own.frames == {}, "a model made again in mid-cycle must not place it by the old one's"
    assert own.at is None and runner.feedback.now == {"x": {"at": {"raw": {"floor": "Up"}}}, "z": {}}
    assert runner.model is None and runner._made is None, "made of the old plan"


def test_the_blend_takes_the_match_the_live_solve_made_unrounded(clock):
    spec = {"mode": "fingerprint", "thing": {}, "refs": {}, "weight": 1.0, "floor_weight": 1.0,
            "match": {"x": 123.456, "y": 7.891, "conf": 0.5, "score": 0.1, "refs": [], "ratio": 1.23456}}
    live = pitterpatter._fuse_fingerprint(spec, (1.0, 1.0), 0.5)[0]
    assert live == (123.456, 7.891) and spec["matched"] is spec["match"]


# --- What it says, and when it asks ---

def _apart(runner, state, hass, clock, secs, step=10.0, floor="F", room="Kitchen"):
    for _ in range(int(secs / step)):
        clock["t"] += step
        runner.publish(hass, state, "x", floor, room)


@pytest.fixture
def differing(clock):
    """A runner whose shadow has "x" on Up in the Office."""
    hass, state, runner = make_hass(), engine_state.EngineState(), shadow.Shadow()
    runner.model = object()
    hass.async_create_task = lambda coro: asyncio.run(coro)
    runner.enter(state, "x", "Up")
    own = state.shadow["x"]
    own.room, own.answer, own.at = "Office", UP, ("Up", 200.004, 100.0)
    own.frames = {"Up": {"ok": True, "theta": 0.0, "tx": 0.0, "ty": 0.0, "scale": 50.0}}
    return hass, state, runner


def test_what_goes_in_the_log_and_on_the_sensor(differing):
    hass, state, runner = differing
    assert runner.publish(hass, state, "x", "F", "Kitchen") == {
        "floor": "Up", "room": "Office", "cords": [200.0, 100.0], "spot": [2.0, 1.0], "costs": {"F": 0.3, "Up": 0.1}}
    runner.show_card(state, "x", 5.0, "F", "Kitchen", runner.publish(hass, state, "x", "F", "Kitchen"), None)
    assert runner.feedback.now["x"]["at"] == {"shadow": {"floor": "Up", "cords": [200.0, 100.0]}, "raw": {"floor": "Up", "cords": [100.0, 50.0]}}
    state.shadow["x"].answer, state.shadow["x"].at = {}, ("F", 5.0, 5.0)   # last placed on a floor it is not on any more
    assert runner.publish(hass, state, "x", "F", "Kitchen") == {"floor": "Up", "room": "Office", "cords": None, "spot": None, "costs": {}}


def test_one_event_a_spell_after_five_minutes_apart(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 300)
    assert hass.events == []
    _apart(runner, state, hass, clock, 10)
    assert hass.events == [("pitterpatter_shadow_disagrees", {"thing": "x", "published_floor": "F", "published_room": "Kitchen",
                                                         "shadow_floor": "Up", "shadow_room": "Office", "question": int(clock["t"]), "last_asked": None})]
    asked = int(clock["t"])
    _apart(runner, state, hass, clock, 3600)
    assert len(hass.events) == 1 and runner.answers.counts()["asked"] == 1
    _apart(runner, state, hass, clock, 10, floor="Up", room="Office")   # they agree: the spell is over
    _apart(runner, state, hass, clock, 400)
    assert len(hass.events) == 2 and hass.events[1][1]["last_asked"] == asked


def _says(runner, state, hass, clock, secs, barometer, floor="F"):
    for _ in range(secs // 10):
        clock["t"] += 10
        runner.publish(hass, state, "x", floor, "Kitchen", barometer)


@pytest.mark.parametrize(("says", "count"), [("F", "barometer_published_right"), ("Up", "barometer_shadow_right")])
def test_a_settled_barometer_answers_for_itself_and_nobody_is_asked(differing, clock, says, count):
    hass, state, runner = differing
    _says(runner, state, hass, clock, 300, says)
    assert runner.answers.answers == []
    _says(runner, state, hass, clock, 1800, says)
    assert hass.events == [] and [a["source"] for a in runner.answers.answers] == ["barometer"], "once a spell"
    counts = {name: n for name, n in runner.answers.counts().items() if name not in BY_MODEL}
    assert counts.pop(count) == 1 and not any(counts.values()), "apart from what people said"
    _says(runner, state, hass, clock, 10, says, floor="Up")
    _says(runner, state, hass, clock, 310, says)
    assert len(runner.answers.answers) == 2


def test_a_barometer_that_settles_after_the_question_answers_too(differing, clock):
    hass, state, runner = differing
    _says(runner, state, hass, clock, 310, "Attic")   # a floor neither says
    _says(runner, state, hass, clock, 60, None)
    assert len(hass.events) == 1 and runner.answers.answers == []
    _says(runner, state, hass, clock, 60, "Up")
    assert asyncio.run(runner.answered(hass, "x", "published")) is True
    assert _answered(runner) == {"asked": 1, "published_right": 1, "barometer_shadow_right": 1}


def test_the_barometers_offsets_are_stored_with_the_answers(monkeypatch):
    kept = {"offset": -46.0, "of": ["sensor.a", "sensor.b"]}
    store = {"data": {"asked": 1, "answers": [], "questions": [], "barometer": {"x": kept}}}

    async def load(_hass):
        return store["data"]

    async def save(_hass, data):
        store["data"] = data

    monkeypatch.setattr(shadow, "load_shadow", load)
    monkeypatch.setattr(shadow, "save_shadow", save)
    runner, hass = shadow.Shadow(), make_hass()
    asyncio.run(runner.load(hass))
    assert runner.barometer.stored() == {"x": kept}
    runner.barometer.things["x"].offset = -40.0
    runner.barometer.changed = True
    hass.async_create_task = lambda coro: asyncio.run(coro)
    runner.measured(hass, LAYOUT, "x", "F")
    assert store["data"]["barometer"]["x"]["offset"] == -40.0 and store["data"]["asked"] == 1
    store["data"] = None
    runner.measured(hass, LAYOUT, "x", "F")
    assert store["data"] is None, "nothing new, nothing written"


def test_the_barometer_is_read_whatever_the_shadow_does_and_never_costs_a_cycle(monkeypatch, caplog):
    runner, hass = shadow.Shadow(), make_hass()
    said = {"floor": "Up", "pa": -36.0, "offset": 1.0}
    monkeypatch.setattr(runner.barometer, "read", lambda *_a: dict(said))
    assert runner.measured(hass, LAYOUT, "x", "F") == said
    assert runner.measured(hass, LAYOUT, "x", None) == {**said, "floor": None}, "outside: level with a floor, and on none"
    monkeypatch.setattr(runner.barometer, "read", lambda *_a: 1 / 0)
    assert runner.measured(hass, LAYOUT, "x", "F") is runner.measured(hass, LAYOUT, "x", "F") is None
    assert caplog.text.count("could not be read") == 1


def test_a_long_update_interval_is_no_gap(differing, clock, monkeypatch):
    hass, state, runner = differing
    monkeypatch.setattr(pitterpatter, "cycle_interval", lambda _now=None: 120)
    _apart(runner, state, hass, clock, 500, step=121.0)
    assert len(hass.events) == 1
    assert runner.said_now("x") is not None
    clock["t"] += 121
    assert runner.said_now("x") is not None, "the newest there is"


def test_a_thing_outside_is_on_neither_floor(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 290)
    assert runner.publish(hass, state, "x", None, None)["floor"] == "Up"
    _apart(runner, state, hass, clock, 290)
    assert hass.events == []
    runner.publish(hass, state, "x", None, None)
    assert asyncio.run(runner.answered(hass, "x", "shadow")) is False


def test_a_thing_not_placed_for_a_while_starts_its_five_minutes_again(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 290)
    clock["t"] += 120
    _apart(runner, state, hass, clock, 290)
    assert hass.events == []


# --- Answers ---

def _pin(runner, hass, number, floor, thing="x"):
    asyncio.run(runner.pinned(hass, {"id": number, "entity": thing, "floor": floor}, runner.said_now(thing)))


BY_MODEL = ("standard_right", "tie_breaker_right", "barometer_standard_right", "barometer_tie_breaker_right")   # test_fit_model.py


def _answered(runner):
    return {k: v for k, v in runner.answers.counts().items() if v and k not in BY_MODEL}


def test_an_answer_goes_with_the_question_asked_not_with_what_is_said_by_then(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 320)
    own = state.shadow["x"]
    own.floor, own.room = "F", "Hall"
    _apart(runner, state, hass, clock, 600)
    assert asyncio.run(runner.answered(hass, "x", "shadow")) is True
    (kept,) = runner.answers.answers
    assert kept["published"] == {"floor": "F", "room": "Kitchen"} and kept["shadow"] == {"floor": "Up", "room": "Office"}
    assert _answered(runner) == {"asked": 1, "shadow_right": 1}


def test_an_answer_that_names_its_question_goes_with_that_one(differing, clock):
    hass, state, runner = differing
    own = state.shadow["x"]
    _apart(runner, state, hass, clock, 320)
    _apart(runner, state, hass, clock, 10, floor="Up", room="Office")     # they agree
    own.floor, own.room = "F", "Hall"                                     # and differ again, the other way round
    _apart(runner, state, hass, clock, 320, floor="Up", room="Office")
    first, second = (event["question"] for _name, event in hass.events)
    assert asyncio.run(runner.answered(hass, "x", "published", first)) is True
    assert [(a["question"], a["published"]["floor"]) for a in runner.answers.answers] == [(first, "F")]
    asyncio.run(runner.answered(hass, "x", "shadow", second))
    asyncio.run(runner.answered(hass, "x", "shadow", first))              # thought better of it
    assert _answered(runner) == {"asked": 2, "shadow_right": 2}
    assert asyncio.run(runner.answered(hass, "x", "shadow", first - 1)) is False
    assert asyncio.run(runner.answered(hass, "y", "shadow", first)) is False


def test_two_people_answering_one_question_are_one_answer_the_last(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 320)
    for answer in ("shadow", "neither"):
        asyncio.run(runner.answered(hass, "x", answer))
    assert _answered(runner) == {"asked": 1, "neither": 1}


def test_an_answer_nobody_was_asked_for_needs_two_floors_that_differ(differing, clock):
    hass, state, runner = differing
    assert asyncio.run(runner.answered(hass, "y", "shadow")) is False
    _apart(runner, state, hass, clock, 20, floor="Up", room="Office")
    assert asyncio.run(runner.answered(hass, "x", "shadow")) is False
    _apart(runner, state, hass, clock, 20)
    assert asyncio.run(runner.answered(hass, "x", "published")) is True
    assert _answered(runner) == {"published_right": 1}


@pytest.mark.parametrize("floor,count", [("F", "published_right"), ("Up", "shadow_right"), ("Attic", "neither")])
def test_a_pin_is_an_answer(differing, clock, floor, count):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 20)
    _pin(runner, hass, 7, floor)
    assert _answered(runner) == {count: 1}
    asyncio.run(runner.unpinned(hass, 7))
    assert _answered(runner) == {}


def test_a_pin_both_have_right_is_counted_apart(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 20, floor="Up", room="Office")
    _pin(runner, hass, 7, "Up")
    assert _answered(runner) == {"both_right": 1}


def test_a_pin_of_a_thing_the_shadow_has_not_placed_lately_is_no_answer(differing, clock):
    hass, state, runner = differing
    _pin(runner, hass, 1, "F")
    _apart(runner, state, hass, clock, 20)
    clock["t"] += 300
    _pin(runner, hass, 2, "F")
    _pin(runner, hass, 3, "F", thing="y")
    assert _answered(runner) == {}


def test_answers_and_the_open_question_survive_a_restart(differing, clock):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 320)
    _pin(runner, hass, 7, "Up")
    again = shadow.Shadow()
    asyncio.run(again.load(hass))
    assert again.answers.counts() == runner.answers.counts() and _answered(again) == {"asked": 1, "shadow_right": 1}
    assert asyncio.run(again.answered(hass, "x", "published")) is True
    assert _answered(again) == {"asked": 1, "shadow_right": 1, "published_right": 1}


@pytest.mark.parametrize("stored", [None, [], {"asked": "3", "answers": {}, "questions": []}, {"answers": [1, {"answer": "maybe"}, {"answer": []}]},
                                    {"asked": -4, "answers": [{"answer": "shadow"}, {"answer": "shadow", "published": {}, "shadow": {}}]},
                                    {"questions": [{"thing": "x", "t": True, "published": {"floor": "F"}, "shadow": {"floor": "Up"}}, {"thing": "x", "t": 1, "published": {}, "shadow": {}}]},
                                    {"questions": [1, {"thing": "x", "t": "now", "published": {}, "shadow": {}}, {"thing": "x", "t": 1, "published": {}}]}])
def test_a_damaged_store_starts_empty(stored):
    runner = shadow.Shadow()
    runner.answers.load(stored)
    assert _answered(runner) == {} and runner.answers.questions == []


@pytest.mark.parametrize("what,kept", [("question", {"asked": 1}), ("answer", {"asked": 1, "shadow_right": 1})])
def test_an_unload_waits_for_what_is_still_being_written(differing, clock, monkeypatch, what, kept):
    hass, state, runner = differing
    if what == "answer":
        _apart(runner, state, hass, clock, 320)

    async def evening():
        writing, disk, save = asyncio.Lock(), asyncio.Event(), storage._shadow_store(hass).async_save

        async def slow(data):   # one at a time, as Home Assistant's store writes
            async with writing:
                await disk.wait()
                await save(data)

        monkeypatch.setattr(storage._shadow_store(hass), "async_save", slow)
        hass.async_create_task = asyncio.ensure_future
        if what == "answer":
            asyncio.ensure_future(runner.answered(hass, "x", "shadow"))
        else:
            _apart(runner, state, hass, clock, 320)
        closing = asyncio.ensure_future(runner.close(hass))
        for _ in range(5):
            await asyncio.sleep(0)
        assert not closing.done()
        disk.set()
        await closing
        return await load_shadow(hass)

    again = shadow.Shadow()
    again.answers.load(asyncio.run(evening()))
    assert _answered(again) == kept


def test_an_answer_given_while_a_reload_reads_the_store_is_kept(differing, clock, monkeypatch):
    hass, state, runner = differing
    asyncio.run(runner.load(hass))
    _apart(runner, state, hass, clock, 320)

    async def reload():
        before, disk = await load_shadow(hass), asyncio.Event()

        async def reading():
            await disk.wait()
            return before

        monkeypatch.setattr(storage._shadow_store(hass), "async_load", reading)
        loading = asyncio.ensure_future(runner.load(hass))
        await asyncio.sleep(0)
        assert await runner.answered(hass, "x", "shadow")
        disk.set()
        await loading

    asyncio.run(reload())
    monkeypatch.undo()
    assert _answered(runner) == {"asked": 1, "shadow_right": 1}


@pytest.mark.parametrize("busy", [False, True])
def test_what_is_said_before_the_store_is_read_is_added_to_it(differing, clock, monkeypatch, busy):
    """During the first read, or (busy) after one that failed and during the next setup's."""
    hass, state, runner = differing
    before = {"asked": 9, "answers": [], "questions": []}
    asyncio.run(save_shadow(hass, before))
    if busy:
        hass._store_raise_on_load = {storage.STORAGE_KEY_SHADOW}
        asyncio.run(runner.load(hass))
        hass._store_raise_on_load = set()
    _apart(runner, state, hass, clock, 20)

    async def setup():
        disk = asyncio.Event()

        async def reading():
            await disk.wait()
            return before

        with monkeypatch.context() as slow:
            slow.setattr(storage._shadow_store(hass), "async_load", reading)
            loading = asyncio.ensure_future(runner.load(hass))
            await asyncio.sleep(0)
            assert await runner.answered(hass, "x", "shadow")
            assert hass._store_backing[storage.STORAGE_KEY_SHADOW] == before, "not written over before it is read"
            disk.set()
            await loading
        again = shadow.Shadow()
        await again.load(hass)
        return again

    assert _answered(asyncio.run(setup())) == _answered(runner) == {"asked": 9, "shadow_right": 1}


@pytest.mark.parametrize("failed", [False, True])
def test_a_pin_deleted_before_the_store_is_read_takes_its_answer_with_it(differing, monkeypatch, failed):
    """During the first read, or after one that failed. The other pin's answer stays."""
    hass, _state, runner = differing
    said = {"published": {"floor": "F"}, "shadow": {"floor": "Up"}, "thing": "x", "t": 1.0}
    before = {"asked": 0, "answers": [{**said, "answer": "shadow", "pin": 1}, {**said, "answer": "published", "pin": 2}], "questions": []}
    asyncio.run(save_shadow(hass, before))

    async def setup():
        if failed:
            hass._store_raise_on_load = {storage.STORAGE_KEY_SHADOW}
            await runner.load(hass)
            hass._store_raise_on_load = set()
            await runner.unpinned(hass, 1)
            return await runner.load(hass)

        async def reading():
            await runner.unpinned(hass, 1)
            return before

        monkeypatch.setattr(storage._shadow_store(hass), "async_load", reading)
        await runner.load(hass)

    asyncio.run(setup())
    assert [a["pin"] for a in runner.answers.answers] == [2]
    assert [a["pin"] for a in hass._store_backing[storage.STORAGE_KEY_SHADOW]["answers"]] == [2]


def test_a_house_that_never_asked_has_no_store_made_for_it(differing):
    hass, _state, _runner = differing
    asyncio.run(shadow.Shadow().close(hass))
    assert asyncio.run(load_shadow(hass)) == {}


def test_a_store_that_could_not_be_read_is_not_written_over(differing, clock, monkeypatch):
    hass, state, runner = differing
    asyncio.run(save_shadow(hass, {"asked": 9}))

    async def unread():
        raise OSError("busy")

    monkeypatch.setattr(storage._shadow_store(hass), "async_load", unread)
    asyncio.run(runner.load(hass))
    monkeypatch.undo()
    asyncio.run(runner.pinned(hass, {"id": 7, "entity": "x", "floor": "Up"}, {"t": 1, "published": {"floor": "F"}, "shadow": {"floor": "Up"}}))
    assert _answered(runner) == {"shadow_right": 1}, "counted while it runs"
    assert asyncio.run(load_shadow(hass)) == {"asked": 9}


def test_a_failed_save_costs_the_pin_nothing_and_the_next_one_keeps_both(differing, clock, monkeypatch, caplog):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 20)

    async def full(*_a):
        raise OSError("disk full")

    with monkeypatch.context() as broken:
        broken.setattr(shadow, "save_shadow", full)
        _pin(runner, hass, 7, "Up")
    assert "disk full" in caplog.text
    _pin(runner, hass, 8, "Up")
    assert len(asyncio.run(load_shadow(hass))["answers"]) == 2


def test_a_thing_forgotten_leaves_nothing_for_the_next_of_its_name(differing, clock, monkeypatch):
    hass, state, runner = differing
    _apart(runner, state, hass, clock, 320)
    runner.quiet.add("x")
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    pitterpatter._forget_thing_state("x")
    assert runner.said == {} and runner.quiet == set() and runner.answers.questions == []


def test_only_so_many_questions_are_kept(clock):
    answers = shadow.Answers()
    for n in range(shadow.KEEP_QUESTIONS + 5):
        answers.ask(f"t{n}", {"t": n, "published": {}, "shadow": {}})
    assert len(answers.questions) == shadow.KEEP_QUESTIONS and answers.question("t0") is None
    assert answers.question(f"t{n}")["t"] == n


def test_only_the_newest_answers_are_kept(differing):
    hass, state, runner = differing
    runner.answers.load({"asked": 5000, "answers": [{"t": n, "thing": "x", "answer": "shadow", "published": {"floor": "F"}, "shadow": {"floor": "Up"}} for n in range(shadow.KEEP_ANSWERS + 5)]})
    assert len(runner.answers.answers) == shadow.KEEP_ANSWERS and runner.answers.answers[0]["t"] == 5
    asyncio.run(save_shadow(hass, runner.answers.stored()))
    assert asyncio.run(load_shadow(hass))["asked"] == 5000


# --- The model behind it, and what goes wrong ---

class _House:
    """Home Assistant with an executor and tasks that run when they are told to."""

    def __init__(self):
        self.hass, self.tasks = make_hass(), []
        self.hass.async_create_background_task = self._task

    def _task(self, coro, _name):
        self.tasks.append(coro)
        self.done = False
        return type("Task", (), {"done": lambda _self: self.done})()

    def run(self):
        for coro in self.tasks:
            asyncio.run(coro)
        self.tasks, self.done = [], True


def _on(**more):
    return {**LAYOUT, "tuning": {"shadow_model": "3d"}, **more}


@pytest.fixture
def models(monkeypatch):
    built = []

    def model(layout, vectors, **_kw):
        built.append(layout)
        return types_model(len(built))

    def types_model(n):
        return type("Model", (), {"n": n, "solve": lambda self, *a, **kw: UP})()

    monkeypatch.setitem(shadow.MODELS, "3d", model)
    monkeypatch.setattr(pitterpatter._fingerprint_db, "vectors", lambda: {"a": {"b": 1.0}})
    return built


def test_off_builds_nothing_and_asks_nothing(models):
    house, state, runner = _House(), engine_state.EngineState(), shadow.Shadow()
    runner.refresh(house.hass, state, LAYOUT, 1)
    assert house.tasks == [] and runner.question(state, LAYOUT, "x", None, None) is None and state.shadow == {}


def test_the_model_is_made_again_for_another_plan_and_every_hour(models, clock):
    house, state, runner, layout = _House(), engine_state.EngineState(), shadow.Shadow(), _on()

    def refresh(version):
        runner.refresh(house.hass, state, layout, version)
        house.run()
        return runner.model.n

    assert [refresh(1), refresh(1), refresh(2), refresh(2)] == [1, 1, 2, 2]
    clock["t"] += 3599
    assert refresh(2) == 2
    clock["t"] += 1
    assert refresh(2) == 3
    runner.refresh(house.hass, state, layout, 3)
    runner.refresh(house.hass, state, layout, 4)      # one at a time
    assert len(house.tasks) == 1 and runner.model.n == 3
    house.run()
    assert refresh(4) == 5


def test_nothing_to_learn_from_yet_is_looked_at_again_soon(models, clock, monkeypatch):
    monkeypatch.setattr(pitterpatter._fingerprint_db, "vectors", dict)
    house, state, runner = _House(), engine_state.EngineState(), shadow.Shadow()
    for _ in range(2):
        runner.refresh(house.hass, state, _on(), 1)
        house.run()
        clock["t"] += 300
    assert len(models) == 2


def test_turned_off_it_forgets_everything_but_the_answers(models, clock):
    house, state, runner = _House(), engine_state.EngineState(), shadow.Shadow()
    runner.refresh(house.hass, state, _on(), 1)
    house.run()
    runner.enter(state, "x", "F")
    runner.quiet.add("y")
    runner.refresh(house.hass, state, LAYOUT, 1)
    assert runner.model is None and state.shadow == {} and runner.quiet == set()
    runner.refresh(house.hass, state, _on(), 1)
    runner.refresh(house.hass, state, LAYOUT, 1)
    house.run()                                       # built after it was turned off again
    assert runner.model is None


def test_a_model_that_cannot_be_built_is_said_once(models, clock, monkeypatch, caplog):
    monkeypatch.setitem(shadow.MODELS, "3d", lambda *_a, **_kw: 1 / 0)
    house, state, runner = _House(), engine_state.EngineState(), shadow.Shadow()
    for version in (1, 1, 2):
        runner.refresh(house.hass, state, _on(), version)
        house.run()
    assert runner.model is None and caplog.text.count("could not be built") == 1


@pytest.mark.parametrize("what", ["vectors", "task"])
def test_what_keeps_a_model_from_being_ordered_costs_the_cycle_nothing_and_is_tried_again(models, clock, monkeypatch, caplog, what):
    house, state, runner = _House(), engine_state.EngineState(), shadow.Shadow()

    def broken(*a, **_kw):
        if a and asyncio.iscoroutine(a[0]):
            a[0].close()
        raise RuntimeError("no")

    with monkeypatch.context() as patch:
        if what == "vectors":
            patch.setattr(pitterpatter._fingerprint_db, "vectors", broken)
        else:
            patch.setattr(house.hass, "async_create_background_task", broken)
        for _ in range(3):
            runner.refresh(house.hass, state, _on(), 1)
    assert caplog.text.count("could not be built") == 1
    runner.refresh(house.hass, state, _on(), 1)
    house.run()
    assert runner.model is not None
    with monkeypatch.context() as patch:
        patch.setattr(pitterpatter._fingerprint_db, "vectors", broken)
        runner.refresh(house.hass, state, _on(), 2)
    runner.enter(state, "x", "F")
    runner.refresh(house.hass, state, LAYOUT, 2)
    assert runner.model is None and state.shadow == {}, "off is off, whatever went wrong before"


def test_a_model_still_being_built_at_an_unload_is_dropped_and_the_next_setup_builds_its_own(models, clock):
    async def reload():
        runner, state, slow = shadow.Shadow(), engine_state.EngineState(), asyncio.Event()

        async def executor(job, *a):
            await slow.wait()
            return job(*a)

        hass = types.SimpleNamespace(async_add_executor_job=executor, async_create_background_task=lambda coro, _name: asyncio.ensure_future(coro))
        runner.refresh(hass, state, _on(), 1)
        building = runner._task
        await asyncio.sleep(0)
        await runner.close(hass)
        slow.set()
        await asyncio.wait([building])
        assert runner.model is None
        runner.refresh(hass, state, _on(), 1)
        await runner._task
        assert runner.model is not None

    asyncio.run(reload())


@pytest.mark.parametrize(("classes", "runs"), [
    (None, {"x", "z"}), (["purse"], {"purse"}), (["paw"], {"x"}), ([], set()), ("cat", {"x", "z"})])   # the last: not a list, so the default
def test_it_runs_for_the_classes_chosen_and_no_other_thing(classes, runs):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    runner.model = object()
    layout = _on(tuning={"shadow_model": "3d", **({} if classes is None else {"shadow_classes": classes})})
    assert {thing for thing in ("x", "z", "purse", "unclassed") if runner.question(state, layout, thing, "F", {"raw": {}}) is not None} == runs
    assert state.shadow.keys() == runs == {thing for thing in ("x", "z", "purse", "unclassed") if shadow.runs_for(layout, thing)}
    assert not shadow.runs_for({**layout, "tuning": {**layout["tuning"], "shadow_model": "off"}}, "x")


def test_a_thing_whose_class_is_taken_off_the_list_has_no_shadow_any_more(differing):
    hass, state, runner = differing
    assert runner.publish(hass, state, "x", "F", "Kitchen") is not None
    assert runner.question(state, _on(tuning={"shadow_model": "3d", "shadow_classes": ["dog"]}), "x", "F", {"raw": {}}) is None
    assert runner.publish(hass, state, "x", "F", "Kitchen") is None and runner.said_now("x") is None


def test_the_raw_floor_is_the_one_of_the_lowest_cost():
    assert shadow.raw_floor({"floor": "F", "costs": {"F": 0.3, "Up": 0.1}}) == "Up"
    state = types.SimpleNamespace(shadow={"x": types.SimpleNamespace(leads=False, floor="F", room=None, at=None, apart=None, answer={"F": (0.10004, 0, 0), "Up": (0.10001, 0, 0)})})
    runner = shadow.Shadow()
    runner.model = object()
    assert shadow.raw_floor(runner.publish(None, state, "x", "F", None)) == "Up", "a tie only once it is rounded for the log"
    assert shadow.raw_floor({"floor": "F", "costs": {}}) is None and shadow.raw_floor(None) is None


def test_an_error_quiets_the_shadow_of_that_thing_alone_and_is_said_once(clock, caplog):
    state, runner = engine_state.EngineState(), shadow.Shadow()
    runner.model = object()
    assert _cycle(runner, state, ZeroDivisionError("no"), clock, F=0.9, Up=0.1) == "F"
    assert "x" not in state.shadow and runner.quiet == {"x"}
    assert runner.question(state, _on(), "x", "F", None) is None
    assert runner.question(state, _on(), "z", "F", None) is not None
    assert caplog.text.count("ZeroDivisionError") == 1


def test_an_error_of_the_model_costs_the_solves_nothing():
    results, answer = shadow.solve_beside(lambda jobs: [j * 2 for j in jobs], [1, 2], lambda: 1 / 0)
    assert results == [2, 4] and isinstance(answer, ZeroDivisionError)


def test_the_question_is_this_cycles_readings_and_the_things_own_height_and_level():
    asked = []
    state, runner = engine_state.EngineState(), shadow.Shadow()
    runner.model = type("Model", (), {"solve": lambda self, *a, **kw: asked.append((a, kw))})()
    layout = _on(thing_heights={"x": 0.3})
    layout["floor"] = [{"name": "F", "scale": 100.0, "receivers": [
        {"entity_id": "p1", "address": "AA:01", "distance": 1.0, "raw_distance": 2.5, "quality": 0.5},
        {"entity_id": "p2", "address": "AA:02", "raw_distance": 2.5}]}]      # not heard now, or dropped
    runner.question(state, layout, "x", None, None)()
    runner.question(state, layout, "x", None, {"raw": {"aa:09": 1.0}})()
    assert asked == [(({"aa:01": 2.5}, {"aa:01": 0.5}, 1.0, 0.3), {}), (({"aa:09": 1.0}, None, 1.0, 0.3), {})]

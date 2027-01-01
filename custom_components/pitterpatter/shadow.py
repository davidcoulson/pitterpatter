"""The shadow floor election: a second one beside the published one, scored against what people say.

A pet between two floors is often scored within a hair on both. The shadow repeats each
thing's floor election with one difference: in a near-tie the scores are leaned towards the
floor whose best spot explains all the readings best (``model3d``). It publishes nothing of
its own but two sensors for each thing of the classes it runs for (its floor, and the model's
alone) and the election log's ``shadow`` field, unless a thing is set to it (``thing_fit_models``):
then ``fit`` gives the live election the leaned scores and the model's fix, and the shadow is the
standard model's. On its floor it also places the thing, from the
model's spot there, and elects its room, with the engine's own blend, filter and room rules on a
state of its own (``Shadow.beside``): what PitterPatter would publish were the shadow in charge. When the two floors have differed for five
minutes it asks (``pitterpatter_shadow_disagrees``), and the answers are counted. A thing whose
barometer knows the floor (``barometer``) answers for itself, counted apart, and nobody is asked.

Off by default (tuning ``shadow_model``). The model is asked in the executor, beside the
floor solves; the rest is the engine's own steps, on the event loop as the live ones are.
Whatever goes wrong in here is said once and quiets the thing it went wrong for: the
published election never waits for this one, and reads it only for a thing that is set to it.
"""
import asyncio
import copy
import logging
import math
import time
from collections import Counter
from importlib import import_module

from shapely.geometry import Point

from . import bermuda_source, election_log, model3d, registration, world
from .barometer import Barometer
from .const import SHADOW_ANSWERS_ENTITY_ID
from .engine_state import EngineState
from .floor_rename import renamed
from .feedback import STORED, Feedback, named, place
from .storage import load_shadow, save_shadow
from .witness import Witnesses, who

_LOGGER = logging.getLogger(__name__)

EVENT = "pitterpatter_shadow_disagrees"
# The models to choose from: name (the tuning's value) -> made with (layout, vectors, heights=, fade=), and asked with
# solve(raw, quality, factor, height) -> {floor: (cost, x, y, room)}, in the house's metres. Another goes here.
MODELS = {"3d": model3d.Model}
# The runner-up's share of the best score from which the model has a say, and the cost that shrinks a floor's score
# by e: twice the usual gap between the best floor's cost and the next one's, both measured in one house over 42 hours.
TIE_RATIO = 0.8
COST_SCALE = 0.078
# The 3D spot is nearer than a poor fingerprint match and further off than a good one, so the match's share of the blend goes from none
# at MATCH_RAMP below ``fingerprint_3d_conf`` to MATCH_PULL times the standard blend's there. Both are from the replay on a robot's own track.
MATCH_RAMP, MATCH_PULL = 0.15, 1.5
ASK_SECS = 300.0        # apart this long before it asks, once until they agree again
GAP_SECS = 60.0         # a thing not placed for this long beyond the update interval starts its five minutes again
RELEARN_SECS = 3600.0
EMPTY_SECS = 300.0      # with no proxy-to-proxy readings to learn from yet, look again this soon
# shortcut: the oldest answers fall off, and out of the counts; keep running totals once a house answers this many.
KEEP_ANSWERS = 2000
KEEP_QUESTIONS = 200    # of all things together: a notification may be answered days later
ANSWERS = ("published", "shadow", "neither")        # what a person may say
# Of the state the shadow's position and room are elected on: a thing's own, which start as the live ones stand, and what is
# only read of the live one.
OWN = ("kf_position_state", "anchor_state", "floor_arrived", "zone_state", "shut_in", "let_out", "away_since", "held_out",
       "behind_since", "door_out", "habits_last", "habits_step", "last_moving", "still_spot")
HANDED = tuple(table for table in OWN if table not in ("habits_last", "habits_step"))   # what goes with its model at a switch: habits are of what was published
READ = ("tag_activity", "tag_beacons", "worn_read", "outside_state", "habits", "hooks")
COUNTED = {"published": "published_right", "shadow": "shadow_right", "neither": "neither", "both": "both_right"}   # a pin may say both


def _core():
    return import_module(__package__)   # the engine, which imports this module


def is_on(layout):
    return _core()._tuning(layout, "shadow_model") != "off"


def runs_for(layout, entity):
    """Whether ``entity`` has a shadow: it is on, and for things of this class (``shadow_classes``)."""
    core = _core()
    classes = core._tuning(layout, "shadow_classes")
    return is_on(layout) and bool(classes) and core.spot_accepts(classes, core.thing_class(layout, entity))


def leads(layout, entity):
    """Whether ``entity`` is set to the 3D model: that is published for it, and its shadow is the standard one."""
    return (layout.get("thing_fit_models") or {}).get(entity) == "3d"


def raw_floor(said):
    """The floor the model alone says: the one of the lowest cost in what ``Shadow.publish`` gave; None without."""
    costs = said["costs"] if said else {}
    return min(costs, key=costs.get) if costs else None


def lean(scores, answer):
    """The live scores, or in a near-tie each times how well its floor explains the readings.

    Left alone when a floor in the running has no answer: the model cannot compare it."""
    best = sorted(scores.values(), reverse=True)[:2]
    if len(best) < 2 or best[0] <= 0 or best[1] / best[0] < TIE_RATIO or not all(f in answer for f in scores):
        return dict(scores)
    lowest = min(a[0] for a in answer.values())
    return {f: s * math.exp(-(answer[f][0] - lowest) / COST_SCALE) for f, s in scores.items()}


def _fix(solved, frame, spot, layout):
    """The model's ``spot`` (cost, x, y, room) on the floor's plan, blended with the fingerprint match, the more the better
    that is; None without a spot or a frame."""
    fix = spot and registration.from_house(frame, spot[1], spot[2])
    if not fix or not _core()._finite_xy(fix):
        return None
    if solved["fp"] is None:
        return fix
    spec = solved["fp_spec"]
    match, weight, full = spec["matched"], spec["weight"], _core()._tuning(layout, "fingerprint_3d_conf")
    if full:
        weight = min(1.0, weight * MATCH_PULL * min(1.0, max(0.0, 1.0 - (full - match["conf"]) / MATCH_RAMP)))
    return _core()._fuse_fingerprint({**spec, "match": match, "weight": weight}, fix, solved["conf"])[0]


def solve_beside(solve, jobs, question):
    """(the live solves, the model's answer or what it raised): one trip to the executor for both."""
    results = solve(jobs)
    try:
        return results, question()
    except Exception as e:  # noqa: BLE001 - the shadow must never cost the thing its position
        return results, e


class _Election:
    """One thing's shadow election. Its odds are kept by thing name, as the engine's own steps read them off a state."""
    __slots__ = ("floor_probability", "floor_probability_at", "floor", "since", "challenge", "dark_since", "incumbent",
                 "answer", "frames", "at", "room", "apart", "leads", "lent", "spotted")

    def __init__(self, state, entity, incumbent, leads=False):
        self.leads = leads           # the 3D model is the published one, and this election the standard model's
        self.floor_probability = {entity: dict(state.floor_probability.get(entity) or {})}
        self.floor_probability_at = {entity: at} if (at := state.floor_probability_at.get(entity)) is not None else {}
        self.floor, self.since = incumbent, state.floor_since.get(entity)
        self.challenge = dict(state.floor_challenge.get(entity) or {}) or None
        self.dark_since = state.floor_dark_cycles.get(entity)
        self.incumbent = incumbent   # the live floor going into this cycle
        self.answer = {}             # the model's, this cycle
        self.frames = {}             # floor -> its frame in the house metres of that answer
        self.at = None               # (floor, x, y): where it was last placed, on that floor's plan
        self.room = None             # the one elected there
        self.lent = None             # where the lock its room election started with was parked: the published model's, not its own
        self.spotted = False         # the state beside the published one is of the 3D model's spots, not only of the standard fit
        self.apart = None            # [since when the two floors differ, when last seen to, whether it has asked, whether the barometer has answered]


class Answers:
    """What was asked, and what people said."""

    def __init__(self):
        self.asked, self.answers = 0, []
        self.questions = []   # oldest first: {"thing", "t": the second it was asked, "published", "shadow"}

    def load(self, stored):
        """What was stored, before what was said since; whatever is not as this module writes it is left out."""
        stored = stored if isinstance(stored, dict) else {}
        asked, answers, questions = stored.get("asked"), stored.get("answers"), stored.get("questions")
        self.asked += asked if type(asked) is int and asked > 0 else 0
        answers = [a for a in answers if _both(a) and isinstance(a.get("answer"), str) and a["answer"] in COUNTED] if isinstance(answers, list) else []
        questions = [q for q in questions if _both(q) and type(q.get("t")) is int] if isinstance(questions, list) else []
        self.answers, self.questions = [*answers, *self.answers][-KEEP_ANSWERS:], [*questions, *self.questions][-KEEP_QUESTIONS:]

    def stored(self):
        return {"asked": self.asked, "answers": list(self.answers), "questions": list(self.questions)}

    def counts(self):
        said = Counter((a.get("source"), a["answer"]) for a in self.answers)
        models = Counter((a.get("source"), named(a["answer"], a.get("model"))) for a in self.answers)
        return {"asked": self.asked, **{name: said[None, answer] for answer, name in COUNTED.items()},
                **{f"barometer_{COUNTED[answer]}": said["barometer", answer] for answer in ("published", "shadow")},
                **{f"{by}{name}_right": models[source, name] for source, by in ((None, ""), ("barometer", "barometer_")) for name in ("standard", "tie_breaker")}}

    def ask(self, thing, said):
        self.asked += 1
        self.questions = [*self.questions, {**said, "thing": thing}][-KEEP_QUESTIONS:]

    def question(self, thing, asked=None):
        """The question about ``thing`` asked at ``asked``, else the last one; None without."""
        return next((q for q in reversed(self.questions) if q.get("thing") == thing and asked in (None, q["t"])), None)

    def add(self, thing, answer, said, **where):
        self.answers = [*self.answers, {"t": time.time(), "thing": thing, "answer": answer,
                                        "published": said["published"], "shadow": said["shadow"],
                                        **({"model": said["model"]} if said.get("model") else {}), **where}][-KEEP_ANSWERS:]


def _both(said):
    """Whether a stored record names both floors."""
    return isinstance(said, dict) and all(isinstance(said.get(k), dict) and isinstance(said[k].get("floor"), str) for k in ("published", "shadow"))


def _beside():
    state = EngineState()
    state.learn_habits = False
    return state


def _swap(one, other, entity):
    """What two tables have of the thing, each in the other's place."""
    a, b = one.pop(entity, None), other.pop(entity, None)
    if b is not None:
        one[entity] = b
    if a is not None:
        other[entity] = a


def _exchange(state, beside, own, entity):
    """The published election and the one beside it change places, each with its floor, position and room."""
    st = beside.zone_state.get(entity)
    if st and st.get("locked") and st.get("park") is own.lent:
        del beside.zone_state[entity]
    for table in HANDED:
        _swap(getattr(state, table), getattr(beside, table), entity)
    for table in ("floor_probability", "floor_probability_at"):
        _swap(getattr(state, table), getattr(own, table), entity)
    beside.floor_probability[entity] = own.floor_probability.setdefault(entity, {})
    for table, field in (("last_floor", "floor"), ("floor_since", "since"), ("floor_challenge", "challenge"), ("floor_dark_cycles", "dark_since")):
        kept, mine = getattr(state, table), getattr(own, field)
        setattr(own, field, kept.pop(entity, None))
        if mine is not None:
            kept[entity] = mine
    filtered = beside.kf_position_state.get(entity)
    own.at = filtered and (filtered["floor"], float(filtered["x"][0]), float(filtered["x"][1]))
    own.room = (beside.zone_state.get(entity) or {}).get("zone")
    own.lent, own.leads = None, not own.leads


def _afresh(state, entity):
    """Its position and room are worked out from nothing, as on another floor."""
    for table in ("kf_position_state", "zone_state", "still_spot"):
        getattr(state, table).pop(entity, None)


def _floors(said):
    return said["published"].get("floor"), said["shadow"].get("floor")


class Shadow:
    """The model, who it is quiet for, and the answers. Each thing's election is in the engine's state (``state.shadow``)."""

    def __init__(self):
        self.model = None
        self.frames = {}         # the floors' frames the model was made in
        self.beside = _beside()  # what the engine's steps keep of the shadow's positions and rooms: OWN and the doors
        self.quiet = set()       # things it went wrong for
        self.led = {}            # thing -> whether the published state is the 3D model's; not kept over a restart: what is restored is of the model it is set to. None: there is no state yet
        self.answers = Answers()
        self.barometer = Barometer()   # read whether or not the shadow runs; here for its offsets, stored with the answers
        self._unmeasured = set()       # things that went wrong for
        self.feedback = Feedback()     # what each model says, for the dashboard card, and what was tapped there; also with the shadow off
        self.witnesses, self._unwitnessed = Witnesses(), False   # the rooms' (witness.py); whether that has gone wrong
        self.said = {}           # thing -> what the two said last: {"t", "published": {floor, room}, "shadow": {floor, room}}
        self._made = None        # (setting, layout version) the model is of, or is being made for
        self._again_at = 0.0
        self._task = None
        self._failed = False
        self._unread = None      # True: the store has not been read, and is not written over; None: not tried yet
        self._unsaved = None   # the newest save, until it is on disk
        self._saving = asyncio.Lock()
        self._deleted = []       # the pins deleted before it was: their answers may be in it

    # --- The model ---

    def refresh(self, hass, state, layout, version):
        """Once a cycle: make the model again for another plan and every hour, off the loop. The old one serves meanwhile."""
        try:
            self._refresh(hass, state, layout, version)
        except Exception:  # noqa: BLE001 - the cycle comes first; the next one tries again
            self._made = None
            self._unbuilt()

    def _unbuilt(self):
        if not self._failed:
            self._failed = True
            _LOGGER.exception("The shadow floor model could not be built")

    def _refresh(self, hass, state, layout, version):
        core = _core()
        kind = core._tuning(layout, "shadow_model")
        if kind == "off":
            if self._made is not None or self.model is not None or state.shadow:
                self.model = self._made = None
                self.quiet.clear()
                self.said.clear()
                state.shadow.clear()
                self.beside = _beside()
            return
        now = time.time()
        if (self._task is not None and not self._task.done()) or (self._made == (kind, version) and now < self._again_at):
            return
        vectors = core._fingerprint_db.vectors()
        self._made, self._again_at = (kind, version), now + (RELEARN_SECS if vectors else EMPTY_SECS)
        self._task = hass.async_create_background_task(self._make(hass, self._made, layout, vectors), "pitterpatter shadow model")

    async def _make(self, hass, made, layout, vectors):
        core = _core()
        heights = {core._thing_height(layout, e) for e in {*(layout.get("thing_heights") or {}), *(layout.get("thing_classes") or {}), None}}
        try:
            model, frames = await hass.async_add_executor_job(
                lambda: (MODELS[made[0]](layout, vectors, heights=tuple(heights), fade=core._close_fade_params(layout)),
                         registration.solve(layout).get("floors", {})))
            self._failed = False
        except Exception:  # noqa: BLE001 - no model, no shadow
            model, frames = None, {}
            self._unbuilt()
        if self._made is made:
            self.model, self.frames = model, frames

    def question(self, state, layout, entity, incumbent, replay_in):
        """What to ask the model about ``entity`` this cycle, for the executor; None when it has no shadow."""
        core = _core()
        if self.model is None or entity in self.quiet:
            return None
        if not runs_for(layout, entity):
            state.shadow.pop(entity, None)
            self.said.pop(entity, None)
            return None
        try:
            raw, quality = (replay_in["raw"], replay_in.get("q")) if replay_in is not None else core._raw_readings(layout)
            if leads(layout, entity):   # what is published heeds "Use in positioning"
                out = {core._replay_key(r) for f in layout.get("floor") or [] for r in f.get("receivers") or [] if not core._solves(r)}
                raw = {key: m for key, m in raw.items() if key not in out}
            factor = core._thing_distance_factor(layout, entity) * core._applied_range_scale(layout, entity)
            height, model = core._thing_height(layout, entity), self.model
            self.enter(state, entity, incumbent, leads(layout, entity))
            state.shadow[entity].frames = self.frames
        except Exception as e:  # noqa: BLE001
            self._quieten(state, entity, e)
            return None
        return lambda: model.solve(raw, quality or None, factor, height)

    def _quieten(self, state, entity, error):
        self.quiet.add(entity)
        self.said.pop(entity, None)
        state.shadow.pop(entity, None)
        _LOGGER.error("No more shadow floor for %s until PitterPatter restarts", entity, exc_info=error)

    def left(self, entity):
        """The thing is not placed any more: neither is it here, for the rules that look at other things."""
        for table in (*OWN, "floor_probability"):
            getattr(self.beside, table).pop(entity, None)
        self.led.pop(entity, None)

    def rename_floor(self, old, new):
        """A floor renamed: the answers kept and the places held of it say so, and the model is made again."""
        self.model = self._made = None
        self.answers.answers = renamed(self.answers.answers, old, new)
        self.answers.questions = renamed(self.answers.questions, old, new)
        self.feedback.answers = renamed(self.feedback.answers, old, new)
        self.feedback.now = renamed(self.feedback.now, old, new)

    async def save(self, hass):
        await self._save(hass)

    def moved(self, state, floor):
        """The floor's plan is in another frame: what is on the old one is no place any more, and the model is made again."""
        self.model = self._made = None
        for own in state.shadow.values():
            own.answer, own.frames = {}, {}
            if own.at and own.at[0] == floor:
                own.at = None
        for said in self.feedback.now.values():
            if at := said.pop("at", None):
                said["at"] = {model: spot for model, spot in at.items() if spot["floor"] != floor}

    def forget(self, entity):
        """The thing is gone, or goes by another name now: what was said and asked of it is not the next one's of that name."""
        self.said.pop(entity, None)
        self.feedback.forget(entity)
        self.quiet.discard(entity)
        self.answers.questions = [q for q in self.answers.questions if q.get("thing") != entity]

    # --- The election ---

    def switch(self, state, layout, entity):
        """At the start of the thing's cycle, before anything is read of it: set to the other model since the last one, what is published
        goes on from that model's own state, and its shadow from the one published until now. Without a shadow there was no other state:
        the new model starts afresh (to the 3D one: in ``spot``), as on another floor, rather than be held by a room the other one locked."""
        if layout is None:
            return
        try:
            runs = runs_for(layout, entity) and entity not in self.quiet and not self._failed
            is_set = leads(layout, entity) and runs_for(layout, entity)
            to_3d = is_set and runs
            own = state.shadow.get(entity)
            if not to_3d:
                if own is not None and own.leads:
                    _exchange(state, self.beside, own, entity)
                    own.spotted = self.led.get(entity, True) is True
                elif self.led.get(entity, is_set):   # is_set: restored, and the model failed before its first spot
                    _afresh(state, entity)
                self.led[entity] = False
            elif own is not None and not own.leads and self.model is not None:   # until there is a model the standard fit is published
                if own.spotted:
                    _exchange(state, self.beside, own, entity)
                else:
                    state.shadow.pop(entity)
                self.led[entity] = own.spotted
            elif entity not in self.led and not (state.zone_state.get(entity) or {}).get("zone"):   # nothing restored
                self.led[entity] = None
            if not runs:   # nothing keeps it up to date, so a later switch must not find it
                state.shadow.pop(entity, None)
        except Exception as e:  # noqa: BLE001 - never no position
            self._quieten(state, entity, e)

    def enter(self, state, entity, incumbent, leads=False):
        """Before the live election: a thing seen for the first time starts where the live one stands."""
        own = state.shadow.get(entity)
        if own is None:
            if not state.shadow:
                self.beside.door_seen, self.beside.door_kept = dict(state.door_seen), copy.deepcopy(state.door_kept)
                for table in ("zone_state", "shut_in"):   # where the others are, as in place(): one not solved just now does not come there
                    getattr(self.beside, table).update(getattr(state, table))
            for table in OWN:
                self._follow(state, entity, table, copy.deepcopy)
            its_own = leads and self.led.get(entity) is False   # the standard fit was published until now, and its state goes on here
            if leads and not its_own:   # after a restart: where the 3D model had it is no place of the standard one's (started)
                self.beside.kf_position_state.pop(entity, None)
            own = state.shadow[entity] = _Election(state, entity, incumbent, leads)
            own.lent = None if its_own else (self.beside.zone_state.get(entity) or {}).get("park")
        own.incumbent = incumbent

    def _follow(self, state, entity, table, take=lambda kept: kept):
        live, mine = getattr(state, table), getattr(self.beside, table)
        if entity in live:
            mine[entity] = take(live[entity])
        else:
            mine.pop(entity, None)

    def started(self, state, layout, entity):
        """The filter whose last position the standard solve may start from: the standard model's, published or not. None where only
        the 3D model's is known (after a restart, say): started from there, the solve could settle beside it and stay."""
        own = state.shadow.get(entity)
        if own and own.leads:
            return self.beside.kf_position_state.get(entity) if self.model is not None else None
        if own is None and leads(layout, entity) and self.feedback.now.get(entity, {"model": "3d"}).get("model"):   # what the last cycle published
            return None
        return state.kf_position_state.get(entity)

    @staticmethod
    def beside_floor(state, layout, entity):
        """The floor the standard model holds a thing on that is set to 3D: solved each cycle, as it would be if it were published."""
        own = state.shadow.get(entity)
        return own.floor if own and own.leads and leads(layout, entity) else None

    def fit(self, case, answer):
        """Before the live election: for a thing set to the 3D model, what that model says of the floors (``case.answer``) and its
        fix on each it can place the thing on (``case.fixes``), or ``case.why`` it has none and the cycle is fitted the standard way."""
        try:
            if leads(case.layout, case.entity):
                self._fit(case, answer)
        except Exception as e:  # noqa: BLE001 - never no position
            case.answer, case.fixes, case.why = None, {}, "error"
            self._quieten(case.state, case.entity, e)

    def _fit(self, c, answer):
        if not runs_for(c.layout, c.entity):
            c.why = "class" if is_on(c.layout) else "off"
        elif c.entity in self.quiet:
            c.why = "error"
        elif answer is None or c.entity not in c.state.shadow:   # released while the model was asked
            c.why = "building"
        elif isinstance(answer, Exception):
            raise answer
        else:
            if not all(math.isfinite(a[0]) for a in answer.values()):
                raise ValueError("the model's cost of a floor is no number")
            frames = c.state.shadow[c.entity].frames
            fixes = {f: _fix(solved, frames.get(f), answer.get(f), c.layout) for f, solved in c.solved.items()}
            c.fixes = {f: fix for f, fix in fixes.items() if fix}
            # A floor it cannot place the thing on is one it says nothing of: the scores are left alone when that one is in the running.
            c.answer = {f: a for f, a in answer.items() if f in c.fixes or f not in c.solved} if c.fixes else None
            c.why = None if c.fixes else "no_spot"

    def spot(self, case, floor):
        """Once the live election has chosen ``floor``: the 3D model's fix there, None to publish the standard one."""
        fix, led = case.fixes.get(floor), self.led.get(case.entity, True)
        if not fix and led is None:   # what comes to be before a first spot is the standard fit's
            self.led[case.entity] = False
        if fix:
            case.model = "3d"
            if led is False:   # its first, on what the standard fit left; that goes on beside it (enter)
                _afresh(case.state, case.entity)
            self.led[case.entity] = True
            if (elected := case.solved[floor])["fp"]:   # the map draws the match with the spot it was blended with
                x, y = registration.from_house(case.state.shadow[case.entity].frames[floor], *case.answer[floor][1:3])
                elected["fp"] = {**elected["fp"], "geo": [round(float(x), 1), round(float(y), 1)]}
        elif case.answer is not None:
            case.why = "no_spot"
        return fix

    @staticmethod
    def standard_floor(case, answer, floor):
        """After ``elect``: the floor the standard model has the thing on, ``floor`` being the published one."""
        own = case.state.shadow.get(case.entity)
        return own.floor if answer is not None and own is not None and own.leads else floor

    def elect(self, case, answer):
        """After the live election ``case``: the same on the leaned scores, for ``question``'s answer (or its error)."""
        own = case.state.shadow.get(case.entity)
        if answer is None or own is None:
            return
        try:
            if isinstance(answer, Exception):
                raise answer
            self._elect(own, case, answer)
        except Exception as e:  # noqa: BLE001
            self._quieten(case.state, case.entity, e)

    def _elect(self, own, c, answer):
        core, entity = _core(), c.entity
        own.answer = answer
        # The holds that come of the live floor's room hold the shadow while it is on that floor; the collar's always does.
        same = own.floor == own.incumbent
        incumbent = c.incumbent if same else own.floor
        if own.floor is not None and own.floor not in c.valid_floors:
            own.floor_probability.clear()
            own.floor_probability_at.clear()
            own.floor = own.since = own.challenge = own.dark_since = own.room = incumbent = None
            self.beside.zone_state.pop(entity, None)
            self.beside.floor_arrived.pop(entity, None)
        if not same and incumbent not in c.scores and incumbent in own.floor_probability.get(entity, {}):
            own.dark_since = own.dark_since or c.now
            self.beside.behind_since.pop(entity, None)   # as in _floor_dark
            if c.now - own.dark_since < core.FLOOR_DARK_GRACE_S:
                return
            incumbent = None
        own.dark_since = None
        scores = dict(c.standard) if own.leads else lean(c.scores, answer)
        probs = core._update_floor_probabilities(
            own, entity, scores, c.valid_floors, now=c.now,
            smoothing=core._class_tuning(c.layout, entity, "floor_smoothing_class", core.FLOOR_PROB_SMOOTHING))
        shut_in = same and c.shut_in
        collar = not shut_in and core._collar_holds_floor(c.state, c.layout, entity, c.now)
        tenure = max(0.0, c.now - (c.now if own.since is None else own.since))
        margin, switch_secs = core._floor_margin(c.layout, entity, tenure, shut_in)
        core._door_let_out(self.beside, entity, incumbent, scores, c.now)
        floor, own.challenge = core._elect_floor(
            probs, incumbent, scores, own.challenge, now=c.now, switch_secs=switch_secs, margin=margin, scores=scores,
            held=same and c.held, shut_in=bool(shut_in or (same and c.companion) or collar), parked=same and c.parked)
        if floor is None:
            return
        if floor != own.floor:
            for table in ("kf_position_state", "zone_state", "anchor_state"):   # as _floor_landed
                getattr(self.beside, table).pop(entity, None)
            if own.floor is not None:
                self.beside.floor_arrived[entity] = c.now
            own.floor, own.since, own.room = floor, c.now, None
        self.beside.floor_probability[entity] = probs

    def place(self, case, data, epochs):
        """After ``elect``, once the live cycle has placed the thing: the thing's position on the shadow's floor, and its room. ``data`` is the cycle's, ``epochs`` the frames
        its plans are in. A thing without a shadow is where the live election has it, for the rules that look at other things."""
        if self.model is None:
            return
        own = case.state.shadow.get(case.entity)
        try:
            if own is None:
                for table in ("zone_state", "shut_in"):
                    self._follow(case.state, case.entity, table)
            elif own.floor in case.solved:   # else held through a dark spell, where it was
                self._place(own, case, data, epochs)
        except Exception as e:  # noqa: BLE001
            self._quieten(case.state, case.entity, e)

    def _place(self, own, c, data, epochs):
        """The live cycle's steps from the fix to the room, on the state beside it. Not its radar, which is paired with the published
        position, nor its Outside."""
        core, beside, entity, layout, floor, now = _core(), self.beside, c.entity, c.layout, own.floor, c.now
        for table in READ:
            setattr(beside, table, getattr(c.state, table))
        solved = c.solved[floor]
        scale, polys = solved["scale"], solved["zone_polys"]
        fix = not own.leads and _fix(solved, own.frames.get(floor), own.answer.get(floor), layout)
        own.spotted = own.spotted or bool(fix)
        fix = fix or solved["fix"]
        anchor = core._elect_anchor(beside, entity, floor, core._floor_receivers(layout, floor), layout, now=now)
        if anchor is not None:
            fix = (anchor["x"], anchor["y"])
        if not core._finite_xy(fix) or core._frame_epoch.get(floor, 0) != epochs.get(floor, 0):
            return
        point = Point(*map(float, core._kalman_position_update(beside, entity, floor, fix, scale, solved["bounds"])))
        point = core._snap_to_its_side(beside, entity, floor, polys, point, scale) or point
        own.room = core._room_this_cycle(
            beside, c.hass, layout, entity, floor, core.find_zone_for_point(c.hass, data, entity, floor, point), point,
            None if anchor is not None else beside.kf_position_state.get(entity), polys, scale, now,
            anchor, solved["weighted"], challenge=own.challenge, new_floor=beside.floor_arrived.get(entity) == now)[0]
        own.at = (floor, point.x, point.y)

    # --- What it says ---

    def measured(self, hass, layout, entity, floor):
        """What the thing's barometer says (``Barometer.read``), None for a thing without. ``floor`` is the published one, None for
        a thing outside: it may be level with a floor, but is on none."""
        try:
            said = self.barometer.read(hass, layout, entity, floor)
        except Exception as e:  # noqa: BLE001 - a check on where the thing is, no part of it
            if entity not in self._unmeasured:
                self._unmeasured.add(entity)
                _LOGGER.exception("The barometer of %s could not be read: %s", entity, type(e).__name__)
            return None
        if self.barometer.changed:
            self.barometer.changed = False
            hass.async_create_task(self._save(hass))
        return {**said, "floor": None} if said and floor is None else said

    def publish(self, hass, state, entity, floor, room, barometer=None, model=None):
        """The election log's ``shadow`` field, or None without one. ``floor`` and ``room`` are the published ones, None for a
        thing outside: it is on neither floor, so there is nothing to ask. Asks when they have differed long enough, unless ``barometer``,
        the floor the thing's own has settled on, is one of the two. ``model`` is "3d" when that is the published one."""
        own = state.shadow.get(entity)
        # With the standard fit published for a thing on the 3D model there is no other to hold it against.
        if own is None or own.floor is None or self.model is None or (own.leads and not model):
            self.said.pop(entity, None)
            if own is not None:
                own.apart = None
            return None
        try:
            self._compare(hass, own, entity, floor, room, barometer, {"model": model} if model else {})
            spot, at = own.answer.get(own.floor), own.at if own.at and own.at[0] == own.floor else None
            return {"floor": own.floor, "room": own.room, "cords": at and [round(at[1], 2), round(at[2], 2)],
                    "spot": None if spot is None else [round(spot[1], 2), round(spot[2], 2)],
                    "costs": {f: round(a[0], 4) for f, a in sorted(own.answer.items(), key=lambda fa: fa[1][0])}}   # the lowest first, for raw_floor
        except Exception as e:  # noqa: BLE001
            self._quieten(state, entity, e)
            return None

    def _compare(self, hass, own, entity, floor, room, barometer, by):
        now = time.time()
        if floor is None:
            self.said.pop(entity, None)
            own.apart = None
            return
        said = self.said[entity] = {"t": now, "published": {"floor": floor, "room": room}, "shadow": {"floor": own.floor, "room": own.room}, **by}
        if floor == own.floor:
            own.apart = None
            return
        if own.apart is None or now - own.apart[1] > self._gap(now):
            own.apart = [now, now, False, False]
        own.apart[1] = now
        if now - own.apart[0] < ASK_SECS:
            return
        if not own.apart[3] and barometer in _floors(said):
            own.apart[3] = True
            self.answers.add(entity, "published" if barometer == floor else "shadow", said, source="barometer")
            hass.async_create_task(self._save(hass))
        if own.apart[2] or own.apart[3]:   # nobody is asked what the barometer says
            return
        own.apart[2] = True
        last, asked = self.answers.question(entity), int(now)
        self.answers.ask(entity, {**said, "t": asked})
        hass.bus.async_fire(EVENT, {"thing": entity, "published_floor": floor, "published_room": room,
                                    "shadow_floor": own.floor, "shadow_room": own.room, **by,
                                    "question": asked,                              # which one it is, for the answer
                                    "last_asked": last["t"] if last else None})   # for whoever limits how often a person is asked
        hass.async_create_task(self._save(hass))

    def show_card(self, state, entity, t, floor, room, shadow, barometer, model=None, why=None):
        """Keep what each model says for the dashboard card: the published floor and room, what ``publish`` and ``measured`` gave, and
        the published ``model`` or ``why`` it is not the one the thing is set to."""
        own = state.shadow.get(entity)
        self.feedback.heard(entity, t, floor, room, own.answer if own else {}, shadow, barometer, own.frames if own else None,
                            **({"model": model} if model else {}), **({"why": why} if why else {}))

    def show(self, hass):
        """The counts, on their sensor."""
        counts = {**self.answers.counts(), "card": self.feedback.tally, "witness": self.feedback.witnessed, "asked_where": self.feedback.asked}
        _core().update_pitterpatter_sensor_state(hass, SHADOW_ANSWERS_ENTITY_ID, counts.pop("asked"), counts)

    # --- What people say ---

    async def load(self, hass):
        """The answers kept before a restart. A store that cannot be read is left as it is until a later setup can.
        Read once: after a reload the ones in memory are the newest."""
        if self._unread is False:
            return
        self._unread = True   # until it has been: what is said meanwhile is added to it, not written over it
        try:
            stored = await load_shadow(hass)
            if stored is None:
                return
            new = self.answers.asked or self.answers.answers or self._deleted or self.barometer.stored() or self.feedback.unsaved()
            self.answers.load(stored)
            self.barometer.load(stored.get("barometer"))
            self.feedback.load([a for kept in STORED if isinstance(stored.get(kept), list) for a in stored[kept]])
            self.answers.answers = [a for a in self.answers.answers if a.get("pin") not in self._deleted]
            self._unread = False
        except Exception:  # noqa: BLE001 - PitterPatter starts without them
            _LOGGER.exception("The shadow floor's answers could not be read")
            return
        if new:
            await self._save(hass)

    async def _save(self, hass):
        if self._unread:
            return
        self._unsaved = mine = object()
        async with self._saving:
            try:
                await save_shadow(hass, {**self.answers.stored(), "barometer": self.barometer.stored(), **self.feedback.stored()})
                if self._unsaved is mine:   # else a later one waits its turn
                    self._unsaved = None
            except Exception as e:  # noqa: BLE001 - a pin or a question stands without it, and the next save keeps this one too
                _LOGGER.warning("Could not save the shadow floor's answers: %s", e)

    async def close(self, hass):
        """Before an unload: a model still being built is dropped, and the next setup builds its own. A question or an answer
        still being written must be on disk before PitterPatter is gone; the store writes one at a time, so this one comes after theirs."""
        if self._task is not None and not self._task.done():
            self._task.cancel()   # what already runs in the executor runs out, and its model goes nowhere
            self._task = self._made = None
        if self._unsaved or self.answers.asked or self.answers.answers or self.barometer.stored() or self.feedback.unsaved():
            await self._save(hass)

    @staticmethod
    def _gap(now):
        return GAP_SECS + _core().cycle_interval(now)

    def said_now(self, thing):
        """What the two say of ``thing``, None when it was not placed lately."""
        said, now = self.said.get(thing), time.time()
        return said if said is not None and now - said["t"] <= self._gap(now) else None

    async def answered(self, hass, thing, answer, asked=None) -> bool:
        """Keep a person's answer about ``thing``: to the question asked at ``asked``, else to the last one, else to what
        the two say now. False with nothing to answer. A second answer to one question takes the place of the first."""
        question, now = self.answers.question(thing, asked), None if asked is not None else self.said_now(thing)
        if question is None and asked is not None:
            return False
        if now is not None and _floors(now)[0] == _floors(now)[1]:
            now = None
        done = question is not None and any(a.get("question") == question["t"] and a.get("thing") == thing for a in self.answers.answers)
        if question is None or (done and now is not None and _floors(now) != _floors(question)):
            if now is None:
                return False
            self.answers.add(thing, answer, now)
        else:
            self.answers.answers = [a for a in self.answers.answers if a.get("question") != question["t"] or a.get("thing") != thing]
            self.answers.add(thing, answer, question, question=question["t"])
        await self._save(hass)
        return True

    async def pinned(self, hass, mark, said):
        """A pin saved by hand says where the thing is: an answer to ``said``, what the two said as it was made."""
        if said is None:
            return
        published, shadow = (floor == mark["floor"] for floor in _floors(said))
        self.answers.add(mark["entity"], "both" if published and shadow else "published" if published else "shadow" if shadow else "neither",
                         said, pin=mark["id"])
        await self._save(hass)

    async def unpinned(self, hass, mark_id):
        """The pin was deleted: a slip of the finger is no answer."""
        if self._unread is not False:
            self._deleted.append(mark_id)
        kept = [a for a in self.answers.answers if a.get("pin") != mark_id]
        if len(kept) < len(self.answers.answers):
            self.answers.answers = kept
            await self._save(hass)

    def witnessed(self, hass, layout, keys):
        """Once a cycle, after the things: keep what the rooms' witnesses (``rooms.room_keys``) said."""
        rooms, now, heard = {}, time.time(), self.feedback.now
        for key in keys:
            for entity in key["witness"]:
                rooms.setdefault(entity, set()).add((key["floor"], key["room"]))
        rooms = {entity: at.pop() for entity, at in rooms.items() if len(at) == 1}   # nothing is in two rooms

        def thing_of(name):   # among those nobody has heard yet too: one of them may share it
            return who(hass, layout, name, {*heard, *(bermuda_source.async_get_tracked_device_prefixes(hass) or ()),
                                            *(layout.get("thing_classes") or {}), *(layout.get("thing_names") or {})})

        def state_of(entity):
            state = world.state(hass, entity)
            return state.state if state is not None else None

        def said_of(thing):
            return heard[thing] if thing in heard and now - heard[thing]["t"] <= self._gap(now) else None
        try:
            for entity, (floor, room), thing, was in self.witnesses.read(now, rooms, state_of, thing_of, said_of):
                hass.async_create_task(self.tapped(hass, thing, was["t"], was["said"], {**place(floor, room), "none": False},
                                                   source="witness", entity=entity, **({"model": was["model"]} if was.get("model") else {})))
        except Exception:  # noqa: BLE001 - an answer is not worth a cycle
            if not self._unwitnessed:
                self._unwitnessed = True
                _LOGGER.exception("The rooms' witnesses could not be read")

    async def tapped(self, hass, thing, shown, said, truth, **by):
        """Keep an answer from the dashboard card (feedback.py), or ``by`` another "source"; ``by`` has the "model" that was published when
        not the standard one. -> its id."""
        answer, replaced = self.feedback.add(thing, shown, said, truth, time.time(), **by)
        log = election_log.get(hass)
        if replaced is not None:
            log.note({"undo": replaced}, answer["t"])
        log.note({k: v for k, v in answer.items() if k != "t"}, answer["t"])
        await self._save(hass)
        return answer["id"]

    async def untapped(self, hass, number) -> bool:
        """Take one back: a slip of the finger is no answer. False for one that is not kept."""
        self._unread = self._unread is not False   # a page can ask before the first load: then nothing may be written yet
        if not self.feedback.undo(number, unread=self._unread):
            return False
        election_log.get(hass).note({"undo": number}, time.time())
        await self._save(hass)
        return True

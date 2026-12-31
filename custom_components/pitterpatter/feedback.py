"""What each model says of a thing now, and which of them a person said was right on the dashboard card.

A room's witness (witness.py) answers here too, under a source of its own.

The shadow's own answers (shadow.py) come of the times two floors differ. These come of whenever somebody looks: the
card shows what every model says, and the tap keeps the true place with what each model was showing.

A place is {"floor", "room"}: the room None where there is none, the floor OUTSIDE for a thing in no room of the house. A truth
may leave the floor None too, and has "none": True when the person said that no answer on the card was right.
"""
import secrets
import time

from . import registration

OUTSIDE = "Outside"
MODELS = ("published", "shadow", "raw", "barometer")   # a barometer knows the floor alone
NAMED = ("standard", "tie_breaker")   # the two of which one is "published" and the other "shadow"
STALE_SECS = 300.0   # an answer to what was shown longer ago than this is about another moment
# shortcut: the oldest answers of each source fall off, and out of the counts; keep running totals once a house answers this many.
KEEP = 2000
VALID_SECS = 90   # an answer to a question of ask_where, from the placing it is about: who has walked on since would mark a right model wrong
SOURCES = (None, "witness", "asked")   # who answered: a person on the card, a room's witness, or a person pitterpatter.ask_where had asked
STORED = {"card": None, "witness": "witness", "asked_where": "asked"}   # what the store calls each source's answers


def place(floor, room):
    return {"floor": floor, "room": room if room and room != "unknown" else None}


def named(said_by, model):
    """The name of the model behind "published" or "shadow", for a thing whose published ``model`` was "3d", or the standard one
    (None, as is all that was kept before there was a choice). None for the others."""
    return {"published": NAMED, "shadow": NAMED[::-1]}[said_by][model == "3d"] if said_by in ("published", "shadow") else None


def is_place(value) -> bool:
    return (isinstance(value, dict) and isinstance(value.get("floor"), str)
            and "room" in value and (value["room"] is None or isinstance(value["room"], str)))


def is_said(said) -> bool:
    """Whether this is what a card can have shown: a place for one model or more, and for nothing else."""
    return isinstance(said, dict) and bool(said) and all(model in MODELS and is_place(p) for model, p in said.items())


def score(model, said, truth):
    """(floor, room): whether ``model`` was right in saying ``said``, each None where the truth does not settle it."""
    floor, room = truth["floor"], truth["room"]
    if model != "published" and floor == OUTSIDE:
        return None, None   # no other model can say so
    if said["floor"] == OUTSIDE:
        return floor == OUTSIDE, None
    floor_ok = None if floor is None else said["floor"] == floor
    if said["room"] is None:
        return floor_ok, None
    if room is not None:
        return floor_ok, bool(floor_ok) and said["room"] == room
    return floor_ok, False if truth.get("none") or floor_ok is False else None


def answers(said):
    """The distinct answers with their labels, as the card has a button for each: answers() of frontend/pitterpatter-feedback.js.
    The published one is the first, for the question to name it; the card has the standard model's first, whichever is published."""
    out = []
    for model in (m for m in MODELS if m in said):
        at = said[model]
        same = [a for a in out if a["floor"] == at["floor"] and (model == "barometer" or a["room"] == at["room"])]
        for a in same or [{**at, "models": []}]:
            a["models"].append(model)
            if not same:
                out.append(a)
    floors = {a["floor"] for a in out}
    return [{"answer": str(n), "label": f"{a['room']}, {a['floor']}" if a["room"] and len(floors) > 1 else a["room"] or a["floor"], **a}
            for n, a in enumerate(out, 1)]


def _tally(answers):
    out = {"answers": len(answers)}
    for model in (*MODELS, *NAMED):
        kinds = ("floor",) if model == "barometer" else ("floor", "room")
        out[model] = {f"{kind}_{mark}": 0 for kind in kinds for mark in ("right", "wrong")}
    for a in answers:
        for model, said in a["said"].items():
            for kind, right in zip(("floor", "room"), score(model, said, a["truth"])):
                for name in (model, named(model, a.get("model"))):
                    if right is not None and name and f"{kind}_right" in out[name]:
                        out[name][f"{kind}_{'right' if right else 'wrong'}"] += 1
    return out


def _is_answer(a) -> bool:
    truth = a.get("truth") if isinstance(a, dict) else None
    return (isinstance(truth, dict) and a.get("model") in (None, "3d") and a.get("source") in SOURCES
            and type(a.get("id")) is int and isinstance(a.get("thing"), str)
            and all(type(a.get(k)) in (int, float) for k in ("t", "shown")) and is_said(a.get("said"))
            and all(truth.get(k, 0) is None or isinstance(truth.get(k, 0), str) for k in ("floor", "room")))


def _display(a):
    """What an answer is to; one source answers it once, and one witness."""
    return a["thing"], a["shown"], a.get("source"), a.get("entity")


class Feedback:
    """The models' answers now, and the people's: {"id", "t", "thing", "shown": the ``t`` of what was on the card, "truth", "said"},
    with "model": "3d" when the published one was the 3D model's, and for what is no tap its "source" and, a witness's, "entity"."""

    def __init__(self):
        self.now = {}        # thing -> {"t", "said": {model: place}, "at": {model: {"floor", "cords"}} of those with a position, "model": "3d" when that was published, "why" when it should have been}, as the last cycle that placed it left them
        self.answers = []    # oldest first
        self.tally = self.witnessed = self.asked = _tally([])   # of the card's, of the witnesses' and of those asked for
        self.questions = {}  # id -> {"thing", "asked": the thing or person it was put about, "shown", "said", "valid_for", "by": what its answer is kept with}, until it expires
        self._undone = set()   # taken back before the store they may be in was read
        self._last_id = 0

    def heard(self, thing, t, floor, room, answer, shadow, barometer, frames=None, **by):
        """One cycle's: the published floor and room (None, None outside), the model's ``answer`` {floor: (cost, x, y,
        room)} in the house metres of ``frames``, what ``Shadow.publish`` and ``Shadow.measured`` gave, and ``by`` which "model" or "why"."""
        at = {}   # on that floor's plan
        said = {"published": place(OUTSIDE, None) if floor is None else place(floor, room)}
        if shadow:
            said["shadow"] = place(shadow["floor"], shadow["room"])
            if shadow["cords"]:
                at["shadow"] = {"floor": shadow["floor"], "cords": shadow["cords"]}
            if answer:
                raw = min(answer, key=lambda f: answer[f][0])
                said["raw"] = place(raw, answer[raw][3])
                if spot := registration.from_house((frames or {}).get(raw), *answer[raw][1:3]):
                    at["raw"] = {"floor": raw, "cords": [round(spot[0], 2), round(spot[1], 2)]}
        if barometer and barometer["floor"]:
            said["barometer"] = place(barometer["floor"], None)
        self.now[thing] = {"t": t, "said": said, **by}
        if at:
            self.now[thing]["at"] = at

    def ask(self, thing, asked, shown, said, valid_for, t, **by) -> int:
        """Keep what is ``said`` of a thing as a question put at ``t``, ``by`` the "model" that is published when not the standard one. -> its id."""
        self.questions = {n: q for n, q in self.questions.items() if self.question(n, t)}
        number = 1 + secrets.randbelow(2 ** 53 - 1)   # not to be guessed from another; a page and a template keep it whole
        self.questions[number] = {"thing": thing, "asked": asked, "shown": shown, "said": said, "valid_for": valid_for, "by": by}
        return number

    def question(self, number, t):
        """The question of that id while it can be answered, or None."""
        question = self.questions.get(number)
        return question if question and abs(t - question["shown"]) <= question["valid_for"] else None

    def forget(self, thing):
        self.now.pop(thing, None)
        self.questions = {n: q for n, q in self.questions.items() if q["thing"] != thing}

    def add(self, thing, shown, said, truth, t, **by):
        """Keep an answer, ``by`` the "model" that was published when not the standard one, and the "source" of what is no tap with a witness's "entity". -> (it, the id of the one it takes the place
        of: another tap on the same display)."""
        self._last_id = max(self._last_id + 1, int(t * 1000))
        answer = {"id": self._last_id, "t": t, "thing": thing, "shown": shown, "truth": truth, "said": said, **by}
        replaced = next((a["id"] for a in self.answers if _display(a) == _display(answer)), None)
        self._keep([a for a in self.answers if a["id"] != replaced] + [answer])
        return answer, replaced

    def undo(self, number, unread=False) -> bool:
        """Take an answer back; ``unread`` when it may be in a store that has not been read. False for one not kept."""
        kept = [a for a in self.answers if a["id"] != number]
        if len(kept) == len(self.answers) and not unread:
            return False
        if unread:
            self._undone.add(number)
        self._keep(kept)
        return True

    def load(self, stored):
        """What was stored, before what was said since; whatever is not as this module writes it is left out."""
        stored = [a for a in stored if _is_answer(a) and a["id"] not in self._undone] if isinstance(stored, list) else []
        self._keep(list({_display(a): a for a in [*stored, *self.answers]}.values()))
        self._last_id = max([self._last_id, *(a["id"] for a in self.answers)])

    def stored(self):
        """Each source's under a name of its own: a PitterPatter from before it would take them for taps."""
        return {name: [a for a in self.answers if a.get("source") == source] for name, source in STORED.items()}

    def unsaved(self) -> bool:
        return bool(self.answers or self._undone)

    def _keep(self, answers):
        of = {source: [a for a in answers if a.get("source") == source][-KEEP:] for source in SOURCES}
        self.answers = sorted((a for some in of.values() for a in some), key=lambda a: a["id"])
        self.tally, self.witnessed, self.asked = (_tally(of[source]) for source in SOURCES)


def answerable(layout, said) -> bool:
    """Whether every floor in it is still on the plan."""
    floors = {f["name"] for f in plan(layout)} | {OUTSIDE}
    return is_said(said) and all(p["floor"] in floors for p in said.values())


def refusal(layout, msg, now):
    """Why this answer from the card cannot be kept, or None."""
    said, truth, rooms = msg["said"], msg["truth"], {f["name"]: f["rooms"] for f in plan(layout)}
    if not abs(now - msg["t"]) <= STALE_SECS:   # also a NaN
        return "That was shown too long ago. Look again, then answer"
    if not is_said(said):
        return "There is nothing to answer: no model said where it is"
    if not answerable(layout, said):
        return "A floor on the card is not on the plan any more"
    if not (isinstance(truth, dict) and all(truth.get(k, 0) is None or isinstance(truth.get(k, 0), str) for k in ("floor", "room"))):
        return "That is not a place"
    true = place(truth["floor"], truth["room"])
    if any(true == place(p["floor"], p["room"]) for p in said.values()):
        return None
    if true["room"] is not None and true["room"] not in rooms.get(true["floor"], ()):
        return "That room is not on that floor of the plan"
    if true["floor"] is not None and true["floor"] not in rooms and true["floor"] != OUTSIDE:
        return "That floor is not on the plan"
    return None if msg["none"] else "There is nothing to keep: that is none of the answers shown"


def plan(layout):
    """The floors with the names of their rooms, for the card to choose from."""
    return [{"name": f["name"], "level": f.get("level") or 0, "rooms": [z["entity_id"] for z in f.get("zones") or [] if z.get("entity_id")]}
            for f in (layout.get("floor") if isinstance(layout, dict) else None) or [] if f.get("name")]

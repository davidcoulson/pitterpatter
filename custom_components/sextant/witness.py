"""A room's ``witness``: an entity of some other device that names the thing it has there (a litter box, a feeder, a pet door).

Each visit it names is one answer to which model is right (feedback.py), kept with the card's under a source of its own. It moves
nothing and asks nobody.
"""
from . import persons, world

SETTLE_SECS = 30.0       # another name sooner than this is a correction of the first
SAME_VISIT_SECS = 600.0  # named again in the same room this soon, the thing never left


class Witnesses:
    """What each witness last said, and the visits seen but not settled yet."""

    def __init__(self):
        self.seen = {}      # entity -> (its state, the thing that names), None while the entity says nothing
        self._held = {}     # entity -> (since, room, thing, what the models said: {"t", "said"})
        self._visits = {}   # (room, thing) -> when it was last named there, or stopped being

    def read(self, now, rooms, state_of, who, said_of):
        """Once a cycle. ``rooms`` {entity: its (floor, room)}; ``who`` of a state the thing it names, ``said_of`` a thing what the
        models say of it now, each or None. -> the settled visits: [(entity, room, thing, said)]."""
        for entity in self.seen.keys() - rooms.keys():
            del self.seen[entity]
        self._held = {e: held for e, held in self._held.items() if rooms.get(e) == held[1]}
        settled = [(e, *self._held.pop(e)[1:]) for e, held in list(self._held.items()) if now - held[0] >= SETTLE_SECS]
        for entity, room in rooms.items():
            state, before = state_of(entity), self.seen.get(entity)
            if state in (None, "unknown", "unavailable"):
                state = None
            if state == (before and before[0]):
                self.seen.setdefault(entity, None)
                continue
            thing = who(state) if state is not None else None
            self.seen[entity] = None if state is None else (state, thing)
            if thing is not None and entity in self._held and self._held[entity][2] == thing:   # back while it waits: judged as it was first named
                continue
            if before and (room, before[1]) in self._visits:
                self._visits[room, before[1]] = now
            if before is None or thing is None:   # what stands there as it is first heard may be long gone
                continue
            if held := self._held.pop(entity, None):
                self._visits.pop((room, held[2]), None)
            again = now - self._visits.get((room, thing), -SAME_VISIT_SECS) < SAME_VISIT_SECS
            said = None if again else said_of(thing)
            if again or said:
                self._visits[room, thing] = now
            if said:
                self._held[entity] = (now, room, thing, said)
        return settled


def who(hass, layout, name, things):
    """Which of ``things``, all that are tracked, goes by ``name``: its own, its id, or that of the pet it speaks for now. None for nobody, and for a name two share."""
    from .ws import _person_says, _thing_names  # noqa: PLC0415 - ws imports this package lazily

    want = name.strip().casefold()
    if not want:
        return None
    names = _thing_names(hass, things, layout)
    found = {t for t in things if want in (t.casefold(), str(names.get(t) or "").casefold())}
    if not found:
        for pet in persons.pet_persons(persons.owners(layout), layout.get("thing_classes") or {}):
            state = world.state(hass, pet)
            if want in (pet.split(".", 1)[1].casefold(), str((state.attributes.get("friendly_name") if state else None) or "").strip().casefold()):
                found.add(_person_says(hass, pet)[0])
    return found.pop() if len(found) == 1 else None

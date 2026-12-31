# A witness: something else that knows who is in the room

2026-12-30. Follows [the feedback card](2026-12-30-shadow-feedback-card-design.md).

## Why

The long spells on a wrong floor are the cats', and the only truth for them is somebody tapping the card. Other devices in the
house name an animal where it is: a litter box that reads its tag, a feeder, a pet door. Each time one does, that is an answer
nobody has to give.

## What it is

A room's setting `witness` (Edit, the room's occupancy settings, next to its mode): one entity or more whose state is the name of
the thing that is there. When it becomes the name of one of PitterPatter's things, one answer is kept: truth = that room and its floor,
with what every model said in the cycle that saw the name. It asks nobody and tells nobody.

It is on the room because rooms have such settings and spots have none. A list, because a room can have two boxes.

## Whose name

Case ignored, and spaces around it. The thing's name as PitterPatter shows it, or its id; else a pet's (its person in Home Assistant),
which is the thing that speaks for the pet now. A name two things share, and anything else ("None", "Unknown"), is nobody's.
A person's name is not taken: their phone can be elsewhere.

## One visit, one answer

- Only a change counts: a state that stays is one name, however long. What stood there when PitterPatter started, or comes back after the
  entity was unavailable, may be old, and is only noted.
- The name has to survive 30 seconds: another name in its place is a correction and takes it back. Going empty does not.
- The same thing named again in the same room within ten minutes of when it was last named there is the same visit, whichever of
  the room's witnesses says so.
- A thing not placed within the last minute and an update interval has nothing to be judged on: no answer.
- An entity set in two rooms is a mistake, and says nothing.

It is read once a cycle, not on every state change: what the models say is of the cycle anyway.

## Where it is kept

With the card's answers (`feedback.py`), in their form, with `source: "witness"` and the `entity`; the same line in the election log.
A tap and a witness about one display are two answers. Each source keeps its own newest 2,000, or a box's daily visits would push
out the rare taps. Counts: the attribute `witness` of `sensor.pitterpatter_shadow_answers`, of the shape of `card`. The card's own line
counts taps only.

In the store they have a list of their own, `witness`, beside `card`: a PitterPatter from before this does not see them, and loses them
when it saves, but never takes them for taps.

A visit can be missed, never invented: a room renamed or a wrong first name in a second box of the same room within the half
minute costs that one answer. A restart in the ten minutes after a visit can count it twice.

## What a witness should be

One that goes back to something else when the place is empty. A "last visitor" is weaker: it is often set as the visitor leaves,
and does not change when the same one comes twice.

## Not done

Spots; a witness for a floor; undoing a witness's answer; using these answers to change where anything is.

# The feedback card: which model is right?

2026-12-30. Follows [the shadow floor model](2026-12-29-shadow-floor-model-design.md).

## Why

Two models that agree prove nothing; only what is really so does. So far that reaches PitterPatter by a notification after
five minutes of two floors differing, by a truth pin, or by the barometer of a phone. On 2026-12-30 the dog was in the
Morning Room, the published room said Foyer and the 3D spot said Morning Room, and there was nowhere to say so.

A dashboard card shows what each model says of a person, a pet or a thing, and an administrator taps the right one, or none.

## Approaches

- **(a) A card with a websocket read and answers of its own kind.** Chosen.
- **(b) `pitterpatter.shadow_answer` from buttons on an entities card.** Rejected: it takes published / shadow / neither, about a
  floor, during a disagreement, and such a card cannot see the shadow's room or the raw floor.
- **(c) A sensor for each model and a template card.** Rejected: it brings back the recorder writes that were just removed.

## What each model says

`feedback.py` keeps, in memory and per thing, the last cycle's answers. A place is `{floor, room}`, the room None where there is none.

| Model | On the card | Floor | Room |
| --- | --- | --- | --- |
| `published` | published | the sensors' | the sensors' |
| `shadow` | tie-breaker | the shadow election's | the shadow's room ([elected](2026-12-30-shadow-placement-design.md)) |
| `raw` | raw 3D | the lowest cost | its spot's room on that floor |
| `barometer` | barometer | the settled one | never |

A thing outside is published as floor `Outside` with no room. The cycle reads nothing new for this: with the shadow off a
replay is what it was. With the shadow off, or for a thing of a class it does not run for, only `published` and
`barometer` are there.

## Websocket

- `pitterpatter/feedback/get` `{things, classes}`, any user: a row per thing (name, picture, class, age, whether fresh, the
  answers), the floors with their rooms for the picker, and the tally. `things` takes a thing's key or a `person.*`: a
  person gets a row per line, all with the same `person`, `via` naming the thing and `speaks` on the one their sensors follow;
  or one row without a thing, its `word` saying *away* or *not heard*.
  On a thing's row that is not fresh `word` is *not placed* while it is still heard, else *not heard*, and `age` is for how long.
- `pitterpatter/feedback/answer` `{thing, t, said, truth: {floor, room}, none}`, administrators only.
- `pitterpatter/feedback/undo` `{answer}`, administrators only.

**What was on screen.** The card sends back the row it drew (`t`, `said`), so the answer keeps what the person saw,
whatever a cycle has changed since. One older than five minutes is refused: a page left open would otherwise judge an old
answer by a new truth. A row whose thing was last heard longer ago than `stale_after_secs` has no buttons, for the same reason.

**One answer for one display.** A second answer to the same `t` of a thing takes the place of the first: a double tap, or a change of mind.

## The card

One row a thing: picture, name, then a button for each distinct answer with the models that give it.

```
(o) Primrose      [ Foyer · published ]  [ Morning Room · tie-breaker, raw 3D ]  [ None of them ]
```

- A person's row has a line for each of their things that can stand for them (`persons.locates_owner`: the thing's own setting,
  else its class) and is not *away* by the engine's own times. The one their sensor names in `via` is marked. An answer is about
  the line's thing and is kept under its key. With no such line there is one word, *away* or *not heard*, from their tracker.
  Before 2026-12-30 the row was the one thing that spoke for them, else whatever of theirs was heard last: a suitcase left at home
  put its owner in a bedroom.
- What can stand for a person on the card is not shown again by its class, nor by its own key while it has a line.
- Equal answers are one button. All agreeing is still one button to confirm, so that the counts are not drawn from disagreements alone.
- An answer without a room (the barometer's, always) joins the buttons on its floor; with none there it is a button naming the floor.
- The floor is on the buttons when they are not all on one.
- *None of them* opens a floor and a room to choose. Both may be left: that is stored as none, place unknown.
- After an answer the card says what it kept, with *Undo*, until the next one.
- At the top a search (a part of the name, or of the device beside it) and *Disagreeing only* (rows with more than
  one distinct answer for a thing; a person's row is shown whole, as one line helps to judge the other).
  Both apply together, to the rows the card already has; nothing is asked of the server. The option `disagreeing` starts the
  second one on. A row whose place is being chosen stays, and so does the line with *Undo*.
- Anyone who is not an administrator sees the same answers without anything to tap.

It asks every five seconds while the page is in view.

**Loading.** PitterPatter rewrites the version in dashboard resources that exist; it does not add any. The card is loaded the way
the add-ons load theirs, as an extra module of the frontend, which needs no resource and works with YAML dashboards too.
As every page then loads it, it imports only Lit and two small files; the rest comes when a card is drawn.

## Keeping and counting

Answers go to the shadow's store under `card`, apart from the answers to disagreements, the barometer's and the pins': the
newest 2,000. `sensor.pitterpatter_shadow_answers` has a `card` attribute: `answers`, and for each model `floor_right`,
`floor_wrong`, `room_right`, `room_wrong` (the barometer on the floor alone). The card shows a line of it.

A model is counted only on what it said and what the answer settles:

- a model that names no room is not counted on the room;
- *none, place unknown* says every room shown was wrong, and nothing of the floors, but for *Outside*: that was an answer, and wrong;
- *none* with a floor alone counts the floors, and every room as wrong;
- a tap on an answer with a floor alone settles the rooms on other floors (wrong) and leaves those on it;
- when the thing was really outside, only `published` is counted: no other model can say so.

With the election log on, each answer is a line of its own, without `ent` so that whatever reads the cycles passes over it:
`{"t", "answer": {"id", "thing", "shown", "truth", "said"}}`, and an undo `{"t", "answer": {"undo": id}}`.

## Not in this

What is published, notifications, a second dot on the Live map, the model, the election.

## Plan

1. `feedback.py` (answers per model, scoring, the kept answers) and its place in the shadow's store and counts sensor; tests in `test_feedback.py`.
2. The hook in the cycle; the election log's line and its readers.
3. The three commands; tests for who may, what is refused, and an answer kept as it was shown.
4. `pitterpatter-feedback.js` (grouping, payload, tally line; node tests), `pitterpatter-feedback-card.js` with its editor; the extra module.
5. Docs, all suites, replays with the shadow off, the card looked at in a browser.

# The shadow's position and room

2026-12-30. Follows [the shadow floor model](2026-12-29-shadow-floor-model-design.md) and
[the feedback card](2026-12-30-shadow-feedback-card-design.md).

## Why

The shadow names a floor, and a room that is only the one the 3D model's raw spot was in most over 30 seconds.
Neither is a position, and nothing in it is filtered as the published position is. A replay of 42 logged hours put the
3D spot through the engine's own blend, filter and room election and scored it against a robot's track: 1.60 m off at
the median while driving against 2.11 m today, in the right room 68 % of the time against 61 %. This makes the shadow
do the same live, so it can be looked at and scored.

"Tie-breaker" then means what PitterPatter would publish with the shadow in charge: its floor, its position, its room.
"Raw 3D" stays the model alone, this instant.

## The position

Each cycle, after the shadow's floor election and once the live cycle has placed the thing and elected its room (so none of this is in the
live filter's clock), on the shadow's floor:

1. The model's spot on that floor, from house metres onto its plan. With no spot there, the live fit of that floor.
2. The engine's fingerprint blend (`_fuse_fingerprint`), with the match the live solve of that floor already made.
3. The engine's anchor election: a thing on a proxy is at the proxy.
4. The engine's position filter, then the snap into the rooms.

A cycle in which the shadow's floor was not solved places nothing: the last position stands, as the floor does.

## The room

The room election reads and writes much per-thing state, so the question was whether it can honestly run twice. It can.
What it writes (the room and its lock, shut in, let out, held out at a door, the still spot) are tables of
`EngineState`, and every step takes the state as an argument. The shadow has a second `EngineState`, `beside`:

| Table | In `beside` |
| --- | --- |
| Filter, anchor, room, shut in, let out, away, held out, door out, still spot, last moving, arrived | its own, started as a copy of the live one's when a thing gets its shadow |
| When each door was seen to shut | its own: a door it reads on another floor must not count as seen by the live election |
| Collar activity, watch worn, outside, habits, hooks | the live ones, only read. `learn_habits` is off |
| The room of a thing without a shadow | the live one, so a cat's or a bag's rules still see the phones |

Doors, chargers and wrist sensors are read again and nothing is told to them. The published cycle and the shadow call
one function for the snap and one for the room election with its door rules, so a rule added there reaches both.

## What it does not repeat

- **Outside.** A thing published as Outside is so for the shadow too; what it says is where it would be indoors.
- **Radar.** A target is paired with the published position, so taking it would be borrowing the published answer.
- **Spots.** Nobody asked for them.
- **The holds on the shadow's floor.** They stay as they were (the live room's holds, while it is on the live floor):
  a change would split the week of floor scores that is being logged.

## Where it shows

- **Election log.** `shadow` gains `cords`, on the plan of `shadow.floor` in its pixels, as the row's own are. `room` is
  now the elected room; before this it was the raw spot's most common one. `spot` and `costs` are as they were.
- **Feedback card and the Live page's rows.** The tie-breaker's room is this one. Stored answers keep their keys, so
  those before and after stand together; the time of an answer tells which room was meant.
- **The Live page's map.** With a thing's panel open, two marks beside the published dot, in the thing's colour, each
  named as its row is: "Tie-breaker", a dashed ring round a small cross at the shadow's position, and "Raw 3D", a
  fainter and smaller cross alone at the model's spot of this instant, on the floor it likes best. The second is not
  smoothed: its jumping shows why the two rows differ. The barometer has no position, so no mark. Neither can be
  clicked. When one is on another floor than the one shown, its row says so. On the flat map only: not in the
  2.5D picture, of one floor or of all, and not while history is played back.

## Cost and safety

The blend, the filter and the room election run on the event loop, as the live ones do: the filter and the room
election need the floor first. Measured over 42 logged hours of one tag: about 0.4 ms a thing a cycle there, beside
0.8 ms for the model in the executor. An error quiets the shadow of that thing, as
before. Nothing published reads any of it, and with the shadow off none of it runs.

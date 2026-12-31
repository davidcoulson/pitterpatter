# The fit model per thing

2026-12-30. Follows [the shadow floor](2026-12-29-shadow-floor-model-design.md) and
[the feedback card](2026-12-30-shadow-feedback-card-design.md).

## Why

The tie-breaker has run beside the published position since it was built. Someone who trusts it for one pet should be able to have
it published for that pet, and keep the rest as they are. This is the first of these changes that alters what is published.

## The setting

`thing_fit_models: {thing: "3d"}` in the layout; a thing that is not in it is on **standard**. Set on the Edit page with a thing's
other settings, and by `pitterpatter/thing/tune` (`fit_model`: `standard`, `3d` or null).

## What a thing on 3D gets

One live pipeline, with two inputs of another origin:

1. The floor election runs on the leaned scores (`shadow.lean`), as the tie-breaker's does.
2. The fix is the 3D model's spot on the elected floor, blended with the fingerprint match as the tie-breaker's is (both by how
   sure the match is since 2026-12-31: `fingerprint_3d_conf`). A thing on a
   proxy is still placed on the proxy.

The model is not asked about a proxy with *Use in positioning* off, which the shadow of a thing on standard goes on reading as
before. It does read one with only *Use for floor choice* off: that is how the model was measured, and what it weighs is all the
readings at once, not which floor's proxies are nearest.

All that follows is the pipeline as it is, on the thing's own live state: filter, snap, room rules, doors, holds, Outside, the radar
adjustment, spots, presence, which device speaks for a person. What is learned from a fit (the range scale, the fingerprint gain)
and the fit's confidence and residual stay those of the standard fit, which is solved for every thing as before: the 3D model has
no numbers of those kinds. They are learned on the floor the *standard* model has the thing on: the fingerprint gain is shared by
all things, and on another floor it would move the ones that are on standard.

## Its shadow is the standard model

The shadow election of a thing on 3D takes the unleaned scores and the standard fix. So both are always there to compare: the panel,
the marks, the card, the log. The standard solve starts from where the *standard* last had the thing (`stable_hint`), so it is the
same solve whichever of the two is published. The floor the standard model holds is solved each cycle like the published one, also
when three other floors are nearer. After a restart only the published place is known, and that is the 3D model's: the standard
solve and its filter then start afresh, for a solve started from there could settle beside it and stay. While the thing is fitted
the standard way (below), the published place is the standard model's, and the solve starts from it.

## When the 3D model has no answer

Never no position: the thing is fitted the standard way for that cycle, on the state it has. The panel says why:

| Reason | When |
|---|---|
| `off` | `shadow_model` is off |
| `class` | the thing's class is not in `shadow_classes` |
| `building` | the model is not built yet (after a start, or after a plan was moved) |
| `error` | the model raised for this thing; quiet until a restart, as before |
| `no_spot` | no usable answer this cycle, or none on the elected floor (one that is not lined up with the others) |

In such a cycle there is no standard shadow to show: what is published is the standard fit. The last comparison ends with it, for a
pin and for the five minutes before a question. The next cycle with an answer is the model's again; the filter takes both.

A plan that is edited keeps its old model for the seconds the new one is built, as the shadow does: its spots are on the plan
itself, and stay right there. One that is moved into another frame (an import) drops it at once.

## Switching

*Changed 2026-12-31. At first the live state stayed, and the shadow was made again as a copy of it: a parked bag then stayed in the
room the standard model had locked, though the 3D model had had the right one for minutes.*

At the start of the thing's next cycle the two states change places (`Shadow.switch`): floor, odds, filter, room, lock and its clocks,
doors. Each model's answer is as if nothing had happened; what is published jumps to where the other already was. The habits' clocks stay,
as they are of what is published.

- A shadow starts with the live room and its lock. A lock it never earned itself is not handed to the published side.
- Without a shadow (its class is off the list, the shadow was off) there is no state to take over. The filter and the room start
  afresh, as on a change of floor; the floor and its odds stay. Going to 3D, the standard state goes on beside it.
- Set to 3D before the model is built, nothing changes hands until it is, and afresh is from its first spot, not before. When the
  model fails, the standard fit goes on afresh; while it cannot be made again, from its own state. A shadow that never had a spot of the 3D model counts as none.
  A restart is no switch: what is restored is taken to be of the model set.

## Names

Everywhere a person reads one, a model goes by its own name: **Standard**, **Tie-breaker**, **Raw 3D**, **Barometer**, and the
published one has "(published)" after it.

In what is stored, `published` and `shadow` keep their meaning (what PitterPatter showed, and the other of the two), and a field `model`
says which model was published: `"3d"`, the tie-breaker; **absent, the standard one**. That is how all that was stored before this
is read, and it is right: only the standard model has been published until now. The field is on the election log's rows, the card's
answers and their log lines, the answers to a question and the questions, and the event `pitterpatter_shadow_disagrees`. The card sends
back the `model` it was showing, as it does the answers. A cycle fitted the standard way is recorded as standard.

Counts: `published_*` and `shadow_*` stay as they are, and `standard_*` and `tie_breaker_*` count per model across a switch. The
card's own line shows the counts per model.

`sensor.<thing>_pitterpatter_tie_breaker_floor` stays the tie-breaker's floor: for a thing on 3D it is the published one.

## The election log

`floor_cands[f].score` is what the election ran on, so for a thing on 3D it is leaned, and `lean` is the factor, beside `wifi` and
`habit`: `replay.resolve` multiplies it in as it does those. `raw` is the fix the filter was fed, so the 3D one.

## What differs from what the shadow said before a switch

The shadow never ran, and the live pipeline does:

- the radar adjustment, Outside, and spots;
- the holds of the live floor (a room lock, a shut door, a companion, parking) at all times: the shadow has them only while it is
  on the published floor;
- habits, which learn from what is published;
- rules that look at other things see where those are published.

## Safety

Each of the two places where the live pipeline takes something of the model's is guarded: whatever goes wrong there is said once,
quiets the thing's 3D model, and the cycle goes on with the standard fit. With every thing on standard no value of the live pipeline
comes from here, and a replay is byte for byte the one before.

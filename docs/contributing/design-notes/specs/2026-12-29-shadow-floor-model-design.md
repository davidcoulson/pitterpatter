# A shadow floor model, scored against reality

Status: draft for the owner's approval. Nothing is built.

## Why

When a room is wrong for a long time, the floor is usually what is wrong. A 3D model of the house looked useful in replay as a tie-breaker for the floor election (`pitterpatter-lagstudy/3d-placement`): for pets with a still collar, the published floor later came round to the tie-breaker's floor for 11.4 hours in 42, against 3.4 hours the other way. But that compares two models with each other. Two models that agree can both be wrong, and the log holds almost no truth: one hand-made pin in those 42 hours.

So the thing to build is a way to run a second model beside the live one for every thing and to collect what was really true, at the moments it matters.

## Goals

- A second floor verdict (and a room on that floor) for every thing, every cycle, beside the published one.
- Nothing published changes: with the shadow on or off, every sensor, tracker and log field that exists today is the same.
- Reality is recorded: when the two disagree for five minutes, someone at home is asked where the thing really is, and the answer is kept. Truth pins count as answers too.
- A scoreboard: of the times reality is known, how often the live floor was right and how often the shadow's.
- The second model is a slot. The 3D model is its first occupant; another approach (the fresh-look session's, if it finds one) can take its place without redoing the rest.

## Not in this change

- Publishing the shadow's floor, or letting it break ties in the live election. That is a later decision, made on the scoreboard.
- A second dot on the Live map.
- New add-on hooks. See approaches.
- Fitting the range curve per house. Its twelve numbers were measured on this house's truth marks and ship as constants; that is a stated limit.

## What would make it a failure

- It changes what is published, or costs enough CPU to bring the loop stalls back.
- It asks so often that the questions get ignored.
- The scoreboard counts agreement between the models as if it were truth.

## Approaches considered

1. **Offline only.** Keep replaying the election log each day with any candidate model. The log already holds every input, and the replay reproduces the published floor in 99.8 to 100 % of cycles. Cheapest, no risk to the house. But it cannot ask anyone where the cat is at the moment the models disagree, and without that there is no truth to score against. Stays as the acceptance check, not the product.
2. **An add-on (PitterPatter: Lab) through hooks.** Keeps the core small. But the model needs every proxy's raw reading, the floor scores and the election's own functions and state, and the add-on interface passes none of them. It would need three new hooks whose only user is this.
3. **A shadow inside the core, off by default (chosen).** The core already has the readings in hand each cycle and the election as plain functions on a state object, so a second election on a second state is small. One setting turns it on.

## Design

**Setting.** `shadow_model` on the Tuning page: `off` (default) or `3d`.

**The model** (`model3d.py`, numpy only, runs in the executor with the cycle's other solves). Ported from `p3d2.py`:
- The house in one frame: every placed proxy at (x, y, floor elevation + mount height) through `registration`, each floor's rooms as a 1 m grid of candidate spots at the thing's height.
- What a proxy should read from a spot: a shared curve of reading against 3D distance, a larger reading where a slab lies between, plus that proxy's own offset for that place. Offsets are learned from the proxies hearing each other (the fingerprint reference vectors), again every hour.
- A thing's overall signal level is left free (within a factor of 2.5).
- Since 31 December a spot costs more when over 60 % of the 25 proxies that should hear it best are silent (one in three of a house with fewer than 75, and not at all with fewer than 15 or before the proxies' offsets are learned). With the level free, the weak and even readings of a cat curled up on its tag fitted the far edge of the house better than the chair it lay in. A few silent proxies near by still cost nothing: a tag that lies on one side is often not heard by the nearest one. Holding the level near what is usual for the thing was tried and made it worse: the far spot needed the more usual level.
- Per floor: the cost of its best spot, and that spot. All proxies count, floor-vote off or not.

**The shadow election** (`shadow.py`). The live election's own functions, run a second time per thing on a second state. Its scores are the live scores, multiplied by the model's factor only when the runner-up is within 0.8 of the best (the "tie" rule replayed as `tie .8/2`). Holds follow the live ones while both are on the same floor; the collar hold always applies. Its room was the room that held the model's spot most over the last 30 seconds; since [the shadow's position](2026-12-30-shadow-placement-design.md) it is elected, as the published one is.

**The slot.** `shadow.py` asks one function for `{floor: (cost, x, y, room)}`, where the room is the one the spot is in, or the nearest when it is in none. `model3d` is the only one registered.

**What it gives out.**
- Election log: a `shadow` field per row (floor, room, cords, spot, costs), so the day can still be replayed and checked.
- Two sensors for each thing of the chosen classes (`shadow_classes`: cat, dog, phone, watch and robot by default): the raw 3D floor (lowest cost this cycle) and the tie-breaker floor (the shadow's elected one), written when they change. The raw one is made disabled in the entity registry (up to 2,800 writes a day for a thing) and is enabled by hand for the things to watch; its floor is in the election log either way. A thing of another class has no shadow at all. The shadow's room is in the election log only. (First built as attributes of the location sensor; they doubled its writes.)
- An event, `pitterpatter_shadow_disagrees`, once per spell when the two floors have differed for five minutes: thing, both floors, both rooms.
- A service, `pitterpatter.shadow_answer` (thing, `published` / `shadow` / `neither`), which stores the answer with what both said at the time.
- Saving a truth pin stores an answer by itself: the pin's floor against both.
- A diagnostic sensor with the counts, there while the shadow is on: asked, published right, shadow right, neither; what barometers answered apart.

**The barometer** (`barometer.py`, added 30 December). A phone's pressure sensor (`thing_pressure_entity`) less one indoor sensor that never moves (tuning `pressure_reference`) less a learned offset is level with a floor, or with none. Rules measured in `pitterpatter-lagstudy/fresh-look/baro_score.py`: 11.8 Pa a metre, readings at most 180 s old, within 10 Pa, settled 30 s. The offset is named once by the published floors (an hour of samples, two floors more than 20 Pa apart, 80 % agreeing) and follows the clusters after that; only a full day of samples can name it anew; it is stored with the answers. It gives a third sensor and a `baro` field in the election log, and runs without the shadow, as it needs none of it. When the two floors have differed for five minutes and the barometer is settled on one of them, it answers (source `barometer`) and nobody is asked.

**Asking.** The question itself is a Home Assistant automation, not PitterPatter: on the event, an actionable notification to whoever is home ("Pepper: Landing or Study?"), at most one per thing per hour and none at night. The buttons call the service. Set up on the box after install.

## Checks before merge

- With `shadow_model` on, every existing output of a replayed day is identical to the same day with it off.
- The shadow's floor over a replayed day matches `tb.py`'s `tie .8/2` within one percent of cycles.
- Model unit test on a made-up two-storey house; shadow election equals the live one when the factor is 1; answer store round trip.
- CPU: the model's time per thing per cycle measured on a recorded day, target under 3 ms in the executor, nothing on the event loop.

## Left to the builder

Where exactly the second election is called in `FLOOR_STEPS`, how the hourly relearn is scheduled, the store's file format, the wording of the attributes in the docs.

## Open

- Whether a better approach than the 3D model should fill the slot first: the fresh-look session's findings (`pitterpatter-lagstudy/fresh-look/findings.md`) decide.

[PitterPatter](../README.md) › How positioning works

# How positioning works

Each cycle (15 s by default) runs this pipeline per thing.

**Distances.** Bermuda's smoothed distance per proxy, or with
`distance_estimator: median` the median of the recent raw RSSI samples
converted with Bermuda's own path-loss parameters, which is symmetric where
Bermuda's running minimum reads far proxies short. Calibration factors and
the proxy and thing heights are applied here: a slant range becomes a
horizontal one before it reaches the solver. A proxy 1 m or more above a pet
or robot (thing height 0.5 m or less) drops any reading under 90% of that height: a ceiling light cannot
hear a cat closer than the drop to the floor. Readings under 0.5 m are
weighted as "right here" rather than by 1/r².

**Which proxies.** Every proxy within `solver_near_always` metres plus the
nearest `solver_max_receivers`, dropping readings beyond `solver_max_range`
once three remain. Beyond eight metres a BLE range is mostly noise.

**The fit.** A bounded, robustly weighted least-squares trilateration in
pure numpy (`solver_numpy.py`, benchmarked against SciPy on a 48-proxy
layout), run in the executor. Spiky readings are down-weighted rather
than dropped. A fix that lands outside every room is snapped to the
nearest room, unless it stays more than `outside_margin_m` beyond every room for
`outside_secs`, when the thing reads **Outside** instead (`kind: outside`, and
`outside_m` in its fix). Only the ground floor (level 0, or a plan's only floor
when none has a level) has a way out: on any other floor the fix is always snapped into a room.
With the add-on [PitterPatter: Pets](https://github.com/davidcoulson/pitterpatter-pets) a dog in the garden can read **Outside** even when its fix lands
in a room. And once no proxy hears a dog at all, one whose GPS tracker (its collar, set under the dog's owner in Household; needs the add-on PitterPatter: People) says home reads **Outside** rather than home. With PitterPatter: Pets a cat never reads **Outside** for where its fix lands; without it a cat is placed like any other thing. A fix in a no-go area is snapped out of it, to the room the
thing is already in while that room's wall is within 1.5 m of the nearest one
(a fix inside a void is no evidence for either side of it).

**Fixes on the walls.** A fix that lands outside every room is snapped to the
nearest room (unless it reads Outside, above), which puts it on that room's wall. A history full of dots along
the walls means fixes are landing outside the rooms: proxies reading long
(not calibrated yet), proxy positions that are off, or a floor plan that is
not lined up with the one above or below. Check the proxies sit where the plan
says, run [calibration](https://github.com/davidcoulson/pitterpatter-calibration), and add location pins where a thing
sits often.

**Fingerprints.** Every proxy that advertises is heard by every other
proxy, so Bermuda continuously measures a labelled vector of ranges at a
known position: one reference fingerprint per proxy, for free. With
`position_estimator: fused` (the recommended setting once the reference
database has a minute of samples) a thing's vector of ranges is matched
against those references and the fix is blended,
`(1 - fingerprint_weight) × fit + fingerprint_weight × fingerprint`. A
wall that makes a proxy read the thing long makes it read the references
behind that wall long too, and the comparison cancels it. The gain
between probe beacons and things is learned from the things themselves
(`fingerprint_auto_gain`): a shared gain, plus a faster multiplier per
thing, because a watch reads weak and a Tile reads hot. It is published
per fix as `fp.gain`. A match whose scale still disagrees with the thing
counts for less (`fp.trust`, zero at a factor of three). A floor with only
one or two proxies can compete on its fingerprint. Any thing can opt out
from its dialog on the Household page (under More options): **Positioning** is the estimator for
that thing alone, so a tag the fingerprint makes worse can be geometric
only. The references are sampled from the proxies' own beacons, and a proxy
set up to forward those only during a calibration run (it follows
`binary_sensor.pitterpatter_calibrating`, or `binary_sensor.sextant_calibrating` on an install
that [came from Sextant](from-sextant.md#what-has-a-new-name)) sends none otherwise: a home with such
proxies on the fused or fingerprint estimator wants the add-on
[PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration) installed, with auto-calibration on.
Proxies that forward them all the time need no add-on for this.

**Smoothing.** A constant-velocity Kalman filter on the position, in
metres so it behaves the same on any plan resolution; it resets on a floor
change or an absence.

**Floors.** Every floor with three or more proxies hearing the thing is
solved and scored by how well its fit explains all of its proxies. A
through-ceiling reading fits one proxy and contradicts the rest. Scores
are scaled by proximity (the mean of the `floor_proximity_k` nearest
distances on this floor, or the nearest alone when it reads under
`floor_proximity_near_m`, against the best competing floor; `gated`, or the
weighted `geometric` mean of fit and proximity, see
[`floor_proximity_blend`](tuning.md)) and by the floor's `bias`, then
smoothed; a challenger must lead for `floor_switch_secs`, by a margin that
grows with the incumbent's tenure, or by any amount without a break for four times as long. All the smoothing here (floors, rooms,
spots) and the hold timers are per second of wall clock, tuned at the 15 s
cycle, so a faster refresh gives more fixes rather than jumpier ones.

A pet whose motion collar has said still for `floor_collar_still_secs` (two
minutes) keeps its floor against a lead under the margin, however long that
lead lasts: a cat seldom changes floor without its collar moving. Pepper on an
upstairs cat bed was put on the floor below twice in an hour by a lead of 0.03,
the collar still throughout. A lead over the margin still wins after the
dwell, and one shake lets the election run as before until the collar has
been still that long again. The cost: a pet put on the wrong floor while it
moved is held there against a small lead too, until the collar moves again.

A proxy mounted between storeys - a basement ceiling light a foot and a half
under the floor above - hears the room overhead about as well as its own. Turn
off *Use for floor choice* in its panel on the Edit page and it still helps
place things on its own floor, but it no longer counts toward which floor wins:
it is left out of the proximity term, of the nearest-proxy test that decides
which floors are solved at all, and of the fit score's corroboration. The voting
proxies it pushes out of the eight nearest are still counted in that fit score
(not in the position), so a room full of such lights does not cost its floor
the count. A
floor whose proxies are all position-only is scored on them anyway.

A wall tablet or phone panel used as a proxy often reads things across the
room as under a metre away. Set *Counts only within* in its panel on the Edit
page (for example 0.4 m) and it only counts when Bermuda reads a thing closer
than that - someone standing at it. Farther readings are dropped before the
solve, the floor election and the near-proxy anchor, as if the panel had not
heard the thing. The cut-off is on Bermuda's own distance, before the proxy's
correction and any per-thing trim.

**Bias fields.** A floor's `bias` is one prior for the whole plan, and a
house is not uniform. Over a slab the floor below is attenuated and the
election has an easy time. Beside a void — a catwalk over a foyer, a gallery
over a great room — both floors hear the thing line-of-sight, fit it equally
well, and nothing in the evidence separates them. So a floor can carry a
*bias field*: a coarse grid of multipliers over its plan, sampled where
**that floor's own solve** put the thing, and multiplied onto the scalar.
Paint the catwalk up ("a fix that lands here is to be believed") and the
void itself down ("there is no floor here to stand on"). Because a field is
only ever read at its own floor's fix, it needs nothing to line one floor's
plan up against another's. It is sampled bilinearly, so a fix jittering
across a cell edge moves the bias smoothly instead of flickering it.

**Registration.** Anchors placed on the [Edit page](edit.md#lining-the-floors-up)
- the same named point on two or more floors - give each floor a rigid
motion into one *house frame* in metres, and an `elevation` gives it a
height. The fit holds each floor's measured scale and reports the scale the
anchors imply rather than absorbing the difference, so a drawing error shows up
as a number instead of hiding inside the alignment. Registered floors
publish each candidate fix in house coordinates as well.

A flat field is all ones and changes nothing, to the last digit — lay it
first, confirm nothing moved, then shape it. Set it with
[`pitterpatter.set_floor_bias_field`](automation.md#services). Every cycle
publishes each contending floor's own fix and score as `floor_cands`, and
`tools/floor_field_replay.py` re-scores a log of those under a proposed
field, so a stroke can be graded against what really happened before it
ships.
`election_log_hours` on the Tuning page keeps those cycles on disk, and
`tools/replay_floors.py` replays the whole election - margin, dwell,
proximity weight - over them (see [Tuning](tuning.md)). Logs from before the
cycle speed-up also carry `cross` per floor, the fix that floor would have
had with the other floors' proxies helping; it placed nothing and is no
longer worked out. `tools/replay_cross_floor.py` still reads those logs.
A truth pin's comparison on the Household page still shows that fit.
`tools/receiver_report.py` reads the election log and lists, per proxy,
how often it was in the elected floor's fix and how far its ranges sat
from that fix (a steady bias means a misplaced or miscalibrated
proxy), with the placed proxies that never took part. The add-on [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab)
shows the same report under **Proxies against real fixes**. Finished hours of the log are gzipped; the tools
read both.

**Rooms.** Membership, not a point test: samples on the filter's error
ellipse are attributed to rooms and the shares smoothed. The current room
holds until a challenger leads by `zone_switch_margin` for
`zone_switch_secs` - or, when the challenger is not next door (its
outline more than 2.5 m from the current room's, the same rule the
far-move KPI counts by), by `far_move_margin` for `far_move_secs`:
walking there passes through the rooms between, which a real move shows
and a fix that jumped does not. A thing slower than `stationary_speed` for
`stationary_secs` is on a table and its room locks - but only a room it
has earned, held for that long already and still the best-supported, so a
first guess after a restart is never frozen. It unlocks after
`zone_unlock_secs` more than `zone_unlock_margin` outside, when it clearly
moves, or when the locked room has kept under a tenth of the evidence for
twice `zone_unlock_secs`: the lock holds through jitter on a boundary, not
through the thing being somewhere else.

**A clear move.** A fix with nine tenths of its uncertainty in another room
and `zone_clear_inset_m` in from that room's walls, for `zone_clear_secs`,
changes the room at once: no smoothing, dwell or lock to wait out. A thing
resting by a wall splits its evidence and stays under the rules above.

**Moving, and out of its room.** Clear moves want one room to have most of
the fix, and a fix between two rooms never gives it. A tag that reports its
own motion helps: while it says moving and its fix is more than
`zone_unlock_margin` outside the room, for `zone_clear_secs`
(`zone_switch_secs` with that at 0), it is shown in the room the fix is in,
though no room leads yet; one not next door has to hold the fix for
`far_move_secs`. It also gives up its spot as
soon as it is `subzone_lock_release_m` off it. A tag at rest, or one that says
nothing about motion, keeps to the rules above.

**Put down.** A carried thing - a bag, a wallet, a laptop, AirPods in their
case - with no person's phone or watch placed on its floor is sitting where
someone left it. It changes room only after another room has led for
`unattended_move_secs` (two minutes) without a break, so a quiet night does
not walk it into the next room.

**Agreed.** A phone or watch also moves at once when its fix is in another
room and the nearest proxy it hears is in that room too, for
`zone_agree_secs` (4 s; the setting comes with the add-on PitterPatter: People, and
without it this rule is off). The fix wanders 2-3 m and the nearest proxy flips
between neighbours, but they fail differently, so the two together need no
lock or dwell. Replayed over 14 hours against Bermuda's area for two phones
and two watches (62 moves), the median lag behind Bermuda fell from 34 s to
17 s, for 28 short bounces where there were 18; following the nearest proxy
alone gave 13 s and 664 bounces. Pets are left out: their bounces more than
doubled. The time a thing spent outside a room that then unlocked also now
counts toward the next room's dwell, whenever that room gets its lead.

**Parked.** A thing that cannot move by itself (the same classes), once its
room has locked, is parked where its point was. Its fit can creep a metre or
more over a room line with no speed at all, so it leaves that room only when
its point has stayed `park_move_m` (3 m) from where it parked for
`park_move_secs` (a minute). On the night of 2026-12-01 a laptop at the
kitchen's edge flipped to the foyer for hours this way; no creep that night
held 3 m for 40 s. A proxy it sits on still moves it at once, and a room
left with almost no evidence for five minutes lets it go, so a wrong first
lock or a short move does not stay wrong for good. A tag with motion slots
says more: once it reports movement it is no longer parked, and the usual room
rules follow it (a knock on the table moves nothing, since another room still
has to win). While it reports still, a point up to `motion_hold_release_m`
(4 m) off does not let it go; further than that, the distance rule applies as
usual. Replayed over that night,
the laptop, backpack, purse and office AirPods kept their rooms while
Sam's AirPods still followed them upstairs. A parked thing keeps its
floor too: a lead under the floor margin has to last 15 minutes, not 5. The
same laptop on the kitchen peninsula, about as close to the bedroom above as
to the kitchen, lost its floor three times in an hour to leads of 0.02 that
lasted 5 to 7 minutes. A lead over the margin (it was carried) still wins
after the usual dwell.

**Just settled.** While a pet's motion collar says still, another room has to
lead for `motion_hold_secs` (three minutes) without a break. A pet that lay
down in the next room before the election followed it there can wait much
longer than that, because single reads of the old room keep breaking the lead.
So in the first five minutes after the collar goes still, a room its position
has been in for 80 % of the last `motion_settled_move_secs` (two minutes) takes
it. Only then: later in a long rest the same share is mostly its position
drifting, and following that moved sleeping pets about.

**Across a restart.** A cycle's state - each thing's filter, its room and
spot elections with their smoothed probabilities and timers, the proxy it
is anchored to, when and where a pet's collar last said it was moving, and
when it arrived where it is - is written to `.storage/pitterpatter_runtime` every two
minutes and again on a clean stop. A restart reads it back and carries on,
as a starting point the next readings can disagree with, so a thing keeps
its room and its spot instead of re-earning them, a sleeping pet is still held
where it lies, and a person does not follow whichever of their things settles
first. Past `restore_state_secs`
(five minutes) the elections are stale and only each thing's last sighting
is kept, which is what the Live page shows as *away since*.

**Spots.** The same election scaled down: the share of the ellipse inside
each spot of the elected room, entered at `subzone_enter_prob`, left at
`subzone_unlock_margin` outside, every change waiting
`subzone_switch_secs`. Two things speak beside that share, each lifting it
to at least their own strength: a [proxy on the spot](edit.md) that hears
the thing close and clearly nearest, and the share of a fingerprint fix
that came from [pins](live.md#location-pins) inside the spot. The pins
matter where the proxies cannot help - a cat lying on a couch makes the
couch's own outlets read about twice too far - and only speak for a thing
on or beside the spot, since pins are shared by a class. A locked room
keeps its spot while the fix stays within `subzone_lock_release_m` of it:
a still thing's fix wanders, often further than a bedside table is wide,
but a pet that crossed the room has really left. A spot can be limited
to certain [classes](things.md) — a bedside table to a phone, a watch and
keys, a cat bed to the cat — and is then not a candidate for anything else
at all, so the cat bed never competes for the phone. A spot with no classes
set takes any thing, which is how every spot drawn before this behaves.
Three of the classes stand for a family: **Person** also takes a man, a woman
or a child, **Pet** also takes the dog or the cat, and **Bag** also takes a
backpack, a purse or a piece of luggage. The picker shows the
members of a family you have picked outlined, so a spot's real reach is on
the screen. It does not work the other way round — a spot asking for Man is
not satisfied by something classed merely Person.

**Near-field anchor.** A thing one proxy reads inside `anchor_max_m`
with every other proxy at least `anchor_ratio` times farther, for
`anchor_secs`, is placed on that proxy: a watch on the bedside table next
to its proxy, not 1.7 m away where the far proxies' errors pull the fit.
Released once the reading opens past `anchor_release_m`, or another proxy
reads the thing closer, for `anchor_secs`.

**Calibration.** Probe-to-probe ranges against the placed positions (3D
when both proxies have heights) solve a per-proxy multiplier, normalised so
they never rescale everything at once. A multiplier is exactly a
per-scanner RSSI offset in Bermuda's model, which is how
`calibration_target: bermuda` writes it. The runs and the solve are the
add-on [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration)'s; PitterPatter itself matches the
proxies, hands it their ranges and stores the factors it hands back.

### Close range

A correction is learned from proxies hearing each other, metres apart. A
proxy that hears its siblings short gets a stretch above 1, and that is
right across the room but wrong for a thing lying beside it: a watch on a
bedside-table proxy read 1.1 m, the stretch of 1.73 made it 1.8 m, and the
fix was pushed off the table into the room. So a stretch fades out at close
range: none of it below `correction_fade_near_m` (1 m), all of it from
`correction_fade_far_m` (2.5 m), blended in between. Corrections below 1
are always applied in full. On the location pins this halved the error at
that table and moved the others by a few centimetres. Switch it off, or
move its edges, under Calibration on the Tuning page. It acts on factors
stored with the layout; with `calibration_target: bermuda` the correction
lives inside Bermuda's distances and is not faded.

## Routine: where a thing usually is

PitterPatter counts the time each thing spends in each room, by weekday or weekend and hour of the day, from the rooms it is confident about, and forgets with a half-life of three weeks. A thing on the line between two rooms then switches a little more easily into the room it is usually in at that hour and a little less easily out of it (`habit_margin_gain`, 0.1: at most that much on the lead a challenger needs). It never overrides clear evidence, needs about 20 minutes in an hour slot before it says anything, and is kept in `.storage/pitterpatter_habits`. Set `habit_margin_gain` to 0 to turn it off; delete that file to start over.

The pull is set per class: in a thing's dialog on the Household page, "Routine pull for every <class>" (0 to 0.3). Blank uses `habit_margin_gain`, except pets, which default to none because a tag on a dog or cat has no routine to lean on. Every thing still learns its own history either way.

The same history can weigh the floor election too (`habit_floor_weight`, 0 = off by default). Each floor's score is multiplied by the share of this hour the thing is usually on that floor, raised to the weight, and a floor it is never on at that hour still counts as 5%. At 0.25 a dog asleep upstairs at 03:00 nine nights in ten has its upstairs score multiplied by about 0.97 and the ground floor's by about 0.56, which holds it upstairs through the readings that dip, while a plain walk downstairs still wins. It is set per class in a thing's dialog ("Floor routine for every <class>", 0 to 1; blank uses `habit_floor_weight`), so it can be tried on the dogs first. It is skipped while the thing's charging sensor says it is charging, and for a watch whose advert says it is off a wrist: either sits where it was put, not where its owner usually is. The election log shows each floor's factor as `habit`. It only applies at an hour when one floor has at least `habit_floor_min_share` (0.7) of the thing's time: a cat that roams the house in the afternoon has no floor to be held to then. Replayed over 40 hours of the election log at weight 0.2, a gate of 0.6 to 0.75 kept a dog's nights upstairs right and halved the extra cat moves the prior missed without it; 0.8 lost the nights.

Spots are counted the same way, inside rooms the room election is sure of. They pull nothing yet; with the rooms and floors they show as the `usual_*` attributes on a thing's sensors (see [automation](automation.md)).

A holiday or a day off is not the routine. `pitterpatter.pause_habits` stops both pulls and the learning until a time (`until`) or for a number of `hours`, for some `things` or `classes` or, with neither, for everything; `pitterpatter.resume_habits` ends every pause. Pauses are stored with the floor plan, so they survive a restart. `sensor.pitterpatter_habit_pauses` counts the pauses running; its `pauses` attribute lists each one's end and the things or classes it covers, and `until` is when the last one ends. An automation can call it from a holiday calendar:

```yaml
triggers:
  - trigger: calendar
    event: start
    entity_id: calendar.holidays
actions:
  - action: pitterpatter.pause_habits
    data:
      until: "{{ trigger.calendar_event.end }}"
```

## The shadow floor

When a room is wrong for a long time, the floor is usually what is wrong, and the floors of a thing lying near a stairwell are often scored within a hair of each other. `shadow_model` on the Tuning page (`off` by default) runs a second floor election beside the published one, to find out whether another way of breaking such ties is right more often. It changes no floor, room or position, except for a thing you [set to the 3D model](#publishing-the-3d-model-for-a-thing).

With `3d`, a model of the house asks of every floor: from its best spot, how well are all the proxies' readings explained at once? It places every proxy at its height in one frame, expects a longer reading through a slab, and allows for what each proxy reads differently, learned every hour from the proxies hearing each other. A spot where most of the proxies that should hear it best are silent counts as a worse answer; a few silent ones change nothing. Only when the second-best floor scores at least 0.8 of the best does the model lean the scores; otherwise the shadow elects on the live scores. The margins, dwells and holds are the live election's. The shadow then places the thing at the model's spot on its floor and elects a room there as the live election does.

What it gives:

- It runs for the thing classes in `shadow_classes` (cats, dogs, phones, watches and robots). Each such thing gets two sensors: `sensor.<device>_pitterpatter_raw_3d_floor`, the floor the model alone puts first in that update, and `sensor.<device>_pitterpatter_tie_breaker_floor`, the 3D fit's floor: the one elected with its lean (the published one, for a thing on the 3D model). The raw one jumps about, so it is made disabled and costs nothing until you [enable it](automation.md#sensors-card-services-and-api) for a thing you want to watch. Measured in one house, an enabled one is written about 365 times a day for a phone and up to 2,800 for a robot. The election log has the raw floor of every such thing, enabled or not. Both are gone again with `shadow_model` off or the class taken off the list, and after a restart they are `unknown` until PitterPatter has worked them out.
- A `shadow` field in the [election log](tuning.md#tuning-reference), which has the shadow's room too.
- The event `pitterpatter_shadow_disagrees`, once each time the two floors have differed for five minutes. A thing that is outside is not asked about, nor one whose [barometer](#the-barometer-floor) has settled on one of the two: that is an answer by itself, counted apart as `barometer_published_right` or `barometer_shadow_right`.
- The action `pitterpatter.shadow_answer`, which keeps what you say, and `sensor.pitterpatter_shadow_answers`, which counts it and is there while the shadow is on. [Automation](automation.md#asking-which-floor-is-right) has a notification to copy.
- The [feedback card](recipes.md#which-model-is-right), which shows what each model says at any time, and takes your word for which is right. Its answers do not wait for a disagreement, cover rooms too, and are counted apart. An automation can [ask the same on a timer](automation.md#asking-whether-a-phone-is-in-the-right-room), with a count of its own.

An answer goes with the question it names, or else with the last one about the thing; a second answer to the same question replaces the first, unless it names none and the two floors now say something else, which it then answers. Saving a truth pin is an answer too, when the shadow has placed the thing within the last minute and an update interval; a pin on the floor both chose counts apart, as `both_right`. Deleting the pin takes its answer back.

What to know before reading the counts: they come from the times the two disagree, so they say which is better at a tie, not how often either is right. The curve of reading against distance and the strength of the lean were measured in one house. The floors have to be [lined up](edit.md#lining-the-floors-up) with each other for the model to compare them; a floor that is not gets no say, and a tie with it is left as it is. In a house where nothing uses the proxies' own readings of each other, the model runs without the per-proxy allowance. It costs about a millisecond per thing per update, away from Home Assistant's event loop. If the model fails for a thing, that is logged once and its shadow stops until PitterPatter restarts.

### Publishing the 3D model for a thing

Once the counts say the 3D fit is right more often for, say, one cat, it can be published for that cat: Household → the thing → *Fit model* → *3D fit*. The choice is there while `shadow_model` is on. Everything else stays on *Standard*.

For such a thing the floor election runs on the leaned scores, and the position comes from the 3D model's best spot on that floor, blended with the fingerprint match. In a fused fix the match counts here by how sure it is: from a confidence of 0.75 (`fingerprint_3d_conf`) it has one and a half times its usual weight (at most all of it), at 0.60 and below nothing, because the 3D spot alone is nearer than a poor match but further off than a good one. With `fingerprint_3d_conf` at 0 it is blended as for any other thing. The rest is as for every thing: the filter, the room rules, shut doors, holds, radars, spots, Outside, and which device speaks for a person. The confidence and the residual shown are still those of the standard fit. Switching either way hands over at once: while the other model ran beside the published one, PitterPatter goes on from the floor, position and room that model already had, and the model published until then goes on beside it. Where it did not run (the thing's class is not in `shadow_classes`, or `shadow_model` was just turned on or off) there is nothing to take over: the thing keeps its floor, and its position and room are worked out afresh, so a room the other model had locked does not hold it.

A proxy with *Use in positioning* off has no say in what is published here either. One with only *Use for floor choice* off does: the model weighs what every proxy reads.

The two change places: now the *standard* model runs beside it, so the Live page, its map, the feedback card and the election log go on showing both, each under its own name and the published one marked *(published)*.

When the 3D model has nothing to say, the thing is fitted the standard way for that update, never left without a position, and the thing's panel says why: the model is off, does not run for the thing's class, is not built yet (for the first updates after a start), failed on this thing (until a restart), or had no spot on that floor (one that is not lined up with the others).

The popup of a person, a pet or a thing (the Rooms list, the Where card, the room chips) has a chip for it: *3D fit* while the 3D model chooses the floor of the device that speaks for them, *Standard fit* while it is set to 3D and was placed the standard way, with the reason. While the proxy the thing sits on or a radar gives its spot, or a dog's faint signal says it is outside, the chip stays and its text says so. The Where card puts a test tube on the photo whenever the chip reads *3D fit*. There is neither for anything on *Standard*.

## The barometer floor

A phone has a barometer, and one floor up the air presses about 35 Pa less. Give a thing its pressure sensor (Household → the thing → More options → *Pressure sensor*; the Home Assistant app on a phone has one to switch on) and the house one indoor pressure sensor that never moves (`pressure_reference`, on the Tuning page under Floors), and the thing gets `sensor.<device>_pitterpatter_barometer_floor`: the floor its air pressure says. It is there to check PitterPatter with; it changes no floor, room or position, and works with `shadow_model` off. hPa, inHg, psi and the like are converted.

The floor is the one whose height (its *elevation*, at 11.8 Pa a metre) the difference of the two sensors is within 10 Pa of, for 30 seconds. On the stairs, while the thing is outside, or with either reading over three minutes old, it is `unknown`, and after such a silence the 30 seconds start again.

No two sensors read quite the same, so each pair has an offset, and until that is learned the sensor is `unknown` too. PitterPatter learns it from the published floors of the last day: it takes an hour of readings, ten minutes or more of them on each of two floors at least 1.7 m apart, and four in five of them agreeing. From then on the offset follows the readings' own levels, not the published floors, so a floor PitterPatter has wrong does not move it; only a whole day of readings that agree on another offset replaces it. It is kept over restarts, and learned again for another sensor or a renamed thing.

The floors need their elevations. Two floors less than about 1.7 m apart cannot be told from each other everywhere; where they cannot, the sensor is `unknown`.

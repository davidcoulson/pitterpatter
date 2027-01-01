[PitterPatter](../README.md) › Sensors, card, services and API

# Sensors, card, services and API

Each tracked device gets six sensors under its own `<device>`
device, nested beneath its Bermuda device:

| Sensor | State |
|---|---|
| `sensor.<device>_pitterpatter_location` | **the one to read**: the spot if it is in one, otherwise the room |
| `sensor.<device>_pitterpatter_floor` | the elected floor |
| `sensor.<device>_pitterpatter_room` | the elected room, with hysteresis and the stationary lock |
| `sensor.<device>_pitterpatter_nearest_room` | the nearest room on that floor, instantaneous |
| `sensor.<device>_pitterpatter_nearest_proxy` | the name of the placed proxy that reads the device closest (the name Bermuda's Nearest Scanner shows); `unknown` when none hears it. Another proxy takes over only after it has been the closest for `nearest_proxy_secs` (120 s) without a break, by 20% whenever the held one is heard too; or once the held one has not been heard for that long, or is no longer placed |
| `sensor.<device>_pitterpatter_raw_3d_floor`, `sensor.<device>_pitterpatter_tie_breaker_floor` | only with `shadow_model` on, for the classes in `shadow_classes`: the floor the 3D model alone says, and the floor the [shadow election](positioning.md#the-shadow-floor) picks with it (for a thing set to the 3D model, the published floor); `unknown` when there is none. The raw one is made disabled: enable it for the things you want to watch (Settings > Devices & services > Entities, filter on disabled, open it, turn on Enabled). Home Assistant then reloads PitterPatter after about 30 seconds, and the sensor has its floor from the first update that works one out. Enabled, it is written about 365 times a day for a phone and up to 2,800 for a robot |
| `sensor.<device>_pitterpatter_barometer_floor` | only for a thing with a pressure sensor, with `pressure_reference` set: the floor its [air pressure](positioning.md#the-barometer-floor) says; `unknown` on the stairs, outside, with an old reading, or until the offset of its sensor is learned |
| `sensor.<device>_pitterpatter_spot` | the spot inside the room, `unknown` when in none; attribute `room` |

`_pitterpatter_location` is the whole answer in one entity, at the finest
resolution available: *Alex Bedside Table* when the watch is on the table,
*Master Bedroom* when it is somewhere else in the room. Its attributes say
which of the two you got and fill in the rest, so nothing needs a second
lookup:

| Attribute | Value |
|---|---|
| `kind` | `spot` or `room` — the state alone cannot be told apart, *Couch* and *Office* both being names |
| `room` | always the room, whether the state is the spot or the room |
| `spot` | the spot, or `None` |
| `floor` | the elected floor |
| `area_id`, `floor_id` | the linked Home Assistant area and floor, or `None` where unlinked |
| `presence` | `here` (heard within `stale_after_secs`, 2 min), `quiet` (until `away_after_secs`, 15 min), `away` — on every one of the sensors but nearest proxy, which has no attributes |
| `activity` | on the **room**, **location** and pet sensors of a thing whose collar has motion slots (a Holy-IoT tag set to send another minor while Shake or Fall fires): `still` or `moving` from its latest frames, so a cat at the window reads `still`. A Holy-IoT collar whose slots send major 10770 says which slot fired: minor 1 is `still`, 2 `shake` (Shake) and 3 `fall` (Fall, the fast one); the sensors show it from the last 2 minutes: `fall` once 10% of the collar's cycles heard Fall, `shake` once 25% heard Shake, else `still` (the room election still uses each cycle's own frame); a collar that numbers its slots differently uses another major and gets `still` / `moving`. What it has learned about the collar is kept through restarts; after a code reload a 10770 collar says nothing until its scan response is heard again. Absent for any other tag. Recorded, so it can trigger an automation |
| `shut_in` | on the **location** sensor only, and only while it holds: `true` while PitterPatter holds the thing in its room and on that floor because the door shut with it inside, and that door still reads closed. The hold ends as [occupancy](occupancy.md) describes under `door_leave_secs`. Never while it is outside. Kept while it is quiet; dropped when its position is cleared. The cards show "Shut in" |
| `fit_model`, `fit_why`, `fit_spot` | on the **location** sensor only (and on the person's or pet's, from the thing that speaks for them), and only for a thing whose *Fit model* is [set to 3D](positioning.md#publishing-the-3d-model-for-a-thing): `3d` while the 3D model chose its floor, `standard` while the standard one had to, with why in `fit_why` (`off`, `class`, `building`, `error` or `no_spot`). `fit_spot` is there while something other than the model gives the spot: `proxy` (the one it sits on), `radar`, or `faint` (a dog whose faint signal says it is outside). Its popup shows "3D fit" or "Standard fit", and the Where card a test tube on the photo for `3d` |
| `last_heard` | on the **location** sensor only: when the thing was last heard, ISO 8601 UTC, to within five minutes. While it is the only thing changing it is written every five minutes rather than every cycle, and exactly whenever the state or another attribute changes. Not recorded. The other sensors write only when what they say changes |
| `outside_m`, `rms_m`, `conf`, `n_prox`, `nearest_m` | on the **location** and person sensors: how far beyond the rooms the fix was, the fit's residual and confidence, how many proxies heard it and how near the nearest was. `settled_conf` is `conf` lifted by how long it has stayed in the room, spot moves included (at most half the way to 1, 63 % of that after ten minutes; none while it is only quiet, and none outside), what the Occupancy popup shows as Confidence. They wobble every cycle, so like `last_heard` they are written at once with any other change and otherwise every five minutes. Not recorded |

When the state is a spot, `room` is the room that spot belongs to rather
than the separately elected room. The two disagree for a cycle or so while
a thing crosses a boundary, and a spot paired with a room it is not in is
worse than one that lags.

`_pitterpatter_nearest_room` drops to `unknown` as soon as no proxy reports a
distance (about 30 s, Bermuda's timeout): the clean "who is home" signal.
`_pitterpatter_room` and `_pitterpatter_floor` hold their value through a grace
period (`position_timeout`, five minutes by default) so a brief gap does
not blink someone out of a room; after it the thing leaves the map and
all three read `unknown`. `sensor.pitterpatter_position_accuracy` is the global
self-test result. With the add-on
[PitterPatter: Radar](https://github.com/davidcoulson/pitterpatter-radar#sensor),
`sensor.pitterpatter_untracked_people` counts the people the mmWave sensors see that
no tracked thing accounts for.

## People

Give things an owner on the Household page and each person gets three sensors
of the same shape — `sensor.<person>_pitterpatter_person_location`, `_room` and
`_floor` — placed by whichever of their things speaks for them (`via`), and a
`device_tracker.<person>_pitterpatter`.

The add-on [PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md)
adds GPS, asking the phone for its location and
[events of people](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#events).
Without it Bluetooth (and Wi-Fi, with the add-on PitterPatter: Wi-Fi) says who is
home, and someone lost to these is `away` (`source: none`).

While PitterPatter hears any of the person's things they are placed by BLE
(`source: ble`). Not heard for a couple of minutes, the last place they were
put stands (`source: held`): they have not left the house. With PitterPatter: People,
[GPS or another Wi-Fi network can end that hold sooner](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#leaving-sooner).
With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md#keeping-people-home),
a phone or watch still on the house's Wi-Fi then keeps them home
(`source: wifi`). Otherwise, with PitterPatter: People, a
[GPS source](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#gps) gives the zone
(`source: gps`), or the state is `away` with nothing usable (`source: none`).

Every cycle, each person's result and inputs are written to
`config/pitterpatter_person_log` (hourly files, `person_log_hours`, 48 h) to find
out why a location or an arrival was wrong.

| Attribute (location sensor) | Value |
|---|---|
| `source` | `ble`, `held`, `wifi`, `gps` or `none` |
| `access_point` | with `source: wifi`, the access point the phone or watch is joined to |
| `presence` | as for things: the most present of the person's things |
| `via`, `considered` | the thing that placed them, and every thing that was in the running: `thing`, `where`, `here_since` (when it arrived there, UTC), `on_charger`, and for a watch `worn` (true when on a wrist and unlocked, false when locked, missing when unknown, as it always is without the add-on [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter-people-apple)) |
| `with` | only while a phone beside their worn watch places them: that watch. `via` is the phone |
| `watches` | with the add-on [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people_apple/README.md#where-you-see-it): which watches are worn (it also adds `phones`, `screens` and the times). For automations each device has a binary sensor of its own, `binary_sensor.<thing>_pitterpatter_in_use` or `_unlocked` |
| `zone`, `latitude`, `longitude`, `gps_accuracy`, `tracker` | the GPS side, carried whichever source is speaking |
| `distance_m` | from Home Assistant's home location, when there are coordinates |
| `gps_ignored` | `[{entity, reason}, …]` |

`device_tracker.<person>_pitterpatter` says the same in Home Assistant's own
currency: `home` while presence is `here` or `quiet` (source type
`bluetooth_le`), `home` while a phone or watch is on the house's Wi-Fi
(source type `router`, with PitterPatter: Wi-Fi), the GPS fix after that (with
PitterPatter: People; source type `gps`, so the
state is the zone), `not_home` with nothing usable. Add it to the person
entity, the map card, or a zone automation.

The tracker also says *when*: `arrived_at` while it reads home, `departed_at`
while away, ISO 8601 UTC, exactly one of the two set so the state and the
time agree (BLE lost them but GPS still has them in the home zone is still
home, and no departure). A departure is stamped at the last time any of the
person's things was heard, not when `away_after_secs` ran out - "left at
08:12" means 08:12 - and the quiet period is the grace, so someone heard
again within it never left. A departure GPS calls early (`gps_leave_m`, with PitterPatter: People) is
stamped the same way, at the last sighting. Both survive a restart, and they change only on an arrival or
a departure, so the recorder gets one row per event: trigger on the
attribute leaving `None` and the time is in the event
([recipe](recipes.md#when-someone-left)).

`sensor.pitterpatter_household_floor` is the one floor everyone at home is on:
the floor's name, `mixed` when people are on more than one, `unknown` while
anyone at home is on no floor (lost, outside, or held home by Wi-Fi alone)
and `away` with nobody home. `floors` lists who is on each and `unplaced`
who is on none. Pets do not count. "Everyone has been upstairs for 20
minutes" is a state trigger on it, `to: Second Floor`, `for: "00:20:00"`.

### Events

The same arrivals and departures are on the event bus, for a trigger that
needs no state to compare. Those of people come with the add-on
[PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#events). PitterPatter's own:

| Event | Fired when | Data |
|---|---|---|
| `pitterpatter_room_occupancy_changed` | a room's occupancy `state` changes between `clear`, `occupied` and `extended` (not in the first five minutes after a restart, nor for a room's first reading) | `entity_id`, `room`, `floor`, `area_id`, `state`, `previous`, `people`, `pets`, `sources`, `mode`, `dark`, `asleep` |
| `pitterpatter_layout_changed` | a save changes how a floor is drawn (the editor, `update_layout`, `import_layout`, a snapshot restore); calibration writing corrections does not count | `floors` (names of the floors added, removed or changed), `version` (the layout version to fetch with `pitterpatter/layout/get`), `source` (`pitterpatter`, or the `source` an import named) |
| `pitterpatter_shadow_disagrees` | with `shadow_model` on, the published floor of a thing and the [shadow's](positioning.md#the-shadow-floor) have differed for five minutes; once until they agree again, and not when the thing's [barometer](positioning.md#the-barometer-floor) has already settled it | `thing` (the slug before `_pitterpatter_room`), `published_floor`, `published_room`, `shadow_floor`, `shadow_room` (a room can be null), `question` (which question this is, for the answer: the time in Unix seconds), `last_asked` (the `question` before it about the same thing, or null), and `model`: `3d` when the published floor is the 3D fit's and the shadow's the standard model's, for a thing [set to it](positioning.md#publishing-the-3d-model-for-a-thing) |

## Rooms

[How occupancy works](occupancy.md) explains how a room turns on and
off, with examples; this section lists the sensors and their attributes.

Each room also gets `binary_sensor.<room>_pitterpatter_people_occupancy`, the same
answer without the pets: a cat's or dog's tag alone leaves it `off`, so
lights can switch off on it while the pets stay put. Radars, other sensors
and the force switch cannot tell a pet from a person, so they turn it `on`.
The exception is a radar track that a pet's tag is on: that one is the pet.

After a Home Assistant restart a room that was `on` stays `on` for up to ten
minutes while PitterPatter places things again, unless the first readings say it
is occupied; both room sensors carry over this way.

Floors and the house have people-only twins too: `binary_sensor.<floor>_pitterpatter_floor_people_occupancy` and
`binary_sensor.pitterpatter_house_people_occupancy`, rolled up from the rooms' people-only sensors.

Each room on the plan gets `binary_sensor.<room>_pitterpatter_occupancy`
(device class occupancy): `on` while PitterPatter places a person or a pet in
it. What counts is the thing speaking for each person ([People](#people))
and each pet's tag; a watch left on the bedside table while its owner's
phone is in the kitchen is a watch, not a person, and a wallet on the
counter or luggage in a bedroom is listed but does not make the room
occupied. A thing nobody owns (a guest's phone) counts by its class. A
robot vacuum is not counted at all. With the add-on PitterPatter: Radar a placed [mmWave
sensor](https://github.com/davidcoulson/pitterpatter-radar) counts too: the room is `on` while the
radar has a track in it, device or no device, and stays `on` for the hold
after the radar loses everyone (`mmwave_hold_s`, 10 s, or the room's own
**Stays occupied for** on the Edit page). It answers the question a room automation asks - is
anyone in the Kitchen, and who - without a template over every thing's
sensor:

| Attribute | Value |
|---|---|
| `people` | the people placed in the room, by the thing that speaks for each |
| `pets` | the cats and dogs in it |
| `things` | every thing in it, by name, the ones heard lately first |
| `count` | how many people-bearing things and pets |
| `spots` | the spots they are in (the Couch, a bedside table) |
| `presence` | `here` while any of them was heard within `stale_after_secs`, `quiet` while all have gone quiet (the sensor stays `on` until they are `away`), `None` when empty |
| `radar` | how many targets the mmWave sensors see in the room (pets and robots included), held ones included; 1 when only the room's presence sensor says so, one more when it is on beside only pets' tracks |
| `unknown` | how many of the room's mmWave targets no tracked thing has claimed, held ones included: a guest, or someone without their phone. A pet's tag and a robot claim theirs; a pet without a tag counts. 0 when only the room's presence sensor says someone is there. It can read 1 while a phone's position lags its owner, so give an automation a `for:` |
| `held` | `true` while the room is `on` only because its hold has not run out since the radar lost everyone |
| `room`, `floor`, `area_id`, `floor_id` | the room, its floor, and the linked Home Assistant area and floor |

The sensor sits on a `<Room>` device that is put in the room's
linked area when it is first created, and left wherever you move it
afterwards. Two floors with a room of the same name get the floor in the
entity id (`binary_sensor.second_floor_office_pitterpatter_occupancy`).

It is also the shape an occupancy aggregator wants as an input: [Area
Occupancy Detection](https://github.com/Hankanman/Area-Occupancy-Detection)
takes it as a custom binary sensor for the area and gets identity with it,
alongside the room's motion and media sensors.

Each spot gets two sensors of its own, on its room's device:
`binary_sensor.<spot>_pitterpatter_spot_occupancy`, `on` while anyone, pets
included, is at it, and `binary_sensor.<spot>_pitterpatter_spot_people_occupancy`,
`on` only for people (the lights over the Peninsula, not the cat on the
counter). A person is at the spot their person sensor names; a pet or a
guest's phone at the spot its own fix is in. Attributes: `spot`, `room`,
`floor`, `people`, `pets`, `things`, `count`, `presence`, `state` and `since`,
as for a room. They are held for `room_hold_secs` as rooms are, but radars,
inputs and doors play no part (they say who is in a room, not at which
spot), and they are not restored over a restart. A fix near a spot's edge
can flick in and out, so give a light automation a `for:` of half a minute:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.peninsula_pitterpatter_spot_people_occupancy
    to: "on"
    for: "00:00:30"
conditions:
  - condition: template
    # the person's full name, as Home Assistant shows it
    value_template: "{{ 'Sam' in trigger.to_state.attributes.people }}"
actions:
  - action: light.turn_on
    target: { entity_id: light.peninsula_hanging_lights }
```

The people sensors count a person once, where the thing speaking for them
is. While your watch places you, the phone you left on the Peninsula counts
for no one. To keep the Peninsula lights on for the phone itself, each
room and each spot also has a phone, a watch and a headphones sensor:
`binary_sensor.<room>_pitterpatter_phone_occupancy` (and `_watch_occupancy`,
`_headphones_occupancy`), and
`binary_sensor.<spot>_pitterpatter_spot_phone_occupancy` (and
`_spot_watch_occupancy`, `_spot_headphones_occupancy`). Each is `on` while a
thing of that class is there, whoever owns it and whichever thing speaks
for them. They are made disabled, so enable the ones you use (Settings >
Entities). Attributes: `room` (and `spot`), `floor`, `class`, `things`,
`count`, `presence`, `state` and `since`. Like the spot sensors, they are
held for `room_hold_secs` and are not restored over a restart.

`sensor.pitterpatter_people_home` counts the people PitterPatter hears in the house
(presence `here` or `quiet`), with `home` and `away` listing them by name
and `pets_home` the pets, kept apart (a cat may be a person to Home
Assistant, but not to this count).

`sensor.pitterpatter_cat_activity` (the cat that moved most) and
`sensor.pitterpatter_holiday` are made by the add-on
[PitterPatter: Pets Toybox](https://github.com/davidcoulson/pitterpatter-pets-toybox), not by PitterPatter itself: its README describes
them.

`sensor.pitterpatter_habit_pauses` counts the habit pauses running
(`pitterpatter.pause_habits`, for a holiday: see [positioning](positioning.md)),
with `pauses` listing each one's end and what it covers and `until` the
last end; 0 means the routines are in use.

`sensor.pitterpatter_shadow_answers`, there while `shadow_model` is on, counts how often the
[shadow floor](positioning.md#the-shadow-floor) has asked, with the answers
as attributes: `published_right`, `shadow_right`, `neither`, and
`both_right` for truth pins on the floor both had chosen. What a thing's
[barometer](positioning.md#the-barometer-floor) answered is apart from what
people said: `barometer_published_right` and `barometer_shadow_right`. For a thing
[set to the 3D model](positioning.md#publishing-the-3d-model-for-a-thing) the
published floor is the 3D fit's, so the same answers are counted by model
too: `standard_right`, `tie_breaker_right`, `barometer_standard_right` and
`barometer_tie_breaker_right`. The newest 2,000
answers are counted. What people tapped on the
[feedback card](recipes.md#which-model-is-right) is apart from all of these, in
the attribute `card`: `answers`, and for `published`, `shadow` (the other of the two),
`standard`, `tie_breaker` (the 3D fit), `raw` (the 3D model alone) and `barometer` how often each was right and wrong,
as `floor_right`, `floor_wrong`, `room_right` and `room_wrong` (the barometer
has floors only). The attribute `witness` has the same for the visits named by
a [room's witness](voice.md#per-room-timing-other-sensors-a-door), and
`asked_where` for the answers to
[questions an automation put](#asking-whether-a-phone-is-in-the-right-room).

Where a thing usually is at this hour (its routine, the same counts the
habit pulls use) is on its floor, room and spot sensors: `usual_floor` on
`_pitterpatter_floor`; `usual_floor` and `usual_room` on `_pitterpatter_room`;
`usual_floor`, `usual_room` and `usual_spot` on `_pitterpatter_spot`; each with
`usual_share`, the fraction of this hour's time it spends there (a spot's
is of all the hour, so it is at most the room's). They are left out while
the hour has under about 20 minutes of history, while a habit pause
covers the thing and while it is away, so "the dog is usually upstairs
now" can be checked against where it is.

[Recipes](recipes.md) has automations and cards built on all of this.

## Map card

First add `/pitterpatter/pitterpatter-map-card.js` as a dashboard resource
(JavaScript module), once, as for the
[where card](recipes.md#where-everyone-is).

```yaml
type: custom:pitterpatter-map-card
floor: Ground Floor
entities:            # thing keys as in /api/pitterpatter/cords; omit for every tracked thing
  - alex_phone
title: Downstairs    # optional
height: 360          # px
circles: false       # the solver's distance circles
trails: true
labels: true
subzones: true       # draw spots
follow: false        # switch floors with the first entity
```

The card draws with the panel's renderer and the same subscription, so it
shows exactly what Live shows. `image` (a URL) or `map_file` (the name of a
file in `config/pitterpatter_maps/`) overrides the floor's plan.

## API

- `GET /api/pitterpatter/cords`: one row per thing (`ent` is the thing key)
  with its position (`cords`), confidence, the radii the solver used and
  their fit residual, `floor` and the floor probabilities (`floors`), the
  room (`zone`), the raw room, the lock state and speed, the spot and the
  spot shares (`sub_zones`), the anchor proxy, the estimator and the
  fingerprint telemetry (`fp`).
- `pitterpatter/subscribe` over the websocket pushes the same payload plus proxy
  health once per positioning cycle:

  ```js
  hass.connection.subscribeMessage(
    (event) => console.log(event.positions, event.offline_receivers),
    { type: "pitterpatter/subscribe" },
  );
  ```

  `cords` and `radii` arrive rounded to two decimals. Add `detail: false`
  to the subscribe message for slim rows (`ent`, `cords`, `zone`,
  `sub_zone`, `floor`, `conf`, `updated`, `outside`, `presence`, `kind`,
  `class`, `heading`), enough to draw a map without the solver circles:
  a few kilobytes a cycle instead of tens.
  Each contending floor's fix and score (`floor_cands`) is left out unless you
  add `floor_cands: true`; it about doubles the size.
- Websocket commands, all request/response: `layout/get`, `layout/save`,
  `receivers`, `scanner_linking`, `beacon_links`, `adjust_zones`,
  `history/index`,
  `history/get`, `history/clear`, `tuning/set`,
  `thing/tune`, `selftest`, `replay` (`tuning`, optional `hours`: what other room
  settings would have done), `truth/mark`, `truth/list`,
  `truth/delete`, `truth/evaluate`, `truth/health`, `truth/apply`, `proxy/info`,
  `snapshots/list`, `snapshots/restore`, `thing/forget`,
  `person/trackers/set` (needs the add-on PitterPatter: People; an error without it), and under `bermuda/`: `candidates`,
  `tracked`, `track`, `scanners`, `scanner_ranging`, `options`,
  `options/set`, `findmy`, `findmy/add`, `findmy/remove`, `tiles`,
  `tile_identities`, `tile/bind`, `tile/adopt`. All are prefixed
  `pitterpatter/`. The add-ons
  [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration) and
  [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab) answer more
  commands, listed in their READMEs.
- `GET /api/pitterpatter/selftest` runs the leave-one-out self-test on demand.

## Services

The add-on [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration)
adds the calibration services, `pitterpatter.start_calibration` and the rest.

| Service | Fields | Does |
|---|---|---|
| `pitterpatter.set_receiver_heights` | `heights` (slug → m), `default` | proxy mount heights |
| `pitterpatter.update_layout` | `floor`, `kind` (`floor` or a list: `receivers`, `zones`, `subzones`, `pins`, `remarks`, `radars`, `access_points`), `item`, `changes` (key → value, null removes) | change a floor or one item on it without the editor, for scripts and MCP clients; same checks and room clipping as an editor save. Ids and keys PitterPatter writes itself are refused. Returns what changed |
| `pitterpatter.import_layout` | `source` (a slug), `floors` (each: `id`, `name`, `floor_id`, `level`, `elevation`, `scale`, `image` (a `/local/` path), `adopt`, `transform`, and lists `rooms` (`id`, `name`, `area_id`, `cords`), `pins` (`id`, `name`, `x`, `y`), `proxies` (`address`, `x`, `y`, `height`)), `dry_run` | create or update floors from another integration that has the house drawn already. Every item it creates is marked with `source`; a later import updates or removes only its own, and a floor or item drawn in PitterPatter is only taken over with `adopt: true`. A list left out is untouched; a list sent replaces the source's own items in it. Proxies moved less than 2 cm keep their place, so calibration is not reset by rounding. A floor drawn on another picture can be adopted with `transform` `{a, b, c, d, tx, ty}` (old plan pixels to new: x' = a·x + b·y + tx, y' = c·x + d·y + ty; a turn, a scale and a shift only, no mirror or squash): everything already on the floor moves with it first (rooms, spots, no-go areas, pins, proxies, radars and their heading, access points, notes, robot alignments and dock marks, truth marks with their samples), then the sent lists apply. Without `scale`, a resizing transform scales the floor's scale with it. The floor's bias field moves too when the turn is under half a degree and is dropped otherwise; its Wi-Fi map cells are dropped and measured again; history from before stays in the old frame, and the last few minutes of cycles kept for new truth marks on it are dropped. Restoring a snapshot from before the import does not move the marks back (nor the plan, #387). Reload any PitterPatter page that was open on that floor: a page still showing the old plan places pins in the old frame. `moved` in the report counts each. Returns per floor what was created, updated, removed and skipped (with why), spots clipped (`confined`) or left without their room (`orphaned_spots`), and the new `version` |
| `pitterpatter.set_thing_heights` | `heights` (thing → m) | carry heights |
| `pitterpatter.set_floor_bias_field` | `floor`, `action` (`flat` / `paint` / `clear`), `value`, `area` or `points`, `mode`, `cell_m` | shape a floor's election bias by place; see [bias fields](positioning.md). Returns the field's shape |
| `pitterpatter.set_tuning` | `settings`, `reset` | any [tuning key](tuning.md#tuning-reference); an unknown key or out-of-range value is refused with the allowed range |
| `pitterpatter.release` | `thing` (the slug before `_pitterpatter_room`) | let a thing go from a room or floor it is wrongly held in (a stationary lock, or shut in behind a door PitterPatter never saw open); the next update places it afresh. Each thing's device has a **Release** button (`button.<thing>_pitterpatter_release`) that does the same |
| `pitterpatter.shadow_answer` | `thing` (as the event gives it), `answer` (`published`, `shadow` or `neither`), `question` (optional, as the event gives it; otherwise the last one about the thing) | say which floor a thing was really on, after `pitterpatter_shadow_disagrees`; the answer is kept with what both said then. Refused when there is nothing to answer, or that question is no longer kept |
| `pitterpatter.ask_where` | `thing` (as PitterPatter names it, or a person: then the thing that speaks for them now), `valid_for` (optional, 90 seconds; 10 to 300) | returns what the [feedback card](recipes.md#which-model-is-right) would ask about it now: `answers`, the distinct answers of the models (each with `answer`, `label`, `floor`, `room` and `models`, the published one first), the `question` they belong to, and until when it can be answered: `expires`, and `expires_in` seconds, which is `valid_for` counted from when the thing was last placed. While the thing is not placed, or was placed more than half of `valid_for` ago, `question` is null and `word` says why. See [the example](#asking-whether-a-phone-is-in-the-right-room) |
| `pitterpatter.answer_where` | `question`, `thing` (the one asked about, or the person), `answer` (one of the returned ones, or `none`), and with `none` optionally `floor` and `room` | keep the answer; each model is scored on what it said when the question was asked. A second answer to a question replaces the first. Refused once the question has expired, when it was about another thing, or after a restart |
| `pitterpatter.record_cycles` | `hours` (24), `max_mb` (4096), `stop` | write down what the positioning reads, for a set time; see [recording cycles](tuning.md#recording-cycles) |
| `pitterpatter.get_map` | `floor` (optional) | returns the plan in metres (rooms with outlines, areas, neighbours, spots and proxies; no-go areas; access points; mmWave) and who and what is where now: every person and pet, and every thing with its room, spot, position and confidence. A floor with no scale yet comes back in pixels. For scripts, templates and an LLM that wants the house as data |

```yaml
action: pitterpatter.get_map
data: {floor: Ground}
response_variable: house
# house.floors[0].rooms[*].occupants, house.things[*].room, ...
```

```yaml
action: pitterpatter.set_tuning
data:
  settings: {position_estimator: fused, zone_switch_secs: 30}
```

```yaml
# Believe an upstairs fix that lands on the catwalk; doubt one out in the void.
action: pitterpatter.set_floor_bias_field
data: {floor: Second Floor, action: paint, area: Catwalk, value: 1.4}
```

## Asking which floor is right

With `shadow_model` on, the first of these automations asks a phone where a thing is once the [two floors](positioning.md#the-shadow-floor) have differed for five minutes: once in any clock hour for each thing, not at night, and only while the person who gets it is home. The second hands the button pressed to `pitterpatter.shadow_answer` with the question it belongs to, however late it comes. Put in your own notify action, person and hours, and start on the hour: a question asked before the first hour does not hold back the ones after it.

```yaml
alias: Ask which floor is right
mode: queued
max: 20
triggers:
  - trigger: event
    event_type: pitterpatter_shadow_disagrees
conditions:
  - condition: time
    after: "08:00:00"
    before: "22:00:00"
  - condition: state
    entity_id: person.you
    state: home
  - condition: template
    value_template: "{{ (trigger.event.data.last_asked or 0) < now().replace(minute=0, second=0, microsecond=0).timestamp() }}"
actions:
  - variables:
      thing: "{{ trigger.event.data.thing }}"
      published: "{{ trigger.event.data.published_room or 'somewhere' }} ({{ trigger.event.data.published_floor }})"
      shadow: "{{ trigger.event.data.shadow_room or 'somewhere' }} ({{ trigger.event.data.shadow_floor }})"
  - action: notify.mobile_app_phone
    data:
      title: "Where is {{ thing }}?"
      message: "{{ published }} or {{ shadow }}?"
      data:
        tag: "pitterpatter-shadow-{{ thing }}"
        actions:
          - action: "PITTERPATTER_SHADOW|published|{{ thing }}|{{ trigger.event.data.question }}"
            title: "{{ published }}"
          - action: "PITTERPATTER_SHADOW|shadow|{{ thing }}|{{ trigger.event.data.question }}"
            title: "{{ shadow }}"
          - action: "PITTERPATTER_SHADOW|neither|{{ thing }}|{{ trigger.event.data.question }}"
            title: Neither
```

```yaml
alias: Keep the answer about a floor
mode: queued
triggers:
  - trigger: event
    event_type: mobile_app_notification_action
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.action.startswith('PITTERPATTER_SHADOW|') }}"
actions:
  - action: pitterpatter.shadow_answer
    data:
      answer: "{{ trigger.event.data.action.split('|')[1] }}"
      thing: "{{ trigger.event.data.action.split('|')[2] }}"
      question: "{{ trigger.event.data.action.split('|')[3] }}"
```

## Asking whether a phone is in the right room

People tap the [feedback card](recipes.md#which-model-is-right) mostly when something looks wrong, so its counts lean towards the times the models differ. A question that comes on a timer has no such lean. With `shadow_model` on, the first of these automations asks at most every 30 minutes, and only while the phone is in use and its owner is home. The buttons are the card's answers. *Somewhere else* records that none was right and, on an iPhone, opens the dashboard with the card, where you can say where the phone is. That is an answer of its own, counted with the card's.

- An answer counts for where the phone was when it was asked about. A minute and a half after it was placed there (`valid_for`) an answer is no longer taken: by then you may be in another room. The notification is cleared then too, if the phone can be reached.
- *In use* can lag by about two minutes, so now and then a question reaches a phone that was just put down.
- When there is nothing to ask, because the phone is not placed just then, that try still uses up the half hour.
- Android shows three buttons at most. *Somewhere else* is therefore never later than the third, and what an Android phone may miss is a third or fourth answer. *Somewhere else* would then count against a model that was right, so for an Android phone add `and where.answers | count < 3` to the condition after `pitterpatter.ask_where`.

Put in your own thing, notify action, person and dashboard. Whether the phone is in use comes from the add-on [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people_apple/README.md#where-you-see-it).

```yaml
alias: Ask whether the phone is in the right room
mode: single
triggers:
  - trigger: time_pattern
    minutes: "/1"
conditions:
  - condition: state
    entity_id: binary_sensor.robin_phone_pitterpatter_in_use
    state: "on"
  - condition: state
    entity_id: person.robin
    state: home
  - condition: template
    value_template: "{{ not this.attributes.last_triggered or now() - this.attributes.last_triggered >= timedelta(minutes=30) }}"
actions:
  - action: pitterpatter.ask_where
    data:
      thing: robin_phone
    response_variable: where
  - condition: template   # nothing to ask while the phone is not placed
    value_template: "{{ where.question is not none }}"
  - action: notify.mobile_app_robin_phone
    data:
      title: PitterPatter
      message: "Is your phone in {{ where.answers[0].label }}?"
      data:
        tag: pitterpatter-where
        actions: >-
          {% set ns = namespace(buttons=[]) %}
          {% for a in where.answers %}
            {% set ns.buttons = ns.buttons + [{'action': 'PITTERPATTER_WHERE|' ~ where.question ~ '|' ~ a.answer, 'title': a.label}] %}
          {% endfor %}
          {% set other = {'action': 'PITTERPATTER_WHERE|' ~ where.question ~ '|none', 'title': 'Somewhere else', 'uri': '/lovelace/pitterpatter'} %}
          {{ ns.buttons[:2] + [other] + ns.buttons[2:] }}
  - delay:
      seconds: "{{ [where.expires - as_timestamp(now()), 0] | max }}"
  - action: notify.mobile_app_robin_phone
    data:
      message: clear_notification
      data:
        tag: pitterpatter-where
```

The second hands the button to PitterPatter. Its condition takes only a button pressed by the phone's owner, whose Home Assistant user the person has to have. `thing` keeps the answers of two people apart: a question about one phone is not answered for another.

```yaml
alias: Keep the answer about the phone's room
mode: queued
triggers:
  - trigger: event
    event_type: mobile_app_notification_action
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.action.startswith('PITTERPATTER_WHERE|') }}"
  - condition: template
    value_template: "{{ trigger.event.context.user_id is not none and trigger.event.context.user_id == state_attr('person.robin', 'user_id') }}"
actions:
  - action: pitterpatter.answer_where
    data:
      question: "{{ trigger.event.data.action.split('|')[1] }}"
      thing: robin_phone
      answer: "{{ trigger.event.data.action.split('|')[2] }}"
```

These answers are counted under `asked_where` on `sensor.pitterpatter_shadow_answers`, apart from the taps on the card.

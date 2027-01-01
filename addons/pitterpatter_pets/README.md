# PitterPatter: Pets

The rules for cats and dogs, for
[PitterPatter](https://github.com/davidcoulson/pitterpatter), which shows where people,
pets and things are, in Home Assistant.

- **Dogs:** a dog in the garden reads Outside even when its position still lands
  in a room, because few proxies hear it and none is near.
- **Cats:** a cat never reads Outside for where its position lands: past a wall, it
  is shown in the nearest room.
- **Shut doors:** a pet that walks about is let out of a room a shut door was
  holding it in.
- **Activity:** how many points a pet's motion collar earns.
  [PitterPatter: Pets Toybox](https://github.com/davidcoulson/pitterpatter-pets-toybox) ranks
  the cats by them.
- **Slept In:** a sensor for each pet, with the room it spent most of the night in.

## What it needs

- PitterPatter @MIN_PITTERPATTER@ or later, installed and set up. If it is missing or too
  old, PitterPatter: Pets waits and Repairs says what to do.
- Home Assistant 2026.10.0 or later.
- Each pet's class set to cat or dog on PitterPatter's Household page.

## Install

1. In the Home Assistant Marketplace, add
   `https://github.com/davidcoulson/pitterpatter-pets` as a custom repository of the
   type Integration, and download it.
2. Restart Home Assistant.
3. Under Settings > Devices & services, add **PitterPatter: Pets**. There is nothing to
   fill in.

The settings, the points and the nights so far are the ones PitterPatter already has. Slept In
sensors that PitterPatter: People made for the pets move over with their names and history.

## Outside

PitterPatter reads something **Outside** when its position stays well beyond every
room (see [How positioning works](https://github.com/davidcoulson/pitterpatter/blob/main/docs/positioning.md)).
This add-on changes that for pets, on the ground floor:

- **A dog** often still lands in a room while it is in the garden, because there
  is no proxy out there to pull its position out. So it also reads Outside when
  few proxies hear it and none is near, for `outside_secs` (a setting of
  PitterPatter's, 45 seconds by default). It reads inside again once a proxy has been
  close for as long.
- **A cat** never reads Outside for where its position lands.

## Shut doors

A room with a door contact keeps what was inside when its door shut (see
[How occupancy works](https://github.com/davidcoulson/pitterpatter/blob/main/docs/occupancy.md#settings-that-change-this)).
A pet (class cat, dog or paw) walking about should not stay shut in a room it has
left, so it is let out when all of this is true over `door_pet_out_secs`:

- On 80% of the readings its position was in another room, or another floor led
  the room's floor by `floor_switch_margin` (or the pet's class's own margin in
  `floor_switch_class_margin`, if set).
- Its collar said it moved at least once.

It is let out once for that shutting of the door. A still collar never lets a
pet out, so a cat asleep on the bed and read through the floor stays inside. A
pet with no motion collar is not let out either.

## Activity points

A collar earns one point for each minute it is moving and four for each minute
of running about. Only a Holy-IoT collar whose motion slots send major 10770
earns points: minor 2 (Shake) is moving and minor 3 (Fall) is running about. A
tag that sends its battery level in the same minor, in the layout PitterPatter reads,
counts too. A gap between two of the collar's signals counts for 30 seconds at
most.
PitterPatter keeps the points; the cat board that shows them is in
[PitterPatter: Pets Toybox](https://github.com/davidcoulson/pitterpatter-pets-toybox).
The `activity` attribute on a pet's sensors is PitterPatter's own and is there
without this add-on (see
[Sensors, card, services and API](https://github.com/davidcoulson/pitterpatter/blob/main/docs/automation.md)).

## Slept In

`sensor.<pet>_pitterpatter_pet_sleep`, one for each pet, named "Slept In", is the
room it spent most of the night in, 22:00 to 06:00 by default
(`pet_sleep_start_hour`, `pet_sleep_end_hour`; equal hours switch it off). It reads
`unknown` when there was no such room, and for a moment when the night starts. Its
attributes are those of a person's (see
[PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#slept-in)),
which that add-on makes and this one does not need. It keeps last night's answer
through the day.

A PitterPatter from before this sensor moved here does not ask for it: update PitterPatter too.

## Settings

On PitterPatter's Tuning page, which needs **Expert mode**:

| Setting | Default | What it does |
|---|---|---|
| Dog outside: heard by at most (`outside_faint_prox`) | 6 proxies (0 to 50) | A dog reads Outside when no more proxies than this hear it, with the nearest as far as the next setting says; 0 turns this rule off |
| Dog outside: nearest at least (`outside_faint_m`) | 3 m (0.5 to 30) | How far the nearest of those proxies must be |
| Dog inside: nearest within (`outside_near_m`) | 1.5 m (0.1 to 10) | A proxy this close means the dog is back in the house |
| Walking pet let out of a shut room (`door_pet_out_secs`) | 600 s (0 to 7200) | How long a pet that walks about must read elsewhere before a shut door no longer holds it; 0 turns it off |
| Pets' Slept In: night starts (`pet_sleep_start_hour`) | 22 (0 to 24) | The local hour the night starts |
| Pets' Slept In: night ends (`pet_sleep_end_hour`) | 6 (0 to 24) | And the one it ends; it may wrap past midnight. People's hours are a setting of their own |

## While it is not loaded

For five minutes a pet that was outside stays outside, and one that was inside
stays inside, counted from the first time its position is judged without the
add-on. After that a cat reads inside, and a dog goes by its position
alone: outside only when that is well past the outer walls. Collars earn no
activity points in that time; the points already earned are safe, because
PitterPatter keeps them. A pet that walks about behind a shut door is not let out, and
its `door_pet_out_secs` start again once the add-on is back. The
Slept In sensors are unavailable. The same holds while its entry is disabled.

A dog whose position is on an upper floor reads inside at once, without the five
minutes.

After a restart of Home Assistant every pet starts inside, so a dog in the garden
near the house reads Outside only once PitterPatter: Pets has run for `outside_secs`.

## Removing

Delete the **PitterPatter: Pets** entry under Settings > Devices & services, then remove
the download in the Marketplace. The rules end with it: a cat or dog is then placed
like any other thing, so a cat near an outside wall can read Outside and a dog in
the garden can read a room, a pet that walks about is no longer let out of a shut
room, collars earn no more points, and the Slept In sensors stop. Those stay listed under
PitterPatter as no longer provided until you add this again, or delete them. The settings, the
points and the nights so far stay stored, and are used again if you add it again.

## Problems and source

Report problems at [PitterPatter's issues](https://github.com/davidcoulson/pitterpatter/issues).
This repository is built from `addons/pitterpatter_pets` in
[PitterPatter's](https://github.com/davidcoulson/pitterpatter), so send changes there.

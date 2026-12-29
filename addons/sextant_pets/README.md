# Sextant: Pets

The rules for cats and dogs, for
[Sextant](https://github.com/davidcoulson/sextant), which shows where people,
pets and things are, in Home Assistant.

- **Dogs:** a dog in the garden reads Outside even when its position still lands
  in a room, because few proxies hear it and none is near.
- **Cats:** a cat never reads Outside for where its position lands: past a wall, it
  is shown in the nearest room.
- **Activity:** how many points a pet's motion collar earns.
  [Sextant: Pets Toybox](https://github.com/davidcoulson/sextant-pets-toybox) ranks
  the cats by them.

There are no entities of its own.

## Settings

On Sextant's Tuning page, which needs **Expert mode**:

| Setting | Default | What it does |
|---|---|---|
| Dog outside: heard by at most (`outside_faint_prox`) | 6 proxies | A dog reads Outside when no more proxies than this hear it, with the nearest as far as the next setting says; 0 turns this rule off |
| Dog outside: nearest at least (`outside_faint_m`) | 3 m | How far the nearest of those proxies must be |
| Dog inside: nearest within (`outside_near_m`) | 1.5 m | A proxy this close means the dog is back in the house |
| Walking pet let out of a shut room (`door_pet_out_secs`) | 600 s | How long a pet that walks about must read elsewhere before a shut door no longer holds it; 0 turns it off |

## What it needs

- Sextant @MIN_SEXTANT@ or later, installed and set up. If it is missing or too
  old, Sextant: Pets waits and Repairs says what to do.
- Home Assistant 2026.10.0 or later.
- Each pet's class set to cat or dog on Sextant's Things page.

## Install

1. In the Home Assistant Marketplace, add
   `https://github.com/davidcoulson/sextant-pets` as a custom repository of the
   type Integration, and download it.
2. Restart Home Assistant.
3. Under Settings > Devices & services, add **Sextant: Pets**. There is nothing to
   fill in.

The settings and the points so far are the ones Sextant already has.

## While it is not loaded

For five minutes a pet that was outside stays outside, and one that was inside
stays inside, counted from the first time its position is judged without the
add-on. After that a cat reads inside, and a dog goes by its position
alone: outside only when that is well past the outer walls. Collars earn no
activity points in that time; the points already earned are safe, because
Sextant keeps them. A pet that walks about behind a shut door is not let out, and
its `door_pet_out_secs` start again once the add-on is back. The same holds while its entry is disabled.

A dog whose position is on an upper floor reads inside at once, without the five
minutes.

After a restart of Home Assistant every pet starts inside, so a dog in the garden
near the house reads Outside only once Sextant: Pets has run for `outside_secs`.

## Removing

Delete the **Sextant: Pets** entry under Settings > Devices & services, then remove
the download in the Marketplace. The rules end with it: a cat or dog is then placed
like any other thing, so a cat near an outside wall can read Outside and a dog in
the garden can read a room, a pet that walks about is no longer let out of a shut
room, and collars earn no more points. The settings and the points so far stay
stored, and are used again if you add it again.

## Problems and source

Report problems at [Sextant's issues](https://github.com/davidcoulson/sextant/issues).
This repository is built from `addons/sextant_pets` in
[Sextant's](https://github.com/davidcoulson/sextant), so send changes there.

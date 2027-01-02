[PitterPatter](../README.md) › Installing PitterPatter

# Installing PitterPatter

## What you need

- **Home Assistant** 2026.9 or newer; the add-ons need 2026.10.
- **Bermuda** ([how to install it](hardware.md#then-bermuda)) tracking at least one device. For positioning alone upstream
  Bermuda is enough. For everything PitterPatter does, install
  [davidcoulson/bermuda](https://github.com/davidcoulson/bermuda) (the
  fork's latest release): it adds the device-management API behind the
  Household and Find My and Tiles pages, proxy-to-proxy ranging for fingerprint fusion
  and calibration (the add-on below), RSSI history for the median estimator, per-scanner RSSI
  offsets so calibration can be written into Bermuda, and Tile tracking
  across address rotations. PitterPatter detects what the installed Bermuda
  offers and hides what it cannot do.
- **Three or more Bluetooth proxies per floor** you want positions on:
  ESPHome `bluetooth_proxy` boards or Shelly Plus/Gen2+ devices. More is
  better; a proxy every three to four metres gives room-level accuracy.
  No proxies yet? See [Your first proxies](hardware.md#your-first-proxies).
- For calibration (the add-on
  [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration),
  installed separately) and fingerprint fusion, **each ESPHome proxy should
  advertise an iBeacon** so its siblings can range it (Shelly proxies
  already advertise). One block per proxy, same UUID across the fleet,
  a different `minor`:

  ```yaml
  esp32_ble_beacon:
    type: iBeacon
    uuid: fde3b150-2f64-43ba-aee9-867f75ee4a6f
    major: 1
    minor: 1  # a different number on each proxy
    min_interval: 500ms
    max_interval: 1000ms
  ```

No SciPy: the solver is pure numpy, so 32-bit and constrained installs work.

## Installation

This is the short version. [Getting started](getting-started.md) is the
same thing step by step, with what to check when a thing lands in the
wrong room.

1. **Settings → Marketplace → Add from link**. Enter
   `davidcoulson/pitterpatter`, then install **PitterPatter** (restart Home Assistant
   if it asks). Adding from a link needs a one-time GitHub sign-in. On
   Home Assistant 2026.9 or 2026.10, use HACS → ⋮ → **Custom
   repositories**, add it as an Integration, download it and restart.
2. **Settings → Devices & Services → Add Integration → PitterPatter**. Bermuda
   must already be set up.
3. Open **PitterPatter** in the sidebar. In **Settings** (the gear) → **Edit floor plan**, add a floor from a
   floor-plan image, set its scale by measuring a known distance, place the
   proxies (picked from the list Bermuda reports), draw the rooms. The first
   time, PitterPatter shows these steps as a checklist.
4. Open **Settings → Household** and **Add** your people, pets and things.
   Positions appear on the map within a cycle.

The integration's options (⋮ on its card) hold the sidebar toggle and the
positioning interval (15 s by default, 1 to 300).

### Coming from Sextant

PitterPatter is the new name of Sextant, and takes a Sextant install over as it is. The steps above do not work for that: the
Marketplace cannot update Sextant to PitterPatter. Follow [Coming from Sextant](from-sextant.md) instead, and leave Sextant installed until then.

### Upgrading from a PitterPatter without add-ons

Earlier versions did by themselves what [add-ons](../README.md#add-ons) do
now. To keep what you had, install the ones you used: People (and Apple
Devices), Pets (and Pets Toybox), Vacuums, Radar, Wi-Fi, Calibration or Lab.
Your settings and history stay. Add-ons need Home Assistant 2026.10 or
newer, so update it first. **Settings → Repairs** cannot see every case, so
go by this list: it can miss GPS used only for pets, paw tags that need
Pets, or Toybox cards on a YAML dashboard. If you added the old
`pitterpatter-cat-board.js` resource in YAML, remove it; Pets Toybox loads its
card itself.

### Upgrading when your pets have Slept In sensors

A pet's Slept In sensor comes from PitterPatter: Pets now, no longer from
PitterPatter: People. Update PitterPatter and both add-ons, in any order. The
sensors keep their entity ids, names, areas and history. Update all three before you
make a pet's tags a person's or the other way round: in between, that one can get a
second sensor and its history is split.

- **You have People and not Pets:** the pets' sensors are no longer provided.
  They stay listed under PitterPatter: People until you install PitterPatter: Pets, which
  takes them over, or delete them.
- **You changed the night's hours:** the pets have
  [their own two settings](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_pets/README.md#settings),
  at 22 and 6 until you change them.

### Who can see and change what

Every Home Assistant user gets PitterPatter in the sidebar: the map, where
every tracked thing and person is, with the list by thing or by room. The map
card shows the plan and the positions on it to anyone who can open the
dashboard it is on.

Changing anything needs an administrator. The floor plan editor, Household,
Find My and Tiles, Proxies, Tuning, Privacy and data, the add-ons' pages, the
pin buttons on the map and every `pitterpatter.*` service are for
administrators only, and Home Assistant refuses them for anyone else. The one
exception is a room's
[force occupied switch](occupancy.md), an ordinary Home Assistant switch
that any user can turn on and off. On the map,
where things have been (**Trails**, the replay and the heat map) is for administrators too. **Where has … been?** gives everyone that person's, pet's or thing's rooms over the last day.

Each thing's card on Live has a **Details** fold that says more about how a position was worked out; its controls are for administrators.

Nothing hides the panel from some users and not others: the sidebar
toggle above takes it away for everyone. Home Assistant shows its
entities to every user, so the room and person sensors can be read by any
user either way.

### Upgrading from BPS or BPS-improved

PitterPatter is a separate integration, so this is a re-install rather than an
update:

1. Install PitterPatter and add the integration as above. On its first start it
   copies the old layout, calibration state, position history and map
   images from where BPS kept them. Nothing is deleted.
2. Remove the old BPS integration entry.
3. Update automations: `sensor.<device>_bps_zone` is now
   `sensor.<device>_pitterpatter_room`, `_bps_floor` is `_pitterpatter_floor`,
   `_bps_nearest_zone` is `_pitterpatter_nearest_room`, and `_bps_sub_zone` is
   `_pitterpatter_spot`. Services are `pitterpatter.*`.
4. Dashboards switch to `custom:pitterpatter-map-card` (resource
   `/pitterpatter/pitterpatter-map-card.js`). The old `custom:bps-map-card` type
   and the `/bps/` path were retired in 3.10.0.

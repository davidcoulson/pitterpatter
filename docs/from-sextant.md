# Coming from Sextant

PitterPatter is the new name of Sextant. Home Assistant cannot rename an integration, so PitterPatter takes your
Sextant install over the first time it is set up. Nothing has to be drawn or set again.

## What to do

If your Sextant is older than 2026.12, update to the last Sextant release first and start it once: PitterPatter takes
over what that release saves, not the older file layouts.

<!-- Install steps: start. How the new files get here; everything after this section holds for any way of installing. -->

### Put the new files in place

The Marketplace cannot do this as an update. It refuses with "changed its domain from sextant to pitterpatter,
uninstall it and install it again", and it does not uninstall Sextant while that is set up. **Do not remove Sextant to get past
that**: PitterPatter takes over what is still there. Copy the files by hand instead:

1. Make a backup of Home Assistant.
2. Download the release zip of [PitterPatter](https://github.com/davidcoulson/pitterpatter/releases) and of each add-on you
   use, from that add-on's own repository.
3. Copy the contents of each zip into its own new folder in the configuration folder: `custom_components/pitterpatter`, and
   `custom_components/pitterpatter_<add-on>`, for example `custom_components/pitterpatter_people`. Leave the
   `custom_components/sextant…` folders where they are.
4. Restart Home Assistant.

Then do [the take-over](#let-pitterpatter-take-over). After it, let the Marketplace know the new names, or it offers no
updates: remove each of the Sextant repositories there and download it again. Until there is a full PitterPatter release,
pick a version by name when you download. Until then the Marketplace also logs "changed its domain from pitterpatter to
sextant" at each start, which is harmless.

<!-- Install steps: end. -->

### Let PitterPatter take over

Go to **Settings → Devices & services → Add integration** and add **PitterPatter**.

That takes over the floor plan, the settings, the devices and the sensors with their history, areas and names, and
removes the Sextant entry. Add-ons are taken over by themselves when their PitterPatter versions are installed; until then
their Sextant entries are disabled. A notice under **Settings → Repairs** says that it is done; confirm it there and it goes
away.

## What has a new name

| | Before | Now |
|---|---|---|
| Entity ids | `sensor.pepper_sextant_room` | `sensor.pepper_pitterpatter_room` |
| Actions | `sextant.record_cycles` | `pitterpatter.record_cycles` |
| Events | `sextant_person_arrived` | `pitterpatter_person_arrived` |
| Dashboard cards | `custom:sextant-where-card` | `custom:pitterpatter-where-card` |
| Panel address | `/sextant` | `/pitterpatter` |

Change these by hand in your own automations, scripts, template sensors, helpers and dashboards.

You do not have to change:

- An entity id you chose yourself. It stays as it is.
- The dashboard resources of the cards, and the device trackers of the people under **Settings → People**. They are changed for you.
  A person you wrote in YAML is yours to change.
- ESPHome proxies that follow `binary_sensor.sextant_calibrating`. That sensor keeps its entity id, because the
  proxies have it in their firmware; a new install, or one that had no such sensor yet, calls it
  `binary_sensor.pitterpatter_calibrating`. The first
  PitterPatter versions (2026.12.31.4 to 2027.1.1.2) did rename it. If yours was, give it the old entity id back in its settings, or
  change the id in your ESPHome configuration and install that on each proxy. Until then those proxies send nothing to a
  calibration. Those versions also left the people's device trackers as they were: set them under **Settings → People**.

## Good to know

- A room, person or thing whose own name starts with or contains "sextant" may get new sensors without their history.
- The logs move from `.cache/sextant` to `.cache/pitterpatter` in the configuration folder. They are not copied, so
  the old folder is gone afterwards; a script of your own that reads them needs the new path.
- Earlier saved versions of the floor plan are copied too, so they are in the Restore list. If your install was taken
  over by a version before this, they are copied at the next restart.
- Your Expert switch carries over, and so does what your browser remembered (the map's look, auto-save) the first
  time you open the PitterPatter page in it.
- The old files stay in place, so you can go back: `custom_components/sextant…`, `.storage/sextant…`,
  `sextant_maps`, `sextant_snapshots` and `www/sextant_icons` in the configuration folder. Delete them when you are
  happy. If you do go back and set Sextant up again, PitterPatter leaves it alone from then on, and so do its add-ons.
- Until the next restart of Home Assistant the old actions (`sextant.…`) are still listed. They do nothing.
- If the set-up fails with "still starting or stopping", wait a moment and add PitterPatter again. Nothing has moved.
- If it fails because a file could not be saved (a full disk), free some space and restart. It goes on where it stopped.
- An add-on you had disabled stays disabled under its old name. Add its PitterPatter version yourself when you want it.
- If PitterPatter already has a floor plan of its own, it leaves the Sextant install alone and says so in the log.

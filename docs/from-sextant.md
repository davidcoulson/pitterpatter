# Coming from Sextant

PitterPatter is the new name of Sextant. Home Assistant cannot rename an integration, so PitterPatter takes your
Sextant install over the first time it is set up. Nothing has to be drawn or set again.

## What to do

1. Update Sextant and its add-ons in the Marketplace. They arrive as PitterPatter and "PitterPatter: …".
   If your Sextant is older than 2026.12, update to the last Sextant release first and start it once: PitterPatter
   takes over what that release saves, not the older file layouts.
2. Restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and add **PitterPatter**.

That last step takes over the floor plan, the settings, the devices and the sensors with their history, areas and
names, and removes the Sextant entry. Add-ons are taken over by themselves once their PitterPatter versions are
installed; until then their Sextant entries are disabled.

## What has a new name

| | Before | Now |
|---|---|---|
| Entity ids | `sensor.pepper_sextant_room` | `sensor.pepper_pitterpatter_room` |
| Actions | `sextant.record_cycles` | `pitterpatter.record_cycles` |
| Events | `sextant_person_arrived` | `pitterpatter_person_arrived` |
| Dashboard cards | `custom:sextant-where-card` | `custom:pitterpatter-where-card` |
| Panel address | `/sextant` | `/pitterpatter` |

Change these by hand in your own automations, scripts, template sensors and dashboards. An entity id you chose
yourself stays as it is. The dashboard resources of the cards are changed for you.

## Good to know

- A room, person or thing whose own name starts with or contains "sextant" may get new sensors without their history.
- The logs move from `.cache/sextant` to `.cache/pitterpatter` in the configuration folder. They are not copied, so
  the old folder is gone afterwards; a script of your own that reads them needs the new path.
- Your Expert switch carries over, and so does what your browser remembered (the map's look, auto-save) the first
  time you open the PitterPatter page in it.
- The old files stay in place, so you can go back: `custom_components/sextant…`, `.storage/sextant…`,
  `sextant_maps` and `www/sextant_icons` in the configuration folder. Delete them when you are happy.
- Until the next restart of Home Assistant the old actions (`sextant.…`) are still listed. They do nothing.
- If the set-up fails with "still starting or stopping", wait a moment and add PitterPatter again. Nothing has moved.
- An add-on you had disabled stays disabled under its old name. Add its PitterPatter version yourself when you want it.
- If PitterPatter already has a floor plan of its own, it leaves the Sextant install alone and says so in the log.

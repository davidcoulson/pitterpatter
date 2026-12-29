# Sextant: Radar

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidcoulson&repository=sextant-radar&category=integration)

An add-on to [Sextant](https://github.com/davidcoulson/sextant) that puts mmWave presence sensors (Everything Presence,
Apollo R PRO-1 and others that report target coordinates) on Sextant's floor plan. A thing near a sensor's target is
placed on it, one still target and one still thing make a location pin, and a person no tracked thing accounts for is
counted in `sensor.sextant_untracked_people`.

## Requirements

- Home Assistant 2026.10.0 or newer.
- Sextant @MIN_SEXTANT@ or later, set up.

## Install

1. In the **Marketplace**, open **⋮ → Custom repositories**, add `https://github.com/davidcoulson/sextant-radar` as an
   **Integration** and download **Sextant: Radar**.
2. Restart Home Assistant.
3. Add **Sextant: Radar** under **Settings → Devices & services → Add integration**.
4. Reload any open browser tab, or restart the companion app.

Until the Sextant it needs is running, setup waits and **Settings → Repairs** says what to do. Nothing reads the
sensors in the meantime.

## What it adds

The mmWave tool, the map layers and a room's mmWave settings on Sextant's **Edit** page, the mmWave settings on
**Settings → Tuning → Robots and mmWave**, and `sensor.sextant_untracked_people`. Sensors you placed while Sextant did
this itself stay where they are, the settings keep their values, and the sensor keeps its entity id, its history and
your changes to it.

To change its code without a restart, call Sextant's `sextant.reload_code` action with `integration: sextant_radar`.

## Disabling or removing

While the integration is **disabled** or **removed**, nothing reads the sensors: they place nobody, count nobody and
keep no room occupied. Sextant keeps what you placed and set, and the untracked people sensor's history, for when you
enable or add it again.

## Problems and source

Report them at [Sextant](https://github.com/davidcoulson/sextant/issues). This add-on is built from
`addons/sextant_radar` in that repository; change it there.

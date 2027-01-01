[PitterPatter](../README.md) › Proxies

# Proxies

**Settings → Expert tools → Proxies** (administrators; the Expert switch is not
needed), or **All proxies** on the [Is it working?](live.md) page.

![The Proxies page: the proxies grouped by floor and room, each group with its health count](../img/screenshots/pitterpatter-proxies.png)

Every placed proxy grouped by floor and room, with a count per group of
online, quiet (no reading for two minutes), offline and unmatched (placed
but no scanner by that name or address). A proxy is **behind** when its
ESPHome or ble-proxy version is older than the one most proxies run: an
update that failed or never reached it. Only ble-proxy builds are compared;
wall tablets and vendor firmware keep their own versions. Each row shows its firmware, the
last time it heard anything, its calibration correction and its height. A second card
lists what each proxy hears right now, so a proxy that is up but not
scanning stands out.

A kiosk, a test board or an outdoor proxy shows up under "Heard but not placed" for as long as Bermuda hears it. To leave one out on purpose, click **Ignore** next to it under unplaced proxies on the Advice page (with [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab)); **Un-ignore** there brings it back. The list is kept in the layout, so it survives edits and restarts.

The **self-test** locates each proxy from what the others hear of it and compares that with where you placed it. Its whole-house CEP95 is published as `sensor.pitterpatter_position_accuracy` (metres) with per-floor and per-room figures in its attributes; the full detail is at `/api/pitterpatter/selftest`. Both need the samples of the add-on [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration) and have no figures without it. With it, a floor has figures once it has been sampled; keep **Auto calibration** on to cover the whole house. The add-on [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab) shows the results as a table, and points out proxies that look wrongly placed.

With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter-wifi#wi-fi-signal-map), a **Wi-Fi signal by room** card here ranks the rooms, weakest first.

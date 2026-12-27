# Sextant Wi-Fi

Uses what a UniFi controller knows of the phones and watches in the house, for
[Sextant](https://github.com/davidcoulson/sextant), which shows where people,
pets and things are, in Home Assistant.

- **Presence:** a person whose phone is on the house Wi-Fi counts as home when
  Bluetooth has lost them.
- **A floor hint:** the access point a phone is on sways the floor of that
  person's phone and watch. Its weight is *Wi-Fi floor hint* on the Tuning page.
- **A signal map:** where the Wi-Fi is weak, from the readings of the proxies
  and phones (admins only).
- **Access points on the plan:** place them on the Edit page.

## What it needs

- Sextant @MIN_SEXTANT@ or later, installed and set up. If it is missing or too
  old, Sextant Wi-Fi waits and Repairs says what to do.
- Home Assistant 2026.10.0 or later.
- The UniFi Network integration.

## Install

1. In the Home Assistant Marketplace, add
   `https://github.com/davidcoulson/sextant-wifi` as a custom repository of the
   type Integration, and download it.
2. Restart Home Assistant.
3. Under Settings > Devices & services, add **Sextant Wi-Fi**. There is nothing
   to fill in.
4. Refresh the browser.

Whose phone is whose, the placed access points, what was learned and the signal
map are the ones Sextant already has; nothing moves.

## Removing

Delete the **Sextant Wi-Fi** entry under Settings > Devices & services, then
remove the download in the Marketplace. Sextant then does the Wi-Fi work itself
again, as before the add-on. A later Sextant release will take its own Wi-Fi
part out; from then on, removing this add-on ends it. The stored settings stay.

## Problems and source

Report problems at [Sextant's issues](https://github.com/davidcoulson/sextant/issues).
This repository is built from `addons/sextant_wifi` in
[Sextant's](https://github.com/davidcoulson/sextant), so send changes there.

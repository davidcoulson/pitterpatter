[PitterPatter](../README.md) › Bermuda

# Bermuda

**Settings → Expert tools → Find My and Tiles** (administrators)
has what Bermuda hears, the Find My accessories, the Tiles and Bermuda's global
options.

## Heard, not tracked

Everything Bermuda hears but does not track, with the kind of device (iBeacon,
Tile, Apple, IRK, plain address), what it appears to be (the Bermuda fork names
families the Bluetooth SIG's lists cannot, such as a Govee sensor or a Samsung
SmartTag, and says when that kind rotates its address, which is why some of
them cannot be followed at all), where it is (the room of the loudest placed
proxy) and the signal there in dBm, and for Apple adverts what they are
(AirPods and accessories, an iPhone, Watch or Mac nearby, a Find My tag).
Search by name, address, room, floor, proxy, kind or maker. Adverts heard only
by unplaced proxies are ignored, and the proxies' own probe beacons are hidden.
**Track…** opens the thing's dialog first, so you choose the name and class
before Bermuda is told and reloads. [Household → Add](things.md#add) is the
shorter way for something you have in your hand.

To find which entry is the device in your hand, pick a proxy in **Find near**
and hold the device against it. The list then shows only what that proxy hears,
loudest first, and refreshes every 3 seconds, so the device rises to the top.
Set Find near back to Off when you're done.

## Global options, Find My and Tiles

![Find My and Tiles: devices heard but not tracked, Bermuda's global options, Find My accessories and the Tiles card](../img/screenshots/pitterpatter-findmy.png)

Bermuda's global options (reference power, attenuation, max area radius,
max velocity, not-home timeout, update interval, smoothing samples, scanner
entities, Tile identity probes) edited in place; Bermuda reloads to apply.
**Add accessories…** walks through exporting a Find My accessory's keys and
pasting them. The Tiles card shows each configured Tile (click its name to rename it),
the address it is bound to, its rotation history, and an **Adopt** picker
for the moment Bermuda loses one; see
[Tiles](bermuda.md#tiles-find-my-and-apple-devices).

## Tiles, Find My and Apple devices

**Tiles** rotate their Bluetooth address, and rotate again right after any
connection, so an address never names one for long. The Bermuda fork
tracks a Tile as a metadevice (`tile_<id>`) and follows rotations by
matching the per-proxy RSSI pattern of the old and new address, which
needs at least two proxies hearing both. The pattern is remembered, so a
Tile is found again after a restart. When one is lost anyway (marked *not
heard*, typically a Tile sitting among other Tiles), the
**Adopt** picker (here, or in the Tile's own dialog) lists the live Tile addresses with the room of the
loudest proxy; pick the one where the Tile is. *Tile identity probes*
reads each Tile's ID over Bluetooth, but on the Private ID Tiles seen so
far that ID rotates with the address, so the switch stays off unless your
Tiles keep a stable ID. Ringing a Tile needs the Tile account's
authentication and is not possible from here. Name a Tile from
Household ("Kitchen keys") so the map does not show an address.

**Find My accessories** (AirTags, licensed tags and AirPods - not the Siri
Remote, which despite tvOS's "find my remote" is not a Find My accessory and
needs a tag stuck to it) rotate on a key schedule. Export the accessory's pairing keys
(`master_key`, `skn`, `sks`, `paired_at`) and paste them in the walkthrough
on this page (Household → Add opens the same one); Bermuda then derives the addresses the tag can be using
and tracks it like an IRK device. Getting those keys is the awkward part and
depends on your macOS version: on 14 and earlier `tools/findmy_export.py` in
the Bermuda fork reads them off the Mac; on 15 and later they come from
iCloud; and when the iCloud sign-in will not complete, a throwaway macOS 15
virtual machine does it. [The walkthrough](https://github.com/davidcoulson/bermuda/blob/main/docs/findmy.md)
has all three. The keys live in Bermuda's config entry; treat backups and
diagnostics accordingly, and delete the exported files once they are pasted.

The list shows each accessory's state. *Seen as* primary or secondary, with
how long ago, is a tag being tracked. *Looking for it* means Bermuda knows
roughly where the tag's key schedule is but has not heard it yet: a tag that
lives at home with you rotates slowly and runs months behind its pairing
date, so Bermuda searches up from Apple's last sighting a month of schedule
per rebuild, and the first find can take a few. *Not heard yet* means there
is no sighting to start from. AirPods near their owner send a different
advert from the Find My one; an ESPHome proxy that blocks Apple's
manufacturer ID needs the `ble_advert_filter` component's `allow_findmy` to pass
it ([Hardware](hardware.md#what-every-proxy-runs)).

**Apple phones and watches** come in through Home Assistant's Private BLE
Device integration (their IRK) and appear in Bermuda automatically. The
heard list labels other Apple adverts by type so you can tell AirPods from
an iPhone from a Find My tag before tracking anything.

Bermuda's own *Select Devices* list skips Private BLE devices on purpose, so
a phone added by its IRK (through Home Assistant's form or PitterPatter's
Household → Add, which runs the same one) will not be in it. That is expected:
if the phone has a position in PitterPatter, it is being tracked.

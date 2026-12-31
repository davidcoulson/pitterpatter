[PitterPatter](../../README.md) › [Docs](../README.md) › Household

# Household

The page of everything PitterPatter tracks: **+** on the map, or **Settings → Household**. Administrators only.

![The Household page: every tracked thing with its class icon and where it is](../../img/screenshots/pitterpatter-things.png)

Bermuda's device management without its options flow. **Add a thing…** asks
what you are adding, because how a thing is followed depends on whether its
Bluetooth address stays put:

| What | What it needs |
|---|---|
| A phone or watch | Its Identity Resolving Key. A phone changes its address every few minutes and only that key follows it. Paste the key here and PitterPatter fills in Home Assistant's own Private BLE Device form, which will only take a key it can watch resolve an address right now — so keep the phone awake and near a proxy. |
| An AirTag or FindMy tag | Its pairing keys, exported from the Mac it was paired from or from iCloud, depending on the macOS version. Opens the walkthrough on the [Find My and Tiles page](bermuda.md). |
| A Tile | A binding, on the [Find My and Tiles page](bermuda.md), so one Tile is followed across its rotations. |
| Anything else | Nothing. An iBeacon, a fitness band or a tag with a fixed address simply appears below once a couple of proxies hear it. |

The top list is what
is tracked, with its class and where it is: click the name or the icon to open the thing dialog and set a
display name, a class (person, dog, cat, phone, watch, headphones, keys, tag and more,
each with its icon on the map), pronouns (he, she, they or it: how the panel
refers to it; left unset, a man is he, a woman she, a device it, and a
person, child or pet they), who it belongs to (a Home Assistant person),
a colour used everywhere it is drawn, a
photo framed in a circle that replaces the icon, the height it is carried
at, a reference-power trim (with Expert on), and its own position estimator. **Untrack** removes it from Bermuda and
removes its six PitterPatter sensors and its device with it; a device untracked
while Home Assistant was down is cleaned up on the next cycle.

PitterPatter also learns that trim on its own. Every fix compares the ranges the
fit settled on with the ranges measured, and a radio that reads long or short
shows up as a ratio that stays off 1; the running value is published with each
fix as `range_scale` (0.5 to 1.5, below 1 for a thing that reads far). It is
only applied to the ranges when `range_auto_scale` is switched on in Tuning,
so the number can be watched first. A hand-set trim still applies; the learned
scale works on what is left.

A thing Bermuda no longer tracks under a slug it once did - a rename, an IRK
swap, a Tile whose ID rotated - would otherwise live on in the list on the
[Live](live.md) page as a ghost that is *away* for ever, still pinned to its
owner. **If the device is still tracked under its new name, its settings
follow it there first**: PitterPatter remembers which slug is which device by
Bermuda's stable unique id, and a rename moves the name, class, colour,
owner, remembered sighting and pins to the new slug in one cycle. Its
sensors do get new entity ids under the new slug, so an automation that
names the old ones needs updating, and their history stays with the old
ids. Only a slug whose device is gone entirely is forgotten, and after
an hour of Bermuda not naming the slug at that: its settings, its
remembered last sighting and its history go (the same as selecting it on
the Live page and choosing **Forget**). The one exception is a new slug
that already has settings of its own: nothing is moved onto it, and the old
slug's settings are forgotten once Bermuda has not named that slug for the
hour. The hour is a
grace, so a Bermuda reload, a restart, or an untrack undone within it costs a
thing nothing. Robots are never forgotten this way, and nothing is while a
FindMy accessory set up in Bermuda has not been heard since Bermuda started:
Bermuda does not count it as tracked until then, and an AirTag that is only
away must not lose its settings.

Below, folded until you tap it (it opens by itself while nothing is tracked, after **Add a thing…** for a phone or a plain device, or with Find near on), is everything Bermuda hears but does not track, with the kind of
device (iBeacon, Tile, Apple, IRK, plain address), what it appears to be
(the Bermuda fork names families the Bluetooth SIG's lists cannot — a Govee
sensor, a Samsung SmartTag — and says when that kind rotates its address,
which is why some of them cannot be followed at all), where it is (the room
of the loudest placed proxy) and the signal there in dBm, and for Apple
adverts what they are (AirPods and accessories, an iPhone, Watch or Mac
nearby, a Find My tag). Search by name, address, room, floor, proxy, kind
or maker. Adverts heard only by unplaced proxies are ignored, and the
proxies' own probe beacons are hidden. **Track…** opens the same dialog
first, so you choose the name, class and height before Bermuda is told and
reloads.

To find which entry is the device in your hand, pick a proxy in **Find
near** and hold the device against it. The list then shows only what that
proxy hears, loudest first, and refreshes every 3 seconds, so the device
rises to the top. Set Find near back to Off when you're done.

## People

Give things an owner - **Belongs to**, a Home Assistant person - and two
things follow. On Live, each owner gets a heading of their own (their
picture, and where they are), which folds their things away with a click. And each owner gets these sensors of their own:
`sensor.<person>_pitterpatter_person_location` (the spot, or the room),
`_pitterpatter_person_room` and `_pitterpatter_person_floor` (and a
`device_tracker.<person>_pitterpatter`), with `via` naming the
thing they came from and `via_class` its class (`phone`, `watch`, `cat`...). Automations can then ask where Alex is rather than
where his phone is.
A pet's are named `sensor.<pet>_pitterpatter_pet_location`, `_pitterpatter_pet_room` and
`_pitterpatter_pet_floor` instead (a pet is one whose things are all cat, dog or
paw tags); an existing pet's sensors are renamed on the next start.
A `_pitterpatter_person_sleep` sensor ("Slept In"), the room they spent most of the
night in, comes with the add-on [PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#slept-in).

Which thing speaks for a person: only things that **give their owner's
location** count - by default a watch, a phone, or a person's or pet's own
tag, not headphones, keys, a bag or other tags, which go along only some of
the time (the thing dialog switches it either way); of those, only ones
heard recently and placed in a room. One moving now, or that arrived where
it is in the last ten minutes, beats one that has sat still longer (the
phone left on the couch is not you), and among those a pet's own tag, a
watch, then a phone. When nothing is on the move, the one that arrived
where it is most recently wins - the phone you carried downstairs, not the
watch on its charger since last night. One exception: a watch placed at
least as well as that phone still wins, since a phone is set down more
often than a watch is taken off - unless the phone went to another room
when the watch had already been still for four hours (`watch_still_secs`):
that watch was left behind. If the phone is on another floor the watch only needs to have been still
for ten minutes.

With the add-on [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people_apple/README.md),
a watch that says it is worn speaks for its owner ahead of any phone, a locked
watch takes no part, and an iPhone in use comes next; without it the rules above
and the charger sensor below decide. A locked watch that is all that could place
its owner still keeps them home. The add-on also gives each such device a
binary sensor for automations: `binary_sensor.<thing>_pitterpatter_in_use` for an
iPhone, iPad or Mac, `binary_sensor.<thing>_pitterpatter_unlocked` for a watch.

A thing can also name an **On-charger sensor** - its battery state from
iCloud3, the companion app, or any `binary_sensor` that is on while it
charges. While that reads Charging, the thing does not
speak for its owner at all: a watch on its charger is on nobody's wrist.
Once seen charging, a thing counts as on its charger until it moves away:
a watch held at its charge limit reads "not charging" while it still sits
on the puck. Charged and Full work the same way: they hold the thing only
until it moves, because a sensor that refreshes rarely goes on saying
Charged for hours after the watch is back on your wrist.
Unavailable or unknown counts as not charging, so a sensor that has nothing
to say never takes a thing out of the running. The location sensor's
`considered` list marks a thing left out this way with `on_charger`.


## The People card

Below the things, a **People** card lists each owner: where they read as
being and how (by their things, or the last place held while unheard).
With the add-on
[PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#gps)
a GPS tracker can place them too, and the card lists their GPS sources.

### Wi-Fi

With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md),
a phone or watch still on the house's Wi-Fi keeps its owner home, and the access
point a phone is on sways the floor of that person's phone and watch.

## Robot vacuums

With the add-on [PitterPatter: Vacuums](https://github.com/davidcoulson/pitterpatter-vacuums),
Roborock and Ecovacs vacuums are placed from their own maps, with the usual
room, floor, spot and location sensors (`sensor.vacuum_<name>_pitterpatter_room`,
and `vacuum_state` on `_location`).

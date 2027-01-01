[PitterPatter](../README.md) › Household

# Household

Your household, the people, pets and things PitterPatter tracks, in one list:
**Settings → Household** (while nothing is tracked yet, the empty list beside
the map has an **Add** button too). Administrators only.

![The Household page: people, pets and things, and where each one is](../img/screenshots/pitterpatter-household.png)

A person with a thing of their own is listed by name under **People** (or under
**Pets**, when all they carry are pet tags), with their things below them. A
thing that belongs to nobody is listed by its class.

## Add

**Add** asks whether it is a **Person**, a **Pet** or a
**Thing**, what to call it, and which device it is. For a person you pick who
they are (a Home Assistant person) and what they carry: a phone, a watch or a
tag. Hold the device near a proxy: the list is what is heard and not yet
tracked, the closest first. **Add** tracks it and gives it the name, class and
owner; the colour and photo are in its dialog. A pet whose name is a
Home Assistant person's goes to that person, as long as they carry nothing but
pet tags.

How a device is followed depends on whether its Bluetooth address stays put:

| What | What it needs |
|---|---|
| A phone or watch | Its Identity Resolving Key. A phone changes its address every few minutes and only that key follows it. **A phone or watch, by its key**: paste it and PitterPatter fills in Home Assistant's own Private BLE Device form, which will only take a key it can watch resolve an address right now, so keep the phone awake and near a proxy. Then pick it from the list. |
| An AirTag or FindMy tag | Its pairing keys, exported from the Mac it was paired from or from iCloud, depending on the macOS version. **AirTag or Find My tag** opens the walkthrough. Then pick it from the list. |
| A Tile | Nothing more: pick it from the list, where it is marked **Tile**. See [Tiles](bermuda.md#tiles-find-my-and-apple-devices). |
| Anything else | Nothing. An iBeacon, a fitness band or a tag with a fixed address is in the list once a proxy hears it. |

## A thing's dialog

Click a thing's name or its icon to set a display name, a class (person, dog,
cat, phone, watch, headphones, keys, tag and more, each with its icon on the
map), who it belongs to (a Home Assistant person), a colour used everywhere it
is drawn and a photo framed in a circle that replaces the icon. **More
options** holds pronouns (he, she, they or it: how the panel refers to it; left
unset, a man is he, a woman she, a device it, and a person, child or pet they),
the charger, the home tracker and **Always treat as home**. For administrators it also holds the battery and pressure sensors, the height it is carried at, a
reference-power trim and its own position estimator. An AirTag's dialog shows
whether its keys are finding it and can remove them; a Tile's shows the address
it is bound to and can **Adopt** another.

**Stop tracking** (at the bottom of the edit dialog) removes it from Bermuda and removes its six
PitterPatter sensors and its device with it; a device untracked while Home
Assistant was down is cleaned up on the next cycle.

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
A "Slept In" sensor, the room they spent most of the night in, comes with an add-on:
a person's (`_pitterpatter_person_sleep`) with [PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#slept-in),
a pet's (`_pitterpatter_pet_sleep`) with [PitterPatter: Pets](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_pets/README.md#slept-in).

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


## Where a person is

Under each person Household says where they read as being (by their things, or
the last place held while unheard) and, for administrators, what says so.
With the add-on
[PitterPatter: People](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_people/README.md#gps)
a GPS tracker can place them too, and their GPS sources are listed there.

### Wi-Fi

With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md),
a phone or watch still on the house's Wi-Fi keeps its owner home, and the access
point a phone is on sways the floor of that person's phone and watch.

## Robot vacuums

With the add-on [PitterPatter: Vacuums](https://github.com/davidcoulson/pitterpatter-vacuums),
Roborock and Ecovacs vacuums are placed from their own maps, with the usual
room, floor, spot and location sensors (`sensor.vacuum_<name>_pitterpatter_room`,
and `vacuum_state` on `_location`).

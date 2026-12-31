[PitterPatter](../README.md) › Live

# Live

Until a floor has a scale and a proxy placed on it, Live shows a checklist
instead of the map: Bluetooth listening, floor plan, scale, rooms, proxies and
somebody to track. An administrator's tap on a step opens the page that does
it; everyone else can read it. Once that visit has set a floor up, the
checklist stays until a person or thing is added. **Show the map** skips it
when there is a floor plan. See [Edit](edit.md) and
[positioning](positioning.md).

The floor plan with every tracked thing drawn as an avatar in its own colour, the
same colour as its row in the list. Click a thing (row or avatar) to
focus it: the map zooms to its room, the other things fade and lose their names,
it is drawn on top with a halo, the panel switches to its
floor, and the side panel shows its room, spot, floor, how long it has been
there, its battery and its timeline. A thing with no fix shows *seen 40s
ago* rather than a blank. **Edit** (administrators) opens the
thing's dialog on the Household page - name, class, colour, photo -
without hunting for it in the list, and two buttons answer the usual
questions: **Where has it been?** and **That's wrong** (see
[below](#where-it-has-been-and-thats-wrong)).

With **Expert** on, the card also has the proxy it is anchored to if any, every
proxy that hears it with the distance, the other floor models, its location
pins, **Release**, a **Confidence** disclosure with the floor odds, spot
shares, estimator telemetry, trust and speed, and (administrators) a **blend
slider** from geometric to fingerprint that sets how this thing's position is
estimated (the two ends are drawn on the map when the fingerprint switch is
on). Click a **proxy**, also with Expert on, and a card says what it is and
what it is doing: its ESPHome release and project version, uptime, how many
things it is hearing, how many adverts it forwarded and ignored (and the IRKs
behind that, where the BLE filter publishes them), its Wi-Fi - with the band,
channel and the 802.11 generation it negotiated, where the proxy publishes
them - its chip and board, and its MACs - the Bluetooth one Bermuda tracks,
the one it talks on (Wi-Fi, or Ethernet on a wired proxy), and the chip's own
where it publishes it. Whatever it publishes is what the card shows.

Two buttons over the map change how it looks. **3D** draws the floor with
depth. **Map look** opens a sheet of switches for the plan image, the labels,
the trails (administrators), the spots and the proxies; in 3D, the walls and
all floors. Labels names the rooms and the things (and whichever proxy you
point at); a room's name sits at its most open point, so an L-shaped room's
label is never in a corner or outside it. Proxies (off by default) draws the
points themselves, which a busy plan is often better without.

With Expert on, the sheet also has signal lines, all lines, the solver's distance
circles, the fingerprint fix, a grid and (with the add-on **PitterPatter: Wi-Fi**)
the Wi-Fi access points and signal map; the map has its scale bar and signal key;
and under the floor tabs a countdown says how many seconds until the
next positioning cycle, and falls back to how long ago the last one was
when a cycle is late. For an admin it is also a menu: pick 5 or 10 seconds
to watch something move (or 30 or 60 to go easy on the box) and PitterPatter
refreshes that often for the next 15 minutes, then goes back to the
configured interval by itself; the countdown shows "every 5s" meanwhile, and
picking "normal" ends it early. The menu also says how long the last cycle
took. A faster refresh does not make the rooms or floors jumpier: their
smoothing and hold timers run on seconds, not cycles, so three 5 s cycles
move them as far as one 15 s cycle did.

The map follows the theme: on a dark one the floor plan is inverted, so a
drawing that is black on white becomes white on black, and the labels take
a dark plate. Nothing to set - it reads the page's own background.

**Heard, late, away.** A thing moves through three states, each with its
own timer on the [Tuning](tuning.md) page:

| State | When | On the map | In the list |
| --- | --- | --- | --- |
| Heard | a fix this cycle | drawn plainly | plainly, with how long it has been there |
| Late | nothing heard for `stale_after_secs` (2 min) | a ghost: faint, dashed, *3m ago* under it | an hourglass badge and when it was last heard |
| Away | nothing heard for `away_after_secs` (15 min) | gone after `position_timeout` (5 min) | faded, a ghost badge, *since* when and where it was last seen |

A sighting is remembered across restarts, and a thing that went quiet
before PitterPatter last started is dated from the position history, so *since*
survives an update rather than resetting to it. That holds however many
restarts it has been quiet through: a thing's last sighting stays in the
saved state until it is heard again.

**What the other floor models say.** With Expert on, under *Floor*, the focused thing's panel
names the published model, *Standard (published)*, and has a row for each other model that has something to say
about it while it is heard: *3D fit* and *Raw 3D* (floor and room, with `shadow_model` on and
the thing's class in `shadow_classes`) and *Barometer* (a floor, for a thing
with a pressure sensor). A row that differs from the published floor or room is
amber. The names are those of the
[feedback card](recipes.md#which-model-is-right), where you say which is right;
here they are only shown, to everyone who can see the page.

The history sheet of a person or pet has the same rows under its map, and the
marks on it, for the tag that places them, to administrators with Expert on.

For a thing [set to the 3D model](positioning.md#publishing-the-3d-model-for-a-thing)
the two change places: *3D fit (published)* under *Floor*, and a *Standard* row
and mark. When the 3D model could not fit it, *Standard (published)* is followed by
the reason.

The 3D fit has a position too: where PitterPatter would put the thing if the
3D fit were in charge, with the same fingerprint blend, filter and room
rules as the published one. While the thing's panel is open, the map marks it
with a dashed ring round a small cross, in the thing's colour and labelled
*3D fit*. A fainter, smaller cross without a ring, labelled *Raw 3D*, is
the 3D model's spot of this instant on the floor it picks. Nothing smooths it,
so it jumps about, and that is why the two rows can differ. The barometer knows
a floor and no position, so it has no mark. Neither mark can be clicked. When
one is on another floor than the one shown, its row says *its mark is on that
floor's map*. They are on the flat map only, not in the 2.5D picture (of one floor
or of all), and not while history is played back.

**The list floats over the map**, and the focused thing's detail opens as a
panel in the opposite corner rather than pushing the list down - the plan
runs the full width underneath both. Close it with the × or by clicking the
row again.

**On a phone** there is one switch under the header, **Map | Who | Rooms**, and
each view shows one thing. Map has the floor picker and the map, with the
selected thing's details under it. Who and Rooms list the whole house; tapping a
name opens the map on that floor with its details.

**Is it working?** A dot beside the gear is green, or orange with the number of
things that need somebody. It opens a page open to everyone, with the faults
first: a proxy that has gone quiet (shown at once; its repair waits an hour), a
thing not heard for so long that something is wrong (a flat battery, GPS saying
it is home, or a day's silence from a thing that never leaves), a low battery,
an update waiting for a restart or a reload, and a house with no floor plan or
proxies yet. **Show it on the map** goes to the proxy or thing. Below are how
many proxies are working and things heard, **Improve accuracy** when
[PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration)
is installed (administrators), and **Report a problem** and **Copy debug info**.
Proxies heard but not placed on the plan are counted, but do not turn the dot
orange: some are left off on purpose.

**Batteries.** A thing can name its own battery sensor (Things → the thing →
*Battery sensor*; the list offers percentage sensors, the thing's own first).
Its level shows in the focused thing's card, and once it drops to 20 % a
battery badge appears in the bottom corner of its disc - amber, then red at
10 %. It sits apart from the status badge in the top corner because both can
be true at once, and usually are: a tag that has gone quiet because its
battery is dying looks exactly like a thing that has left, until the battery
says why.

A battery at 20 % or less also raises a Repair (Settings → System → Repairs),
which clears itself above 25 %. There is none for a phone, watch, person,
headphones, tablet, laptop, car or robot read from a battery sensor you picked,
which are charged all the time anyway, none while a thing is on its charger,
and none beside the "has not been heard" repair, which quotes the level itself.

A tag that puts its level in its own adverts needs no sensor set: PitterPatter
reads it from the last advert Home Assistant heard and publishes it as
`sensor.<thing>_pitterpatter_battery`, on the thing's device, for automations too.
That covers Holy-IoT tags (byte 8 of their 0x180A service data, sent only in
a scan response, so at least one proxy must scan actively), any tag with
the standard Battery Service (0x180F), and a tag whose iBeacon frame has a
UUID starting `ca77a600`, major 10770 and the level in the top byte of its
minor (the low byte is then its motion slot: 1 still, 2 shake, 3 fall, as on
the collars; 0 says nothing; the frame's last byte is its motion peak, which only
the election log keeps: 32 mg a step when the UUID's last byte, the tag's
layout version, is 2 or more, and 8 mg a step before that). The sensor appears the first time a
level is read and keeps its last value while the tag is out of range. A
Battery sensor set on the thing wins while it has a number to give; when it
goes unavailable, PitterPatter's own is used.

What you see while a thing is late or away is where it *was*; its room and
spot sensors still say the same, because nothing has contradicted them yet.
Every thing PitterPatter knows stays in the list, so a phone that left the house
sits in its owner's group instead of vanishing, and a person whose things
are all away fades with them. `stale_after_secs` also decides which
readings the solver will use at all, so raising it makes PitterPatter patient in
both senses. The dashboard card draws ghosts the same way.

**How long it has been there, and where it has been.** The focused thing's
card says how long it has been where it is - *Pepper's Cafe for 1h 12m, since
2:41 pm*, and when that is a spot, how long it has been in the room around
it too. Below is the **timeline**: the last day as a band, one colour per
room (a spot is the darker shade of its room, a stretch nobody heard it is
hatched), then the stays newest first with their times and lengths. A `+`
means the stay began before the start of what history keeps, so it is at
least that long. Stays come from the position history, which records a
point on every room and spot change.

On a phone the floor picker moves to
a bar under the page. The page opens on the search box (or, with eight things or fewer, a count) and the list; for an
administrator a **+** to add a thing floats at the
bottom right. The map takes about half the screen: the map button beside the
search box, which stays put as the list scrolls, shows and hides it, as does
the button on the map itself. Picking a thing opens it
again, under that thing's details. Editing the floor plan itself is still
a desktop job.

Each row carries the thing's name and floor on the left, with how long it
has been in that room or spot beside the floor (the exact time on hover),
and on the right the room it is in with its Home Assistant area's icon, the
spot underneath.
A small badge on the disc says what is special about it: a location marker
for the thing its owner's location is being read from (combined shapes on
both a phone and the worn watch beside it, while the two place their owner
together; these two with Expert on), an hourglass while
it is late, a ghost once it is away, and a lock on a watch that says it is
locked (off a wrist, so it does not place its owner; the add-on
[PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter-people-apple)
reads that).

In a thing's details, a lock beside the room means it is held there because it
has been still, and a locked door means the door shut with it inside. A door
opened and shut again between two updates is never seen open, so a pet that
slipped out can stay "in" that room. With Expert on, an administrator's **Release** button beside
the room lets go of both, and the next update places the thing afresh. The same
is the `pitterpatter.release` action and each thing's Release button in Home
Assistant ([automation](automation.md#services)).

## Grouped by person

With more than eight things, a **Find a thing** box above the list narrows
it by name or room.

When things have owners (**Belongs to** on the Household page), each person
gets a heading in the list - their picture, their name, and under it where
their own location sensor puts them (with *watch on wrist* while one of
theirs says so) - and a click on the heading folds the
group away. One thing is enough for a section; only a pet - a person
everything of whose is a cat or dog tag - stays a plain row. Those rows -
the cats and the dog - come
next under **Pets**, and the rest follow under **Everything else**.

## Where it has been, and "That's wrong"

For an administrator, the card of a selected thing has two buttons at its top:

- **Where has … been?** colours the plan by where it spent its time
  ([below](#where-it-has-been)), with a choice of the last 6 hours, 24 hours,
  7 days, or **Replay**: a scrubber under the map that moves it along the
  floor over the retention window, with a room band, playback and a
  jump-to-time picker. Press the button again to clear the map.
- **That's wrong** records a [location pin](#location-pins). A robot vacuum
  has **Dock** there instead.

A thing that is away also has **Forget**.

## Location pins

When a thing sits in the wrong place, select it on the Live page, click
**That's wrong** and tap the spot on the map where it really is.
The pin goes down when your finger lifts without moving, so panning or
pinching never places one.

On a phone the same button fills the screen with the plan, already zoomed to
your room or the thing's, with a ring fixed at its centre - drag the
plan until the ring is on the thing, or tap a room or spot chip to jump
there, and press **Pin … here**. With more than one floor, the floor chips
above them change floor when the thing is shown on the wrong one. Your finger never covers the point. The
caption under the ring names the room and spot it is over. **Undo pin** takes
it back.

With Expert on, the result also shows which setting would have put the thing
closest to your pin, with **Apply**.
PitterPatter keeps the solver inputs of the last few minutes for every
thing, so it re-solves those cycles under every blend of geometric fit
and fingerprint match and every reference gain, and shows how far each
lands from your pin and how often it gets the room right. **Apply** on a
row makes those the thing's settings (its blend weight, and a gain
multiplier folded into its learned gain). One pin can overfit, so pin a
thing in two or three rooms. Where the other floors' proxies heard the
thing too, a line under the table says how far the fit would have landed
with them helping, beside this floor's proxies alone. That is a comparison
only: nothing is placed that way yet.

A pin inside a spot is also evidence of being in that spot: a fix is the
weighted blend of the pins and proxies it matched, and the share of that
blend sitting inside the spot counts the way a proxy on the spot does - but
only for a thing whose own fix is on or beside that spot, since pins are
shared by a class and a cat across the room still matches the couch's.
This is what gets a cat onto a couch - lying on it, the cat's own body
makes the couch's outlets read about twice too far, while the pins still
match.

A pin uses the readings since the thing last moved, up to 5 minutes, so a longer wait gives a better pin; if it moved too recently the pin is refused until it has held still a bit longer.

A pin keeps the readings as Bermuda gave them, before calibration and
per-thing trims, and applies whatever corrections are in force each time
it is used, so re-running calibration or changing the close-range fade
never leaves a pin describing yesterday's corrections. Pins made before
3.17.7 have the correction then in force divided back out, assumed to be
the one in force now: re-pin a spot that matters if calibration has
changed since.

A pin guides the thing that made it and things of the same class - the
cats share one another's pins, a phone's pin helps the other phones -
and nothing else: a pin records how one device looks from one place, and
a watch on a wrist does not look like a phone in a hand
(`fingerprint_marks_scope`: `own`, `class` or `all`).

With Expert on, a selected thing lists its own pins - which pin, its floor, when it was
placed and over how many cycles - each with a bin to forget it.

A pin for something that never moves - a wallet on its hook, a tag on a
shelf, a dock - can be **kept fresh**: the pin button beside the bin. A kept
pin re-takes its readings at most once an hour, whenever its thing has
sat still for the whole five-minute window, so it follows the house as
furniture, doors and proxies change instead of describing the day it was
placed. The fresh readings are taken only while they still look like the
pin's own (the nearest proxies within about 28% of what they read
last time, and about 65% of what they read when it was first kept, so
nothing walks a pin away an hour at a time): a thing that has been moved, or a spot that changed overnight,
leaves the pin as it was and marks it *readings changed - moved? Re-pin
it*. The mark clears itself when the readings match again; turning keep
fresh off and on again accepts the pin's readings as they are now.

Pins stay, with their samples, in `.storage/pitterpatter_truth`, and do two
more jobs. The add-on
[PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab) shows, for each
thing, how far off its pins land on average and how often the room is right,
with the settings in force. And each pin becomes a fingerprint reference
at the pinned point, in the pinning thing's own scale, so rooms with no
probe nearby get a reference too (`fingerprint_marks` turns that off).

## Where it has been

An administrator's **Where has … been?** button colours the plan by how long
the thing spent in each half-metre square over the last hour, 6 hours, day or
week, blended into a smooth wash: blue for passing through, red for the
longest stay. The note beside
it gives the time on this floor, the longest stay in one square, and the
time on other floors. A reading holds until the next one for at most five
minutes, and a dropout counts for one minute, so a thing that went quiet
does not pile hours onto its last square. History keeps 6 hours by
default; **History kept (hours)** on the Tuning page raises it, up to a
week. Asking for more than is kept says how far back it goes.


## Signal lines

With a thing selected, **Signal lines** (off by default, in Map look with Expert on) draws a line from it
to every proxy the solver used for it this cycle. Each line is green when the
proxy is close and red by ten metres, labelled with the distance, and thicker
for the proxies the solver weighted most. With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md#access-points),
a phone or watch also gets a dashed line to its access point. The thing's
[location pins](live.md#location-pins) carry their numbers while the lines are on.

A key in the bottom-left corner says what the colours mean while the lines
show. The thing's details list the same proxies under **In the solve**: each one's
name, how far it reads the thing, and its share of the weight, the ones that
count most first, with the line's colour beside it.

**All lines** (off by default, with Expert on) draws one line from every thing on the floor
to the proxy that heard it best, without selecting anything, in the same
colours: a glance says which proxy is carrying what, and a proxy with no
lines to it is one the solver is not leaning on. The selected thing still
gets its full set.

## Scale bar

With Expert on, the bottom-left corner of the map has a scale bar, a round length
(1, 2 or 5 metres or feet, or a power of ten of them) that grows and shrinks as
you zoom. A floor with no scale shows an administrator **No scale** there, with
Expert on or off; it opens the Edit page, where the Scale tool sets one.

## Wi-Fi signal

With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md#wi-fi-signal-map), the
**Signal** switch in Map look (admins only, with Expert on) shows how strong the Wi-Fi is
across the floor.

## Property view

**Property**, at the end of the floor tabs, shows the whole house on a map instead of one floor: every floor's rooms over a street map or aerial photo, the outdoor proxies and placed access points, and everyone with a fix, on whichever floor they are. It is the one picture of the house and the garden together.

- **Street** comes through Home Assistant's own map service (2026.10 or later), so the browser only talks to Home Assistant.
- **Aerial** is Esri World Imagery, fetched by the browser straight from Esri. Esri then sees which map tiles are looked at, so it is off until you pick it. The choice is remembered in this browser.

Floors are placed through their anchors (Edit → Anchor), the same registration the stacked 3D view uses. A floor that is not anchored to the others is drawn on its own frame and the page says so.

**Lining up** (admins): until the house has a site, it is drawn at the home location from Settings → System → General, unturned. Press **Line up the house**, drag the plan onto its footprint on the map, turn it with the rotate buttons (15° and 1° steps, about the middle of the house) until the walls match, and **Save**. The site is stored with the layout and restored with layout snapshots. **Cancel** puts it back.

Drag to pan, scroll, pinch or use **+**/**−** to zoom (past the map's last tile level the photo is enlarged), and the house button brings the view back to the house.

## Rooms

The list beside the map (under it on a phone) goes by thing (**Who**) or by
**Rooms**, and the browser remembers which. Rooms is read-only: floors stacked top to bottom, and on each floor a row per room with something going on (alphabetical), then one line naming the empty ones ("Empty: Pepper's Room"; "Nobody:" when the whole floor is empty). A row shows the room's name, its mode if it has one ("Sleep"), the people and pets in it as chips, and icons for why the room is on (Bluetooth, media playing, radar, door held; hover for the name; see [How occupancy works](occupancy.md)). The row's left edge says what kind of on it is: solid for people, faint for pets only, orange (with a tinted row) for a room in a mode. The chips sit under the room's name. It reads the room sensors, so it follows them live.

A person's chip shows their first name (the full name is in the details), and a chip names the spot when the person or pet is in one ("Pepper · Cafe"). A chip's icon is grey while a locked iPhone is what tracks the person: a locked phone is heard less and is less sure than one in use (needs the add-on [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter-people-apple)). With a mouse, hover a chip for a short summary: the room and spot, the floor, and icons for how long they have been in the room (a spot's own time is in brackets after it, "Robin's Room · Bedside Table (8m)"), when they were last heard (and by Bluetooth, Wi-Fi or GPS), how sure PitterPatter is of the room (crosshairs: Confident in green from 70%, Likely in amber from 40%, else Unsure in red; hover it for the percentages) and what tracks them. On a phone, tap the chip: the same summary heads its history, with the percentages written out.

**History.** Tap or click a person's or pet's chip, a room's name (empty ones too) or a floor's name to see the last 24 hours of it as a timeline, newest first. Each move reads like "Sam Great Room → Master Bedroom": the room they came from, then the room they went to, with how long they stayed on the right.

- a person or pet: their details as above; the floor plan about 4 m each way round their photo, which stays in the middle (tap it for a line to each proxy that heard them, greener and thicker the nearer and surer, and how many heard them and how near the nearest is, the plan widening to take in those proxies; tap again to close); a lane for each of their 6 longest rooms over the 24 hours, ending in their time there in all, the rest (and any under 20 minutes) sharing an **Other** lane - tap it for every room, and **Fewer** under them to fold them again - with a line of totals under it (rooms, moves and the longest stay); then each room they were in, when they arrived and how long they stayed ("Not placed" while PitterPatter had no room for them; a gap under two minutes, such as PitterPatter reloading, is left out and the stays either side are joined). The plan shows only while they are placed in a room on a floor that has one; placed by Wi-Fi or GPS, it shows the room with no position. Away, the place reads their GPS zone (or **Away** outside any zone) with how far from home they are under it, and Home Assistant's own map card shows them at their GPS position instead of the plan;
- a room: who was in it, when and for how long, and when its mode began and how long it lasted ("Robin's Room → Sleep", from the mode its occupancy sensor recorded);
- a floor: who was on it, in which room, when and for how long, and its rooms' modes.

Each dot is in the colour the map gives that person's or pet's name, and a mode's dot is amber. The same move made several times in a row, such as a cat going from Alex's Room to the Catwalk again and again, is one row: "12 times since 12:08 AM", with the time there in all on the right. The current stay reads "now" and has a filled dot. On a phone the history comes up from the bottom of the screen; on a wider screen it opens on the right. Close it with the cross, by tapping outside it or with Escape. A pet known only by its tag (no person entity) has no room sensors, so it has no history. It comes from Home Assistant's own history of each person's and pet's room and floor sensors (`sensor.<person>_pitterpatter_person_room` and `_floor`, `sensor.<pet>_pitterpatter_pet_room` and `_floor`) and of each room's PitterPatter occupancy sensor (its `mode` attribute; the mode entity itself where the room has no sensor), so anyone who can open the panel can read it, and it is only there for sensors the recorder keeps. A stay that began before the 24 hours shows from the start of the window.

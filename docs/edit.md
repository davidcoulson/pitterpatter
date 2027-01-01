[PitterPatter](../README.md) › Edit

# Edit

![Edit floor plan: rooms, a spot and proxies on the plan of an invented house, with the floor's details beside it](../img/screenshots/pitterpatter-edit.png)

A room can be linked to a **Home Assistant area** (and a floor to a Home
Assistant floor): pick it on the selected room, or press **Link rooms to
areas** to link every unlinked room on the floor to the area of the same
name. A room is a shape on a plan and an area a grouping of devices, so
they stay separate things, but linked, the room's label and the Live list
show the area's icon (and **Use area name** on the room renames it after
the area, when the two differ), and the sensors of a thing in that room carry
`area_id` (and `floor_id`), so an automation can act on the area itself:

```yaml
action: light.turn_on
target:
  area_id: "{{ state_attr('sensor.alex_pitterpatter_person_location', 'area_id') }}"
```

**The toolbar** shows the tools used every day: Select, Proxy, Room, Spot
and Note, and Scale while the floor has none. Round spot, Scale, mmWave
(with the add-on **PitterPatter: Radar**) and Wi-Fi (with the add-on
**PitterPatter: Wi-Fi**) are under **More tools** (the **⋯** button); the one
in use shows in the toolbar until you go back to Select. A selected item's
card shows its main fields, and the rest are under **More options**. A new
room offers this floor's Home Assistant areas first, and takes the name of
the one you pick.

Administrators also have the **No-go** and **Anchor** tools,
a floor's level, elevation, scale in px/m, election bias and mode label, a
room's mode and timings, and **History**. **Anchor** also shows without it
while a house with two or more floor plans has a floor that does not line up
with the others yet.

What you select opens at the top of the side panel. The set-once parts -
adding a floor, and with them alignment and the save history - are folded
under **Floor setup**, which opens by itself while the Anchor tool is in
use.

A room is moved or reshaped only once it is selected: the first press picks
it, so placing a proxy cannot drag a wall by accident.

**One room at a time:** the focus button next to it lists the floor's rooms.
Pick one and the map zooms to that room and fades the rest of the floor, so
you can place its proxies, spots and sensors without the whole plan in the
way. The room's name then shows in the toolbar; click it, or pick **Whole
floor**, to go back.

**Keys:** **Esc** cancels whatever is in progress. In the middle of a drag
it puts the item, and anything it carried, back where it was; while drawing
it drops the shape; otherwise it returns the tool to Select, then clears the
selection. **Ctrl/Cmd+Z** undoes and **Ctrl/Cmd+Shift+Z** (or **Ctrl+Y**)
redoes, as do the Undo and Redo buttons. **Delete** or **Backspace** removes
what is selected. While drawing, Ctrl/Cmd+Z, Delete and Backspace take back
the last corner instead. None of these fire while you are typing in a field.

**Moving a room** by dragging its body takes its spots along. Hold
**Shift** to take everything inside it as well: proxies, mmWave sensors,
access points and notes. Anchors never move, because they are how the floors
line up. A dashed outline marks where the room started, and dropping it close
to that outline snaps it exactly home.

Changes live in the page until they are saved, by **Save** or by auto-save a
couple of seconds later. With changes still unsaved, switching floor, leaving the Edit
page, or reloading asks first, so a draft is not lost by accident;
**Discard** throws it away on purpose.

**Renaming a floor:** open the floor's menu, press **Rename floor** and type
the new name. It takes effect at once (changes not yet saved are saved
first), and **Undo** renames it back. An empty name, a name another floor
has, and one with a slash are refused. The floor keeps its plan, rooms,
spots, proxies and settings, and so do its marks, signal map, learned habits
and position history. Entity ids and their history stay as they are, so an
id made from the old name keeps it. Your own automations and dashboards that
name the floor, and what Home Assistant's history recorded before, still say
the old name.

The same map as an editor. Place proxies from a searchable list of the
scanners Bermuda knows (a proxy belongs to one floor), drag them, give them
a mount height. A dragged proxy snaps onto a wall within about 25 cm, a few
centimetres inside the room you are dragging it from, and stays on that
side until you pull it well past the wall: a proxy in an outlet or a switch
is part of the wall, and which side it lands on decides which room it
counts for. Hold Alt to place one freely. A proxy's panel also has **Use in
positioning**: off keeps it out of the solve, the floor election, anchoring
and spot evidence while it stays placed (drawn hollow), calibrated and
self-tested - for a proxy that hears fine but reads wrong where it sits
(metal under the counter, a range hood) and keeps dragging the fix its way. Draw rooms, spots and no-go areas as polygons: vertices
drag, edge midpoints add a vertex, right-click removes one. An edge within
7° of horizontal, vertical or 45° snaps exact as you draw or drag a
corner - the preview turns orange when it does - so right angles and cut
corners come out clean without aiming; a corner between two such edges
lands where they cross. Hold Alt to place a corner freely; a wall at any
other angle is never close enough to snap. **Square up** on a selected
room or spot does the same to a shape drawn before. A selected spot also
takes its real size: measure the furniture, type the width (across the
plan) and depth (up the plan) in inches or centimetres, pick the corner to
keep where it is, and **Set size** makes the spot that exact rectangle.
**Make round** makes it a circle of that size instead (an oval if width
and depth differ), around the spot's centre: type the same width and depth
for a tree or a round table. The **Round spot** tool (under More tools)
draws one directly: click the centre, then the edge; the radius shows as
you move. A round spot is stored as an ordinary 16-sided spot, so its
corners drag like any other.
A spot's **On** switch turns it off without deleting it - a Christmas
tree in January: an off spot is drawn faded and dashed here and nowhere
else, positioning ignores it and its spot sensors go away. Switched back on
next December, it is matched again and its sensors come back with the same
entity ids. An automation can do the same with `pitterpatter.update_layout`
(kind `subzones`, changes `off: true`, or `off: null` to switch it back on).
**Proxies on this spot** names the proxies sitting on or against the
furniture (a nightstand, an outlet at each end of a couch): when one hears a
thing close by and clearly closer than every proxy not on the spot, that
counts as the thing being on the spot, however wide the position estimate
is. Its weight fades as the reading grows (full within
1.2 m, none from 2 m) and as another proxy reads nearly as close, so being
the nearest proxy from across the room says nothing; the edges are on the
Tuning page under Spots. **Entry share** overrides the Tuning page's
`subzone_enter_prob` for this spot alone; blank uses it.
Pinch to zoom on a phone or tablet. Set the scale
by measuring a known distance. Give a floor a *level* (0 ground, -1
basement, 1 above) for ordering and an election *bias* (1.15 gives the
ground floor a standing head start; where one number for the whole floor
is too blunt, see [bias fields](positioning.md)). **Show floor bias**
under the floor's settings colours the plan by where its election prior
leans against a neighbouring floor's, at the same place in the house: grey
where the two are even, green where a thing leans to the other floor, red
where it leans to this one. The Basement and the Second Floor are compared
with the floor nearest in level; a floor between two picks either. It
shows the saved layout. A spot belongs to one room: the room under its first
corner (or under its middle, if that corner is outside every room; a round
spot goes by its centre). Save
trims any part that pokes through that room's walls, and a spot dragged
wholly into another room moves to that room. A selected spot can be limited to the thing classes it
takes — pick phone, watch and keys on a bedside table, cat on a cat bed —
and nothing else will be placed there; pick none and it takes anything.
Person also takes a man, a woman or a child, and anything that stands for
a person (their phone or watch, set on the Household page); Pet also takes the dog or the
cat, and Bag also takes a backpack, a purse or luggage — shown outlined in
the picker so the spot's reach is visible.
Undo holds fifty steps. **Adjust rooms** squares
near-rectangles, snaps neighbours to shared walls and removes overlaps
with a live preview. **Auto** next to Discard is on unless you turn it off
(the choice is remembered in the browser): the plan is written a couple of seconds after each
change, once nothing is mid-drag or mid-draw. Every write, by hand or
automatic, keeps a copy of the plan it replaces under History (shown to administrators), and a
change that would break a shape (a spot squashed to a line, say) is never
written quietly: auto-save says so and waits for Save, which asks.
A save sends every floor whole, so before each one the editor checks the
stored plan is still the one it loaded. If another tab, another person or
**Move it there** (a button of the add-on PitterPatter: Lab) changed it meanwhile, auto-save holds
off and Save asks first; **Discard** loads the other copy.

## Colours and scale

A room is coloured from its name unless you pick a colour for it; a spot has a
colour of its own. Both offer Home Assistant's own colour list, so they match
the rest of Home Assistant and follow the theme, or **Custom…** for any colour.

The scale bar sits over the zoom buttons. On a floor with no scale it reads
**No scale**: click it to start the Scale tool.

## A busier plan than the map needs

A plan drawn for a builder carries a tile hatch over every floor, room
names, room dimensions and a title block. PitterPatter draws its own rooms,
proxies and things on top of it, and all that ink competes with them —
badly, on a phone. `tools/clean_floorplan.py` strips a plan down to its
walls and door swings, which is all the map needs behind the rooms you
draw:

```bash
python3 tools/clean_floorplan.py "Ground Floor.jpg" -o "Ground Floor.png"
```

It keeps the image's pixel dimensions, so the floor's scale and everything
already placed on it still line up; upload the result as that floor's plan.
What separates a wall from the rest is mostly weight, so `--thick` is the
knob that matters: raise it if hatch survives, lower it if walls break up.
Two other passes handle what weight cannot: `--diagonal` drops the
45-degree rules that fill an "open to below" area, which are drawn as
heavily as a wall, and `--dashes` drops dashed lines, which mark what is
not built on this storey. Keep the original — every plan is drawn
differently, and this is a one-way trip.

## mmWave sensors

With the add-on [PitterPatter: Radar](https://github.com/davidcoulson/pitterpatter-radar), the **mmWave**
tool places presence sensors that report target coordinates on the plan, and a
room takes a **Presence sensor** and its own **Stays occupied for**.

## Wi-Fi access points

With the add-on [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter/blob/main/addons/pitterpatter_wifi/README.md#access-points),
the **Wi-Fi** tool places the house's access points on the plan.

## Lining the floors up

Each floor is its own drawing, at its own resolution, cropped its own way,
so out of the box PitterPatter has no idea how they stack: it cannot tell
whether a spot on the Second Floor plan is above the foyer or above the
garage. **Anchors** fix that.

Pick points that run straight up through the house and that you can find on
every plan: outside corners, a stair post, a stair opening, a chimney
breast. Avoid interior room corners: interior walls move between storeys,
so the corner of a room upstairs is often not above the corner of the room
below, even when the plans make it look that way. With the **Anchor**
tool, click each one. An anchor lands exactly on a room corner when one is near
(hold Alt to place it freely), which is both easier than aiming and more
accurate. Then switch floor and click the same points in the same order: the
names carry over, so linking a floor is a row of clicks. An anchor is green once
its name exists on another floor, amber while it is on its own, and red if
it disagrees with the rest.

Under the Anchor tool, **Next anchor** says which name the next click takes: a
name another floor is waiting on (the first by default), or **New anchor** for
a point no other floor has yet - the choice holds while you place several.
**not here** beside a name says that point does not exist on this floor (a
post only in the basement), so it is no longer offered; **Not on this
floor** lists those, and a click puts one back. An anchor placed under the wrong
name can be renamed in its panel, or split off with **New anchor**. An anchor only
needs to be on the floors it links: each pair of neighbouring floors wants
three or more shared anchors, and a floor lines up with the one it shares anchors
with.

Two shared anchors line a floor up. Use four to eight, spread across the plan:
the extra ones turn into a check. The **Alignment** card says how closely
the anchors agree ("typically within 8 cm; worst is NE corner at 21 cm"), which
anchor to look at first when they do not, and what scale the anchors themselves
imply. With well-spread anchors that figure is usually better than the single
tape measurement behind the floor's scale, and one button adopts it. The fit
deliberately does not absorb a scale error on its own: floors that lined up
while every distance on one of them stayed 3 % wrong would be worse than
floors that visibly disagree.

An anchor on the wrong corner is the usual mistake, and an easy one: the room
upstairs runs a few metres longer than the room under it, or its wall is set
in from the wall below, and the "same" corner is not the same point. The fit
looks for the smallest set of anchors whose removal leaves the rest agreeing,
sets those aside and names them, rather than letting two bad anchors drag every
good one a metre off. On the plan, a grey ring marks where the *other*
floors put each anchor; an anchor that disagrees is joined to its ring by a red
line, so a wrong corner shows as a long red line rather than a number. Move
the anchor to its ring's corner, or to whatever point really is straight above
- or delete it, which is usually the better answer: an anchor does not have to
exist on every floor, it only links the floors that carry it.
With fewer than five shared anchors nothing can be set aside with any
confidence, which is one more reason to place more than two.

The anchors' scale is only offered when at least four anchors agree with each
other, and only when it differs from the floor's by 1 % or more; below that
the difference is smaller than the anchors' own placement error. A scale read
out of anchors that disagree is noise with two decimals. After adopting it,
re-run [calibration](https://github.com/davidcoulson/pitterpatter-calibration) on that floor.

Anchors cannot give the vertical leg. **Elevation** is how far this floor's
finished floor sits above the ground floor's: the ceiling height below it
plus the floor structure, usually about 30 cm (a foot). Left blank, a storey
is taken as 3 m.

Nothing uses the alignment to move a thing yet. What it does today is put
every contending floor's fix into one frame in the per-cycle telemetry
(`floor_cands[*].house`, metres), so it can be seen whether two floors that
both hear a thing agree on where it is. That is the evidence the next step -
letting a proxy on one floor testify about a position on another - will be
built on.


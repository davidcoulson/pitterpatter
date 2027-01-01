<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/dark_logo.png">
  <img src="img/logo.png" alt="PitterPatter" width="320">
</picture>

# PitterPatter

**Real-time view of where every person, pet and thing is in your home, using your floor plan in Home Assistant.**

PitterPatter listens to the Bluetooth devices around your house (phones,
watches, pet collar tags, key finders) through the small Bluetooth
proxies you may already have, and places each one on a map of your
home. Your automations then know who is in which room, and even on which
spot: the sofa, the bed, the dog basket.

[![Open your Home Assistant instance and show PitterPatter in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidcoulson&repository=pitterpatter&category=Integration)

![The map of an invented house: the ground floor with a person in the kitchen, another on the sofa and a dog in the hall, the list of people and pets beside it, and the dog's card open showing its room, its floor and where it has been](img/screenshots/pitterpatter-map.png)

## What you can do with it

- 🐶 **"Where's the dog?"** Open the map and see her on the bed upstairs.
  The same works for the cat, your phone, your watch or the car keys.
- 💡 **Lights and music that follow you.** Walk into the kitchen and its
  lights come on; leave the study and it goes dark. Music can move from
  room to room with you.
  ([Recipe](docs/recipes.md#lights-follow-a-person-from-room-to-room))
- 🛏️ **Rooms that know who is in them.** Every room gets a sensor that
  says who is inside, people and pets by name. Skip heating empty
  bedrooms, or pause the TV when the last person walks out.
  ([Recipe](docs/recipes.md#nobody-left-in-a-room))
- 🐱 **Keep an eye on the pets.** Count how often each cat visits the
  litter box, and hear about it when the count stops going up.
  ([Recipe](docs/recipes.md#a-cat-at-the-litter-boxes))
- 📱 **"You left your phone at home."** Get a nudge when you've gone out
  with your watch and your phone is still in
  the house, or when your wallet goes quiet, with the room it was last heard
  in.
  ([Recipes](docs/recipes.md#a-phone-left-behind))
- 🗣️ **Just ask.** "Where is Alex?", "Who is in the kitchen?", "Who is
  home?" with Home Assistant's voice assistant.
  ([Voice setup](docs/voice.md#voice-assist))

![The same house by room: each room with the people and pets in it, and the rooms nobody is in listed as empty](img/screenshots/pitterpatter-rooms.png)

## How it works

1. **Bluetooth proxies hear your things.** ESP32 boards running ESPHome
   or Shelly Plus switches and plugs act as Bluetooth proxies, a few per
   floor. Phones, watches and tags are heard by several of them at once.
2. **[Bermuda](https://github.com/agittins/bermuda) turns that into
   distances.** It is a Home Assistant integration that works out how far
   each thing is from each proxy.
3. **PitterPatter puts it on your floor plan.** It turns those distances into a
   position on the map, then decides the floor, the room and the spot, and
   keeps the answer steady so a watch on the line between two rooms
   doesn't flip back and forth.

It doesn't have to rely on Bluetooth alone. Add the motion sensors,
mmWave presence sensors, door contacts and TVs you already have to a room
and PitterPatter counts them too, so a guest without a phone still lights up
the room. (The mmWave sensors need the add-on
[PitterPatter: Radar](#add-ons).)

![A sketch plan of an invented single-floor house with seven rooms. Bluetooth proxies sit in most rooms, motion sensors in the Kitchen, Lounge, Study and Bedroom, a tracking mmWave radar and a presence sensor on the Study wall, a door contact on the Bedroom door, and a TV in the Kitchen whose power draw is used as a sensor. Sam is in the Study, Robin in the Bedroom and Pepper the cat in the Lounge.](docs/images/occupancy-house.svg)

*Bluetooth, mmWave radar, motion sensors, a door and a TV working together:
Sam is in the Study, Robin in the Bedroom and Pepper the cat in the
Lounge. [How occupancy works](docs/occupancy.md) explains it.*

## What you need

- **Home Assistant** with **[Bermuda](https://github.com/agittins/bermuda)**
  installed.
- **At least three Bluetooth proxies on each floor.** More gives better
  answers; one every three to four metres gets you the right room.
- **A floor plan image** for each floor, ideally to scale. A builder's
  plan works.
- **Something to track:** a phone with the Home Assistant app, a watch,
  an iBeacon pet tag, a Tile or a Find My accessory.

That's enough to start. [What you need](docs/install.md#what-you-need)
has the full list, including the one setting each ESPHome proxy needs for
calibration, and why some features want
[the Bermuda fork](https://github.com/davidcoulson/bermuda).

## Get started

1. Install **PitterPatter** from the Marketplace with the button above, or
   **Settings → Marketplace → Add from link** and `davidcoulson/pitterpatter`.
2. Go to **Settings → Devices & Services → Add Integration → PitterPatter**.
3. Open **PitterPatter** in the sidebar. Upload your floor plan, draw your
   rooms and mark where the proxies are.
4. Pick what to track. It shows up on the map a few seconds later.

There's no YAML for PitterPatter itself: everything is set up on its own page
in Home Assistant. Plan on an afternoon for a whole house; most of it is
drawing rooms. [Getting started](docs/getting-started.md) walks through
every step and ends with a first automation.

On Home Assistant 2026.9 or 2026.10, install it through HACS →
**Custom repositories** instead, as an Integration
([details](docs/install.md#installation)).

## A tour of the PitterPatter page

PitterPatter adds its own page to the Home Assistant sidebar, in your theme
and units:

- **[The map](docs/live.md)**: everything on the plan, with each thing's room,
  spot, floor and history. The list beside it (under it on a phone) has people,
  pets and other things; the **Rooms** tab shows every room with who is in it.
- **[Household](docs/things.md)**, from **+** or Settings: add people, pets and
  things, with names, colours and owners.
- **[Is it working?](docs/live.md)**, under Settings: what needs a
  look (a quiet proxy, a low battery, something not heard), with
  **Show it on the map**.
- **Settings** (the gear): [Edit floor plan](docs/edit.md) (draw rooms and
  spots, place proxies and sensors), how the map looks, clearing history, the
  [add-ons](#add-ons), and for administrators an **Advanced** section.
- **Advanced** and **More tools**: [Proxies](docs/proxies.md), [Find My and
  Tiles](docs/bermuda.md) (with everything heard but not tracked),
  [Tuning](docs/tuning.md), and the pages some
  [add-ons](#add-ons) add.

<p>
<img src="img/screenshots/pitterpatter-edit.png" alt="Edit floor plan: the rooms, a spot and the proxies drawn on a floor plan, with the floor's details beside it" width="49%">
<img src="img/screenshots/pitterpatter-household.png" alt="Household: the people, pets and things PitterPatter tracks, and where each one is" width="49%">
</p>

A few more things it does:

- **People, not just phones.** Give each phone, watch or tag an owner and
  PitterPatter places the person by whichever of their things is with them.
- **Steady answers.** Someone asleep on the sofa stays "on the sofa".
- **Teach it.** If something shows up in the wrong place, click where it
  really is and PitterPatter works out better settings for your house.

## How it compares

Other Home Assistant projects do part of this. Bermuda and ESPresense
track Bluetooth devices; Magic Areas and Area Occupancy Detection turn
sensors into room occupancy. PitterPatter does both, on a floor plan, and
leaves what to do about it to your automations. It works alongside them:
it needs Bermuda to hear the devices, and its room sensors can feed Magic
Areas or Area Occupancy Detection.

PitterPatter began as a fork of [BPS](https://github.com/Hogster/BPS) and can
[take over a BPS setup](docs/install.md#upgrading-from-bps-or-bps-improved).
[Where PitterPatter fits](docs/compared.md#next-to-other-room-presence-projects)
has the full side-by-side table.

## Add-ons

PitterPatter works on its own. Nine add-ons add the rest, each its own
integration from its own repository.

| Add-on | What it adds |
|---|---|
| [PitterPatter: People](https://github.com/davidcoulson/pitterpatter-people) | Events when people come, leave and change rooms, GPS for someone the house has lost, and a Slept In sensor for each person |
| [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter-people-apple) | Whether an Apple Watch is worn and an iPhone, iPad or Mac is in use, so the right device speaks for its owner (needs PitterPatter: People) |
| [PitterPatter: Pets](https://github.com/davidcoulson/pitterpatter-pets) | Rules for cats and dogs (outdoors, shut doors), activity points from motion collars, and a Slept In sensor for each pet |
| [PitterPatter: Pets Toybox](https://github.com/davidcoulson/pitterpatter-pets-toybox) | A cat board card, and holiday and away pictures |
| [PitterPatter: Vacuums](https://github.com/davidcoulson/pitterpatter-vacuums) | Roborock vacuums and Ecovacs Deebots on the plan |
| [PitterPatter: Radar](https://github.com/davidcoulson/pitterpatter-radar) | mmWave presence sensors on the plan, and a count of people no tracked thing accounts for |
| [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter-wifi) | With UniFi: a phone on the home Wi-Fi keeps its owner home, a floor hint, and a signal map |
| [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration) | Measures how far each proxy reads long or short, and corrects it |
| [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab) | How steady and accurate positions are, what another setting would do, and where one more proxy would help |

To install one, add its repository in the Marketplace as a custom repository
of the type Integration and download it, restart Home Assistant, then add it
under **Settings → Devices & services**. Add-ons need Home Assistant 2026.10
or newer.

## Docs

| Start | Set up | Improve | Automate |
|---|---|---|---|
| [Getting started](docs/getting-started.md) · [Installing](docs/install.md) · [Hardware](docs/hardware.md) | [Edit](docs/edit.md) · [Things](docs/things.md) · [Bermuda](docs/bermuda.md) · [Proxies](docs/proxies.md) | [Live](docs/live.md) · [Calibration](https://github.com/davidcoulson/pitterpatter-calibration) · [Tuning](docs/tuning.md) · [Lab](https://github.com/davidcoulson/pitterpatter-lab) · [How positioning works](docs/positioning.md) | [Recipes](docs/recipes.md) · [How occupancy works](docs/occupancy.md) · [Sensors, card and services](docs/automation.md) · [Voice](docs/voice.md) |

Also [Where PitterPatter fits](docs/compared.md) and
[Data and development](docs/development.md).

## Built with AI, tested in a real house

PitterPatter was written with [Claude](https://claude.ai) as a coding partner.
Claude wrote most of the code, tests and docs; the author sets the
direction and decides what ships. Every change runs in the author's home
first: more than 100 Bluetooth proxies, 21 rooms on three floors, mmWave
sensors, three robot vacuums, and a mix of people, phones, watches and
seven animals wearing collar tags. Bugs are still bugs, whoever typed
them, so issues and pull requests are welcome.

## Credits

PitterPatter began as a fork of [Hogster/BPS](https://github.com/Hogster/BPS)
via [maxi1134/BPS-improved](https://github.com/maxi1134/BPS-improved).
Thanks to [@Hogster](https://github.com/Hogster) and
[@maxi1134](https://github.com/maxi1134) for the original integration, to
[@agittins](https://github.com/agittins) for
[Bermuda](https://github.com/agittins/bermuda), and to
[Megarushing](https://github.com/Megarushing/bermuda) for the Find My
support in the Bermuda fork. MIT licensed, see [LICENSE](LICENSE).

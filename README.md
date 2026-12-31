<p align="center"><img src="img/logo.png" alt="PitterPatter" width="160"></p>

# PitterPatter

**See who's in which room, on your own floor plan.**

PitterPatter follows people, pets and keys around your home with Bluetooth, inside Home Assistant.

[![Open your Home Assistant instance and show PitterPatter in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidcoulson&repository=pitterpatter&category=Integration)

<!-- Screenshot to add: the map on an invented house: a pet in the kitchen, a person in the study, a second person on the landing, one card open. -->

- **Where is everyone?** A live map, and a room sensor for each person and pet.
- **A home that follows you.** Lights, music and heating that know which room is in use.
- **Yours and local.** Runs inside Home Assistant on inexpensive Bluetooth proxies. Positioning runs locally inside Home Assistant.

## Install

1. Install **PitterPatter** from the Marketplace with the button above, then restart Home Assistant.
2. Add it under **Settings → Devices & services → Add integration → PitterPatter**.
3. Open **PitterPatter** in the sidebar and follow the four steps: upload a floor plan, draw the rooms, mark the proxies, pick what to track.

You need at least three Bluetooth proxies on each floor and the [Bermuda](https://github.com/agittins/bermuda) integration. There is no YAML for PitterPatter itself; plan on an afternoon for a whole house, most of it drawing rooms. [Getting started](docs/start/getting-started.md) walks through every step. On Home Assistant 2026.9 or 2026.10, install through HACS → **Custom repositories** instead ([details](docs/start/install.md#installation)). Coming from Sextant? See [Coming from Sextant](docs/from-sextant.md).

## What you can do with it

- 🐶 **"Where's the dog?"** Open the map and see her on the bed upstairs.
  The same works for the cat, your phone, your watch or the car keys.
- 💡 **Lights and music that follow you.** Walk into the kitchen and its
  lights come on; leave the study and it goes dark. Music can move from
  room to room with you.
  ([Recipe](docs/automate/recipes.md#lights-follow-a-person-from-room-to-room))
- 🛏️ **Rooms that know who is in them.** Every room gets a sensor that
  says who is inside, people and pets by name. Skip heating empty
  bedrooms, or pause the TV when the last person walks out.
  ([Recipe](docs/automate/recipes.md#nobody-left-in-a-room))
- 🐱 **Keep an eye on the pets.** Count how often each cat visits the
  litter box, and hear about it when the count stops going up.
  ([Recipe](docs/automate/recipes.md#a-cat-at-the-litter-boxes))
- 📱 **"You left your phone at home."** Get a nudge when you've gone out
  with your watch and your phone is still in
  the house, or when your wallet goes quiet, with the room it was last heard
  in.
  ([Recipes](docs/automate/recipes.md#a-phone-left-behind))
- 🗣️ **Just ask.** "Where is Alex?", "Who is in the kitchen?", "Who is
  home?" with Home Assistant's voice assistant.
  ([Voice setup](docs/use/voice.md#voice-assist))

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
the room. (The mmWave sensors need the extra
[PitterPatter: Radar](#extras).)

![A sketch plan of an invented single-floor house with seven rooms. Bluetooth proxies sit in most rooms, motion sensors in the Kitchen, Lounge, Study and Bedroom, a tracking mmWave radar and a presence sensor on the Study wall, a door contact on the Bedroom door, and a TV in the Kitchen whose power draw is used as a sensor. Sam is in the Study, Robin in the Bedroom and Pepper the cat in the Lounge.](docs/images/occupancy-house.svg)

*Bluetooth, mmWave radar, motion sensors, a door and a TV working together:
Sam is in the Study, Robin in the Bedroom and Pepper the cat in the
Lounge. [How occupancy works](docs/automate/occupancy.md) explains it.*

## What you need

- **Home Assistant** with **[Bermuda](https://github.com/agittins/bermuda)**
  installed.
- **At least three Bluetooth proxies on each floor.** More gives better
  answers; one every three to four metres gets you the right room.
- **A floor plan image** for each floor, ideally to scale. A builder's
  plan works.
- **Something to track:** a phone with the Home Assistant app, a watch,
  an iBeacon pet tag, a Tile or a Find My accessory.

That's enough to start. [What you need](docs/start/install.md#what-you-need)
has the full list, including the one setting each ESPHome proxy needs for
calibration, and why some features want
[the Bermuda fork](https://github.com/davidcoulson/bermuda).

## A tour of the PitterPatter page

PitterPatter adds its own page to the Home Assistant sidebar, in your theme
and units:

- **[The map](docs/use/live.md)**: everything on the plan, with each thing's room,
  spot, floor and history. The list beside it (under it on a phone) goes by
  thing or by **Rooms**: every room at a glance, with who is in it.
- **[Household](docs/use/things.md)**, from **+** or Settings: choose what to track,
  give things names, colours and owners.
- **Settings** (the gear): [Edit floor plan](docs/use/edit.md) (draw rooms and
  spots, place proxies and sensors), [Proxies](docs/use/proxies.md),
  [Find My and Tiles](docs/use/bermuda.md), how the map looks, clearing history,
  the [extras](#extras), and the **Expert** switch.
- **Expert tools**: [Tuning](docs/expert/tuning.md), with Expert on, and the pages
  some [extras](#extras) add.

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
[take over a BPS setup](docs/start/install.md#upgrading-from-bps-or-bps-improved).
[Where PitterPatter fits](docs/start/compared.md#next-to-other-room-presence-projects)
has the full side-by-side table.

## Extras

PitterPatter works on its own. Nine extras add the rest, each its own
integration from its own repository. [One page for each](docs/extras/README.md).

| Extra | What it adds |
|---|---|
| [PitterPatter: People](https://github.com/davidcoulson/pitterpatter-people) | Events when people come, leave and change rooms, GPS for someone the house has lost, and a Slept In sensor |
| [PitterPatter: Apple Devices](https://github.com/davidcoulson/pitterpatter-people-apple) | Whether an Apple Watch is worn and an iPhone, iPad or Mac is in use, so the right device speaks for its owner (needs PitterPatter: People) |
| [PitterPatter: Pets](https://github.com/davidcoulson/pitterpatter-pets) | Rules for cats and dogs (outdoors, shut doors) and activity points from motion collars |
| [PitterPatter: Pets Toybox](https://github.com/davidcoulson/pitterpatter-pets-toybox) | A cat board card, and holiday and away pictures |
| [PitterPatter: Vacuums](https://github.com/davidcoulson/pitterpatter-vacuums) | Roborock vacuums and Ecovacs Deebots on the plan |
| [PitterPatter: Radar](https://github.com/davidcoulson/pitterpatter-radar) | mmWave presence sensors on the plan, and a count of people no tracked thing accounts for |
| [PitterPatter: Wi-Fi](https://github.com/davidcoulson/pitterpatter-wifi) | With UniFi: a phone on the home Wi-Fi keeps its owner home, a floor hint, and a signal map |
| [PitterPatter: Calibration](https://github.com/davidcoulson/pitterpatter-calibration) | Measures how far each proxy reads long or short, and corrects it |
| [PitterPatter: Lab](https://github.com/davidcoulson/pitterpatter-lab) | How steady and accurate positions are, what another setting would do, and where one more proxy would help |

To install one, add its repository in the Marketplace as a custom repository
of the type Integration and download it, restart Home Assistant, then add it
under **Settings → Devices & services**. Extras need Home Assistant 2026.10
or newer ([steps](docs/extras/README.md#installing-an-extra)).

## Docs

Pick by what you are trying to do; [all docs](docs/README.md).

| Start | Use | Automate | Fix | Expert |
|---|---|---|---|---|
| [Installing](docs/start/install.md) · [Getting started](docs/start/getting-started.md) · [Hardware](docs/start/hardware.md) | [The map](docs/use/live.md) · [Edit floor plan](docs/use/edit.md) · [Household](docs/use/things.md) · [Proxies](docs/use/proxies.md) · [Voice](docs/use/voice.md) | [Recipes](docs/automate/recipes.md) · [How occupancy works](docs/automate/occupancy.md) · [Sensors, card and services](docs/automate/automation.md) | [Something is wrong](docs/fix/something-is-wrong.md) | [Tuning](docs/expert/tuning.md) · [How positioning works](docs/expert/positioning.md) |

Also [Extras](docs/extras/README.md), [Where PitterPatter fits](docs/start/compared.md) and [Data and development](docs/contributing/development.md).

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

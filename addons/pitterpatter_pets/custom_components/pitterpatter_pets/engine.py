"""The rules of the pets: cats stay in, a dog's second way outside, what a stretch of motion earns, and where each slept. The walking pet
let out of a shut room is PitterPatter's own step; its setting is here."""
import types

from homeassistant.util import dt as dt_util

from . import pets, sleep
from .link import tuning

# What the "Slept In" sensors are told through (sensor.py), while there are any.
nights = None

TUNING = [
    ("Rooms", "outside_secs", {
        "outside_faint_prox": ((6.0, float, 0.0, 50.0), "Dog outside: heard by at most", "a dog heard by no more than this many proxies, with the nearest at least the distance below away, reads Outside even when its fix lands in a room; 0 turns it off"),
        "outside_faint_m": ((3.0, float, 0.5, 30.0), "Dog outside: nearest at least (m)", "the nearest proxy this far or farther, with few hearing it, is a dog in the garden"),
        "outside_near_m": ((1.5, float, 0.1, 10.0), "Dog inside: nearest within (m)", "a proxy this close means the dog is back in the house"),
    }),
    ("Occupancy", "door_leave_secs", {
        "door_pet_out_secs": ((600.0, float, 0.0, 7200.0), "Walking pet let out of a shut room (s)", "a pet shut in a room is let out once, over this long, its position was out of the room or another floor outvoted the room's on most cycles and its collar moved; a still collar never lets one out; 0 = off"),
    }),
    ("Occupancy", "room_force_max_secs", {
        # Not PitterPatter: People's two: those are there only with that add-on.
        "pet_sleep_start_hour": ((22.0, float, 0.0, 24.0), "Pets' Slept In: night starts (hour)", "the local hour the night starts that the pets' Slept In sensors count; it may wrap past midnight"),
        "pet_sleep_end_hour": ((6.0, float, 0.0, 24.0), "Pets' Slept In: night ends (hour)", "the local hour that night ends; the same as the start = the pets' Slept In off"),
    }),
]


def outside(_hass, _layout, _thing, cls, n_prox, nearest_m):
    """"exempt" (a cat's fix is only ever snapped into the nearest room), a dog's faint signal, or None: no opinion."""
    if cls == "cat":
        return "exempt"
    if cls != "dog" or tuning("outside_faint_prox") <= 0:
        return None
    return pets.faint_signal(n_prox, nearest_m, tuning("outside_faint_prox"), tuning("outside_faint_m"), tuning("outside_near_m"))


def slept(_hass, by_person, places, kept, now) -> dict:
    """The pets' nights so far, which PitterPatter keeps, from ``kept`` and where each is now; and their sensors."""
    tallies = {pet: sleep.sleep_tally(kept.get(pet), place, now, dt_util.get_default_time_zone(),
                                      tuning("pet_sleep_start_hour"), tuning("pet_sleep_end_hour")) for pet, place in places.items()}
    if nights is not None:
        nights.owners(by_person)
        nights.leave(person for person in by_person if person not in places)
        for pet, tally in tallies.items():
            nights.show(pet, *sleep.sleep_state(tally))
    return tallies


# What PitterPatter asks (its api's PET_CALLS, and nights).
SOURCE = types.SimpleNamespace(outside=outside, nights=slept, moved=lambda _thing, *stretch: pets.earned(*stretch))

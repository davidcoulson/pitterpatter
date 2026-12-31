"""The rules of the pets: cats stay in, a dog's second way outside, and what a stretch of motion earns. The walking pet
let out of a shut room is PitterPatter's own step; its setting is here."""
import types

from . import pets
from .link import tuning

TUNING = [
    ("Rooms", "outside_secs", {
        "outside_faint_prox": ((6.0, float, 0.0, 50.0), "Dog outside: heard by at most", "a dog heard by no more than this many proxies, with the nearest at least the distance below away, reads Outside even when its fix lands in a room; 0 turns it off"),
        "outside_faint_m": ((3.0, float, 0.5, 30.0), "Dog outside: nearest at least (m)", "the nearest proxy this far or farther, with few hearing it, is a dog in the garden"),
        "outside_near_m": ((1.5, float, 0.1, 10.0), "Dog inside: nearest within (m)", "a proxy this close means the dog is back in the house"),
    }),
    ("Occupancy", "door_leave_secs", {
        "door_pet_out_secs": ((600.0, float, 0.0, 7200.0), "Walking pet let out of a shut room (s)", "a pet shut in a room is let out once, over this long, its position was out of the room or another floor outvoted the room's on most cycles and its collar moved; a still collar never lets one out; 0 = off"),
    }),
]


def outside(_hass, _layout, _thing, cls, n_prox, nearest_m):
    """"exempt" (a cat's fix is only ever snapped into the nearest room), a dog's faint signal, or None: no opinion."""
    if cls == "cat":
        return "exempt"
    if cls != "dog" or tuning("outside_faint_prox") <= 0:
        return None
    return pets.faint_signal(n_prox, nearest_m, tuning("outside_faint_prox"), tuning("outside_faint_m"), tuning("outside_near_m"))


# What PitterPatter asks (its api's PET_CALLS).
SOURCE = types.SimpleNamespace(outside=outside, moved=lambda _thing, *stretch: pets.earned(*stretch))

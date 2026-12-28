"""The rules of the pets: cats stay in, a dog's second way outside, a walking pet let out of a shut room (its setting;
the step itself is the core's), and the activity points."""
import types
from importlib import import_module

from . import activity as activity_mod
from . import hooks as hooks_mod
from . import pets

TUNING = [
    ("Rooms", "outside_secs", {
        # A dog's second way out (see pets.faint_signal): heard by no more than
        # outside_faint_prox proxies with the nearest outside_faint_m or more
        # away, for outside_secs, reads "Outside" even when the fix lands in a
        # room; back inside once a proxy is within outside_near_m. 0 proxies = off.
        "outside_faint_prox": ((6.0, float, 0.0, 50.0), "Dog outside: heard by at most", "a dog heard by no more than this many proxies, with the nearest at least the distance below away, reads Outside even when its fix lands in a room; 0 turns it off"),
        "outside_faint_m": ((3.0, float, 0.5, 30.0), "Dog outside: nearest at least (m)", "the nearest proxy this far or farther, with few hearing it, is a dog in the garden"),
        "outside_near_m": ((1.5, float, 0.1, 10.0), "Dog inside: nearest within (m)", "a proxy this close means the dog is back in the house"),
    }),
    ("Occupancy", "door_leave_secs", {
        # A pet shut in a room is let out once, over this long, its dot was out of the room or its floor
        # outvoted by the floor margin on most cycles (DOOR_PET_OUT_SHARE) and its collar moved: a cat
        # walking about is not shut in a room the evidence keeps leaving. Socks, 2026-12-19 10:40: put
        # in Eilee's Room on a 0.03 floor lead three minutes before its door shut, he walked about the
        # Sewing Room below for 58 minutes, held there by every brief read back inside. Over two nights
        # of shut-ins (9) only his two ended sooner (39 and 2 min); a still collar (a cat asleep on the
        # bed, read through the floor) or none never lets one out. 0 is off.
        "door_pet_out_secs": ((600.0, float, 0.0, 7200.0), "Walking pet let out of a shut room (s)", "a pet shut in a room is let out once, over this long, its position was out of the room or another floor outvoted the room's on most cycles and its collar moved; a still collar never lets one out; 0 = off"),
    }),
]

_points: dict = {}   # slug -> {hour start: points} (activity.py)


def _core():
    return import_module(__package__)


def outside(hass, layout, thing, cls, n_prox, nearest_m):
    """"exempt" (a cat's fix is only ever snapped into the nearest room), a dog's faint signal, or None: no opinion."""
    if cls == "cat":
        return "exempt"
    if cls != "dog" or _core()._tuning(layout, "outside_faint_prox") <= 0:
        return None
    return pets.faint_signal(n_prox, nearest_m, _core()._tuning(layout, "outside_faint_prox"),
                             _core()._tuning(layout, "outside_faint_m"), _core()._tuning(layout, "outside_near_m"))


def renamed(old, new) -> None:
    if old in _points and new not in _points:
        _points[new] = _points.pop(old)


def restore(saved) -> None:
    _points.clear()
    _points.update(saved.get("activity") or {})


# Looked up as they are called, as the presence source's are.
SOURCE = types.SimpleNamespace(
    outside=lambda *args: outside(*args), moved=lambda *args: activity_mod.add(_points, *args),
    activity=lambda: {"fast_weight": activity_mod.FAST_WEIGHT, "things": _points}, renamed=lambda *args: renamed(*args),
    forget=lambda thing: _points.pop(thing, None), state=lambda: {"activity": _points}, restore=lambda saved: restore(saved))


def attach(hooks):
    hooks_mod.add(hooks, "pets", "pets", SOURCE)

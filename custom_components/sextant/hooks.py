"""What the groups of rules in this package attach to an engine (EngineState.hooks), and how the core asks them.

A group's hook is handed the layout itself, which holds the Bermuda device ids; an add-on's gets the sections
of it an add-on may see (api.addon_hooks)."""
import asyncio
import copy
import math
from collections.abc import Callable, Mapping

from homeassistant.helpers.json import json_bytes

from . import api
from .const import ADDON_PAYLOAD

# Say of a new kind which of its arguments is the layout: api.LAYOUT_ARGUMENT.
KINDS = ("things", "adjust_fix", "forget", "floor_moved", "floor_factors", "floor_cells", "presence", "payload")


def new() -> dict[str, dict[str, Callable]]:
    """{kind: {owner: function}}, nothing attached."""
    return {kind: {} for kind in KINDS}


def add(hooks: dict, kind: str, owner: str, function: Callable) -> None:
    if kind not in KINDS or owner in hooks[kind]:
        raise ValueError(f"no such hook, or {owner} has it already: {kind}")
    hooks[kind][owner] = function


def not_running(_layout) -> None:
    """The source of things of a group whose add-on is installed but not running: what it places is unknown."""


def no_fields(_what: str) -> dict:
    """The payload of an add-on that gives none, or is not running."""
    return {}


def payload(hooks: dict, what: str) -> dict:
    """The fields of the add-ons in what the pages get (const.ADDON_PAYLOAD), the empty value for one not given, or that
    Home Assistant could not send: it would refuse the whole message for it."""
    found = {}
    for owner, function in hooks["payload"].items():
        if not (fields := ADDON_PAYLOAD.get(owner, {}).get(what)):
            continue
        key, own = ("payload", owner, what), {}
        try:
            own = function(what)
            if not isinstance(own, Mapping):
                raise TypeError("not a mapping of names to values")
            own = {name: own[name] for name in fields if name in own}
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            own = {}
            api._say_failed(key, function, "payload")
        for name, empty in fields.items():
            found[name] = copy.deepcopy(empty)
            if name not in own:
                continue
            try:
                if not isinstance(own[name], (list, type(None)) if empty is None else type(empty)):
                    raise TypeError(f"not a {'list or None' if empty is None else type(empty).__name__}")
                json_bytes(own[name])
                found[name] = own[name]
                api._failing.discard((*key, name))
            except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as above
                api._say_failed((*key, name), function, f"payload field {name}")
    return found


def things(hooks: dict, layout) -> dict[str, bool] | None:
    """Every thing the groups place themselves, and whether it may have sensors now.

    None when a source failed or is not running: its things are then unknown, not gone, and nothing may be deleted on this answer."""
    found, failed = {}, False
    for owner, function in hooks["things"].items():
        if function is not_running:   # no failure to warn of: it may be starting
            failed = True
            continue
        key = ("things", owner)
        try:
            own = function(layout)
            if not isinstance(own, Mapping) or not all(
                    isinstance(thing, str) and thing and isinstance(placeable, bool) for thing, placeable in own.items()):
                raise TypeError("not a mapping of names to bools")
            for thing, placeable in own.items():
                found[thing] = found.get(thing, False) or placeable
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, "source of things")
            failed = True
    return None if failed else found


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def adjusted_fix(hooks: dict, entity: str, floor: str, layout) -> dict | None:
    """Where a group places a thing instead of its own fix: {"cords": (x, y), "conf", "by": who says so}, or None.

    The first answer wins, in the order attached; one that fails, or answers no usable point, is as if it had none."""
    for owner, function in hooks["adjust_fix"].items():
        key = ("adjust_fix", owner, entity)   # as in floor_factors
        try:
            answer = function(entity, floor, layout)
            if answer is not None:
                cords, conf, by = answer["cords"], answer["conf"], answer["by"]
                if not isinstance(cords, (tuple, list)):
                    raise TypeError("cords is no tuple or list")
                x, y = cords
                if not (_number(x) and _number(y) and _number(conf) and 0 <= conf <= 1 and isinstance(by, str) and by):
                    raise TypeError("not a finite point, a confidence from 0 to 1 and a name")
                answer = {"cords": (x, y), "conf": conf, "by": by}
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, "fix adjuster")
            continue
        if answer is not None:
            return answer
    return None


def floor_factors(hooks: dict, entity: str, layout, floors: list[str]) -> dict[str, float]:
    """{floor: what a thing's election score there is multiplied by}: the groups' factors multiplied, 1.0 where none has one.

    A source that fails, or gives any floor something other than a finite number from 0 up, counts for no floor."""
    factors = dict.fromkeys(floors, 1.0)
    for owner, function in hooks["floor_factors"].items():
        key = ("floor_factors", owner, entity)   # one thing it fails for is no news each time another works
        try:
            own = function(entity, layout, floors)
            if not isinstance(own, Mapping) or not all(_number(factor) and factor >= 0 for factor in own.values()):
                raise TypeError("not a mapping of floors to finite numbers from 0 up")
            factors = {floor: factor * own.get(floor, 1.0) for floor, factor in factors.items()}
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, "floor factors")
    return factors


def _tell(hooks: dict, kind: str, what: str) -> None:
    """Call every function of a kind, also after one that fails."""
    for owner, function in hooks[kind].items():
        key = (kind, owner)
        try:
            function(what)
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, f"{kind} hook")


def forget(hooks: dict, entity: str) -> None:
    """A thing is forgotten on purpose: its last sighting goes too."""
    _tell(hooks, "forget", entity)


def floor_moved(hooks: dict, floor: str) -> None:
    """A floor has a new plan frame: what was held in the old one is no use. Called under the frame lock."""
    _tell(hooks, "floor_moved", floor)

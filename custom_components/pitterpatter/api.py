"""What an add-on integration gets of PitterPatter: the object in hass.data["pitterpatter"]["api"].

An add-on imports nothing from this package and fetches the object each time it needs something, so
pitterpatter.reload_code never leaves it holding old code. INTERFACE goes up when something here changes meaning.
"""
import asyncio
import copy
import functools
import json
import logging
import math
import time
import types
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from importlib import import_module

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_register_admin_service

from . import activity, calibration, election_log, history, person_log, runtime, tuning_page, wifi, world
from .const import (
    LOG_ROOT,
    ADDON_COMMANDS, ADDON_NAMES, ADDON_RADAR, ADDON_SECTIONS, ADDON_SERVICES, DOMAIN, FAMILY, GROUP_TAPS, HANDED_OVER, PLACED_FIELDS,
    SHARED_SECTIONS)
from .storage import LAYOUT_LOCK, get_layout, get_layout_for_edit, get_layout_version, load_truth, save_layout

_LOGGER = logging.getLogger(__name__)

INTERFACE = 1
# Not inside hass.data["pitterpatter"], which reload_code drops whole: this key is on _reset_runtime_state's keep list.
AFTER_CYCLE = "pitterpatter_after_cycle"
# {"commands": {name: (key, handler)}, "services": the same, "window": {key: snapshot},
# "hooks": {(kind, add-on): (key, function)}, "tuning": {add-on: (key, blocks)}}, on that keep list too.
REGISTERED = "pitterpatter_registered"
# What an add-on may put in a floor's stamp, which goes with the layout to every browser.
REASON_MAX = 500     # characters of a revert's reason
SELFTEST_MAX = 4096  # characters of a revert's verdict as JSON; the core's own is under 400
SOURCE_MAX = 500       # characters of an automatic pin's source: its prefix and its radars' names
# What a calibration service answers with no handler of PitterPatter: Calibration's.
NO_CALIBRATION = "PitterPatter: Calibration is not installed, or not running"
# The fields of each service an add-on may answer: fixed here, as its name is (const.ADDON_SERVICES).
_SERVICE_SCHEMAS = {
    "start_calibration": vol.Schema({
        vol.Required("floor"): cv.string,
        vol.Optional("duration", default=600): vol.All(vol.Coerce(int), vol.Range(min=60, max=3600)),
    }),
    "cancel_calibration": vol.Schema({}),
    "apply_corrections": vol.Schema({vol.Optional("floor"): cv.string}),
    "reset_corrections": vol.Schema({vol.Optional("floor"): cv.string}),
    "set_auto_calibration": vol.Schema({vol.Required("enabled"): cv.boolean}),
}
PRESENCE_CALLS = ("begin", "clients", "word", "learn", "sample", "state", "restore", "save")
PEOPLE_CALLS = ("begin", "evidence", "ask", "told", "unknown", "rest", "events", "state", "restore")
ADVERT_CALLS = ("worn", "in_use", "attributes")
PET_CALLS = ("outside", "moved")
# The kinds of hook that are an object, and the calls each has.
OBJECTS = {"presence": PRESENCE_CALLS, "people": PEOPLE_CALLS, "adverts": ADVERT_CALLS, "pets": PET_CALLS}
# What placed() gives of a row, with the add-on's own fields.
_ROW_FIELDS = ("cords", "raw", "zone", "sub_zone", "floor", "updated")
# The keys of the callbacks that failed on their last call, each warned about already.
_failing = set()


def _core():
    """The integration module (pitterpatter/__init__), imported lazily: it imports us."""
    return import_module(__package__)


@world.reads("entries.addon", default=False)
def addon_owns(hass, domain: str) -> bool:
    """Whether an add-on has taken over its sensors: it has a config entry, disabled or not.

    When that is removed the core reloads itself and makes the sensors again (async_setup_entry)."""
    entries = getattr(getattr(hass, "config_entries", None), "async_entries", None)
    return entries is not None and bool(entries(domain))


def in_force(hass, addon: str) -> bool:
    """Whether what this add-on registered counts: it has a group of rules, and a config entry."""
    return addon in HANDED_OVER and addon_owns(hass, addon)


class PitterPatterApi:
    """Version 1 of the interface."""

    interface = INTERFACE

    def __init__(self, hass):
        self._hass = hass
        self.release: str = _core()._CODE_VERSION
        self._taps = {}   # (kind, name) -> (function, that function tapped)

    def pet_activity(self) -> dict:
        """Each classed thing's class, owner and activity points by hour, as copies.

        No things until the layout is loaded, which at a restart is when Home Assistant has started."""
        layout = get_layout(self._hass)
        if not isinstance(layout, dict):   # a fresh install's is an empty list
            layout = {}
        owners = layout.get("thing_owners") or {}
        points = _core()._cat_activity
        return {"fast_weight": activity.FAST_WEIGHT,
                "things": {slug: {"class": cls, "owner": owners.get(slug), "buckets": dict(points.get(slug) or {})}
                           for slug, cls in (layout.get("thing_classes") or {}).items()}}

    def after_cycle(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Call ``callback`` after every pass of the positioning loop in which PitterPatter publishes its own sensors, a
        pass with too little to solve included, until the returned remover is called.

        It is a plain function and a quick one: it runs inside the positioning pass, which waits for it, and an
        ``async def`` would never run. It stays registered across a reload of PitterPatter, so in it fetch
        hass.data["pitterpatter"]["api"] each time (it is always there then) rather than keep the object, and call
        the remover when your config entry unloads: ``entry.async_on_unload(api.after_cycle(callback))``."""
        callbacks = self._hass.data.setdefault(AFTER_CYCLE, {})
        key = object()   # its own, so a remover called twice cannot take out another registration of the same function
        callbacks[key] = callback

        def remove() -> None:
            callbacks.pop(key, None)
            _failing.discard(key)

        return remove

    def register_command(self, name: str, handler: Callable[[HomeAssistant, dict], Awaitable[dict]]) -> Callable[[], None]:
        """Answer this websocket command of the core's (const.ADDON_COMMANDS) until the returned remover is called. The
        core keeps its fields and its administrator check.

        ``handler(hass, msg)`` answers the result. A later registration of the name replaces this one, and like
        after_cycle's it stays across a reload of PitterPatter."""
        forget = self._register("commands", ADDON_COMMANDS, name, handler)

        def remove() -> None:   # nothing answered: Home Assistant refuses an unload callback that answers something true
            forget()

        return remove

    def register_service(self, name: str, handler: Callable[[ServiceCall], Awaitable[None]]) -> Callable[[], None]:
        """Make the service ``pitterpatter.<name>`` (const.ADDON_SERVICES) and answer it, until the returned remover is
        called: the service goes with its last handler. It is for administrators and has the fields the core keeps
        for it (services.yaml). Like a command's handler it stays across a reload of PitterPatter."""
        hass = self._hass
        before = _registered(hass, "services").get(name)
        forget = self._register("services", ADDON_SERVICES, name, handler)

        async def answer(call: ServiceCall) -> None:
            if (current := service(hass, name)) is None:   # taken out by a remover that could not remove the service
                raise HomeAssistantError(NO_CALIBRATION, translation_domain=DOMAIN, translation_key="calibration_not_running")
            await current(call)

        try:
            async_register_admin_service(hass, DOMAIN, name, answer, schema=_SERVICE_SCHEMAS[name])
        except BaseException:
            forget()   # no handler without its service
            if before is not None:   # whose service is still the one there, and whose remover knows this entry
                _registered(hass, "services")[name] = before
            raise

        def remove() -> None:
            if forget():
                hass.services.async_remove(DOMAIN, name)

        return remove

    def _register(self, kind: str, allowed, name, handler) -> Callable[[], bool]:
        if name not in allowed:
            raise ValueError(f"{name} is not one of the {kind} an add-on may answer")
        handlers = _registered(self._hass, kind)
        handlers[name] = entry = (object(), handler)   # its own, as in after_cycle: the same function may come again

        def remove() -> bool:
            """Whether it was still the one registered, and so was taken out."""
            if mine := handlers.get(name) is entry:
                del handlers[name]
            return mine

        return remove

    def register_hook(self, addon: str, kind: str, function: Callable) -> Callable[[], None]:
        """Have the positioning call ``function`` while ``addon`` has a config entry and until the returned remover
        is called: one of each kind (hooks.KINDS) for an add-on, the last registered.

        things(layout) -> {thing: whether it may have sensors now}, every thing the add-on places itself;
        adjust_fix(entity, floor, layout) -> {"cords": (x, y), "conf": 0 to 1, "by": who says so} or None;
        floor_factors(entity, layout, floors) -> {floor: what its score there is multiplied by, from 0 up}, 1 if absent;
        floor_cells(floor) -> how many squares of a signal map a move of its frame drops;
        forget(entity); floor_moved(floor); floor_renamed(old, new); payload(what) -> {field: value} of what the pages get, ``what`` and the
        fields as in const.ADDON_PAYLOAD, of the type there and plain JSON, and to every user. Plain functions and quick ones. ``layout`` has the sections() an add-on may
        see, not copied: read it, never change or keep it.
        "presence" is instead an object with PRESENCE_CALLS, as PresenceSource of PitterPatter: Wi-Fi: it keeps its own signal map, is
        handed by restore() what was learned before it came, and is asked by state() for what is to be kept.

        "people" is an object with PEOPLE_CALLS, as SOURCE in the add-on's __init__.py. Each cycle, in this order:
        begin(hass, layout, by_person, visits, settles): forget who is not in by_person; when ``settles`` (when telling
        events starts) is not the one it has, take it, and ``visits`` as what the events were last told from.
        For each person evidence(hass, layout, person, now) -> {"sources": usable fixes in their order, "ignored":
        [{"entity", "reason"}], "leave_m": metres from home that end the hold, 0 = off, "networks": [(name, since)] of
        their phones}; ask(hass, layout, person, presence, placed, last_heard) -> whether it asked a phone where it is;
        told(person) -> the visit the events last told from, or None; unknown(person): drop that;
        rest(hass, layout, person, (room, floor) or None, is_pet, now): the night. Then events(hass, visits, places, pets, now).
        And state() -> {"sleep", "asked"}, which is saved (a part left out keeps its last), and restore(that): you begin
        serving now, so forget the visits, rooms and pending changes the events were told from; begin() gives the visits.
        "adverts" is an object with ADVERT_CALLS, as SOURCE in its engine.py: worn(hass, thing, max_age) -> bool or None;
        in_use(hass, thing, max_age, tracker) -> bool or None, ``tracker`` the device_tracker of a thing not named after
        its own, else None; attributes(watches, phones, screens, now, before) -> the location sensor's ADVERT_FIELDS.
        "pets" is an object with PET_CALLS, as SOURCE in its engine.py: outside(hass, layout, thing, class, proxies that hear it,
        metres to the nearest or None), for a cat, dog or paw on the ground floor each cycle -> "exempt" (never outside),
        "out", "in" or "between" (counts as outside, as inside, stays as it is), "unread" (cannot say: it stays
        as it is for five minutes, then as None, a cat as "exempt") or None (only the distance rule); moved(thing, when its
        collar was heard before or None, now, shake, fall) -> the points this stretch earns, a plain int or float, or
        None: no more than fast motion all the way, of which activity.MAX_STEP_S count at most. The core keeps the points.
        It may also have nights(hass, by_person, {pet: (room, floor) or None}, {pet: its night so far or None}, now) -> {pet: its
        night now}, once a cycle, with empty ones when nobody owns anything. The core keeps the nights.
        Like after_cycle's it stays across a reload of PitterPatter."""
        if lacks := [n for n in OBJECTS.get(kind, ()) if not callable(getattr(function, n, None))]:
            raise ValueError(f"{'an' if kind == 'adverts' else 'a'} {kind} source also has {lacks}")
        kinds = [known for known in _core().hooks.KINDS if known in LAYOUT_ARGUMENT]
        # Any add-on may keep something under a floor's name; the other hooks are rules the core hands over.
        key = (kind, (_addon if kind == "floor_renamed" else _handed_over)(addon))
        forget = self._register("hooks", {(known, addon) for known in kinds}, key, function)
        return self._synced(forget, key)

    def register_tuning(self, addon: str, blocks: list) -> Callable[[], None]:
        """Put the add-on's settings on the Tuning page and among what pitterpatter.set_tuning takes, until the returned
        remover is called. ``blocks`` is [(group on the page, the setting it follows, ""
        for the start or None, {name: ((default, type, lowest or choices, highest), label, help)})]. A setting there
        is already, the core's or another add-on's, is a ValueError, and nothing is registered.

        A stored value stays in the layout when its setting goes. Like after_cycle's it stays across a reload of PitterPatter."""
        addon, blocks = _handed_over(addon), copy.deepcopy(blocks)
        others = [(other, theirs) for other, theirs in addon_tuning(self._hass) if other != addon]
        spec, page = _core()._tuning_with(others)
        _core()._put_tuning(dict(spec), {group: dict(rows) for group, rows in page.items()}, addon, blocks)
        return self._synced(self._register("tuning", FAMILY[1:], addon, blocks))

    def _synced(self, forget: Callable[[], bool], failing=None) -> Callable[[], None]:
        """The remover of something the core has to be told of, now and when it goes."""
        hass = self._hass
        try:
            sync(hass)
        except Exception:   # the caller gets no remover, so nothing may stay behind
            forget()
            sync(hass)
            raise

        def remove() -> None:
            if forget():
                _failing.difference_update([key for key in _failing if isinstance(key, tuple) and key[:2] == failing])
                sync(hass)

        return remove

    def sync(self) -> None:
        """For api.sync only."""
        _core()._sync_addons(self._hass)

    def tuning(self, name: str):
        """The value in force of this setting."""
        return _core()._tuning(get_layout(self._hass), name)

    def layout_version(self) -> int:
        """Goes up with every save of the layout: what was made of sections() holds until then."""
        return get_layout_version(self._hass)

    def room_polygons(self, floor: str) -> list[tuple]:
        """[(room, its outline as a shapely geometry in the floor's pixels, whether it is a no-go area)] in drawn order.
        Kept until the layout is saved, so it may be asked at every reading."""
        return [(name, polygon, no_go) for name, polygon, _buffer, no_go in
                _core()._floor_zone_polygons(self._hass, self._plan(), "_addon", floor)]

    def room_at(self, floor: str, x: float, y: float) -> str:
        """The room a thing at this point of the floor's plan is given: the one it is in, else one whose wall it is just
        outside, never a no-go area. "unknown" when there is none."""
        return _core().find_zone_for_point(self._hass, self._plan(), "_addon", floor, (x, y))

    def _plan(self) -> list[dict]:
        version = get_layout_version(self._hass)   # first: a save in between, seen from another thread, makes the rooms newer, never older
        return [{"entity": "_addon", "version": version, "data": {"floor": [], **_shown(get_layout(self._hass), ("floor",))}}]

    async def place_thing(self, addon: str, thing: str, floor: str, x: float, y: float, at: float, *, estimator: str,
                          rms_m: float | None, row: dict, location: dict) -> None:
        """Publish where a thing of the add-on's own is, one its "things" hook answers True for now: at this point of the
        floor's plan, out of a no-go area if it is in one, with the core's sensors, history and row for the pages.
        ``at`` is when it was read (time.time()), ``rms_m`` how far it may be off; ``row`` and ``location`` add the
        fields of const.PLACED_FIELDS to its row and to its location sensor."""
        self._places(addon, thing)
        fields = PLACED_FIELDS[addon]
        for what, given in (("row", row), ("location", location)):
            # The row's all: by them it is known as the add-on's, and one left out would stay as it was.
            if (any(name not in fields[what] or not isinstance(value, (str, type(None))) for name, value in given.items())
                    or what == "row" and len(given) != len(fields[what])):
                raise ValueError(f"not what {addon} may add to the {what}: {sorted(given)}")
        await _core().place_thing(
            self._hass, get_layout(self._hass), thing, floor, (_finite(x, "x"), _finite(y, "y")), _finite(at, "at"),
            estimator=estimator, rms_m=None if rms_m is None else _finite(rms_m, "rms_m"), extra=dict(row), location=dict(location))

    def placed(self, addon: str) -> dict[str, dict]:
        """The things the add-on has placed that are still shown, none while it is not running: {thing: its row's cords
        and raw (the point as it was given), zone, sub_zone, floor, updated, and what the add-on added}."""
        own = PLACED_FIELDS[_handed_over(addon)]["row"]
        if self._its_things(addon) is None:   # its last rows are still shown
            return {}
        return {row["ent"]: {name: copy.copy(row.get(name)) for name in (*_ROW_FIELDS, *own)}
                for row in _core().apitricords if any(name in row for name in own)}

    def touch_thing(self, addon: str, thing: str, at: float) -> None:
        """A thing the add-on placed was heard at ``at`` and has not moved."""
        if thing in self.placed(addon) and self._its_things(addon).get(thing):
            _core().touch_thing(thing, _finite(at, "at"))

    async def drop_thing(self, addon: str, thing: str) -> None:
        """A thing the add-on placed is known to be elsewhere: it goes now, not when its position has timed out."""
        if thing in self.placed(addon) and self._its_things(addon).get(thing):
            await _core().drop_thing(self._hass, thing)

    def record_path(self, addon: str, thing: str, floor: str, points: Sequence, since: float, at: float, *,
                    new: bool = False) -> None:
        """Keep the line a thing of the add-on's drew between two reads, ``since`` and ``at``: points (x, y) of the
        floor's plan in order, None where it breaks. Each gets the room and spot a placement there would. ``new``: it
        does not go on from the line before. Call it before the place_thing of the same read."""
        self._places(addon, thing)
        for point in points:
            if point is not None and len(point) != 2:
                raise ValueError("a point of the line is not a pair")   # not which: it may say where somebody is
        points = [None if point is None else (_finite(point[0], "x"), _finite(point[1], "y")) for point in points]
        _core().record_path(self._hass, get_layout(self._hass), thing, floor, points,
                            _finite(since, "since"), _finite(at, "at"), new=new)

    def _places(self, addon: str, thing: str) -> None:
        """A ValueError unless the add-on is running and this is a thing it places: a read may come back after its unload."""
        if not (self._its_things(addon) or {}).get(thing):
            raise ValueError(f"{thing} is not a thing {addon} places now")

    def _its_things(self, addon: str) -> dict | None:
        """What the add-on's "things" hook says now of the vacuums in the layout, None while it is not running."""
        hook, layout = _core()._engine.hooks["things"].get(_handed_over(addon)), get_layout(self._hass)
        if hook is None or (things := hook(layout)) is None:
            return None
        vacuums = _core().robots._vacuum_things(layout)   # not on its word alone: a faulty one could name a phone
        return {thing: places for thing, places in things.items() if thing in vacuums}

    def robot_timeout(self) -> float:
        """Seconds a vacuum's position counts after it was read."""
        return _core()._robot_timeout(get_layout(self._hass))

    def floor_frame(self, floor: str) -> tuple[int, float]:
        """(which plan frame the floor is in, when it last moved): a point from before is in the old one. The first goes
        up with every move, the second is a time.time(), 0 for a floor that has not moved.

        Both are counted from the start of PitterPatter's code and begin again when it is reloaded, so compare them only with
        what the same hass.data["pitterpatter"]["api"] said: of points kept from an earlier one it cannot be told."""
        core = _core()
        return core._frame_epoch.get(floor, 0), core._frame_moved_at.get(floor, 0.0)

    def push(self, *, radar_targets: list | None = None) -> None:
        """Send the open pages what a cycle sends them, now; with ``radar_targets`` those alone. On the event loop."""
        core = _core()
        core.async_dispatcher_send(self._hass, core.SIGNAL_BPS_UPDATE, core._push_payload(self._hass) if radar_targets is None
                                   else {"stamp": time.time(), "radar": True, "radar_targets": radar_targets})

    def sections(self, *names: str) -> dict:
        """Copies of these sections of the layout (const.SHARED_SECTIONS), without the ones it does not have."""
        if other := set(names).difference(SHARED_SECTIONS):
            raise ValueError(f"not a section an add-on may read: {sorted(other)}")
        return copy.deepcopy(_shown(get_layout(self._hass), names))

    async def edit_sections(self, addon: str, change: Callable[[dict], None]) -> None:
        """Change the add-on's own sections of the layout (const.ADDON_SECTIONS): ``change`` gets copies of the ones
        there are, under the layout's lock, and changes that dict. It is a plain function. Nothing is saved when it
        raises or changes nothing, or on a section that is not the add-on's or not plain JSON, a ValueError."""
        if (mine := ADDON_SECTIONS.get(addon)) is None:
            raise ValueError(f"{addon} has no section of the layout")
        async with LAYOUT_LOCK:
            layout = get_layout_for_edit(self._hass)
            if not layout:
                raise ValueError("No PitterPatter data saved yet.")
            before = _shown(layout, mine)
            after = copy.deepcopy(before)
            change(after)
            for name, value in after.items():
                if name not in mine or not isinstance(value, mine[name]):
                    raise ValueError(f"{addon} may not write this as the section {name}")
            try:
                after = json.loads(json.dumps(after, allow_nan=False))
            except (TypeError, RecursionError) as err:
                raise ValueError(f"a section of {addon} is not plain JSON") from err
            if after != before:
                for name in before:
                    del layout[name]
                layout.update(after)
                await save_layout(self._hass, layout)

    def device_trackers(self) -> list:
        """[(entity id, state, attributes)] of the device trackers: read here, it is in a recording too."""
        return world.device_trackers(self._hass)

    def state(self, entity_id: str):
        """An entity's state, or None: read here, it is in a recording of the positioning too."""
        return world.state(self._hass, entity_id)

    def tap(self, kind: str, name: str, function: Callable, **how) -> Callable:
        """``function(hass, ...)`` as the cycle recorder follows it: ``kind`` is "tick" (a pass of a loop), "pushes" (a
        call from outside) or "reads" (what it reads of Home Assistant; ``how`` as in world.reads). ``name`` is one a
        group had, which old recordings know it by, or begins with the add-on's domain and a dot.

        Fetch it here for each call, ``await api.tap("tick", "robot", robot)(hass)``: it is made once, and one that
        was kept would record nothing after a reload of PitterPatter's code."""
        if kind not in _TAPS:
            raise ValueError(f"no such tap: {kind}")
        known, made = self._taps.get((kind, name), (None, None))
        if known is not function:
            if name not in GROUP_TAPS and not name.startswith(tuple(f"{addon}." for addon in FAMILY[1:])):
                raise ValueError(f"{name} is not a tap of a group, nor named after an add-on")
            getattr(world, _TAPS[kind]).pop(name, None)   # the one before a reload of the add-on
            made = getattr(world, kind)(name, **how)(function)
            self._taps[kind, name] = function, made
        return made

    def range_window_source(self, snapshot: Callable[[], dict[str, list[float]]]) -> Callable[[], None]:
        """Give the self-test its samples, until the returned remover is called: ``snapshot()`` answers
        {"tx|rx": [metres, ...]}, the ranges between the proxies, as copies.

        It is a plain function and a quick one: it runs on the event loop. The newest source is the one asked, and
        like after_cycle's it stays across a reload of PitterPatter."""
        sources = _registered(self._hass, "window")
        key = object()   # as in after_cycle
        sources[key] = snapshot

        def remove() -> None:
            sources.pop(key, None)
            _failing.discard(key)

        return remove

    # --- PitterPatter: Lab ------------------------------------------------------------

    def thing_heights(self) -> dict:
        """How high each thing is carried, in metres: {"things": {slug: height}, "other": every other thing's}."""
        core, layout = _core(), get_layout(self._hass)
        layout = layout if isinstance(layout, dict) else {}
        slugs = {*(layout.get("thing_heights") or {}), *(s for s, kind in (layout.get("thing_classes") or {}).items() if kind == "robot")}
        return {"things": {s: core._thing_height(layout, s) for s in slugs}, "other": core._thing_height(layout)}

    def log_rows(self, since: float) -> Iterable[dict]:
        """The election log's rows from this time on, one at a time; call it in the event loop, and read them in the
        executor. Never the lines between them: the settings, which hold the layout with the things' ids, and people's answers."""
        rows = election_log.iter_rows(election_log.get(self._hass).dirpath, since)
        return (row for row in rows if not any(head in row for head in (*election_log._HEADS, "answer")))

    async def placement_evidence(self) -> dict:
        """What says how well the proxies are placed. ValueError without a floor plan.

        {"selftest": the self-test's answer, "unplaced" and "ignored": [proxy, ...], "pins": [{"entity", "floor", "x",
        "y", "error_m"}, ...], "tracks": {slug: its positions}, "pairs": [(tx, rx, true metres, [measured, ...]), ...],
        "room_log": the people's rooms as {"t", "p", "place"}, oldest first}. Reading room_log reads files: in the executor."""
        hass, core, ws = self._hass, _core(), import_module(f"{__package__}.ws")
        layout = get_layout(hass)
        if not isinstance(layout, dict) or not layout.get("floor"):
            raise ValueError("No floor plan yet: add a floor and place proxies first")
        samples = core._range_samples(hass)
        selftest = await hass.async_add_executor_job(core.run_selftest, hass, samples)
        unplaced = ws._unplaced_scanners(hass, layout)
        # shortcut: every request reads the person log's whole window, in the executor with the rest: about 30,000 lines
        # (12 MB) a person for 48 hours at a six-second cycle, some 3 s for twelve; keep a sum per hour file if that gets slow.
        since = time.time() - core._tuning(layout, "person_log_hours") * 3600.0
        # Pins re-solved at the geometric fit alone, one cheap solve each, as truth/health does.
        pins = []
        for mark in list((await load_truth(hass)).get("marks", [])):
            rows = await ws._evaluate_mark(hass, core, mark, weights=(0.0,), gains=(1.0,))
            if rows and rows[0].get("mean_m") is not None:
                pins.append({"entity": mark["entity"], "floor": mark["floor"], "x": mark["x"], "y": mark["y"], "error_m": rows[0]["mean_m"]})
        hist, now = core.get_position_history(hass), time.time()
        wins = {ent: win[0] for ent in core._truth_buffer.entities() if (win := hist.window(ent, 0.0, now))}

        def measured() -> list:
            # The solver scales a proxy's distances by its correction, so the noise is judged on corrected ones.
            # True distances from the plan: a calibration run's own receiver map is
            # empty after a restart with Auto off, and one floor after a manual run.
            fade, truth = core._close_fade_params(layout), {"receivers": calibration._build_receiver_map(layout)}
            corrections = {str(r.get("entity_id")): r.get("correction") for f in layout["floor"] for r in f.get("receivers") or []
                           if isinstance(r.get("cords"), dict) and r["cords"].get("x") is not None and r["cords"].get("y") is not None}
            pairs = []
            for key, ranges in samples.items():
                tx, _, rx = key.partition("|")
                if true_m := calibration._true_distance_m(truth, tx, rx):
                    corr = corrections.get(rx)
                    k = float(corr) if isinstance(corr, (int, float)) and corr > 0 else 1.0
                    pairs.append((tx, rx, true_m, [v * core._close_range_correction(k, v, layout, fade) for v in ranges]))
            return pairs

        log = person_log.rows(hass.config.path(LOG_ROOT, person_log.LOG_DIRNAME), since)
        return {"selftest": selftest, "unplaced": unplaced, "ignored": ws._ignored_scanner_rows(hass, layout), "pins": pins,
                "tracks": {ent: history._PointView(w, 0, len(w.t)) for ent, w in wins.items()},
                "pairs": await hass.async_add_executor_job(measured),
                "room_log": ({k: row[k] for k in ("t", "p", "place") if k in row} for row in log)}

    def proxies(self) -> dict:
        """The placed proxies of each floor and what a calibration run needs of them, as copies: x and y in the
        floor's pixels, scale in pixels to the metre, height in metres. ``version`` is for apply_corrections."""
        layout = get_layout(self._hass)
        if not isinstance(layout, dict):   # a fresh install's is an empty list
            layout = {}
        return {"version": get_layout_version(self._hass), "target": calibration._calibration_target(layout),
                "auto_calibration": bool(layout.get("auto_calibration")),
                "floors": {floor.get("name"): {
                    "scale": float(floor["scale"]) if floor.get("scale") else None,
                    "auto": bool((floor.get("calibration") or {}).get("auto")),
                    "proxies": {str(r["entity_id"]): _proxy(r) for r in floor.get("receivers", []) if r.get("entity_id")}}
                    for floor in layout.get("floor", [])}}

    async def proxy_ranges(self) -> dict:
        """One round of the ranges between the proxies, over every floor: {"source": "ranging" | "dump",
        "pairs": {"tx|rx": [metres, ...]}, "matched": [slug, ...]}. Raises when Bermuda's dump fails."""
        return await calibration.collect_round(self._hass)

    async def apply_corrections(self, floor: str, factors: dict[str, float], *, auto: bool, stats: dict,
                                if_version: int | None = None) -> dict:
        """Store a floor's correction factors where the layout's target says, in the layout or in Bermuda.

        ``stats`` is {"pairs_used", "error_factor_before", "error_factor_after"}. Answers {"updated": int,
        "restart": [slug, ...], "stale": bool}. ``restart`` names the proxies whose offsets in Bermuda changed:
        drop the ranges they heard before. Stale: the layout is no longer ``if_version``, and nothing was written.
        A factor that is not a number from calibration.CORRECTION_MIN to calibration.CORRECTION_MAX, the range a
        solve of the core's is kept to, is a ValueError, and so is an ``auto`` or a ``stats`` of another shape:
        nothing is written. The factors are stored as floats."""
        factors = dict(factors)   # ours from here: the caller's may change while this waits for the lock
        low, high = calibration.CORRECTION_MIN, calibration.CORRECTION_MAX
        for slug, factor in factors.items():
            # Written so that a NaN fails it, and an int too large for a float is never converted.
            if isinstance(factor, bool) or not isinstance(factor, (int, float)) or not low <= factor <= high:
                raise ValueError(f"The correction for proxy {slug} is not a number from {low} to {high}: {factor!r}")
            factors[slug] = float(factor)   # a float of our own, not the caller's object
        if not isinstance(auto, bool):
            raise ValueError(f"auto is not true or false: {auto!r}")
        if not isinstance(stats, Mapping) or set(stats) != set(_STATS):
            raise ValueError(f"stats is not the three of {', '.join(_STATS)}")
        pairs = stats["pairs_used"]
        if isinstance(pairs, bool) or not isinstance(pairs, int) or pairs < 0:
            raise ValueError(f"pairs_used is not a count: {pairs!r}")
        stats = {"pairs_used": int(pairs), **{key: _finite(stats[key], key) for key in _STATS[1:]}}
        async with LAYOUT_LOCK:
            if if_version is not None and if_version != get_layout_version(self._hass):
                return {"updated": 0, "restart": [], "stale": True}
            layout = get_layout_for_edit(self._hass)
            if not layout:
                raise ValueError("No PitterPatter data saved.")
            stored = calibration._find_floor(layout, floor)
            if stored is None:
                raise ValueError(f'Floor "{floor}" no longer exists.')
            updated, restart = await calibration._write_floor_corrections(
                self._hass, layout, stored, {**stats, "receivers": factors}, auto=auto)
            return {"updated": updated, "restart": restart, "stale": False}

    async def revert_corrections(self, floor: str, *, reason: str, selftest: dict | None = None,
                                 if_version: int | None = None) -> dict[str, float]:
        """Take out the factors of a floor an automatic run last stored on, and keep why with it: what was removed.
        That is every factor on the floor, one set by hand before that run too: the stamp is the floor's.

        A proxy left out of calibration keeps its own. Nothing is removed or written, and the answer is {}, when the
        floor's corrections are not an automatic run's (set by hand since, or taken out already) or the layout is no
        longer ``if_version``. ``reason`` is at most REASON_MAX characters, and ``selftest`` plain JSON values of at
        most SELFTEST_MAX characters: anything else is a ValueError."""
        if not isinstance(reason, str) or len(reason) > REASON_MAX:
            raise ValueError(f"reason is not a text of at most {REASON_MAX} characters")
        if selftest is not None:
            try:
                if not isinstance(selftest, dict):
                    raise TypeError
                text = json.dumps(selftest, allow_nan=False)
                if len(text) > SELFTEST_MAX:
                    raise ValueError
                selftest = json.loads(text)   # the copy that is stored
            except (TypeError, ValueError, RecursionError):
                raise ValueError(f"selftest is not plain JSON values of at most {SELFTEST_MAX} characters") from None
        return await calibration.revert_floor_corrections(self._hass, floor, reason, selftest, if_version)

    async def reset_corrections(self, floor: str) -> int:
        """Remove this floor's corrections, the offsets PitterPatter wrote into Bermuda too: how many. A proxy with ``calibrate`` false keeps its own."""
        return await calibration.reset_corrections(self._hass, floor)

    async def set_auto_flag(self, enabled: bool) -> None:
        """Store whether calibration runs by itself. It starts and stops nothing."""
        async with LAYOUT_LOCK:
            layout = get_layout_for_edit(self._hass)
            if not layout:
                raise ValueError("No PitterPatter data saved yet.")
            if bool(layout.get("auto_calibration")) != bool(enabled):
                layout["auto_calibration"] = bool(enabled)
                await save_layout(self._hass, layout)

    async def selftest(self, samples: dict[str, list[float]], corrections: dict[str, float] | None = None,
                       floors: Iterable[str] | None = None) -> dict:
        """How far each proxy lands from its place when the others locate it, with these factors over the stored
        ones. It runs in another thread, so ``samples`` ({"tx|rx": [metres, ...]}) must be a copy."""
        return await self._hass.async_add_executor_job(_core().run_selftest, self._hass, samples, corrections, floors)

    async def truth_errors(self, floor: str, candidates: dict[str, dict[str, float]]) -> dict | None:
        """How far this floor's pins land under each named set of factors: {"marks": int, "<name>_m": metres, ...},
        or None with no pin to score."""
        marks = [m for m in (await load_truth(self._hass)).get("marks", []) if m.get("floor") == floor]
        if not marks:
            return None
        return await self._hass.async_add_executor_job(
            _core().truth_errors_by_corrections, get_layout(self._hass), marks, floor, candidates)

    # --- for PitterPatter: Radar: its group's way into the positioning --------------

    def fixes(self) -> list[dict]:
        """Each thing's fix of the last positioning cycle, as copies: {"ent", "floor", "raw", "cords", "updated", "speed",
        "robot", "class"}, in the floor's pixels. One from before its floor moved is left out."""
        core, layout = _core(), get_layout(self._hass)
        return [{"ent": r["ent"], "floor": r.get("floor"), "raw": copy.copy(r.get("raw")), "cords": copy.copy(r.get("cords")),
                 "updated": r.get("updated"), "speed": r.get("speed"), "robot": bool(r.get("robot")),
                 "class": core.thing_class(layout, r["ent"])}
                for r in core.apitricords
                if isinstance(r, dict) and (r.get("updated") or 0) > core._frame_moved_at.get(r.get("floor"), 0.0)]

    def room_presence(self, addon: str, rooms: dict) -> None:
        """Which rooms the radars hold occupied, {(floor, room): {"count", "held", "unknown", "pets"}}: published at once.
        Each room has numbers, none below zero, for "count" and "held", or none of the rooms is taken."""
        if rooms or addon != ADDON_RADAR:   # no rooms is taken back after its entry has gone, as its removal does
            _radar(self._hass, addon)
        rooms = {key: dict(seen) for key, seen in rooms.items()}
        for seen in rooms.values():
            for name in ("count", "held", "unknown", "pets"):
                if _finite(seen.get(name, None if name in ("count", "held") else 0), name) < 0:
                    raise ValueError(f"{name} is below zero: {seen[name]!r}")
        _core().radar_rooms(self._hass, rooms)

    async def add_pin(self, addon: str, entity: str, floor: str, x: float, y: float, *, source: str, since: float, frame: int) -> bool:
        """An automatic location pin at (x, y), from the cycles the positioning recorded of the thing since ``since``.

        ``source`` is "mmwave:<radar names>" and ``frame`` the floor's frame when x and y were read. False with too few
        cycles, a recent such pin that close, or a floor moved since."""
        _radar(self._hass, addon)
        if type(frame) is not int:   # without it a floor moved since the reading would go unnoticed
            raise ValueError(f"frame is not the floor's, a whole number: {frame!r}")
        core, layout = _core(), get_layout(self._hass)
        if not isinstance(source, str) or len(source) > SOURCE_MAX or not source.startswith(f"{core.AUTO_PIN_SOURCE}:"):
            raise ValueError(f"not the source of an automatic pin: {source!r}")
        floors = layout.get("floor", []) if isinstance(layout, dict) else []
        scale = next((f.get("scale") for f in floors if f.get("name") == floor), None)
        if not isinstance(scale, (int, float)) or scale <= 0:
            raise ValueError(f"no floor with a scale is named {floor!r}")
        target = {"floor": floor, "cords": (_finite(x, "x"), _finite(y, "y"))}
        return await core._add_auto_pin(self._hass, str(entity), target, scale, time.time(), frame,
                                        since=_finite(since, "since"), source=source)

    async def take_over(self, domain: str, entry) -> None:
        """An add-on's setup, before it makes anything: what the entry under its old name ("Sextant: ...") left
        becomes this entry's. Nothing to do on an install that never had the old name."""
        from . import from_sextant  # noqa: PLC0415

        await from_sextant.take_over(self._hass, entry, domain, files=False)

    async def release_entities(self, entity_ids) -> None:
        """Unload these of the core's sensors, so an add-on can take them over. Their registry entries stay.

        One the core does not make is nothing to do: the calibrating sensor, which PitterPatter: Calibration asks for.

        Each is tried; then the first error is raised. A second call tries the ones that failed again, but Home
        Assistant raises a failed removal's first error on every later call, so that may take a restart."""
        sensors = self._hass.data.get("pitterpatter_sensors") or {}
        error = None
        for entity_id in entity_ids:
            entity = sensors.pop(entity_id, None)
            try:
                # One disabled in the registry was never added to Home Assistant: there is nothing to unload.
                if getattr(entity, "hass", None) is not None:
                    await entity.async_remove()
            except Exception as err:  # noqa: BLE001 - raised below, once the others have gone
                sensors[entity_id] = entity
                error = error or err
        if error is not None:
            raise error


_STATS = ("pairs_used", "error_factor_before", "error_factor_after")


# The kinds of tap an add-on may make, and the table of world.py each is in.
_TAPS = {"reads": "READERS", "tick": "TICKS", "pushes": "PUSHES"}


# Which argument of a kind of hook (hooks.KINDS) is the layout, None for no argument. A kind not in here is refused.
LAYOUT_ARGUMENT = {"things": 0, "adjust_fix": 2, "forget": None, "floor_moved": None, "floor_renamed": None, "floor_factors": 1, "floor_cells": None,
                   "presence": None,   # an object: _shown_presence shows it the layout
                   "payload": None, "people": None, "adverts": None, "pets": None}   # objects: _shown_people, _shown_adverts, _shown_pets


def _addon(addon: str) -> str:
    if addon not in FAMILY[1:]:
        raise ValueError(f"{addon} is not one of PitterPatter's add-ons")
    return addon


def _handed_over(addon: str) -> str:
    if _addon(addon) not in HANDED_OVER:
        raise ValueError(f"this PitterPatter cannot hand over the rules of {addon}")
    return addon


def _radar(hass, addon: str) -> None:
    if addon != ADDON_RADAR or not in_force(hass, addon):
        raise ValueError(f"{addon} does not have the radar group")


def _shown(layout, names: Iterable[str]) -> dict:
    """These sections of the layout, which a fresh install has as an empty list."""
    return {name: layout[name] for name in names if name in layout} if isinstance(layout, dict) else {}


def _finite(value, what: str) -> float:
    """This number as a float of our own, or a ValueError naming it."""
    try:
        if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(number := float(value)):
            return number
    except OverflowError:   # an int too large for a float
        pass
    raise ValueError(f"{what} is not a finite number: {value!r}")


def _proxy(receiver: dict) -> dict:
    cords, height, correction = receiver.get("cords") or {}, receiver.get("height"), receiver.get("correction")
    return {**{axis: None if cords.get(axis) is None else float(cords[axis]) for axis in ("x", "y")},
            # the ranges calibration._build_receiver_map takes, which leave out a hand-edited NaN
            "height": float(height) if isinstance(height, (int, float)) and 0 <= height <= 10 else None,
            "correction": float(correction) if isinstance(correction, (int, float)) and correction > 0 else None,
            "calibrate": receiver.get("calibrate") is not False}


def get(hass) -> PitterPatterApi | None:
    """The object while PitterPatter is set up, else None."""
    return (hass.data.get(DOMAIN) or {}).get("api")


def _registered(hass, kind: str) -> dict:
    return hass.data.setdefault(REGISTERED, {}).setdefault(kind, {})   # each kind: the dict outlives a code reload


def sync(hass) -> None:
    """Have the core take up what is registered now. While it is down there is nobody to tell: its setup looks itself."""
    if (api := get(hass)) is not None:   # the code running now, which a remover from before a code reload is not of
        api.sync()


# What word() answers when Wi-Fi could not be read, and worn() and in_use() when the adverts could not: no word either
# way, which is not "gone" or "unknown". Text: compare it with ==.
UNREAD = wifi.UNREAD


def _mapping_of_rows(value) -> bool:
    return value is None or isinstance(value, dict) and all(isinstance(row, dict) for row in value.values())


def _text_or_none(value) -> bool:
    """What the person cycle may use as a key."""
    return value is None or isinstance(value, str)


def _is_view(view) -> bool:
    """Whether what begin() answered has the shape the person cycle reads."""
    if not (isinstance(view, dict) and isinstance(view.get("by_person", {}), dict)
            and _mapping_of_rows(view.get("candidates")) and _mapping_of_rows(view.get("aps"))):
        return False
    assigned = view.get("assigned")
    return assigned is None or isinstance(assigned, dict) and all(
        isinstance(mine, list) and all(isinstance(a, dict) and isinstance(a.get("entity"), str) for a in mine)
        for mine in assigned.values())


def _guard(kind: str, addon: str, source, name: str, otherwise=lambda: None, good=lambda answer: True, each=None) -> Callable:
    """One call of an add-on's object, answering ``otherwise()`` when it fails or its answer is not ``good``. ``each`` is
    which argument names the thing: one it fails for is no news each time another works."""
    ask = getattr(source, name)

    def call(*args):
        key = (kind, addon, name) if each is None else (kind, addon, name, args[each])
        try:
            answer = ask(*args)
            if not good(answer):
                raise ValueError(f"answered a {type(answer).__name__} of the wrong shape")
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in run_after_cycle
            _say_failed(key, ask, f"{kind} source's {name}")
            return otherwise()
        _failing.discard(key)
        return answer
    return call


def _shown_presence(addon: str, source):
    """An add-on's presence source as the engine asks it: only the shared sections, and a call that fails or answers
    something of the wrong shape answers nothing."""
    guard = functools.partial(_guard, "presence", addon, source)
    begin, sample, save = guard("begin", good=_is_view), guard("sample"), getattr(source, "save")
    word = guard("word", lambda: UNREAD, lambda answer: answer is None or answer == UNREAD
                 or isinstance(answer, dict) and _text_or_none(answer.get("entity")))
    read = True

    def view(hass, layout, by_person) -> dict:
        nonlocal read
        found = begin(hass, _shown(layout, SHARED_SECTIONS), by_person)
        read = found is not None
        found = found if read else {}
        found.setdefault("by_person", {})
        for candidate in (found.get("candidates") or {}).values():
            if not _text_or_none(candidate.get("mac")):
                candidate["mac"] = None   # that one's alone: the rest of the view still stands
        return found

    async def saved(hass) -> None:
        try:
            await save(hass)
        except Exception:  # noqa: BLE001
            _say_failed(("presence", addon, "save"), save, "presence source's save")

    return types.SimpleNamespace(
        source=source,   # the wrapper is made anew at every sync: this says whether the source is the same
        begin=view, save=saved,
        sample=lambda hass, layout, *rest: sample(hass, _shown(layout, SHARED_SECTIONS), *rest),
        clients=guard("clients", dict, lambda answer: isinstance(answer, dict) and _mapping_of_rows(answer)),
        word=lambda *args: word(*args) if read else UNREAD, learn=guard("learn"),
        state=guard("state", good=lambda answer: answer is None or isinstance(answer, dict)), restore=guard("restore"))


def _number(value, low=-math.inf, high=math.inf) -> bool:
    try:
        return low <= _finite(value, "it") <= high
    except ValueError:
        return False


def _number_or_none(value) -> bool:
    return value is None or _number(value)


def _is_accuracy(value) -> bool:
    """As the add-on's judge_source has it: whatever reads as a finite number, a text too."""
    try:
        return value is None or math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _is_source(row) -> bool:
    """Whether this is a fix as an add-on may give it: a tracker, its zone, and a place on the globe or none."""
    if not (isinstance(row, dict) and isinstance(row.get("entity"), str) and isinstance(row.get("zone"), str)):
        return False
    lat, lon = row.get("latitude"), row.get("longitude")
    return ((lat is None and lon is None or _number(lat, -90, 90) and _number(lon, -180, 180))
            and _is_accuracy(row.get("accuracy")) and all(_number_or_none(row.get(name)) for name in ("reported", "fix_at"))
            and isinstance(row.get("stationary", False), bool) and isinstance(row.get("out"), (str, bool, type(None))))   # out: the reason


def _is_evidence(answer) -> bool:
    return (isinstance(answer, dict) and all(isinstance(answer.get(name), list) for name in ("sources", "ignored", "networks"))
            and all(isinstance(row, dict) and all(map(_text_or_none, row.values())) for row in answer["ignored"])
            and _number(answer.get("leave_m"))
            and all(isinstance(pair, (tuple, list)) and len(pair) == 2 and _text_or_none(pair[0]) and _number_or_none(pair[1])
                    for pair in answer["networks"]))


def _is_visit(answer) -> bool:
    """Whether this is a visit as persons.visit gives it: exactly one of the two holds a time, as runtime.restore has it."""
    return answer is None or (isinstance(answer, dict) and _text_or_none(answer.get("via"))
                              and all(answer.get(name) is None or runtime._epoch(answer[name]) is not None for name in ("arrived", "departed"))
                              and (answer.get("arrived") is None) != (answer.get("departed") is None))


def _shown_people(addon: str, source):
    """An add-on's people source as the person stage asks it: only the shared sections, and a call that fails or answers
    something of the wrong shape answers as if nobody served."""
    guard = functools.partial(_guard, "people", addon, source)

    def shown(name, *how):
        ask = guard(name, *how)
        return lambda hass, layout, *rest: ask(hass, _shown(layout, SHARED_SECTIONS), *rest)

    begin, found, tell, events = shown("begin"), shown("evidence", lambda: None, _is_evidence), guard("told", good=_is_visit), guard("events")

    def evidence(*args) -> dict | None:
        if (answer := found(*args)) is None:
            return None
        # A bad fix is left out alone: the rest still stands.
        return {**answer, "sources": [dict(row) for row in answer["sources"] if _is_source(row)], "ignored": [dict(row) for row in answer["ignored"]],
                "networks": [tuple(pair) for pair in answer["networks"]]}

    def told(person):
        visit = tell(person)
        return visit and {name: visit.get(name) for name in ("arrived", "departed", "via")}

    # The core's own tables are handed on as copies; ``source`` tells _sync_addons whether another one serves.
    return types.SimpleNamespace(
        source=source, evidence=evidence, told=told, unknown=guard("unknown"), rest=shown("rest"),
        begin=lambda hass, layout, by_person, visits, settles: begin(
            hass, layout, {p: list(things) for p, things in by_person.items()}, {p: dict(v) for p, v in visits.items()}, settles),
        ask=shown("ask", lambda: False, lambda answer: isinstance(answer, bool)),
        events=lambda hass, visits, places, *rest: events(hass, {p: dict(v) for p, v in visits.items()}, dict(places), *rest),
        state=guard("state", good=lambda answer: answer is None or isinstance(answer, dict)), restore=guard("restore"))


# What an adverts source's attributes() may give, and whether each value is good.
ADVERT_FIELDS = {**dict.fromkeys(("watches", "phones", "screens"), lambda value: isinstance(value, bool)),
                 **dict.fromkeys(("watches_since", "phones_since"), lambda value: isinstance(value, (list, tuple)) and len(value) == 2
                                 and _number(value[0]) and isinstance(value[1], bool))}


def _are_adverts(answer) -> bool:
    return isinstance(answer, dict) and all(
        name in ADVERT_FIELDS and isinstance(rows, dict)
        and all(isinstance(thing, str) and ADVERT_FIELDS[name](value) for thing, value in rows.items()) for name, rows in answer.items())


def _tracker_of(hass, irk) -> str | None:
    """The tracker of the Private BLE Device entry with this id, or None."""
    try:
        registry = er.async_get(hass)
        for entry in hass.config_entries.async_entries("private_ble_device"):
            if entry.data.get("irk") == irk:
                for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
                    if entity.entity_id.startswith("device_tracker."):
                        return entity.entity_id
    except Exception:  # noqa: BLE001 - no registry: nothing found
        pass
    return None


def _shown_adverts(addon: str, source):
    """An add-on's reader of the watches' and screens' advertisements. It is given a thing's tracker, never its id."""
    guard = functools.partial(_guard, "adverts", addon, source)
    in_use = guard("in_use", lambda: UNREAD, lambda answer: answer is None or isinstance(answer, bool))
    return types.SimpleNamespace(
        worn=guard("worn", lambda: UNREAD, lambda answer: answer is None or isinstance(answer, bool)),
        in_use=lambda hass, ent, max_age, irk=None: in_use(hass, ent, max_age, _tracker_of(hass, irk) if irk else None),
        attributes=guard("attributes", dict, _are_adverts))


def _shown_pets(addon: str, source):
    """An add-on's rules of the pets as the core asks them. Where outside() fails the answer is UNREAD."""
    @functools.wraps(source.moved)
    def moved(thing, before, now, *how):
        if not activity.can_be_earned(points := source.moved(thing, before, now, *how), before, now):
            raise ValueError("answered points that stretch cannot have earned")
        return points

    outside = _guard("pets", addon, source, "outside", lambda: UNREAD, lambda answer: answer is None or type(answer) is str
                     and answer in ("exempt", "out", "in", "between", UNREAD), each=2)
    nights = (_guard("pets", addon, source, "nights", good=lambda answer: isinstance(answer, dict))
              if callable(getattr(source, "nights", None)) else lambda *args: None)   # an older add-on has none
    return types.SimpleNamespace(
        nights=nights,
        outside=lambda hass, layout, *rest: outside(hass, _shown(layout, SHARED_SECTIONS), *rest),
        moved=_guard("pets", addon, types.SimpleNamespace(moved=moved), "moved", each=0))


def _counted(addon: str, function):
    """An add-on's floor_cells: a count, or nothing when it fails, so a layout import goes on."""
    def cells(floor) -> int:
        key = ("floor_cells", addon)
        try:
            count = function(floor)
            if type(count) is not int or count < 0:
                raise ValueError(f"answered {type(count).__name__}, not a count")
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in run_after_cycle
            _say_failed(key, function, "floor_cells hook")
            return 0
        _failing.discard(key)
        return count
    return cells


def addon_hooks(hass) -> list[tuple[str, str, Callable]]:
    """What the add-ons in force registered for the engine: (add-on, kind, function), each shown only the layout's
    shared sections. A kind this core does not know, which a newer one before a code reload did, is left out."""
    def shown(at, function):
        if at is None:
            return function
        return functools.wraps(function)(
            lambda *args: function(*args[:at], _shown(args[at], SHARED_SECTIONS), *args[at + 1:]))
    found = []
    for (kind, addon), (_, function) in _registered(hass, "hooks").items():
        if not in_force(hass, addon):
            continue
        if kind in _core().hooks.KINDS and kind in LAYOUT_ARGUMENT:
            wrap = {"presence": _shown_presence, "people": _shown_people, "adverts": _shown_adverts, "pets": _shown_pets, "floor_cells": _counted}.get(kind)
            found.append((addon, kind, wrap(addon, function) if wrap else shown(LAYOUT_ARGUMENT[kind], function)))
        else:
            _LOGGER.warning("%s gives PitterPatter a hook this version does not know, which is left out: %s", ADDON_NAMES[addon], kind)
    return found


def addon_tuning(hass) -> list[tuple[str, list]]:
    """The settings the add-ons in force registered: (add-on, blocks)."""
    found = {addon: blocks for addon, (_, blocks) in _registered(hass, "tuning").items() if in_force(hass, addon)}
    if in_force(hass, ADDON_RADAR):
        found.setdefault(ADDON_RADAR, tuning_page.RADAR_TUNING)   # it reads them and registers none
    return list(found.items())


def command(hass, name: str) -> Callable | None:
    """The add-on's handler for this websocket command, if one is registered."""
    return _registered(hass, "commands").get(name, (None, None))[1]


def service(hass, name: str) -> Callable | None:
    """The add-on's handler for this service, if one is registered."""
    return _registered(hass, "services").get(name, (None, None))[1]


def range_window(hass) -> dict[str, list[float]] | None:
    """The newest source's samples, checked and as copies: none when it fails or answers anything but
    {"tx|rx": [finite number, ...]}, and None when no add-on gives any."""
    sources = _registered(hass, "window")
    if not sources:
        return None
    key, snapshot = list(sources.items())[-1]
    try:
        samples = snapshot()
        if not isinstance(samples, Mapping):
            raise TypeError("not a mapping")
        checked = {}
        for pair, ranges in samples.items():
            if not isinstance(pair, str) or isinstance(ranges, str) or not isinstance(ranges, Sequence):
                raise TypeError("not a text to a sequence")
            values = list(ranges)
            # All floats and finite, the usual case, is told in two passes in C: a call for each value held the
            # event loop for 0.4 s on a house-size window (3000 pairs of 720).
            if set(map(type, values)) - {float} or not all(map(math.isfinite, values)):
                values = [_finite(metres, "a range") for metres in values]
            checked[pair] = values
        _failing.discard(key)
        return checked
    except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in run_after_cycle
        _say_failed(key, snapshot, "range window source")
        return {}


def _say_failed(key, callback, what: str) -> None:
    """Log the error being handled: a warning the first time, until the callback has worked again."""
    if key not in _failing:   # not every cycle; and not the error's text, which may hold the add-on's values
        _failing.add(key)
        _LOGGER.warning("An add-on's %s failed (%s); debug logging of %s has the cause. "
                        "Not said again until it has worked", what, getattr(callback, "__module__", None), __name__)
    _LOGGER.debug("An add-on's %s %r failed", what, callback, exc_info=True)


def run_after_cycle(hass) -> None:
    """Call the add-ons' callbacks. Nothing one does reaches the positioning cycle."""
    if get(hass) is None:   # the first pass after a reload can come before the core is all set up
        return
    for key, callback in list(hass.data.get(AFTER_CYCLE, {}).items()):
        try:
            callback()
            _failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - nothing is awaited here, so a cancel is the add-on's own
            _say_failed(key, callback, "after-cycle callback")

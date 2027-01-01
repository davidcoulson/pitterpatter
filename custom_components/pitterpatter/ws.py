"""Websocket commands: everything the PitterPatter panel reads and writes.

The old panel ran inside an iframe and fetched ``/api/pitterpatter/*`` with a
couriered token. The rebuilt panel is a native Home Assistant panel, so it
talks over the authenticated websocket like the rest of the frontend: one
subscription for positions (``pitterpatter/subscribe``, in __init__) and the
request/response commands below for everything else. The HTTP views stay
for file uploads (a map image, a thing icon), the legacy editor and the
eval tools.

Every command answers with a plain JSON-able dict, or an error whose
message is meant to be shown to the user as is.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import re
import time
from importlib import import_module

import voluptuous as vol
from homeassistant.components import websocket_api

from . import api, bermuda_source, layout_check, world
from . import history as history_mod
from .const import ADDON_COMMANDS, ADDON_NAMES, ADDON_WIFI, PROBE_BEACON_UUID
from . import feedback as feedback_mod
from . import fingerprint as fingerprint_mod
from . import persons as persons_mod
from . import truth as truth_mod
from . import robots as robots_mod
from . import shadow as shadow_mod
from .storage import (
    maps_dir,
    LAYOUT_LOCK, TRUTH_LOCK, get_layout, get_layout_for_edit, get_layout_version,
    load_truth, save_truth,
    save_layout,
)
from .tuning_page import PAGE

_LOGGER = logging.getLogger(__name__)


def _core():
    """The integration module (pitterpatter/__init__), imported lazily: it imports us."""
    return import_module(__package__)


def _error(connection, msg, message, code="pitterpatter_error"):
    connection.send_error(msg["id"], code, str(message))


async def _to_addon(hass, connection, msg) -> None:
    """Answer a command with an add-on's handler (api.register_command), or say there is none. A handler left behind by
    an add-on whose entry is gone answers nobody."""
    if (handler := api.command(hass, msg["type"])) is None or not api.addon_owns(hass, ADDON_COMMANDS[msg["type"]]):
        return _error(connection, msg, f"{ADDON_NAMES[ADDON_COMMANDS[msg['type']]]} is not installed, or not running")
    try:
        payload = await handler(hass, msg)
    except ValueError as e:   # a refusal
        return _error(connection, msg, e)
    connection.send_result(msg["id"], payload)


def _safe(func, fallback):
    """Call a diagnostics helper; a failure (no Bermuda, no registry) is the fallback, never an error."""
    try:
        return func()
    except Exception as e:  # noqa: BLE001
        _LOGGER.debug("panel diagnostics unavailable: %s", e)
        return fallback


def _tuning_spec_json(spec):
    """The settings as the panel gets them, in the order the Tuning page draws them; those in no group come last."""
    page = {key: (group, text) for group, rows in PAGE.items() for key, text in rows.items()}
    out = {}
    for key in [*page, *(k for k in spec if k not in page)]:
        entry = spec[key]
        kind = entry[1]
        if kind is bool:
            out[key] = {"default": entry[0], "type": "bool"}
        elif kind is str:
            out[key] = {"default": entry[0], "type": "str", "choices": list(entry[2])}
        elif kind is list:
            out[key] = {"default": entry[0], "type": "list"}
        elif kind == "sensor":
            out[key] = {"default": entry[0], "type": "sensor"}
        elif kind is dict:
            out[key] = {"default": entry[0], "type": "map", "min": entry[2], "max": entry[3]}
        else:
            out[key] = {"default": entry[0], "type": "int" if kind is int else "float", "min": entry[2], "max": entry[3]}
        group, text = page.get(key, (None, None))
        if group:
            out[key]["group"] = group
        if text:
            out[key]["label"], out[key]["help"] = text
    return out


def _manifest_version() -> str | None:
    try:
        from pathlib import Path  # noqa: PLC0415

        return json.loads((Path(__file__).parent / "manifest.json").read_text()).get("version")
    except Exception:  # noqa: BLE001
        return None


# The version of the running code, set at setup from the manifest the package
# read when it was imported (at start, or by pitterpatter.reload_code). HACS replaces
# the files on disk but the running code (and the panel URL, which carries the
# version) stays the old one until a reload or restart; comparing the two tells
# the panel whether one is needed.
RUNNING_VERSION = None
# A digest of the integration's Python sources as loaded (set at setup). The
# frontend is served from disk and needs only a page reload after an update;
# only when this differs from the files on disk does Home Assistant have to
# restart, and the panel says so.
RUNNING_CODE = None
# files_signature() of the same moment: while the files on disk still give it, pitterpatter.reload_code has only
# a new frontend to serve. None = unknown, so it does the whole reload.
RUNNING_FILES = None


_signature_cache = [None, None]  # [(name, mtime_ns, size) per file, digest]


def code_signature() -> str | None:
    """"<sources>|<requirements>": sha256 over the package's .py files in name order, then over the
    manifest's requirements (blocking: call in the executor)."""
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    try:
        folder = Path(__file__).parent
        paths = sorted(folder.glob("*.py"))
        manifest = folder / "manifest.json"
        # Every panel load asks; re-hash only when a file's size or mtime moved.
        key = tuple((p.name, st.st_mtime_ns, st.st_size) for p in [*paths, manifest] for st in (p.stat(),))
        if _signature_cache[0] == key:
            return _signature_cache[1]
        digest = hashlib.sha256()
        for path in paths:
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
        # A changed requirement needs a restart too: Home Assistant installs them only when it loads the integration.
        reqs = hashlib.sha256(json.dumps(sorted(json.loads(manifest.read_text()).get("requirements") or [])).encode())
        _signature_cache[:] = [key, f"{digest.hexdigest()}|{reqs.hexdigest()}"]
        return _signature_cache[1]
    except (OSError, ValueError):
        return None


def files_signature(folder) -> str | None:
    """sha256 over every file of the package but its frontend, and but the version in the manifest, which each
    release changes: what the running integration may have loaded (blocking: call in the executor)."""
    import hashlib  # noqa: PLC0415

    try:
        digest = hashlib.sha256()
        for path in sorted(folder.rglob("*")):
            name = path.relative_to(folder)
            if name.parts[0] == "frontend" or "__pycache__" in name.parts or not path.is_file():
                continue
            body = path.read_bytes()
            if str(name) == "manifest.json":
                body = json.dumps({**json.loads(body), "version": None}, sort_keys=True).encode()
            digest.update(f"{name}|{len(body)}|".encode() + body)
        return digest.hexdigest()
    except (OSError, ValueError):
        return None


@world.reads("registry.device_name")
def _typed_device_name(hass, thing):
    """The name a person gave a thing's device in Home Assistant, or None.

    Only a name the user typed counts here: the registry's own name is PitterPatter's
    "<slug>" device or Bermuda's, which the tracked list already gives in a nicer form."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415

    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    for entity_id in (f"sensor.{thing}_pitterpatter_room", f"sensor.{thing}_area", f"device_tracker.{thing}"):
        entry = ent_reg.async_get(entity_id)
        device = dev_reg.async_get(entry.device_id) if entry and entry.device_id else None
        if device is not None and device.name_by_user:
            return device.name_by_user
    return None


def _thing_names(hass, entities, layout=None) -> dict:
    """{slug: display name} for the tracked entities.

    Bermuda's device name first ("Fry", "Alex's Phone"), then whatever the
    user renamed the device to in Home Assistant, then the name typed in
    PitterPatter's own thing dialog (layout "thing_names"), which wins.
    """
    names = {}
    for info in (bermuda_source.async_get_tracked_devices(hass) or {}).values():
        slug, name = info.get("slug"), info.get("name")
        if slug and name:
            names[slug] = _tidy_device_name(name)
    try:
        for ent in entities:
            if typed := _typed_device_name(hass, ent):
                # A rename in HA wins, minus the integration prefix HA's
                # own rename dialog pre-fills ("Private BLE Device ...").
                names[ent] = _tidy_device_name(typed)
    except Exception:  # noqa: BLE001 - no registries (tests), Bermuda's names stand
        pass
    overrides = layout.get("thing_names") if isinstance(layout, dict) else None
    if isinstance(overrides, dict):
        for slug, name in overrides.items():
            if isinstance(name, str) and name.strip():
                names[slug] = name.strip()
    return names


def _tidy_device_name(name: str) -> str:
    """"Private BLE Device Alex's Phone" -> "Alex's Phone": the integration
    prefix Bermuda copies into the device name is not part of the name."""
    for prefix in ("Private BLE Device ", "Private BLE "):
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix):]
    return name


# --- layout ----------------------------------------------------------------------


def _tracked_things(hass, layout) -> tuple[set, dict]:
    """(the slug of every thing tracked now, Bermuda's and the robots; robot slug -> name)."""
    core = _core()
    tracked = bermuda_source.async_get_tracked_device_prefixes(hass)
    if tracked is None:
        try:
            allowed = core._bermuda_distance_sensor_ids(hass)
            tracked = {eid[len("sensor."):].split("_distance_to_")[0] for eid in allowed}
        except Exception:  # noqa: BLE001 - no Bermuda, no registry: nothing tracked
            tracked = set()
    robot_names = {}
    for vac in ((layout or {}).get("robots") or {}) if isinstance(layout, dict) else {}:
        st = hass.states.get(vac)
        robot_names[robots_mod.robot_thing(vac)] = (st.attributes.get("friendly_name") if st else None) or vac
    return set(tracked) | set(robot_names), robot_names   # every robot, lined up or not, as the sweep has it


def _has_sensors(hass, ent) -> bool:
    """Whether the thing still has PitterPatter sensors: Stop tracking removes them at once."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    from .sensor import EVERY_KIND  # noqa: PLC0415 - sensor imports this package

    reg = er.async_get(hass)
    return any(reg.async_get_entity_id("sensor", "pitterpatter", f"{suffix}_{ent}") for suffix, _label in EVERY_KIND)


def _shown_on_live(hass, ent) -> bool:
    """Whether Live lists this thing: tracked now, or configured while the tracked set may be short
    (a FindMy accessory not heard since a restart), as the card's own rows have it."""
    layout = get_layout(hass)
    tracked = _tracked_things(hass, layout)[0]
    if ent in tracked:
        return True
    classes = (layout.get("thing_classes") or {}) if isinstance(layout, dict) else {}
    # a stopped phone keeps its class for an hour, so the class alone would reopen it while any accessory is unheard
    return ent in classes and (not tracked or _core()._findmy_not_all_tracked(hass)) and _has_sensors(hass, ent)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/layout/get"})
@websocket_api.async_response
async def ws_layout_get(hass, connection, msg):
    core = _core()
    layout, version = get_layout(hass), get_layout_version(hass)   # together: an edit during the awaits below must not tag old geometry with its version
    maps_path = maps_dir(hass)
    icons_path = hass.config.path("www/pitterpatter_icons")
    try:
        maps = await hass.async_add_executor_job(core.list_map_files, maps_path)
    except Exception:  # noqa: BLE001 - a missing folder is an empty list
        maps = []
    try:
        icons = await hass.async_add_executor_job(core.list_thing_icons, icons_path)
    except Exception:  # noqa: BLE001
        icons = []
    tracked, robot_names = _tracked_things(hass, layout)
    directory = bermuda_source.async_get_scanner_directory(hass) or {}
    dom = hass.data.get(core.DOMAIN, {})
    names = _safe(lambda: _thing_names(hass, tracked, layout), {})
    names = {**robot_names, **(names if isinstance(names, dict) else {})}
    connection.send_result(msg["id"], {
        # Without thing_ids, which Bermuda device each thing is: a phone's or a watch's is the key that
        # identifies it anywhere. No page reads it, and any signed-in user may ask for the layout. A save of
        # this copy keeps the stored table (merge_editor_layout).
        "layout": {k: v for k, v in layout.items() if k != "thing_ids"} if isinstance(layout, dict) else None,
        "version": version,
        "maps": sorted(maps),
        "icons": icons,
        "entities": sorted(tracked),
        # True while "entities" may be missing a thing Bermuda has set up but
        # not heard yet (the orphan sweep holds then too): Live hides nothing.
        "entities_partial": core._findmy_not_all_tracked(hass),
        # Display names: what Bermuda calls the device, overridden by the name
        # the user gave the device in Home Assistant (device registry); a
        # robot is called what its vacuum entity is called.
        "names": names,
        # The installed integration version, and the one Home Assistant is
        # running: installed but not running needs a restart; running but
        # newer than the page only needs a reload.
        "app_version": await hass.async_add_executor_job(_manifest_version),
        # Where each thing was last heard, kept across restarts: what the Live
        # page says for a thing nothing is hearing, which its sensors cannot
        # answer after a restart (see runtime.py).
        "last_seen": {ent: last for ent, last in (getattr(core, "_last_seen", None) or {}).items()
                      if isinstance(last, dict)},
        "running_version": RUNNING_VERSION,
        "restart_needed": RUNNING_CODE is not None and await hass.async_add_executor_job(code_signature) != RUNNING_CODE,
        "scanners": {
            addr: {"slug": info.get("slug"), "name": info.get("name"), "area": info.get("area_name"),
                   "is_remote": info.get("is_remote"), "last_seen_age": info.get("last_seen_age"),
                   "wifi_mac": info.get("address_wifi_mac")}
            for addr, info in directory.items()
        },
        "offline_receivers": list(dom.get("rl_offline") or []),
        "scanner_diagnostics": _safe(lambda: core._scanner_diagnostics(hass, layout or ""), {"unmatched_receivers": [], "unplaced_scanners": []}),
        "tuning_spec": _tuning_spec_json(core.TUNING_SPEC),
        "features": sorted(bermuda_source.async_features(hass)),
        "addons": sorted(addon for addon in ADDON_NAMES if api.addon_owns(hass, addon)),   # those with an entry, running or not
        **core.addon_payload("layout"),
    })


def merge_editor_layout(current, incoming):
    """The editor's floors over the current layout, keeping what the server owns.

    The Edit page works on a copy of the layout taken when it loaded and
    sends the whole copy back on Save. Everything outside ``floor`` (tuning,
    thing names, classes, colours, heights, the auto-calibration flag) is
    written by other pages and by the backend, and inside a floor the
    per-proxy ``correction`` and the ``calibration`` stamp are written by
    calibration, and the ``bias_field`` by its service - none of which the
    editor edits. Taking them from the
    current layout means a Save can no longer wipe corrections that auto
    calibration applied five minutes earlier, or a colour picked on the
    Things page while the editor sat open (that is what happened).
    Receivers are matched by entity_id; one the editor added has no
    correction yet, one it deleted takes its correction with it.
    """
    if not isinstance(current, dict):
        return incoming
    merged = {k: v for k, v in current.items() if k != "floor"}
    by_name = {str(f.get("name")): f for f in current.get("floor", []) if isinstance(f, dict)}
    floors = []
    for floor in incoming.get("floor", []):
        floor = dict(floor)
        old = by_name.get(str(floor.get("name")))
        if old is not None:
            # Server-owned per-floor keys: the editor's copy is whatever it
            # loaded, possibly hours ago, so the store's version always wins.
            for owned in ("calibration", "bias_field"):
                floor.pop(owned, None)
                if isinstance(old.get(owned), dict):
                    floor[owned] = old[owned]
            # The plan revision an import stamps (layout_import): not the editor's either.
            floor.pop("map_sha", None)
            if isinstance(old.get("map_sha"), str):
                floor["map_sha"] = old["map_sha"]
            corrections = {str(r.get("entity_id")): r.get("correction") for r in old.get("receivers", []) if isinstance(r, dict)}
            receivers = []
            for r in floor.get("receivers", []):
                r = dict(r)
                # A proxy the user has taken out of calibration owns its own
                # correction - that is the whole point of the switch - so the
                # editor's number is the one that counts. Everything else
                # keeps the stored value: calibration may have written it
                # since this editor copy was loaded.
                if r.get("calibrate") is False:
                    receivers.append(r)
                    continue
                r.pop("correction", None)
                kept = corrections.get(str(r.get("entity_id")))
                if kept is not None:
                    r["correction"] = kept
                receivers.append(r)
            floor["receivers"] = receivers
        floors.append(floor)
    merged["floor"] = floors
    return merged


def _confine_spots(layout):
    """Clip every spot to its one room; names of the spots that changed."""
    from .zone_adjust import confine_spots  # noqa: PLC0415 - shapely is heavy

    return [name for floor in layout.get("floor") or [] for name in confine_spots(floor)]


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/layout/save",
    vol.Required("layout"): dict,
    vol.Optional("remove_map"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_layout_save(hass, connection, msg):
    core = _core()
    layout = msg["layout"]
    if (problem := layout_check.layout_problem(layout)) is not None:
        return _error(connection, msg, f"Not saved: {problem}")
    remove = msg.get("remove_map")
    # Every await stays under the lock: a save that lands in between would be overwritten,
    # or calibration refreshed from this older layout after it.
    async with LAYOUT_LOCK:
        remove_target = None
        if remove:
            remove_target = await hass.async_add_executor_job(core._safe_maps_child, maps_dir(hass), remove, None)
            if remove_target is None or remove_target.name in core._PROTECTED_MAPS_FILES:
                return _error(connection, msg, "invalid map to remove")
        layout = merge_editor_layout(get_layout(hass), layout)
        # A spot belongs to one room: clip each to its room before it is stored.
        confined = await hass.async_add_executor_job(_confine_spots, layout)
        losses = await save_layout(hass, layout)
        if remove_target is not None and await hass.async_add_executor_job(remove_target.exists):
            try:
                await hass.async_add_executor_job(core._keep_removed_plan, remove_target)
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("Could not remove map %s: %s", remove_target.name, e)
        version = get_layout_version(hass)
    connection.send_result(msg["id"], {"version": version, "confined": confined, "lost": losses})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/tuning/set",
    vol.Optional("keep_maps"): bool,
    vol.Optional("settings", default=dict): dict,
    vol.Optional("reset", default=False): bool,
    vol.Optional("shown"): [str],   # the settings the page was drawn with; without it a reset is of all there are
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_tuning_set(hass, connection, msg):
    core = _core()
    try:
        tuning = await core.async_apply_tuning(
            hass, msg.get("settings") or {}, bool(msg.get("reset")),
            # A save from the panel resets and resends what it shows, which
            # leaves out the maps; Restore defaults does not ask to keep them.
            keep_maps=bool(msg.get("keep_maps")), shown=msg.get("shown"))
    except Exception as e:  # noqa: BLE001 - HomeAssistantError or ValueError: message for the user
        return _error(connection, msg, e)
    connection.send_result(msg["id"], {"tuning": tuning})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/thing/tune",
    vol.Required("entity"): str,
    vol.Optional("ref_offset_db"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("height"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("icon"): vol.Any(None, str),
    vol.Optional("name"): vol.Any(None, str),
    vol.Optional("thing_class"): vol.Any(None, str),
    # How the panel refers to the thing: he, she, they or it. None or "" falls
    # back to its class (a man is he, a phone is it, a pet or person they).
    vol.Optional("pronouns"): vol.Any(None, "", "he", "she", "they", "it"),
    # Whose it is: a Home Assistant person (person.alex). Groups the Live
    # list, and is what a per-person location will be built from.
    vol.Optional("owner"): vol.Any(None, str),
    # Whether this thing's place may stand for its owner's (None: its class decides).
    vol.Optional("locates_owner"): vol.Any(None, bool),
    # Whether a day of silence raises the dead-thing repair; None is "from its class".
    vol.Optional("always_home"): vol.Any(None, bool),
    # The same for every thing of this thing's class (layout class_always_home).
    vol.Optional("class_always_home"): bool,
    # How far this class's usual rooms by hour ease a close room switch (layout
    # class_habit_gain, 0..0.3); None goes back to the default.
    vol.Optional("class_habit_gain"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0.0, max=0.3))),
    # How hard its usual floor at this hour pulls the floor election (layout
    # class_habit_floor_weight, 0..1); None goes back to the default.
    vol.Optional("class_habit_floor_weight"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0))),
    # A tracker of the thing's own (a car's or a phone's GPS): home there while
    # away here raises the dead-thing repair.
    vol.Optional("home_entity"): vol.Any(None, str),
    # A battery sensor whose "Charging" takes the thing out of its owner's location.
    vol.Optional("charging_entity"): vol.Any(None, str),
    # The thing's own battery level, as a percentage sensor: shown on the Live
    # page, and as a badge on the thing once it runs low. A pet's tag that goes
    # quiet reads exactly like a pet that has left, unless the battery says why.
    vol.Optional("battery_entity"): vol.Any(None, str),
    # Its air pressure sensor (a phone's barometer): which floor it is on, beside the one PitterPatter shows (barometer.py).
    vol.Optional("pressure_entity"): vol.Any(None, str),
    vol.Optional("estimator"): vol.Any(None, "", "geometric", "fingerprint", "fused"),
    vol.Optional("fit_model"): vol.Any(None, "", "standard", "3d"),
    vol.Optional("fp_weight"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("color"): vol.Any(None, str),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_thing_tune(hass, connection, msg):
    """Per-thing settings, each applied on its own: ref-power trim (dB),
    carry height (m), map icon, display name, class (person, dog, phone...
    the panel draws an icon per class), position estimator (geometric,
    fingerprint or fused for this thing alone; null follows the tuning) and
    fit model (standard, or 3d: the shadow's is published for it).
    A null clears the field."""
    core = _core()
    entity = msg["entity"]
    changes = {}
    owner = msg.get("owner")
    if owner and not re.fullmatch(r"person\.[a-z0-9_]+", owner):
        return _error(connection, msg, "owner must be a Home Assistant person, like person.alex")
    charging = msg.get("charging_entity")
    if charging and not re.fullmatch(r"(sensor|binary_sensor)\.[a-z0-9_]+", charging):
        return _error(connection, msg, "the on-charger sensor must be a sensor or binary_sensor")
    home = msg.get("home_entity")
    if home and not re.fullmatch(r"device_tracker\.[a-z0-9_]+", home):
        return _error(connection, msg, "the home tracker must be a device_tracker")
    battery = msg.get("battery_entity")
    if battery and not re.fullmatch(r"sensor\.[a-z0-9_]+", battery):
        return _error(connection, msg, "the battery sensor must be a sensor")
    pressure = msg.get("pressure_entity")
    if pressure and not re.fullmatch(r"sensor\.[a-z0-9_]+", pressure):
        return _error(connection, msg, "the pressure sensor must be a sensor")
    async with LAYOUT_LOCK:
        data = get_layout_for_edit(hass)
        if not isinstance(data, dict):
            return _error(connection, msg, "No layout saved yet")
        if "ref_offset_db" in msg:
            raw = msg["ref_offset_db"]
            offsets = data.get("thing_ref_offsets")
            if not isinstance(offsets, dict):
                offsets = {}
            if raw is None or raw == 0.0:
                offsets.pop(entity, None)
                changes["ref_offset_db"] = 0.0
            else:
                if not math.isfinite(raw) or abs(raw) > core.THING_REF_OFFSET_MAX_DB:
                    return _error(connection, msg, f"ref_offset_db must be within +/-{core.THING_REF_OFFSET_MAX_DB} dB")
                offsets[entity] = float(raw)
                changes["ref_offset_db"] = float(raw)
            data["thing_ref_offsets"] = offsets
        if "height" in msg:
            raw = msg["height"]
            heights = data.get("thing_heights")
            if not isinstance(heights, dict):
                heights = {}
            if raw is None:
                heights.pop(entity, None)
                changes["height"] = None
            else:
                if not math.isfinite(raw) or not 0 <= raw <= 5:
                    return _error(connection, msg, "height must be between 0 and 5 m")
                heights[entity] = float(raw)
                changes["height"] = float(raw)
            data["thing_heights"] = heights
        if "color" in msg:
            raw = (msg["color"] or "").strip().lower()
            colors = data.get("thing_colors")
            if not isinstance(colors, dict):
                colors = {}
            if raw:
                if not re.fullmatch(r"#[0-9a-f]{6}", raw):
                    return _error(connection, msg, "color must be #rrggbb")
                colors[entity] = raw
            else:
                colors.pop(entity, None)
            data["thing_colors"] = colors
            changes["color"] = raw or None
        if "icon" in msg:
            icons = data.get("thing_icons")
            if not isinstance(icons, dict):
                icons = {}
            if msg["icon"]:
                icons[entity] = msg["icon"]
            else:
                icons.pop(entity, None)
            data["thing_icons"] = icons
            changes["icon"] = msg["icon"] or None
        if "fp_weight" in msg:
            raw = msg["fp_weight"]
            weights = data.get("thing_fp_weights")
            if not isinstance(weights, dict):
                weights = {}
            if raw is None:
                weights.pop(entity, None)
                changes["fp_weight"] = None
            else:
                if not math.isfinite(raw) or not 0.0 <= raw <= 1.0:
                    return _error(connection, msg, "fp_weight must be between 0 (geometric) and 1 (fingerprint)")
                weights[entity] = round(float(raw), 3)
                changes["fp_weight"] = weights[entity]
            data["thing_fp_weights"] = weights
        if "estimator" in msg:
            estimators = data.get("thing_estimators")
            if not isinstance(estimators, dict):
                estimators = {}
            if msg["estimator"]:
                estimators[entity] = msg["estimator"]
            else:
                estimators.pop(entity, None)
            data["thing_estimators"] = estimators
            changes["estimator"] = msg["estimator"] or None
        if "fit_model" in msg:
            models = dict(data.get("thing_fit_models") or {})
            models.pop(entity, None)
            data["thing_fit_models"] = {**models, entity: "3d"} if msg["fit_model"] == "3d" else models
            changes["fit_model"] = msg["fit_model"] or "standard"
        for key, store in (("name", "thing_names"), ("thing_class", "thing_classes"), ("pronouns", "thing_pronouns"),
                           ("owner", "thing_owners")):
            if key in msg:
                values = data.get(store)
                if not isinstance(values, dict):
                    values = {}
                value = (msg[key] or "").strip()
                if value:
                    values[entity] = value[:60]
                else:
                    values.pop(entity, None)
                data[store] = values
                changes[key] = value or None
        for key in ("locates_owner", "always_home"):
            if key not in msg:
                continue
            values = data.get(f"thing_{key}")
            if not isinstance(values, dict):
                values = {}
            if isinstance(msg[key], bool):
                values[entity] = msg[key]
            else:
                values.pop(entity, None)
            data[f"thing_{key}"] = values
            changes[key] = msg[key]
        cls = (data.get("thing_classes") or {}).get(entity)
        if "class_always_home" in msg and cls:
            values = data.get("class_always_home")
            data["class_always_home"] = {**(values if isinstance(values, dict) else {}), cls: msg["class_always_home"]}
            changes["class_always_home"] = msg["class_always_home"]
        for key in ("class_habit_gain", "class_habit_floor_weight"):
            if key not in msg or not cls:
                continue
            values = dict(data.get(key) if isinstance(data.get(key), dict) else {})
            if msg[key] is None:
                values.pop(cls, None)
            else:
                values[cls] = msg[key]
            data[key] = values
            changes[key] = msg[key]
        for key in ("charging_entity", "battery_entity", "home_entity", "pressure_entity"):
            if key not in msg:
                continue
            values = data.get(f"thing_{key}")
            if not isinstance(values, dict):
                values = {}
            if msg[key]:
                values[entity] = msg[key]
            else:
                values.pop(entity, None)
            data[f"thing_{key}"] = values
            changes[key] = msg[key]
        await save_layout(hass, data)
    connection.send_result(msg["id"], {"entity": entity, **changes})


# --- truth marks ("it is actually here") -------------------------------------


def _zone_lookup(core, hass, data, entity, floor):
    """A function point -> room entity id (None outside every room) for one floor."""
    from shapely.geometry import Point  # noqa: PLC0415

    polys = [(zid, poly) for zid, poly, _b, no_go in core._floor_zone_polygons(hass, data, entity, floor) if not no_go]

    def zone_of(point):
        pt = Point(float(point[0]), float(point[1]))
        return next((zid for zid, poly in polys if poly.covers(pt)), None)
    return zone_of


def _mark_public(mark):
    ss = mark.get("samples") or []
    return {k: v for k, v in mark.items() if k not in ("samples", "origin")} | {
        "samples": len(ss), "span_secs": round(ss[-1]["t"] - ss[0]["t"]) if ss else 0}


def _mark_setup(hass, core, mark, exclude=()):
    """What re-solving one mark needs: layout, scale, room lookup, its gain and
    its fingerprint references by gain (never its own, nor the pins in ``exclude``)."""
    layout = get_layout(hass)
    layout = layout if isinstance(layout, dict) else {}
    # The positioning helpers take the per-cycle list of {entity, data}; one entry is enough here.
    cycle = [{"entity": mark["entity"], "data": layout}]
    floor = mark["floor"]
    scale = core._floor_scale(cycle, mark["entity"], floor) or 0.0
    zone_of = _zone_lookup(core, hass, cycle, mark["entity"], floor)
    base_gain = core._tuning(layout, "fingerprint_ref_gain")
    if core._tuning(layout, "fingerprint_auto_gain"):
        base_gain *= core._fingerprint_db.gain_for(mark["entity"])
    vectors = core._fingerprint_db.vectors()
    extra = core._mark_refs(layout, mark["entity"])
    # A mark must not match its own reference, or the score would be circular.
    skip = {f"mark:{mark['id']}", *(f"mark:{i}" for i in exclude)}
    extra = [r for r in extra if r.get("slug") not in skip] if extra else None

    def refs_for_gain(gain):
        return fingerprint_mod.build_references(layout, vectors, gain, extra=extra).get(floor)

    return layout, scale, zone_of, base_gain, refs_for_gain


async def _mark_guides(hass, core, mark):
    """Ids of the pins the fingerprint match leans on for this mark's samples."""
    layout, _scale, _zone_of, base_gain, refs_for_gain = _mark_setup(hass, core, mark)
    refs = refs_for_gain(base_gain)   # here, not in the executor: the reference cache belongs to the loop
    return await hass.async_add_executor_job(
        lambda: truth_mod.influencers(
            core._rebased_samples(layout, mark), refs,
            core._tuning(layout, "fingerprint_k"), core._tuning(layout, "fingerprint_missing_m")))


async def _evaluate_mark(hass, core, mark, weights=None, gains=None, exclude=()):
    """Re-solve one mark's samples under the sweep (or the current settings only)."""
    layout, scale, zone_of, base_gain, refs_for_gain = _mark_setup(hass, core, mark, exclude)
    floor = mark["floor"]
    kwargs = {"k": core._tuning(layout, "fingerprint_k"), "missing_m": core._tuning(layout, "fingerprint_missing_m"), "base_gain": base_gain}
    if weights is not None:
        kwargs["weights"] = weights
    if gains is not None:
        kwargs["gains"] = gains
    kwargs["cross"] = weights is None   # the full sweep only: "current settings" must stay rows[0]
    return await hass.async_add_executor_job(
        lambda: truth_mod.evaluate(core._rebased_samples(layout, mark), floor, (mark["x"], mark["y"]), scale, zone_of, core._solve_floor_jobs, refs_for_gain, **kwargs)
    )


def _current_weight(core, layout, entity):
    w = core._thing_fp_weight(layout, entity)
    if w is not None:
        return w
    est = core._thing_estimator(layout, entity)
    return 0.0 if est == "geometric" else 1.0 if est == "fingerprint" else core._tuning(layout, "fingerprint_weight")


# --- the dashboard card that asks which model is right (feedback.py) -------------


def _person_says(hass, person):
    """(the thing that speaks for them now or None, "away" or "not heard" for when none of theirs is), as their own sensor and tracker have it."""
    slug = person.split(".", 1)[1]
    st = world.state(hass, f"sensor.{slug}_pitterpatter_person_location") or world.state(hass, f"sensor.{slug}_pitterpatter_pet_location")
    says = st.attributes if st else {}
    tracker = world.state(hass, f"device_tracker.{slug}_pitterpatter")   # home by the Wi-Fi or GPS too, when Bluetooth has lost them
    away = tracker is not None and tracker.state not in ("home", "unknown", "unavailable")
    return says.get("via") if says.get("source") in ("ble", "held") else None, "away" if away else "not heard"


def _feedback_rows(hass, wanted, of_classes=()):
    """The card's lines: what each model says of these things, persons (person.*) and classes of things, from memory."""
    core, layout, now = _core(), get_layout(hass), time.time()
    layout = layout if isinstance(layout, dict) else {}   # none is saved yet
    heard, owned, classes = core._shadow_floor.feedback.now, persons_mod.owners(layout), layout.get("thing_classes") or {}
    pets = persons_mod.pet_persons(owned, classes)
    # What can stand for each person, and what of it is heard: a suitcase left at home says nothing of its owner.
    theirs = {p: [t for t in owned.get(p, ()) if persons_mod.locates_owner(layout, t, classes.get(t))] for p in wanted if p.startswith("person.")}
    # Heard by too few proxies, or just after a start, a thing is not placed, so not in `heard`.
    seen = lambda t: max((heard.get(t) or {}).get("t") or 0, (core._last_seen.get(t) or {}).get("updated") or 0) or None
    lines = {p: [t for t in things if core._presence_of(seen(t), now, layout) != "away"] for p, things in theirs.items()}
    under, of_persons = {t for things in lines.values() for t in things}, {t for things in theirs.values() for t in things}
    of_class = [t for t in heard if t not in of_persons and core.spot_accepts(of_classes, classes.get(t) or "")] if of_classes else []
    names = _thing_names(hass, {*under, *of_class, *(t for t in wanted if t not in theirs)}, layout)
    by_name, asked, words = lambda t: names.get(t, t).lower(), [], {}   # asked: [(thing or None, person or None)]
    for key in wanted:
        if key in theirs:
            words[key] = _person_says(hass, key)
            asked += [(t, key) for t in sorted(lines[key], key=by_name)] or [(None, key)]
        elif key not in under:
            asked.append((key, None))
    asked += [(t, None) for t in sorted(of_class, key=by_name)]
    stale, rows = min(core._tuning(layout, "stale_after_secs"), feedback_mod.STALE_SECS), {}   # no button for an answer that refusal() turns down
    for thing, person in asked:
        owner = (layout.get("thing_owners") or {}).get(thing)
        shown_as = person or (owner if owner in pets else None)   # a collar is the pet
        state = world.state(hass, shown_as) if shown_as else None
        icon = (layout.get("thing_icons") or {}).get(thing)
        at = heard.get(thing) or {"t": None, "said": {}}
        shadowed = shadow_mod.runs_for(layout, thing)   # a thing not placed since the setting changed still has the shadow's last word
        name = names.get(thing) or thing
        fresh, word, since = at["t"] is not None and now - at["t"] <= stale, words[person][1] if person and not thing else None, at["t"]
        if thing and not fresh:   # still heard, it is only not placed
            word, since = ("not placed", since) if core._presence_of(seen(thing), now, layout) == "here" else ("not heard", seen(thing))
        rows.setdefault(thing or person, {
            "thing": thing, "person": person, "name": (state.attributes.get("friendly_name") if state else None) or shown_as or name,
            "via": name if person and thing else None,   # which of a person's things it is
            "speaks": thing is not None and person in words and words[person][0] == thing, "word": word,   # why there is nothing to tap, for `age` seconds
            "picture": (state.attributes.get("entity_picture") if state else None) or (icon and (icon if icon.startswith("/") else f"/pitterpatter/{icon}")) or None,
            "class": classes.get(thing) or "", "t": at["t"], "age": None if since is None else round(now - since, 1), "fresh": fresh,
            "said": {model: p for model, p in at["said"].items() if shadowed or model not in ("shadow", "raw")},
            "at": at.get("at") if shadowed else None,
            "model": at.get("model"), "why": at.get("why")})   # "3d" when that is the published one, or why it is not
    return list(rows.values())


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/feedback/get",
    vol.Optional("things", default=list): [str],
    vol.Optional("classes", default=list): [str],
})
@websocket_api.async_response
async def ws_feedback_get(hass, connection, msg):
    connection.send_result(msg["id"], {"rows": _feedback_rows(hass, msg["things"], msg["classes"]), "floors": feedback_mod.plan(get_layout(hass)),
                                       "tally": _core()._shadow_floor.feedback.tally})


def ask_where(hass, key, valid_for=feedback_mod.VALID_SECS):
    """pitterpatter.ask_where: a question an automation can put about a thing, or about the one that speaks for a person now, answered
    within ``valid_for`` seconds of its placing. None for one PitterPatter does not know."""
    core, layout = _core(), get_layout(hass)
    kept, person = core._shadow_floor.feedback, key if key.startswith("person.") else None
    if not (person in persons_mod.owners(layout if isinstance(layout, dict) else {}) if person
            else key in kept.now or f"sensor.{key}_pitterpatter_room" in (hass.data.get("pitterpatter_sensors") or {})):
        return None
    rows = _feedback_rows(hass, [key])
    row = next((r for r in rows if r["speaks"] or not person), None)
    if row is None:   # the card has the phone they left at home, which does not say where they are
        word = _person_says(hass, person)[1]
        row = {**rows[0], "thing": None, "fresh": False, "word": "not placed" if word != "away" and any(r["word"] == "not placed" for r in rows) else word}
    now = time.time()
    question = until = None
    # An older place leaves too little time to answer, and one from after now is from before the clock was set back.
    if row["fresh"] and 0 <= now - row["t"] <= valid_for / 2 and feedback_mod.answerable(layout, row["said"]):
        question = kept.ask(row["thing"], key, row["t"], row["said"], valid_for, now, **({"model": row["model"]} if row["model"] else {}))
        until = row["t"] + valid_for
    return {"question": question, "thing": row["thing"], "person": person, "name": row["name"], "word": None if question else row["word"] or "not placed",
            "expires": until, "expires_in": int(until - now) if question else None,
            "answers": feedback_mod.answers(row["said"]) if question else []}


async def answer_where(hass, number, thing, answer, floor=None, room=None):
    """pitterpatter.answer_where: keep an answer to a question of ``ask_where`` about ``thing``, on what was said then. -> its id; ValueError with why not."""
    shadow = _core()._shadow_floor
    question = shadow.feedback.question(number, time.time())
    if question is None:
        raise ValueError("that was asked too long ago, or before PitterPatter was started")
    if thing not in (question["thing"], question["asked"]):   # whoever was asked about one thing does not answer for another
        raise ValueError(f"that question was not about {thing!r}")
    none = answer == "none"
    if (floor or room) and not none:
        raise ValueError("a floor and a room go only with none")
    chosen = {"floor": floor, "room": room} if none else next((a for a in feedback_mod.answers(question["said"]) if a["answer"] == answer), None)
    if chosen is None:
        raise ValueError(f"{answer!r} is not one of the answers")
    truth = {**feedback_mod.place(chosen["floor"], chosen["room"]), "none": none}
    if why := feedback_mod.refusal(get_layout(hass), {"t": question["shown"], "said": question["said"], "truth": truth, "none": none}, time.time()):
        raise ValueError(why)
    return await shadow.tapped(hass, question["thing"], question["shown"], question["said"], truth, source="asked", **question["by"])


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/feedback/answer",
    vol.Required("thing"): str,
    vol.Required("t"): vol.Coerce(float),
    vol.Required("said"): dict,
    vol.Required("truth"): dict,
    vol.Optional("none", default=False): bool,
    vol.Optional("model"): vol.Any(None, "3d"),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_feedback_answer(hass, connection, msg):
    """Where the thing really is, with what each model said on the card: ``t``, ``said`` and ``model`` as pitterpatter/feedback/get gave them."""
    shadow = _core()._shadow_floor
    if msg["thing"] not in shadow.feedback.now:
        return _error(connection, msg, f"PitterPatter does not track a thing called {msg['thing']!r}")
    if why := feedback_mod.refusal(get_layout(hass), msg, time.time()):
        return _error(connection, msg, why)
    if "model" not in msg:
        return _error(connection, msg, "This page is older than PitterPatter. Reload it and answer again")   # it cannot say which model it showed as published
    said = {model: feedback_mod.place(p["floor"], p["room"]) for model, p in msg["said"].items()}
    truth = {**feedback_mod.place(msg["truth"]["floor"], msg["truth"]["room"]), "none": msg["none"]}
    number = await shadow.tapped(hass, msg["thing"], msg["t"], said, truth, **({"model": msg["model"]} if msg.get("model") else {}))
    connection.send_result(msg["id"], {"id": number, "tally": shadow.feedback.tally})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/feedback/undo", vol.Required("answer"): vol.Coerce(int)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_feedback_undo(hass, connection, msg):
    shadow = _core()._shadow_floor
    if not await shadow.untapped(hass, msg["answer"]):
        return _error(connection, msg, "That answer is not kept any more", code="not_kept")
    connection.send_result(msg["id"], {"tally": shadow.feedback.tally})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/truth/mark",
    vol.Required("entity"): str,
    vol.Required("floor"): str,
    vol.Required("x"): vol.Coerce(float),
    vol.Required("y"): vol.Coerce(float),
    vol.Optional("window_secs", default=truth_mod.DEFAULT_WINDOW_SECS): vol.Coerce(float),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_mark(hass, connection, msg):
    """Record that ``entity`` is really at (x, y) on ``floor`` right now, from the
    cycles of the last ``window_secs``, and say which settings fit it best."""
    if not (math.isfinite(msg["x"]) and math.isfinite(msg["y"])):
        return _error(connection, msg, "x and y must be finite numbers")
    core = _core()
    since = time.time() - max(30.0, float(msg["window_secs"]))
    # Only the readings since it last moved: earlier ones describe another spot.
    epoch = core._frame_epoch.get(msg["floor"])
    async with TRUTH_LOCK:
        # Under the lock: an import moving this floor holds it until its old cycles are gone.
        if core._frame_epoch.get(msg["floor"]) != epoch:
            return _error(connection, msg, f"{msg['floor']} was just moved onto a new plan; reload the page and pin it again")
        samples, moved_t = truth_mod.pin_samples(core._truth_buffer, msg["entity"], msg["floor"], since)
        said = core._shadow_floor.said_now(msg["entity"])   # now: a cycle may end while the pin is saved
        if len(samples) < truth_mod.MIN_SAMPLES:
            why = f"You moved {round(time.time() - moved_t)}s ago - hold still a bit longer" if moved_t else "Wait a minute with it in place"
            return _error(connection, msg, f"{why} ({len(samples)} cycle(s) placed this thing on {msg['floor']} since, need {truth_mod.MIN_SAMPLES})")
        store = await load_truth(hass)
        x, y = round(float(msg["x"]), 2), round(float(msg["y"]), 2)
        # The same thing pinned at the same point from the very same cycles (a
        # repeated submit) is that pin, untouched, not a copy of it: copies
        # take every one of the k match slots and add nothing. New cycles make
        # a new pin, so Undo on the Live page only ever removes what it added.
        span = (samples[0].get("t"), samples[-1].get("t"))
        mark = next((
            m for m in store.get("marks", [])
            if (m.get("entity"), m.get("floor"), m.get("x"), m.get("y")) == (msg["entity"], msg["floor"], x, y)
            and m.get("samples") and (m["samples"][0].get("t"), m["samples"][-1].get("t")) == span
            and not m.get("refreshed")   # a kept pin's fresh window is not this submit
        ), None)
        if mark is None:
            mark = {"id": int(store.get("next_id") or 1), "entity": msg["entity"], "floor": msg["floor"], "x": x, "y": y, "t": time.time(), "samples": samples}
            store["next_id"] = mark["id"] + 1
            store.setdefault("marks", []).append(mark)
            await save_truth(hass, store)
            await core._shadow_floor.pinned(hass, mark, said)   # it says which of the two floors was right (shadow.py)
            await core._replace_truth_marks(hass, store.get("marks", []))
    rows = await _evaluate_mark(hass, core, mark)
    connection.send_result(msg["id"], {"mark": _mark_public(mark), "rows": rows, "current_weight": _current_weight(core, get_layout(hass), mark["entity"])})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/truth/list", vol.Optional("entity"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_list(hass, connection, msg):
    store = await load_truth(hass)
    marks = [m for m in store.get("marks", []) if not msg.get("entity") or m["entity"] == msg["entity"]]
    connection.send_result(msg["id"], {"marks": [_mark_public(m) for m in marks]})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/truth/delete", vol.Required("mark_id"): vol.Coerce(int)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_delete(hass, connection, msg):
    core = _core()
    async with TRUTH_LOCK:
        store = await load_truth(hass)
        before = len(store.get("marks", []))
        store["marks"] = [m for m in store.get("marks", []) if m.get("id") != msg["mark_id"]]
        await save_truth(hass, store)
        await core._shadow_floor.unpinned(hass, msg["mark_id"])
        await core._replace_truth_marks(hass, store.get("marks", []))
    connection.send_result(msg["id"], {"removed": before - len(store["marks"])})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/truth/keep", vol.Required("mark_id"): vol.Coerce(int), vol.Required("keep"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_keep(hass, connection, msg):
    """Keep a pin fresh (it re-takes its readings hourly while its thing sits
    still there, see truth.refresh), or stop."""
    core = _core()
    async with TRUTH_LOCK:
        store = await load_truth(hass)
        mark = next((m for m in store.get("marks", []) if m.get("id") == msg["mark_id"]), None)
        if mark is None:
            return _error(connection, msg, f"No pin {msg['mark_id']}")
        if msg["keep"]:
            mark["keep"] = True
            mark["origin"] = truth_mod.origin(mark.get("samples") or [])
            mark.pop("stale", None)
        else:
            for k in ("keep", "stale", "origin"):
                mark.pop(k, None)
        await save_truth(hass, store)
        await core._replace_truth_marks(hass, store.get("marks", []))
    connection.send_result(msg["id"], {"mark": _mark_public(mark)})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/truth/evaluate", vol.Optional("entity"): str, vol.Optional("mark_id"): vol.Coerce(int)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_evaluate(hass, connection, msg):
    """Every mark (or one thing's, or one mark) re-solved under the settings in force
    now: the accuracy figure per thing, plus the full sweep for a single mark."""
    core = _core()
    store = await load_truth(hass)
    data = get_layout(hass)
    marks = [m for m in store.get("marks", []) if (not msg.get("entity") or m["entity"] == msg["entity"]) and (msg.get("mark_id") is None or m["id"] == msg["mark_id"])]
    if msg.get("mark_id") is not None:
        if not marks:
            return _error(connection, msg, "No such mark")
        mark = marks[0]
        rows = await _evaluate_mark(hass, core, mark)
        return connection.send_result(msg["id"], {"mark": _mark_public(mark), "rows": rows, "current_weight": _current_weight(core, data, mark["entity"])})
    by_mark, per_mark = {}, []
    for mark in marks:
        w = _current_weight(core, data, mark["entity"])
        rows = await _evaluate_mark(hass, core, mark, weights=(w,), gains=(1.0,))
        row = rows[0] if rows else None
        by_mark[mark["id"]] = (mark["entity"], row)
        per_mark.append({**_mark_public(mark), "current": row})
    connection.send_result(msg["id"], {"things": truth_mod.summarize(by_mark), "marks": per_mark})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/truth/health"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_health(hass, connection, msg):
    """The pins worth a second look (truth.pin_health): each pin re-solved at
    its thing's current settings with and without every pin that guides it.
    And where a pin is missing: the places things rest with none near."""
    core = _core()
    store = await load_truth(hass)
    data = get_layout(hass)
    marks = list(store.get("marks", []))   # a copy: a pin can be forgotten while this awaits
    effects = {}
    for mark in marks:
        w = _current_weight(core, data, mark["entity"])
        rows = {r["weight"]: r for r in await _evaluate_mark(hass, core, mark, weights=(0.0, w) if w > 0 else (0.0,), gains=(1.0,))}
        effect = effects[mark["id"]] = {"own_m": (rows.get(0.0) or {}).get("mean_m"), "without": {}}
        if w <= 0 or w not in rows:
            continue
        for pin_id in await _mark_guides(hass, core, mark):
            without = await _evaluate_mark(hass, core, mark, weights=(w,), gains=(1.0,), exclude=(pin_id,))
            # Only the same cycles compare: one that cannot be placed without the pin would skew the mean.
            # shortcut: the count is compared, not the cycles; upgrade if truth.evaluate ever returns which were placed.
            if without and without[0]["samples"] == rows[w]["samples"]:
                effect["without"][pin_id] = round(rows[w]["mean_m"] - without[0]["mean_m"], 2)
    connection.send_result(msg["id"], {"pins": truth_mod.pin_health(marks, effects), "checked": len(marks), **await _pin_gaps(hass, core, data)})


async def _pin_gaps(hass, core, layout):
    """Where things rest with no pin near (truth.pin_gaps), and the hours of history that is from."""
    if not isinstance(layout, dict):
        return {"gaps": [], "history_hours": 0.0}
    hist, now = core.get_position_history(hass), time.time()
    # Copies of the tracks (cheap on the loop), read in the executor. Only the
    # things Bluetooth places: a robot rests on its dock and takes no pin. A
    # thing on the geometric fit alone is listed too: its first pin is how it
    # finds out whether the fingerprint would place it better (Apply best fit).
    wins = {ent: win[0] for ent in core._truth_buffer.entities() if (win := hist.window(ent, 0.0, now))}
    scales = {f.get("name"): f.get("scale") for f in layout.get("floor", [])}
    pins = {
        ent: [(r["floor"], r["x"] / scales[r["floor"]], r["y"] / scales[r["floor"]]) for r in core._mark_refs(layout, ent) or [] if scales.get(r["floor"])]
        for ent in wins
    }
    gaps = await hass.async_add_executor_job(
        lambda: truth_mod.pin_gaps(layout, {ent: history_mod._PointView(w, 0, len(w.t)) for ent, w in wins.items()}, pins))
    oldest = min((w.t[0] for w in wins.values()), default=now)
    return {"gaps": gaps, "history_hours": round((now - oldest) / 3600, 1)}


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/truth/apply",
    vol.Required("entity"): str,
    vol.Required("weight"): vol.Coerce(float),
    vol.Optional("gain", default=1.0): vol.Coerce(float),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_truth_apply(hass, connection, msg):
    """Make an evaluated row the thing's settings: its blend weight, and the gain
    multiplier folded into its learned gain (and remembered across restarts)."""
    core = _core()
    entity, weight, gain = msg["entity"], float(msg["weight"]), float(msg["gain"])
    if not 0.0 <= weight <= 1.0 or not gain > 0:
        return _error(connection, msg, "weight must be 0..1 and gain positive")
    async with LAYOUT_LOCK:
        data = get_layout_for_edit(hass)
        if not isinstance(data, dict):
            return _error(connection, msg, "No layout saved yet")
        weights = data.get("thing_fp_weights") if isinstance(data.get("thing_fp_weights"), dict) else {}
        weights[entity] = round(weight, 3)
        data["thing_fp_weights"] = weights
        seeds = data.get("thing_fp_gains") if isinstance(data.get("thing_fp_gains"), dict) else {}
        new_gain = core._fingerprint_db.thing_gain.get(entity, seeds.get(entity, 1.0)) * gain
        new_gain = min(fingerprint_mod.LEARNED_GAIN_MAX, max(fingerprint_mod.LEARNED_GAIN_MIN, new_gain))
        seeds[entity] = round(new_gain, 4)
        data["thing_fp_gains"] = seeds
        core._fingerprint_db.thing_gain[entity] = new_gain
        await save_layout(hass, data)
    connection.send_result(msg["id"], {"entity": entity, "fp_weight": weights[entity], "thing_gain": seeds[entity], "estimator": truth_mod.estimator_for(weight)})


# --- history -----------------------------------------------------------------

TIMELINE_JOBS = 2   # timelines built at once; the rest wait their turn


def _history(hass):
    core = _core()
    hist = core.get_position_history(hass)
    hist.configure(history_mod.history_config(get_layout(hass)))
    hist.evict_all()
    return hist


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/history/index"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_history_index(hass, connection, msg):
    core = _core()
    hist = _history(hass)
    files, size = await hass.async_add_executor_job(history_mod.disk_usage, core.history_dir(hass))
    connection.send_result(msg["id"], {
        "now": time.time(),
        "config": dict(hist.cfg),
        "things": [dict(hist.retained(e) or {}, ent=e) for e in hist.entities()],
        "disk": {"files": files, "bytes": size},
    })


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/history/get",
    vol.Required("entity"): str,
    vol.Optional("from"): vol.Coerce(float),
    vol.Optional("to"): vol.Coerce(float),
    vol.Optional("max_points"): vol.Coerce(int),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_history_get(hass, connection, msg):
    core = _core()
    hist = _history(hass)
    now = time.time()
    to = msg.get("to") or now
    frm = msg.get("from") or (to - hist.cfg["max_age"])
    if frm > to:
        frm, to = to, frm
    max_points = int(min(max(2, msg.get("max_points") or core.HISTORY_DEFAULT_POINTS), core.HISTORY_MAX_QUERY_POINTS))
    # The window is copied here, on the loop; decimating it (a pass over every
    # point, more for a week of a busy thing) runs in a worker thread.
    win = hist.window(msg["entity"], frm, to)
    data = await hass.async_add_executor_job(history_mod.query_window, msg["entity"], win, frm, to, max_points)
    data.update({"now": now, "from": frm, "to": to, "retained": hist.retained(msg["entity"]), "config": dict(hist.cfg)})
    connection.send_result(msg["id"], data)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/history/timeline",
    vol.Required("entity"): str,
    vol.Optional("hours"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=24 * 31)),
})
@websocket_api.async_response
async def ws_history_timeline(hass, connection, msg):
    """Where one thing has been, as stays: floor, room, spot, from - to.

    What the Live page's timeline and its "here for" line are drawn from.
    Covers the last ``hours`` (default 24), capped at what history retains.
    Open to every user, so one who is not an administrator may ask only about a
    thing tracked now, and is told of nothing outside the window.
    """
    admin = connection.user.is_admin
    if not admin and not _shown_on_live(hass, msg["entity"]):
        return _error(connection, msg, "Not a tracked thing")
    async with hass.data.setdefault("pitterpatter_timeline_jobs", asyncio.Semaphore(TIMELINE_JOBS)):
        # Not _history(): ageing every track is the flush's job, and the window below is bounded by time itself.
        hist = _core().get_position_history(hass)
        hist.configure(history_mod.history_config(get_layout(hass)))
        now = time.time()
        hours = float(msg.get("hours") or 24.0)
        if not admin:
            hours = min(24.0, hours)   # a day at most. 24 first, so that "nan" is 24
        span = min(hours * 3600.0, hist.cfg["max_age"])
        win = hist.window(msg["entity"], now - span, now)
        data = await hass.async_add_executor_job(history_mod.timeline_window, msg["entity"], win, now - span, now)
        data["now"] = now
        if admin:
            data["retained"] = hist.retained(msg["entity"])   # the whole record's span: not for others
    connection.send_result(msg["id"], data)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/floor_bias_map",
    vol.Required("floor"): str,
    vol.Required("other"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_bias_map(hass, connection, msg):
    """This floor's election prior against another's, per half-metre cell (see floor_bias_map)."""
    core = _core()
    layout = get_layout(hass)
    frames = core._floor_frames(hass, layout)
    result = await hass.async_add_executor_job(core.floor_bias_map, layout, frames, msg["floor"], msg["other"])
    if result is None:
        return _error(connection, msg, "both floors need a scale and this one needs rooms")
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/thing/readings", vol.Required("entity"): str})
@websocket_api.async_response
async def ws_thing_readings(hass, connection, msg):
    """Per placed proxy, the reading PitterPatter would use for one thing, and why not.

    The answer to "Bermuda hears it there, so why does PitterPatter not use it":
    for every placed receiver, whether a reading was found by the proxy's
    address or by its slug, its distance and age, and whether the stale gate
    would drop it. Also lists every prefix Bermuda's tracked devices publish
    that resembles this thing's, since two devices sharing a prefix would
    overwrite each other's readings.
    """
    core = _core()
    ent = msg["entity"]
    layout = get_layout(hass) or {}
    max_age = core._reading_max_age(layout)
    stale_factor = core._tuning(layout, "stale_interval_factor")
    use_history = core._tuning(layout, "distance_estimator") == "median" or bool(stale_factor)
    by_address = bermuda_source.async_get_readings_by_address(hass, include_history=use_history) or {}
    by_slug = bermuda_source.async_get_readings(hass, include_history=use_history) or {}
    rows = []
    for floor in layout.get("floor", []):
        for rx in floor.get("receivers", []):
            address = str(rx.get("address") or "").lower()
            reading, source = by_address.get((ent, address)), "address"
            if reading is None:
                reading, source = by_slug.get((ent, rx.get("entity_id"))), "slug"
            age = None if reading is None else reading.get("age")
            limit = core._stale_limit(reading, max_age, stale_factor)
            rows.append({
                "floor": floor.get("name"),
                "receiver": rx.get("entity_id"),
                "address": address or None,
                "source": source if reading is not None else None,
                "distance": None if reading is None else reading.get("distance"),
                "age": age,
                "stale": bool(limit and age is not None and age > limit),
                "stale_after": limit,
            })
    # The usual-gap rule gives way when it would leave no floor three receivers.
    # Ask the solver's own code, on a copy: if it took a reading the rule calls
    # stale, it fell back to reading_max_age for this thing.
    probe = copy.deepcopy(layout)
    for floor in probe.get("floor", []):
        for rx in floor.get("receivers", []):
            rx.pop("distance", None)
    await core.update_receiver_radii(hass, {"entity": ent, "data": probe})
    used = {(f.get("name"), rx.get("entity_id")) for f in probe.get("floor", []) for rx in f.get("receivers", []) if "distance" in rx}
    if any(r["stale"] and (r["floor"], r["receiver"]) in used for r in rows):
        for r in rows:
            r["stale_after"] = max_age
            r["stale"] = bool(max_age and r["age"] is not None and r["age"] > max_age)
    stem = ent.rsplit("_", 1)[0]
    prefixes = sorted({p for p, _a in by_address if p == ent or p.startswith(stem)})
    connection.send_result(msg["id"], {
        "entity": ent, "max_age": max_age, "receivers": rows, "similar_prefixes": prefixes,
        "address_keys_for_entity": sum(1 for p, _a in by_address if p == ent),
    })


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/history/clear", vol.Optional("entity"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_history_clear(hass, connection, msg):
    core = _core()
    hist = core.get_position_history(hass)
    entity = msg.get("entity")
    dirpath = core.history_dir(hass)
    async with core._history_lock(hass):
        hist.forget(entity or None)
        if entity:
            removed = await hass.async_add_executor_job(history_mod.drop_entity, dirpath, entity)
        else:
            removed = await hass.async_add_executor_job(history_mod.clear_segments, dirpath)
    connection.send_result(msg["id"], {"cleared": entity or "*", "removed": removed})


# --- calibration, self-test, receivers ------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/calibration/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_status(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/calibration/action",
    vol.Required("action"): str,
    vol.Optional("floor"): vol.Any(None, str),
    vol.Optional("duration"): vol.Any(None, vol.Coerce(int)),
    vol.Optional("enabled"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_action(hass, connection, msg):
    if msg["action"] == "auto" and "enabled" not in msg:
        return _error(connection, msg, 'The "auto" action needs "enabled": true or false')
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/selftest"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_selftest(hass, connection, msg):
    core = _core()
    result = await core.async_run_selftest(hass)
    state, attrs = core._selftest_summary(result)
    connection.send_result(msg["id"], {"result": result, "state": state, "summary": attrs, "breakdown": core.selftest_breakdown(result)})


# What a proxy's own entities are called, whatever the integration prefixes
# them with: (key, suffix) pairs matched against the entity id.
PROXY_FACTS = (
    ("esphome_version", "_esphome_version"),
    ("project_version", "_project_version"),
    ("project_name", "_project_name"),
    ("uptime", "_uptime"),
    ("ip", "_ip"),
    ("ssid", "_ssid"),
    ("wifi_signal", "_wifi_signal"),
    ("temperature", "_internal_temperature"),
    ("reset_reason", "_reset_reason"),
    ("chip_mac", "_esp_mac_address"),
    ("generation", "_wifi_generation"),
    ("channel", "_wifi_channel"),
    ("adverts_forwarded", "_ble_adverts_forwarded"),
    ("adverts_dropped", "_ble_adverts_dropped"),
    ("drop_rate", "_ble_advert_drop_rate"),
    ("irks_loaded", "_ble_irks_loaded"),
    ("rpas_dropped", "_ble_rpas_dropped"),
    ("uuid_allowed", "_ble_service_uuid_allowed"),
    # The two counters every proxy keeps enabled (the totals above are
    # disabled by default since ble-proxy 2026.11.07.9): per minute, 5 min window.
    ("probes_forwarded", "_ble_probes_forwarded"),
    ("other_forwarded", "_ble_other_forwarded"),
)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/proxy/info", vol.Required("proxy"): str})
@websocket_api.async_response
async def ws_proxy_info(hass, connection, msg):
    """What one proxy is and what it is doing: its own sensors, and how many
    things it is hearing right now.

    A proxy's entities are named after it but prefixed differently by each
    integration (esphome names some for the area too), so they are found by
    matching the proxy's slug and a known suffix rather than by guessing a
    whole entity id.
    """
    core = _core()
    slug = str(msg["proxy"])
    layout = get_layout(hass) or {}
    rx = next((r for f in layout.get("floor", []) for r in f.get("receivers", [])
               if r.get("entity_id") == slug), None)
    if rx is None:
        return _error(connection, msg, f"No proxy called {slug} is placed")
    address = str(rx.get("address") or "").lower()

    # Its own entities, found through its device: a proxy's entity ids are
    # not always named after it (a Shelly running ESPHome publishes its
    # version as ble_<name>_esphome_version), but they all hang off the same
    # device. Anything named after it counts too, for proxies with no device.
    device = _proxy_device(hass, slug, address)
    candidates = set(device.pop("entity_ids", ()))
    facts = {}
    for state in hass.states.async_all():
        eid = state.entity_id
        if eid not in candidates and slug not in eid:
            continue
        for key, suffix in PROXY_FACTS:
            if eid.endswith(suffix) and key not in facts:
                facts[key] = {"entity_id": eid, "state": state.state,
                              "unit": state.attributes.get("unit_of_measurement"),
                              "name": state.attributes.get("friendly_name")}

    # How many things it hears: the readings Bermuda has for it right now,
    # judged by the same staleness gate the solver uses.
    max_age = core._reading_max_age(layout)
    # A set of things: both maps carry the same reading, under the address
    # and under the slug, so adding the two counted every thing twice.
    heard_things = set()
    for readings, want in ((bermuda_source.async_get_readings_by_address(hass), address),
                           (bermuda_source.async_get_readings(hass), slug)):
        for (ent, key), reading in (readings or {}).items():
            if key == want and isinstance(reading, dict):
                age = reading.get("age")
                if age is None or age <= max_age:
                    heard_things.add(ent)
    heard = len(heard_things)

    connection.send_result(msg["id"], {
        "proxy": slug,
        "address": address,
        "height": rx.get("height"),
        "facts": facts,
        "heard": heard,
        "device": device,
    })


def _proxy_device(hass, slug, address):
    """What the device registry knows: the board and firmware of the node
    itself, its Wi-Fi MAC, and the chip, which ESPHome records on the separate
    device it creates for the Bluetooth address Bermuda tracks.
    """
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415

    devices, entities = dr.async_get(hass), er.async_get(hass)
    out = {}
    # Home Assistant's bluetooth integration gives the address Bermuda tracks
    # a device of its own, carrying the chip and pointing at the node that
    # owns it. Some nodes claim that address too, so the chip is only read
    # from a device that hangs off another - never from the node itself.
    matches = [d for d in _core()._iter_registry_devices(devices)
               if any(kind == "bluetooth" and str(v).lower() == address for kind, v in d.connections)]
    scanner = next((d for d in matches if d.via_device_id), None)
    node = devices.async_get(scanner.via_device_id) if scanner else next((d for d in matches if not d.via_device_id), None)
    if node is None:
        entry = next((e for e in entities.entities.values() if slug in e.entity_id and e.device_id), None)
        node = devices.async_get(entry.device_id) if entry else None
    if scanner is None and node is not None:
        scanner = next((d for d in _core()._iter_registry_devices(devices)
                        if d.via_device_id == node.id and any(kind == "bluetooth" for kind, _ in d.connections)), None)
    if scanner:
        out["chip"] = scanner.model
    if node:
        out.update(board=node.model, maker=node.manufacturer, firmware=node.sw_version,
                   wifi_mac=next((v for kind, v in node.connections if kind == "mac"), None),
                   entity_ids=[e.entity_id for e in er.async_entries_for_device(entities, node.id, True)])
    return out


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/scanner_linking"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scanner_linking(hass, connection, msg):
    core = _core()
    layout = get_layout(hass)
    connection.send_result(msg["id"], core._scanner_linking(hass, layout or ""))


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/beacon_links"})
@websocket_api.async_response
async def ws_beacon_links(hass, connection, msg):
    """For every tracked device, the receivers currently hearing it, nearest first."""
    core = _core()
    connection.send_result(msg["id"], {"beacons": _safe(lambda: core._beacon_links(hass), [])})


def _firmware_by_address(hass):
    """Each Bluetooth address's node firmware, as Home Assistant records it:
    "<project version> (ESPHome <version>)". The address's own device hangs off
    the node (via_device), which carries the version.
    """
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    devices = dr.async_get(hass)
    out = {}
    for d in _core()._iter_registry_devices(devices):
        node = devices.async_get(d.via_device_id) if getattr(d, "via_device_id", None) else d
        fw = getattr(node, "sw_version", None)
        for kind, value in getattr(d, "connections", ()) or ():
            if kind == "bluetooth" and fw:
                out.setdefault(str(value).lower(), fw)
    return out


_FIRMWARE_PARTS = (("ESPHome", re.compile(r"\(ESPHome (\d+(?:\.\d+)*)(?![\d.])")), ("ble-proxy", re.compile(r"\+ble(\d+(?:\.\d+)*)(?![\d.])")))


def firmware_behind(rows):
    """Mark each row whose ESPHome or ble-proxy version is older than the one
    most of the placed proxies run: an update that failed, or one that never
    reached it. Sets row["firmware_behind"] to a short reason, or None.
    Only builds of the ble-proxy package ("+ble" in the version) are compared:
    wall tablets and vendor firmware keep their own ESPHome on purpose.
    """
    def ver(s):
        return tuple(int(x) for x in s.split("."))

    found = {name: {} for name, _ in _FIRMWARE_PARTS}
    for i, r in enumerate(rows):
        fw = r.get("firmware") or ""
        if "+ble" not in fw:
            continue
        for name, pattern in _FIRMWARE_PARTS:
            m = pattern.search(fw)
            if m:
                found[name][i] = m.group(1)
    reasons = {}
    for name, versions in found.items():
        counts = {}
        for v in versions.values():
            counts[v] = counts.get(v, 0) + 1
        if len(counts) < 2:
            continue
        # The most common version; a tie goes to the newer one.
        usual = max(counts, key=lambda v: (counts[v], ver(v)))
        for i, v in versions.items():
            if ver(v) < ver(usual):
                reasons.setdefault(i, []).append(f"{name} {v}, most run {usual}")
    for i, r in enumerate(rows):
        r["firmware_behind"] = "; ".join(reasons[i]) if i in reasons else None
    return rows


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/receivers"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_receivers(hass, connection, msg):
    """Every placed receiver with its liveness, plus scanners Bermuda knows
    that are not placed on any floor."""
    core = _core()
    dom = hass.data.get(core.DOMAIN, {})
    offline = set(dom.get("rl_offline") or [])
    ages = dom.get("rl_ages") or {}
    directory = bermuda_source.async_get_scanner_directory(hass) or {}
    by_slug = {info.get("slug"): (addr, info) for addr, info in directory.items() if info.get("slug")}
    layout = get_layout(hass) or {}
    firmware = _firmware_by_address(hass)
    placed = []
    placed_addresses = set()
    for floor in layout.get("floor", []) if isinstance(layout, dict) else []:
        for rx in floor.get("receivers", []) or []:
            slug = rx.get("entity_id")
            address = (rx.get("address") or "").lower() or None
            info = directory.get(address) if address else None
            if info is None and slug in by_slug:
                address, info = by_slug[slug]
            if address:
                placed_addresses.add(address)
            placed.append({
                "slug": slug,
                "address": address,
                "floor": floor.get("name"),
                "x": (rx.get("cords") or {}).get("x"),
                "y": (rx.get("cords") or {}).get("y"),
                "height": rx.get("height"),
                "correction": rx.get("correction"),
                "online": slug not in offline,
                "age": ages.get(slug),
                "name": info.get("name") if info else None,
                "area": info.get("area_name") if info else None,
                "last_seen_age": info.get("last_seen_age") if info else None,
                "matched": info is not None,
                "firmware": firmware.get(address) if address else None,
            })
    firmware_behind(placed)
    ignored = ignored_scanners(layout)
    unplaced = [
        {"address": addr, "slug": info.get("slug"), "name": info.get("name"), "area": info.get("area_name"),
         "last_seen_age": info.get("last_seen_age")}
        for addr, info in directory.items() if addr not in placed_addresses and addr not in ignored
    ]
    connection.send_result(msg["id"], {"placed": placed, "unplaced": unplaced, "ignored": _ignored_scanner_rows(hass, layout)})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/adjust_zones",
    vol.Optional("target", default="zones"): str,
    vol.Optional("zones", default=list): list,
    vol.Optional("subzones", default=list): list,
    vol.Optional("options", default=dict): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_adjust_zones(hass, connection, msg):
    from .zone_adjust import adjust_subzones, adjust_zones  # noqa: PLC0415

    target = "subzones" if msg.get("target") == "subzones" else "zones"
    zones, subzones, options = msg.get("zones") or [], msg.get("subzones") or [], msg.get("options") or {}
    if target == "subzones" and not subzones:
        return _error(connection, msg, "No sub-zones to adjust")
    if target == "zones" and not zones:
        return _error(connection, msg, "No zones to adjust")
    func = adjust_subzones if target == "subzones" else adjust_zones
    try:
        result = await hass.async_add_executor_job(func, zones, subzones, options)
    except Exception as e:  # noqa: BLE001
        _LOGGER.error("adjust_zones (%s) failed: %s", target, e)
        return _error(connection, msg, "Zone adjustment failed")
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/registration",
    vol.Optional("layout"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_registration(hass, connection, msg):
    """How the floors stack, from their shared pins (registration.py).

    Given a ``layout`` it grades that - the Edit page sends its unsaved draft,
    so a pin's effect on the fit shows while it is still being dragged.
    """
    from . import registration  # noqa: PLC0415

    layout = msg.get("layout") or get_layout(hass) or {}
    # Off the loop: the suspect search is combinatorial in the pin count, and
    # this is called with whatever draft the editor holds, on every drag.
    connection.send_result(msg["id"], await hass.async_add_executor_job(registration.report, layout))


# --- replay -----------------------------------------------------------------------

# An hour of log is some 10,000 rows held in memory, so one replay runs at a time.
REPLAY_MAX_HOURS = 48
_replay_running = False


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/replay",
    vol.Required("tuning"): dict,
    vol.Optional("hours", default=6.0): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=REPLAY_MAX_HOURS)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_replay(hass, connection, msg):
    """What other room tuning would have done over the election log (replay.compare)."""
    from . import election_log, replay  # noqa: PLC0415

    core = _core()
    layout = get_layout(hass)
    if not isinstance(layout, dict) or not layout.get("floor"):
        return _error(connection, msg, "No floor plan yet")
    unknown = sorted(k for k in msg["tuning"] if k not in replay.ROOM_KEYS or k not in core.TUNING_SPEC)
    if unknown:
        return _error(connection, msg, f"Only the room election can be replayed, not {', '.join(unknown)}")
    # An out-of-range value would be replayed as the default while the page showed the value asked for.
    bad = sorted(k for k, v in msg["tuning"].items() if core._coerce_tuning(k, v) is None)
    if bad:
        return _error(connection, msg, "Out of range: " + ", ".join(f"{k} takes {core.TUNING_SPEC[k][2]:g} to {core.TUNING_SPEC[k][3]:g}" for k in bad))
    global _replay_running
    if _replay_running:
        return _error(connection, msg, "A replay is already running")
    habits = copy.deepcopy(core._engine.habits)   # here on the loop, where they are learned

    def work():
        global _replay_running
        try:
            return replay.compare(core, layout, replay.load_rows(election_log.get(hass).dirpath, msg["hours"]), msg["tuning"], habits)
        finally:
            _replay_running = False   # here, not after the await: a closed page cancels that, not the thread

    _replay_running = True
    out = await hass.async_add_executor_job(work)
    if not out.get("rows"):
        return _error(connection, msg, "The election log has nothing for that window: set election_log_hours above 0 and let it record")
    connection.send_result(msg["id"], out)


# --- PitterPatter: Lab answers these, and pitterpatter/advice and pitterpatter/receiver_report: the core keeps who may ask, and the fields ---


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/kpi",
    vol.Optional("hours", default=12.0): vol.Coerce(float),
    vol.Optional("baseline"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_kpi(hass, connection, msg):
    """How steady the rooms and floors were over the window, and with ``baseline`` what changed since that one."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/kpi/baselines"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_kpi_baselines(hass, connection, msg):
    """The saved windows."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/kpi/baseline/save",
    vol.Required("name"): str,
    vol.Optional("hours", default=12.0): vol.Coerce(float),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_kpi_baseline_save(hass, connection, msg):
    """Keep the window as it is now under ``name``."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/kpi/baseline/delete", vol.Required("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_kpi_baseline_delete(hass, connection, msg):
    """Forget a saved window."""
    await _to_addon(hass, connection, msg)


# --- Bermuda management ------------------------------------------------------------


def _bermuda_result(connection, msg, value, feature="device_management"):
    if value is None:
        return _error(connection, msg, f"This Bermuda build has no {feature} API; update Bermuda")
    connection.send_result(msg["id"], value)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/candidates", vol.Optional("max_age"): vol.Coerce(float)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_candidates(hass, connection, msg):
    rows = bermuda_source.async_get_device_candidates(hass, max_age=msg.get("max_age"))
    if rows:
        # The proxies' own calibration iBeacon is not a device anyone tracks; keep it out of every list.
        rows = [r for r in rows if not str(r.get("address") or r.get("config_value") or "").lower().replace("-", "").startswith(PROBE_BEACON_UUID)]
    _bermuda_result(connection, msg, None if rows is None else {"candidates": rows})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/tracked"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_tracked(hass, connection, msg):
    tracked = bermuda_source.async_get_tracked_devices(hass)
    _bermuda_result(connection, msg, None if tracked is None else {"tracked": tracked}, feature="tracked_devices")


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/bermuda/track",
    vol.Optional("add", default=list): [str],
    vol.Optional("remove", default=list): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_track(hass, connection, msg):
    add, remove = msg.get("add") or [], msg.get("remove") or []
    # Resolve the slugs of the devices being removed BEFORE Bermuda forgets
    # them, so their PitterPatter sensors and devices go too; otherwise Bermuda's
    # reload leaves four "unavailable" sensors per device behind.
    slugs = _tracked_slugs_for(hass, remove) if remove else []
    devices = await bermuda_source.async_set_tracked_devices(hass, add=add, remove=remove)
    if devices is not None and slugs:
        from .sensor import remove_sensors_for_things  # noqa: PLC0415 - sensor imports this package

        remove_sensors_for_things(hass, slugs)
    _bermuda_result(connection, msg, None if devices is None else {"configured_devices": devices})


def _tracked_slugs_for(hass, keys):
    """Thing slugs of the tracked devices named by address, unique_id or slug."""
    wanted = {str(k).lower() for k in keys}
    slugs = []
    for address, dev in (bermuda_source.async_get_tracked_devices(hass) or {}).items():
        ids = {str(address).lower(), str(dev.get("unique_id") or "").lower(), str(dev.get("slug") or "").lower()}
        if ids & wanted and dev.get("slug"):
            slugs.append(dev["slug"])
    return slugs


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/findmy"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_findmy(hass, connection, msg):
    rows = bermuda_source.async_get_findmy_accessories(hass)
    _bermuda_result(connection, msg, None if rows is None else {"accessories": rows})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/bermuda/findmy/add",
    vol.Required("accessory_json"): str,
    vol.Optional("name"): vol.Any(None, str),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_findmy_add(hass, connection, msg):
    try:
        added = await bermuda_source.async_add_findmy_accessory(hass, msg["accessory_json"], msg.get("name"))
    except Exception as e:  # noqa: BLE001 - FindMyKeyError carries the reason
        return _error(connection, msg, f"Invalid accessory keys: {e}")
    _bermuda_result(connection, msg, added)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/irk/add",
    vol.Required("irk"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_add(hass, connection, msg):
    """Add a phone or watch by its Identity Resolving Key.

    A modern phone changes its Bluetooth address every few minutes, so it can
    only be followed by the key that generates those addresses. Home Assistant
    owns that: private_ble_device resolves the rotating address and Bermuda
    tracks what it resolves. Rather than send people to a different page to
    paste a key, drive that integration's own flow from here and turn its two
    failures into something worth reading.
    """
    irk = str(msg["irk"]).strip()
    if not irk:
        return _error(connection, msg, "Paste the key first")
    flow = hass.config_entries.flow
    try:
        started = await flow.async_init("private_ble_device", context={"source": "user"})
        result = await flow.async_configure(started["flow_id"], {"irk": irk})
    except Exception as e:  # noqa: BLE001 - an unknown flow, or one that changed shape
        return _error(connection, msg, f"Home Assistant could not take the key: {e}")

    if result.get("type") == "create_entry":
        return connection.send_result(msg["id"], {"title": result.get("title"), "irk": irk})
    errors = result.get("errors") or {}
    reason = errors.get("irk") or result.get("reason") or "unknown"
    try:
        await flow.async_abort(started["flow_id"])
    except Exception:  # noqa: BLE001 - already gone
        pass
    if reason == "irk_not_valid":
        return _error(connection, msg, "That is not a valid key: it should be 32 hex characters, or base64 ending in '='")
    if reason == "irk_not_found":
        return _error(connection, msg, "The key is valid, but nothing near a proxy is using it right now. "
                                       "Wake the phone and keep it near a proxy for a moment, then try again")
    if reason == "bluetooth_not_available":
        return _error(connection, msg, "Home Assistant has no Bluetooth scanner, so it cannot check the key")
    return _error(connection, msg, f"Home Assistant refused the key: {reason}")


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/findmy/remove", vol.Required("address"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_findmy_remove(hass, connection, msg):
    removed = await bermuda_source.async_remove_findmy_accessory(hass, msg["address"])
    _bermuda_result(connection, msg, None if removed is None else {"removed": bool(removed)})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/options"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_options(hass, connection, msg):
    options = bermuda_source.async_get_options(hass)
    _bermuda_result(connection, msg, None if options is None else {"options": options})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/options/set", vol.Required("options"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_options_set(hass, connection, msg):
    try:
        options = await bermuda_source.async_set_options(hass, dict(msg["options"]))
    except ValueError as e:
        return _error(connection, msg, e)
    _bermuda_result(connection, msg, None if options is None else {"options": options})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/scanners"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_scanners(hass, connection, msg):
    directory = bermuda_source.async_get_scanner_directory(hass)
    _bermuda_result(connection, msg, None if directory is None else {"scanners": directory}, feature="scanners")


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/tile_identities"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_tile_identities(hass, connection, msg):
    """Every Tile ID Bermuda has read, with the area / loudest receiver it was last heard at."""
    ids = bermuda_source.async_get_tile_identities(hass)
    _bermuda_result(connection, msg, None if ids is None else {"identities": ids}, feature="tile_identity")


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/bermuda/tile/bind",
    vol.Required("tile_id"): str,
    vol.Required("uid"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_tile_bind(hass, connection, msg):
    """Declare which Tile ID belongs to a configured Tile (the user knows which tag is on which keys)."""
    try:
        result = await bermuda_source.async_bind_tile(hass, msg["tile_id"], msg["uid"])
    except ValueError as e:
        return _error(connection, msg, str(e))
    _bermuda_result(connection, msg, result, feature="tile_identity")


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/bermuda/tile/adopt",
    vol.Required("tile_id"): str,
    vol.Required("address"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_tile_adopt(hass, connection, msg):
    """The user points at the live Tile address a configured Tile is using now."""
    try:
        result = await bermuda_source.async_bind_tile_address(hass, msg["tile_id"], msg["address"])
    except ValueError as e:
        return _error(connection, msg, str(e))
    _bermuda_result(connection, msg, result, feature="tile adoption")


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/scanner_ranging", vol.Optional("max_age"): vol.Coerce(float)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_scanner_ranging(hass, connection, msg):
    """Receiver-to-receiver ranges from Bermuda: {"scanners": {tx: {rx: {distance, age, ...}}}}.
    What the fingerprint references are built from; also how an unplaced
    receiver's position is estimated."""
    ranging = bermuda_source.async_get_scanner_ranging(hass, max_age=msg.get("max_age"))
    _bermuda_result(connection, msg, ranging, feature="scanner_ranging")


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/bermuda/tiles"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bermuda_tiles(hass, connection, msg):
    diag = bermuda_source.async_get_tile_diagnostics(hass)
    _bermuda_result(connection, msg, None if diag is None else {"tiles": diag}, feature="tile")


def ignored_scanners(layout) -> set:
    """Scanner addresses the user has told the reports to leave alone: a
    kiosk, a test board, an outdoor proxy that is deliberately on no floor.
    Kept as a top-level layout key (``ignored_scanners``), so an editor save,
    which owns floor geometry only, never drops it."""
    raw = layout.get("ignored_scanners") if isinstance(layout, dict) else None
    return {str(a).lower() for a in raw if isinstance(a, str) and a} if isinstance(raw, list) else set()


def ignored_warnings(layout) -> set:
    """The warnings the user has said to stop giving: "proxy:<address, else slug>" (an address
    outlives a rename), "battery:<thing>" or "thing:<thing>" (not heard). A top-level layout key."""
    raw = layout.get("ignored_warnings") if isinstance(layout, dict) else None
    return {k for k in raw if isinstance(k, str) and k} if isinstance(raw, list) else set()


def _unplaced_scanners(hass, layout):
    """Scanners Bermuda hears (in the last hour) that sit on no floor of the layout."""
    ignored = ignored_scanners(layout)
    placed_addresses, placed_slugs = set(), set()
    for floor in layout.get("floor", []):
        for r in floor.get("receivers", []):
            if r.get("address"):
                placed_addresses.add(str(r["address"]).lower())
            if r.get("entity_id"):
                placed_slugs.add(str(r["entity_id"]))
    out = []
    for address, info in (bermuda_source.async_get_scanner_directory(hass) or {}).items():
        age = info.get("last_seen_age")
        if isinstance(age, (int, float)) and age > 3600:
            continue
        if address in placed_addresses or (info.get("slug") and info["slug"] in placed_slugs):
            continue
        if address in ignored:
            continue
        out.append({"slug": info.get("slug") or address, "name": info.get("name") or info.get("slug") or address, "address": address})
    return sorted(out, key=lambda u: u["name"].lower())


def _ignored_scanner_rows(hass, layout):
    """The ignored scanners with their current names, for a report to offer un-ignoring."""
    directory = bermuda_source.async_get_scanner_directory(hass) or {}
    rows = []
    for address in sorted(ignored_scanners(layout)):
        info = directory.get(address) or {}
        rows.append({"address": address, "slug": info.get("slug") or address, "name": info.get("name") or info.get("slug") or address})
    return rows


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/scanner/ignore",
    vol.Required("address"): str,
    vol.Required("ignored"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scanner_ignore(hass, connection, msg):
    """Leave a scanner out of (or put it back into) the unplaced lists on the
    Proxies and Advice pages. Returns the ignored list."""
    address = str(msg["address"]).lower().strip()
    if not address:
        return _error(connection, msg, "address required")
    async with LAYOUT_LOCK:
        layout = get_layout_for_edit(hass)
        if not isinstance(layout, dict):
            return _error(connection, msg, "No layout yet")
        current = ignored_scanners(layout)
        if msg["ignored"]:
            current.add(address)
        else:
            current.discard(address)
        layout["ignored_scanners"] = sorted(current)
        await save_layout(hass, layout)
    connection.send_result(msg["id"], {"ignored": _ignored_scanner_rows(hass, layout)})



@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/warning/ignore",
    vol.Required("key"): str,
    vol.Required("ignored"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_warning_ignore(hass, connection, msg):
    """Stop (or start again) warning about one proxy, battery or unheard thing. Returns the ignored list."""
    kind, _, what = str(msg["key"]).partition(":")
    if kind not in ("proxy", "battery", "thing") or not what:
        return _error(connection, msg, "unknown warning")
    async with LAYOUT_LOCK:
        layout = get_layout_for_edit(hass)
        if not isinstance(layout, dict):
            return _error(connection, msg, "No layout yet")
        current = ignored_warnings(layout)
        if msg["ignored"]:
            current.add(msg["key"])
        else:
            current.discard(msg["key"])
        layout["ignored_warnings"] = sorted(current)
        await save_layout(hass, layout)
    connection.send_result(msg["id"], {"ignored": layout["ignored_warnings"]})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/advice"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_advice(hass, connection, msg):
    """Which rooms the proxies serve worst, where one would help, and the predicted error of each floor."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/thing/forget",
    vol.Required("entity"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_thing_forget(hass, connection, msg):
    """Forget a thing: its remembered last sighting, its position history,
    and - unless Bermuda still tracks it - its settings.

    A thing whose identity has gone (a phone after an IRK swap, a Tile after
    its ID rotated) lived on in the layout's thing_* maps and the list of
    things, as a ghost that was "away" for ever, with nothing in the UI able
    to remove it. A thing Bermuda still tracks is only away: its sighting and
    history go, and it comes back with its name and settings when heard.
    """
    core = _core()
    ent = str(msg["entity"]).strip()
    if not ent:
        return _error(connection, msg, "Which thing?")
    tracked = any(
        str(dev.get("slug") or "").lower() == ent.lower()
        for dev in (bermuda_source.async_get_tracked_devices(hass) or {}).values()
    )
    core._forget_thing_state(ent)
    hist = core.get_position_history(hass)
    async with core._history_lock(hass):
        hist.forget(ent)
        removed_points = await hass.async_add_executor_job(history_mod.drop_entity, core.history_dir(hass), ent)
    dropped = []
    if not tracked:
        dropped = await core.forget_thing_settings(hass, [ent])
    try:
        await core._save_runtime(hass)   # so a restart does not bring the sighting back
    except Exception as e:  # noqa: BLE001 - the in-memory forget still stands
        _LOGGER.debug("Runtime not saved after forgetting %s: %s", ent, e)
    connection.send_result(msg["id"], {"entity": ent, "tracked": tracked, "history_removed": removed_points, "settings_dropped": dropped})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/thing/release",
    vol.Required("entity"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_thing_release(hass, connection, msg):
    """The Live page's Release: see release_thing."""
    if not _core().release_thing(hass, msg["entity"]):
        return _error(connection, msg, f"PitterPatter does not track {msg['entity']!r}")
    connection.send_result(msg["id"], {"entity": str(msg["entity"]).strip()})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/person/trackers/set",
    vol.Required("person"): str,
    vol.Required("trackers"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_trackers_set(hass, connection, msg):
    """A person's GPS trackers, in the order they are tried when PitterPatter has
    lost them (layout person_trackers; see persons.choose_gps)."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/person/wifi/set",
    vol.Required("person"): str,
    vol.Required("trackers"): [str],
    vol.Optional("ignore"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_wifi_set(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/wifi/heat", vol.Optional("floor"): str,
                                   vol.Optional("field", default=False): bool,
                                   vol.Optional("band"): vol.In(["2.4", "5", "6"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_wifi_heat(hass, connection, msg):
    """Admin only, like the history: the signal map's cells are where people's phones have been."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/wifi/heat/clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_wifi_heat_clear(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/property"})
@websocket_api.async_response
async def ws_property(hass, connection, msg):
    """The 3D view's geometry (property_view.py): every floor's rooms,
    proxies and access points in the house frame, and each floor's transform
    for live positions. Open like the Live page: no history in it."""
    from . import property_view  # noqa: PLC0415

    layout = get_layout(hass)
    # registration.solve searches the anchors for agreeing sets: off the loop.
    out = await hass.async_add_executor_job(property_view.view, layout if isinstance(layout, dict) else {})
    if not api.addon_owns(hass, ADDON_WIFI):   # nobody can place or hide one then; the layout keeps them
        for floor in out["floors"]:
            floor["access_points"] = []
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/snapshots/list"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_snapshots_list(hass, connection, msg):
    """Every kept copy of the layout, newest first."""
    from .snapshots import listing  # noqa: PLC0415

    connection.send_result(msg["id"], {"snapshots": await listing(hass)})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/snapshots/restore",
    vol.Required("id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_snapshots_restore(hass, connection, msg):
    """Put a kept copy back.

    The restore is itself a save, so the layout being replaced is snapshotted
    on the way out like any other: changing your mind about a restore costs
    nothing.
    """
    from .snapshots import read  # noqa: PLC0415

    try:
        layout = await read(hass, msg["id"])
    except ValueError:
        return _error(connection, msg, "No such snapshot")
    except FileNotFoundError:
        return _error(connection, msg, "That snapshot is no longer there")
    except Exception as e:  # noqa: BLE001
        return _error(connection, msg, f"Could not read that snapshot: {e}")
    if not isinstance(layout, dict) or not layout.get("floor"):
        return _error(connection, msg, "That snapshot has no floors in it")
    if (problem := layout_check.layout_problem(layout)) is not None:
        return _error(connection, msg, f"That snapshot cannot be restored: {problem}")
    core = _core()

    async def _put_back():
        async with LAYOUT_LOCK:
            # The plan images the snapshot's floors were drawn on, where they are still kept.
            maps_path = maps_dir(hass)
            plans = await hass.async_add_executor_job(core._plans_to_restore, maps_path, layout, get_layout(hass))
            undo = await hass.async_add_executor_job(core._install_floor_images, maps_path, plans) if plans else []
            try:
                await save_layout(hass, layout)
            except BaseException:
                await hass.async_add_executor_job(core._undo_floor_images, undo)
                raise
            await hass.async_add_executor_job(core._drop_backups, undo)

    # Shielded: a cancelled call must not leave new images under the old layout, or the lock released mid-way.
    await asyncio.shield(asyncio.ensure_future(_put_back()))
    await core._check_moved_calibration(hass)   # the snapshot's auto flag and stamps are the layout's now
    await core._check_moved_groups(hass)
    connection.send_result(msg["id"], {"version": get_layout_version(hass)})


# --- Robot vacuums (PitterPatter: Vacuums answers) ----------------------------------

@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/robot/list"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_list(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/robot/align",
    vol.Required("vacuum"): str,
    vol.Required("floor"): str,
    vol.Optional("map_entity"): str,
    vol.Optional("room_overrides"): {str: str},
    vol.Optional("map_id"): str,  # the map the overrides were edited for
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_align(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/robot/dock",
    vol.Required("vacuum"): str,
    vol.Required("floor"): str,
    vol.Required("x"): vol.Coerce(float),
    vol.Required("y"): vol.Coerce(float),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_dock(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/radar/devices"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_radar_devices(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/radar/targets",
    vol.Required("device_id"): str,
    vol.Required("floor"): str,
    vol.Required("x"): vol.Coerce(float),
    vol.Required("y"): vol.Coerce(float),
    vol.Optional("heading", default=0.0): vol.Coerce(float),
    vol.Optional("flip", default=False): bool,
    vol.Optional("height_m"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("room"): vol.Any(None, str),
    vol.Optional("mount"): vol.Any(None, vol.In(["wall", "ceiling"])),
    vol.Optional("z_ref"): vol.Any(None, vol.In(["floor", "up", "down"])),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_radar_targets(hass, connection, msg):
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/election_log/clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_election_log_clear(hass, connection, msg):
    """Delete the election log's files (config/.cache/pitterpatter/pitterpatter_election_log)."""
    from . import election_log  # noqa: PLC0415

    files, size = await election_log.clear(election_log.get(hass).dirpath)
    connection.send_result(msg["id"], {"files": files, "bytes": size})


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/election_log/usage"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_election_log_usage(hass, connection, msg):
    """What the election log holds on disk now."""
    from . import election_log  # noqa: PLC0415

    files, size = await hass.async_add_executor_job(election_log.usage, election_log.get(hass).dirpath)
    connection.send_result(msg["id"], {"files": files, "bytes": size})


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/receiver_report",
    vol.Optional("hours", default=6.0): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=24.0)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_receiver_report(hass, connection, msg):
    """Each placed proxy's ranges against the fixes they went into."""
    await _to_addon(hass, connection, msg)


@websocket_api.websocket_command({
    vol.Required("type"): "pitterpatter/interval/set",
    # Seconds between cycles for the next quarter hour; null goes back to the
    # configured interval at once.
    vol.Required("secs"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=1, max=600))),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_interval_set(hass, connection, msg):
    """Refresh faster (or slower) for a while, from the countdown's menu."""
    core = _core()
    secs = msg["secs"]
    if secs is not None and int(secs) not in core.INTERVAL_CHOICES and float(secs) != float(core.secToUpdate):
        return _error(connection, msg, f"Pick one of {sorted(core.INTERVAL_CHOICES)} seconds")
    info = core.set_interval_override(secs)
    connection.send_result(msg["id"], info)


@websocket_api.websocket_command({vol.Required("type"): "pitterpatter/robot/remove", vol.Required("vacuum"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_remove(hass, connection, msg):
    await _to_addon(hass, connection, msg)


COMMANDS = (
    ws_advice,
    ws_snapshots_list, ws_snapshots_restore, ws_thing_forget, ws_thing_release, ws_person_trackers_set, ws_person_wifi_set,
    ws_wifi_heat, ws_wifi_heat_clear, ws_property,
    ws_robot_list, ws_robot_align, ws_robot_dock, ws_robot_remove, ws_election_log_clear, ws_election_log_usage, ws_receiver_report, ws_interval_set,
    ws_radar_devices, ws_radar_targets,
    ws_layout_get, ws_layout_save, ws_tuning_set, ws_thing_tune,
    ws_history_index, ws_history_get, ws_history_timeline, ws_history_clear, ws_thing_readings, ws_floor_bias_map,
    ws_calibration_status, ws_calibration_action, ws_selftest, ws_replay, ws_scanner_linking, ws_receivers, ws_beacon_links,
    ws_proxy_info,
    ws_adjust_zones, ws_registration, ws_scanner_ignore, ws_warning_ignore, ws_kpi, ws_kpi_baselines, ws_kpi_baseline_save, ws_kpi_baseline_delete,
    ws_feedback_get, ws_feedback_answer, ws_feedback_undo,
    ws_truth_mark, ws_truth_list, ws_truth_delete, ws_truth_keep, ws_truth_evaluate, ws_truth_health, ws_truth_apply,
    ws_bermuda_candidates, ws_bermuda_tracked, ws_bermuda_track, ws_bermuda_findmy, ws_bermuda_findmy_add,
    ws_bermuda_findmy_remove, ws_bermuda_options, ws_bermuda_options_set, ws_bermuda_scanners, ws_bermuda_tiles,
    ws_bermuda_scanner_ranging, ws_bermuda_tile_identities, ws_bermuda_tile_bind, ws_bermuda_tile_adopt,
    ws_irk_add,
)


def async_register(hass) -> None:
    for command in COMMANDS:
        websocket_api.async_register_command(hass, command)

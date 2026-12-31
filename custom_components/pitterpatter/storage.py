"""Persistent storage for PitterPatter layout + calibration state.

The floor/zone/receiver layout and the calibration state used to live as flat
files in ``www/pitterpatter_maps`` (``bpsdata.txt`` / ``pitterpatter_calibration_state.json``),
written with ``open(path, "w")`` — which truncates to zero *before* writing, so
an interrupted write left a 0-byte file and wiped the config (issue #104).
Being under ``www/`` also made them readable unauthenticated via ``/local/``.

Both now live in Home Assistant's ``Store`` (``config/.storage/``):
``Store.async_save`` writes atomically (temp file + ``os.replace`` — the live
file is never truncated), and ``.storage`` is not web-served. This module is
the single owner of that data and imports only ``world`` and ``const`` from the
package (so both ``__init__`` and ``calibration`` can import it without a cycle).
"""
from . import world
from .const import DOMAIN, LOG_ROOT
import asyncio
import sys
import copy
import json
import logging
from pathlib import Path

import os
import shutil

from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY_LAYOUT = "pitterpatter"                       # -> config/.storage/pitterpatter
STORAGE_KEY_CALIB = "pitterpatter_calibration_state"      # -> config/.storage/pitterpatter_calibration_state
STORAGE_KEY_KPI = "pitterpatter_kpi_baselines"            # -> config/.storage/pitterpatter_kpi_baselines
STORAGE_KEY_TRUTH = "pitterpatter_truth"                  # -> config/.storage/pitterpatter_truth (marks + their samples)
STORAGE_KEY_FP_GAINS = "pitterpatter_fingerprint_gains"   # -> the learned reference gains, so a restart starts warm
STORAGE_KEY_FP_REFS = "pitterpatter_fingerprint_refs"     # -> the proxy-to-proxy reference ranges (probes are forwarded only while calibrating)
STORAGE_KEY_WIFI_HEAT = "pitterpatter_wifi_heat"          # -> the Wi-Fi signal map's samples (PitterPatter: Wi-Fi's)
STORAGE_KEY_HABITS = "pitterpatter_habits"              # -> where each thing usually is by hour (habits.py)
STORAGE_KEY_SHADOW = "pitterpatter_shadow"                # -> what people said when the shadow floor differed (shadow.py)
STORAGE_KEY_IDS = "pitterpatter_ids"                       # -> which room, spot or floor has which unique ids (rooms.settle_tails)
STORAGE_KEY_RUNTIME = "pitterpatter_runtime"              # -> each thing's elections and filter, to survive a restart

# Serializes read-modify-write sequences on the layout across every writer
# (panel save + calibration). Lives here so both importers share one lock
# without an import cycle (was previously defined in calibration.py).
# One lock for the whole Home Assistant run, kept on the parent package:
# pitterpatter.reload_code imports this module again, while the HTTP save view it
# cannot replace still holds the first module's lock.
LAYOUT_LOCK = vars(sys.modules[__name__.partition(".")[0]]).setdefault("_pitterpatter_layout_lock", asyncio.Lock())
LAYOUT_CHANGED_EVENT = "pitterpatter_layout_changed"
# Held across each load-edit-save of the truth marks.
TRUTH_LOCK = asyncio.Lock()
_TRUTH_READ_LOCK = asyncio.Lock()   # taken after TRUTH_LOCK, never before it
KPI_LOCK = f"{STORAGE_KEY_KPI}_lock"   # in hass.data, on _reset_runtime_state's keep list

# The integration was called "bps" before it became PitterPatter. Its Store keys,
# history directory and maps directory all carried that name.
LEGACY_DOMAIN = "bps"


def maps_dir(hass) -> str:
    """Where the floor-plan images live: ``config/pitterpatter_maps``.

    Not under ``www/``: everything there is served unauthenticated at
    ``/local/``, and a house's floor plans are not for whoever can reach the
    port. The panel and the card fetch them through the authenticated
    ``/api/pitterpatter/map/<file>`` view instead.
    """
    return hass.config.path("pitterpatter_maps")


def legacy_www_maps_dir(hass) -> str:
    """Where the images lived up to 3.11.10 (publicly served)."""
    return hass.config.path("www/pitterpatter_maps")


_MAP_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".jfif", ".jpe", ".gif", ".webp", ".bmp", ".svg", ".avif")


async def migrate_maps_out_of_www(hass) -> int:
    """Move floor-plan images from ``www/pitterpatter_maps`` to ``pitterpatter_maps``, once.

    Runs every boot (a backup restore can bring the old folder back). Files
    already present in the new folder are left alone and the old copy
    removed; the old folder goes when it is empty. Returns how many moved.
    """
    old, new = legacy_www_maps_dir(hass), maps_dir(hass)

    def _move() -> int:
        if not os.path.isdir(old):
            return 0
        os.makedirs(new, exist_ok=True)
        moved = 0
        for name in os.listdir(old):
            src = os.path.join(old, name)
            if not os.path.isfile(src) or not name.lower().endswith(_MAP_IMAGE_EXTS):
                continue
            dst = os.path.join(new, name)
            if os.path.exists(dst):
                os.remove(src)
            else:
                shutil.move(src, dst)
                moved += 1
        if not os.listdir(old):
            os.rmdir(old)
        return moved

    try:
        moved = await hass.async_add_executor_job(_move)
    except Exception as e:
        _LOGGER.warning("Could not move floor-plan images out of www/: %s", e)
        return 0
    if moved:
        _LOGGER.info("Moved %d floor-plan image(s) from www/pitterpatter_maps to pitterpatter_maps (no longer public)", moved)
    return moved


_LOG_FOLDERS = ("pitterpatter_election_log", "pitterpatter_person_log", "pitterpatter_collar_log", "pitterpatter_cycle_log")


async def migrate_logs_into_cache(hass) -> None:
    """Move the log folders from the config folder into config/<LOG_ROOT>, which backups skip.

    Runs every setup (a backup restore can bring an old folder back). A folder already
    in the new place wins: the old one is then left for the user to delete.
    """
    def _move() -> list[str]:
        root = hass.config.path(LOG_ROOT)
        moved = []
        for name in _LOG_FOLDERS:
            old, new = hass.config.path(name), os.path.join(root, name)
            if os.path.isdir(old) and not os.path.exists(new):
                os.makedirs(root, exist_ok=True)
                shutil.move(old, new)   # a rename on the same disk
                moved.append(name)
        return moved

    try:
        moved = await hass.async_add_executor_job(_move)
    except Exception as e:
        _LOGGER.warning("Could not move PitterPatter's logs into %s: %s", LOG_ROOT, e)
        return
    if moved:
        _LOGGER.info("Moved %s into config/%s, which Home Assistant's backups leave out", ", ".join(moved), LOG_ROOT)


def _legacy_layout_path(hass) -> Path:
    return Path(hass.config.path("www/pitterpatter_maps")) / "bpsdata.txt"


def _legacy_calib_path(hass) -> Path:
    return Path(hass.config.path("www/pitterpatter_maps")) / "pitterpatter_calibration_state.json"


# Not inside hass.data["pitterpatter"], which reload_code drops whole (this key is on _reset_runtime_state's keep list):
# a version an add-on took before a reload must never come again for another layout.
LAYOUT_VERSION = "pitterpatter_layout_version"


def _bucket(hass) -> dict:
    return hass.data.setdefault(DOMAIN, {})


def _layout_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_layout_store")
    if store is None:
        store = bucket["_layout_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_LAYOUT)
    return store


def _calib_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_calib_store")
    if store is None:
        store = bucket["_calib_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_CALIB)
    return store


# --- Layout (bpsdata) --------------------------------------------------------

def get_layout(hass):
    """The cached layout for READ-ONLY consumers.

    Defaults to ``[]`` on a fresh install, matching the old empty-file
    behaviour (a populated layout is a dict; consumers guard with isinstance).
    """
    return _bucket(hass).get("layout", [])


def get_layout_version(hass) -> int:
    """Monotonic counter bumped every time the layout is (re)loaded or saved.

    Derived per-floor data compiled from the layout (e.g. shapely zone/sub-zone
    polygons in ``__init__.py``, rebuilt from scratch on every lookup call
    otherwise) can cache against this instead: a cached entry is valid exactly
    as long as this counter hasn't moved, with no need to hash or diff the
    layout content itself.
    """
    return hass.data.get(LAYOUT_VERSION, 0)


def _bump_layout_version(hass) -> None:
    hass.data[LAYOUT_VERSION] = hass.data.get(LAYOUT_VERSION, 0) + 1


def get_layout_for_edit(hass):
    """A deep copy of the layout for read-modify-write callers (calibration).

    Returns ``None`` when there is no layout yet — matching the old
    ``_read_coords`` contract — so callers must never mutate the live cache
    the tracking loop reads.
    """
    data = get_layout(hass)
    return copy.deepcopy(data) if isinstance(data, dict) else None


# --- "tracker" became "thing" (3.12.0) --------------------------------------
# Four stores carry the old word in their keys. Each load path below renames
# what it finds, so an install that has been running since before the rename
# keeps its names, colours, icons, heights, learned gains, truth marks and KPI
# baselines. The layout is written back once; the rest are renamed in memory,
# since they are rewritten in the new shape on their next save anyway.
THING_KEY_RENAMES = {
    "tracker_names": "thing_names",
    "tracker_classes": "thing_classes",
    "tracker_colors": "thing_colors",
    "tracker_icons": "thing_icons",
    "tracker_heights": "thing_heights",
    "tracker_height": "thing_height",
    "tracker_estimators": "thing_estimators",
    "tracker_fp_weights": "thing_fp_weights",
    "tracker_fp_gains": "thing_fp_gains",
    "tracker_ref_offsets": "thing_ref_offsets",
    "tracker_gain": "thing_gain",
    "tracker_vec": "thing_vec",
    "changes_per_tracker_hour": "changes_per_thing_hour",
}


def rename_thing_keys(data, _renames=THING_KEY_RENAMES):
    """Every ``tracker_*`` key in `data`, at any depth, under its new name.

    Returns (data, renamed) - the same object, mutated in place, and how many
    keys moved, so a caller can decide whether the store is worth rewriting.
    """
    renamed = 0
    if isinstance(data, dict):
        for old, new in _renames.items():
            if old in data and new not in data:
                data[new] = data.pop(old)
                renamed += 1
        for value in data.values():
            _, n = rename_thing_keys(value)
            renamed += n
    elif isinstance(data, list):
        for item in data:
            _, n = rename_thing_keys(item)
            renamed += n
    return data, renamed


async def load_layout(hass):
    """Load the layout from the store into the in-memory cache (at setup).

    A corrupt/unreadable store must not abort setup — the old flat-file reader
    tolerated bad JSON and ran with an empty layout, so keep that resilience.

    Under LAYOUT_LOCK, like every writer: the websocket commands are live
    before setup gets here, and a save landing between this read and the
    cache assignment below would otherwise be replaced in memory by the older
    copy read from disk, and written back over itself by the next save.
    """
    async with LAYOUT_LOCK:
        return await _load_layout_locked(hass)


@world.reads("store.layout")
async def _read_layout(hass):
    return await _layout_store(hass).async_load()


async def _load_layout_locked(hass):
    try:
        data = await _read_layout(hass)
    except Exception as e:
        _LOGGER.error("Could not load layout from storage; starting empty: %s", e)
        data = None
    data, renamed = rename_thing_keys(data)
    if renamed:
        _LOGGER.info("Renamed %d tracker_* layout key(s) to thing_*", renamed)
        try:
            await _layout_store(hass).async_save(data)
        except Exception as e:  # the in-memory rename still stands for this run
            _LOGGER.warning("Could not persist the thing_* layout keys: %s", e)
    _bucket(hass)["layout"] = data if data is not None else []
    _bump_layout_version(hass)
    return _bucket(hass)["layout"]


async def _confirm_written(hass, store, data) -> None:
    """HA's Store logs some write errors (a full disk) and returns as if all
    were well. Read the file back and raise unless it holds ``data``, so the
    cache and callers (an import about to drop its old plans) never run ahead
    of disk. A store with no file path (a test's fake) is not checked."""
    path = getattr(store, "path", None)
    if path is None:
        return

    def landed():
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))["data"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    # shortcut: judged by JSON text, so a numeric type change HA's encoder makes would read as a failure; none today.
    if json.dumps(await hass.async_add_executor_job(landed), sort_keys=True) != json.dumps(data, sort_keys=True, default=str):
        raise OSError(f"{path} does not hold what was just saved")


_SHA_SEEN = {}   # plan path -> (mtime_ns, size, sha): a calibration save every few minutes must not rehash 25 MB


def _stamp_map_shas(maps_path, layout, only_missing=False) -> None:
    """Name each floor's plan revision (``map_sha``) from the image on disk, so a
    snapshot of the layout says which plan it was drawn on. A floor with no
    plan file keeps what it had (and with ``only_missing``, so does one already named). Runs in the executor."""
    import hashlib  # noqa: PLC0415
    from . import _ALLOWED_MAP_EXTS, _map_key  # noqa: PLC0415 - the package imports this module

    try:
        files = [p for p in Path(maps_path).iterdir() if p.is_file() and p.suffix.lower() in _ALLOWED_MAP_EXTS]
    except OSError:
        return
    for floor in (layout.get("floor") or []) if isinstance(layout, dict) else []:
        if not isinstance(floor, dict) or (only_missing and floor.get("map_sha")):
            continue
        hit = next((p for p in files if _map_key(p.name) == _map_key(floor.get("name"))), None)
        if hit is None:
            continue
        try:
            stat = hit.stat()
            seen = _SHA_SEEN.get(hit)
            if seen is None or seen[:2] != (stat.st_mtime_ns, stat.st_size):
                seen = _SHA_SEEN[hit] = (stat.st_mtime_ns, stat.st_size, hashlib.sha256(hit.read_bytes()).hexdigest()[:16])
            floor["map_sha"] = seen[2]
        except OSError:
            continue


async def save_layout(hass, data, source: str = "pitterpatter", also=()) -> list:
    """Persist the layout dict atomically, THEN refresh the cache.

    Uses ``async_save`` (immediate atomic write), never ``async_delay_save`` —
    a debounced write could still be lost on a crash inside the delay window.
    Persist first so a raising write leaves the cache matching what survives a
    restart rather than running ahead of disk.

    The layout on its way out is snapshotted first, so any save can be undone
    — every writer goes through here, which makes this the one place that has
    both the old and the new layout in hand. Returns whatever geometry this
    save destroys (see ``snapshots.degraded``), empty in the normal case; the
    save still goes through, because refusing it would be guessing at what the
    person meant, and the snapshot means nothing is lost either way.

    A save that changes a floor's drawing fires ``pitterpatter_layout_changed``
    with the floors, the new version and `source` (who saved: "pitterpatter", or
    the integration an import came from, so it can skip its own echo).
    `also` names floors changed outside the layout (an import's new plan).
    """
    from .snapshots import degraded, take  # noqa: PLC0415 - keeps storage importable on its own

    before = get_layout(hass)
    tuning = data.get("tuning") if isinstance(data, dict) else None
    if isinstance(tuning, dict):
        from . import REMOVED_TUNING  # noqa: PLC0415 - beside TUNING_SPEC; loaded long before any save
        if REMOVED_TUNING & set(tuning):   # a setting that no longer exists is not saved again, whoever saves
            data["tuning"] = {k: v for k, v in tuning.items() if k not in REMOVED_TUNING}
            if not data["tuning"]:
                del data["tuning"]

    def stamp():
        _stamp_map_shas(maps_dir(hass), data)
        _stamp_map_shas(maps_dir(hass), before, only_missing=True)   # a floor deleted by this save is still named in its snapshot

    await hass.async_add_executor_job(stamp)
    losses = degraded(before, data)
    for line in losses:
        _LOGGER.warning("Layout save: %s", line)
    await take(hass, before, get_layout_version(hass))
    store = _layout_store(hass)
    await store.async_save(data)
    await _confirm_written(hass, store, data)
    _bucket(hass)["layout"] = data
    _bump_layout_version(hass)
    from .layout_import import changed_floors  # noqa: PLC0415

    if floors := sorted(set(changed_floors(before, data)) | set(also)):
        hass.bus.async_fire(LAYOUT_CHANGED_EVENT, {
            "floors": floors, "version": get_layout_version(hass), "source": source})
    return losses


def _kpi_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_kpi_store")
    if store is None:
        store = bucket["_kpi_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_KPI)
    return store


async def load_kpi_baselines(hass) -> dict:
    """The saved stability baselines, which are PitterPatter: Lab's to read and write; a ValueError when the file holds something else."""
    data = await _kpi_store(hass).async_load()
    if data is not None and not isinstance(data, dict):
        raise ValueError("the saved baselines could not be read")
    return data or {}


# --- Truth marks ------------------------------------------------------------

def _truth_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_truth_store")
    if store is None:
        store = bucket["_truth_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_TRUTH)
    return store


@world.reads("store.truth")
async def _read_truth(hass):
    return await _truth_store(hass).async_load()


async def load_truth(hass, strict=False) -> dict:
    """``{"marks": [...], "next_id": int}``; empty when none. Marks carry their samples,
    so they stay re-evaluable after a restart (see truth.py). ``strict`` raises
    when the file cannot be read instead of answering empty."""
    # One at a time: Store gives overlapping loads one object, and it is changed here and by the callers.
    async with _TRUTH_READ_LOCK:
        try:
            data = await _read_truth(hass)
        except Exception as e:
            if strict:
                raise
            _LOGGER.warning("Could not load truth marks: %s", e)
            return {"marks": [], "next_id": 1}
        if not isinstance(data, dict):
            return {"marks": [], "next_id": 1}
        await hass.async_add_executor_job(rename_thing_keys, data)   # every sample of every pin
    data.setdefault("marks", [])
    data.setdefault("next_id", 1)
    return data


async def save_truth(hass, data: dict) -> None:
    await _truth_store(hass).async_save(data)


# --- Learned fingerprint gains ----------------------------------------------

def _fp_gain_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_fp_gain_store")
    if store is None:
        store = bucket["_fp_gain_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_FP_GAINS)
    return store


@world.reads("store.fp_gains")
async def _read_fp_gains(hass):
    return await _fp_gain_store(hass).async_load()


async def load_fp_gains(hass) -> dict:
    """``{"learned_gain": float, "thing_gain": {entity: float}, "range_scale": {entity: float}}``; empty when none."""
    try:
        data = await _read_fp_gains(hass)
    except Exception as e:
        _LOGGER.warning("Could not load fingerprint gains: %s", e)
        return {}
    return rename_thing_keys(data)[0] if isinstance(data, dict) else {}


async def save_fp_gains(hass, data: dict) -> None:
    await _fp_gain_store(hass).async_save(data)


def _fp_ref_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_fp_ref_store")
    if store is None:
        # ~1 MB of floats: serialised in the executor, not on the event loop.
        store = bucket["_fp_ref_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_FP_REFS, serialize_in_event_loop=False)
    return store


@world.reads("store.fp_refs")
async def load_fp_refs(hass):
    """The saved fingerprint reference samples (fingerprint.build_snapshot): ``{}`` when
    there are none, None when the file could not be read (so nothing may overwrite it)."""
    try:
        data = await _fp_ref_store(hass).async_load()
    except Exception as e:
        _LOGGER.warning("Could not load fingerprint references: %s", e)
        return None
    if data is None:
        return {}
    return data if isinstance(data, dict) else None


async def save_fp_refs(hass, data: dict) -> None:
    await _fp_ref_store(hass).async_save(data)


# --- Wi-Fi signal map (PitterPatter: Wi-Fi's) ----------------------------------------

def _wifi_heat_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_wifi_heat_store")
    if store is None:
        store = bucket["_wifi_heat_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_WIFI_HEAT)
    return store


async def load_wifi_heat(hass, strict=False):
    """The stored signal map as written, or None when there is none or it cannot be read, which ``strict`` raises.
    PitterPatter: Wi-Fi reads and writes it; the core only looks whether this house has one."""
    try:
        return await _wifi_heat_store(hass).async_load()
    except Exception as e:
        if strict:
            raise
        _LOGGER.warning("Could not load the Wi-Fi signal map; starting empty: %s", e)
        return None


def _habits_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_habits_store")
    if store is None:
        store = bucket["_habits_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_HABITS)
    return store


@world.reads("store.habits")
async def load_habits(hass):
    """The stored habits table, or None (habits.clean makes it safe)."""
    try:
        return await _habits_store(hass).async_load()
    except Exception as e:
        _LOGGER.warning("Could not load the room habits; starting empty: %s", e)
        return None


async def save_habits(hass, data) -> None:
    await _habits_store(hass).async_save(data)


def _ids_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_ids_store")
    if store is None:
        store = bucket["_ids_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_IDS)
    return store


@world.reads("store.ids")
async def load_ids(hass):
    """Who has which unique ids (rooms.tails_from makes it safe), or None. A file that could not be read is left as it is this run."""
    bucket = _bucket(hass)
    bucket["_ids_unread"] = True
    try:
        data = await _ids_store(hass).async_load()
    except Exception as e:
        _LOGGER.warning("Could not load the room sensors' ids; two rooms whose names read alike may swap sensors: %s", e)
        return None
    del bucket["_ids_unread"]
    return data


async def save_ids(hass, data) -> None:
    if "_ids_unread" not in _bucket(hass):
        await _ids_store(hass).async_save(data)


def _shadow_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_shadow_store")
    if store is None:
        store = bucket["_shadow_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_SHADOW)
    return store


@world.reads("store.shadow")
async def load_shadow(hass):
    """The stored shadow answers: ``{}`` when there are none, None when the file could not be read (so nothing may overwrite it)."""
    try:
        data = await _shadow_store(hass).async_load()
    except Exception as e:
        _LOGGER.warning("Could not load the shadow floor's answers; new ones will not be saved this run, so the file is kept: %s", e)
        return None
    return {} if data is None else data


async def save_shadow(hass, data) -> None:
    """Raises when it did not reach the disk. One at a time: another save's data in the file would read as a failure."""
    store = _shadow_store(hass)
    await store.async_save(data)
    if not getattr(hass, "is_stopping", False):   # then the store writes it last of all
        await _confirm_written(hass, store, data)


# --- Runtime state (see runtime.py) -----------------------------------------

def _runtime_store(hass) -> Store:
    bucket = _bucket(hass)
    store = bucket.get("_runtime_store")
    if store is None:
        store = bucket["_runtime_store"] = Store(hass, STORAGE_VERSION, STORAGE_KEY_RUNTIME)
    return store


@world.reads("store.runtime")
async def _read_runtime(hass):
    return await _runtime_store(hass).async_load()


async def load_runtime(hass) -> dict:
    """The last snapshot, or empty. A restart that cannot read it just starts cold."""
    try:
        data = await _read_runtime(hass)
    except Exception as e:
        _LOGGER.warning("Could not load the saved runtime state: %s", e)
        return {}
    return data if isinstance(data, dict) else {}


async def save_runtime(hass, data: dict) -> None:
    await _runtime_store(hass).async_save(data)


# --- One-time migration of the old flat files -------------------------------

async def _read_legacy(path: Path):
    """Read a legacy file. Returns (content, existed)."""
    try:
        return await asyncio.to_thread(path.read_text), True
    except FileNotFoundError:
        return None, False
    except OSError as e:
        _LOGGER.warning("Could not read legacy file %s: %s", path, e)
        return None, True  # exists but unreadable — don't delete it


async def _remove_legacy(path: Path) -> None:
    if not await asyncio.to_thread(path.exists):
        return
    try:
        await asyncio.to_thread(path.unlink)
        _LOGGER.info("Removed legacy file %s (data now lives in .storage)", path.name)
    except OSError as e:
        _LOGGER.error(
            "Could not remove legacy %s — it stays readable via /local until "
            "removed by hand: %s", path.name, e)


async def migrate_from_bps(hass) -> None:
    """Copy everything the pre-rename "bps" integration kept, once.

    Runs before ``migrate_legacy`` and only fills what is still empty, so a
    fresh install and an already-migrated one are both no-ops. Everything is
    copied rather than moved: rolling back to the old integration must still
    find its data where it left it.
    """
    for store, old_key, new_key, label in (
        (_layout_store(hass), LEGACY_DOMAIN, STORAGE_KEY_LAYOUT, "layout"),
        (_calib_store(hass), f"{LEGACY_DOMAIN}_calibration_state", STORAGE_KEY_CALIB, "calibration state"),
    ):
        try:
            if await store.async_load() is not None:
                continue
            old = await Store(hass, STORAGE_VERSION, old_key).async_load()
        except Exception as e:
            _LOGGER.warning("Could not read the %s while migrating from bps: %s", label, e)
            continue
        if old is None:
            continue
        await store.async_save(old)
        _LOGGER.info("Copied the %s from .storage/%s (bps) into .storage/%s", label, old_key, new_key)

    def _copy_dirs() -> list[str]:
        copied = []
        for old, new in (
            (hass.config.path(f"www/{LEGACY_DOMAIN}_maps"), maps_dir(hass)),
            (hass.config.path(".storage", f"{LEGACY_DOMAIN}_history"), hass.config.path(".storage", f"{DOMAIN}_history")),
        ):
            # Setup creates the (empty) target directories before this runs,
            # so "already there" means "has files", not "exists".
            if os.path.isdir(old) and not (os.path.isdir(new) and os.listdir(new)):
                shutil.copytree(old, new, dirs_exist_ok=True)
                copied.append(new)
        return copied

    try:
        for path in await hass.async_add_executor_job(_copy_dirs):
            _LOGGER.info("Copied bps data directory to %s", path)
    except Exception as e:
        _LOGGER.warning("Could not copy bps data directories: %s", e)


async def migrate_legacy(hass) -> None:
    """Move the old ``www/pitterpatter_maps`` files into the store, once.

    Idempotent: only runs while the store is still empty. For each file:
    a blank/whitespace file (the issue-#104 artifact — no recoverable data) is
    deleted; a corrupt-but-non-empty file is LEFT in place (may be
    hand-recoverable); a valid file is saved to the store, verified, and only
    then deleted — closing the ``/local/`` exposure. Map images stay in
    ``www/pitterpatter_maps`` (served via ``/local/``) and are untouched.
    """
    await _migrate_one(
        _layout_store(hass), _legacy_layout_path(hass), "layout",
        lambda parsed: isinstance(parsed, (dict, list)),
    )
    await _migrate_one(
        _calib_store(hass), _legacy_calib_path(hass), "calibration state",
        lambda parsed: isinstance(parsed, dict),
    )


async def _migrate_one(store: Store, legacy: Path, label: str, is_valid) -> None:
    try:
        existing = await store.async_load()
    except Exception as e:
        # Corrupt/unreadable store: don't migrate over it (may be recoverable)
        # and don't touch the legacy file — just don't crash setup.
        _LOGGER.warning("Could not read %s store; leaving legacy file: %s", label, e)
        return
    if existing is not None:
        # Store already owns the data. Retry the cleanup every boot so a
        # previously-failed delete (or a legacy file restored from a backup)
        # can't linger /local-exposed forever.
        await _remove_legacy(legacy)
        return
    content, existed = await _read_legacy(legacy)
    if not existed or content is None:
        return  # fresh install, or unreadable — leave it
    if not content.strip():
        # 0-byte / whitespace: the data-loss artifact, nothing to recover.
        await _remove_legacy(legacy)
        return
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        _LOGGER.warning(
            "Legacy %s file %s is not valid JSON; leaving it in place for "
            "manual recovery and starting empty", label, legacy.name)
        return
    if not is_valid(parsed):
        _LOGGER.warning("Legacy %s file %s has unexpected shape; leaving it", label, legacy.name)
        return
    await store.async_save(parsed)
    if await store.async_load() is None:
        _LOGGER.error("Migrating %s to storage failed to verify; keeping %s", label, legacy.name)
        return
    _LOGGER.info("Migrated %s from %s into .storage", label, legacy.name)
    await _remove_legacy(legacy)

"""Taking an install over from Sextant, the name PitterPatter had before.

Home Assistant cannot rename an integration. So the first setup of PitterPatter (and of each add-on) takes over what
the entry under the old name left: the saved files, and its devices and entities with their history and the user's
own changes. The old files stay where they are; of the old install only its config entry is removed.
"""
import json
import logging
import re
import shutil
from pathlib import Path

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN, FAMILY, LOG_ROOT
from .storage import _confirm_written

_LOGGER = logging.getLogger(__name__)

OLD = "sextant"
OLD_LOG_ROOT = ".cache/sextant"
LOG_KINDS = ("election", "person", "collar", "cycle", "watch")   # <config>/sextant_<kind>_log, before the cache
# Besides every store in .storage: the folders under the configuration folder.
FOLDERS = ("sextant_maps", "www/sextant_maps", "www/sextant_icons", ".storage/sextant_history")
# What a saved value may start with that names one of those, or the old web paths.
URLS = ("/local/sextant_icons/", "/local/sextant_maps/", "/api/sextant/", "/sextant/")
# Entity ids that devices outside Home Assistant read: ESPHome proxies have this one in their firmware.
KEPT_IDS = ("binary_sensor.sextant_calibrating",)


def renamed(name: str, was: str = OLD, now: str = DOMAIN) -> str:
    """An id the old name made, as the new one makes it: 'sextant_people_home', 'pepper_sextant_room'."""
    # shortcut: a room or thing that itself is called "sextant ..." can be read as the integration's word, and then gets
    # new sensors without its history; upgrade to the exact id shapes if anybody has one.
    if name.startswith(was):
        return now + name[len(was):]
    head, word, tail = name.rpartition(was)
    return head + now + tail if word else name


def new_entity_id(entity_id: str) -> str:
    if entity_id in KEPT_IDS:
        return entity_id
    kind, _, name = entity_id.partition(".")
    return f"{kind}.{renamed(name)}"


def mapped(value, ids: dict):
    """A saved value with the entity ids that change and the old paths replaced, all the way down."""
    if isinstance(value, str):
        return ids.get(value) or next((url.replace(OLD, DOMAIN) + value[len(url):] for url in URLS if value.startswith(url)), value)
    if isinstance(value, list):
        return [mapped(v, ids) for v in value]
    if isinstance(value, dict):
        return {mapped(k, ids) if isinstance(k, str) else k: mapped(v, ids) for k, v in value.items()}
    return value


def own_settings(plan) -> None:
    """The plan's settings that hold the integration's name itself: where calibration writes to. In place."""
    if not isinstance(plan, dict):
        return
    floors = plan.get("floor")
    for holder, key in ((plan.get("tuning"), "calibration_target"),
                        *((floor.get("calibration"), "target") for floor in (floors if isinstance(floors, list) else ()) if isinstance(floor, dict))):
        if isinstance(holder, dict) and holder.get(key) == OLD:
            holder[key] = DOMAIN


MARK = f"{DOMAIN}_from_{OLD}"   # the store that says a take-over began here
_STORE_NAME = re.compile(rf"{OLD}[a-z0-9_]*")   # a store's file is named by its key; 'sextant.bak', 'sextant-old' are somebody's copies


def own_plan(config_dir: str) -> bool:
    """Whether a floor plan is saved under the new name that no take-over put there. Blocking."""
    storage = Path(config_dir) / ".storage"
    return (storage / DOMAIN).exists() and not (storage / MARK).exists()


def copy_files(config_dir: str, ids: dict) -> list[dict]:
    """Copy the old folders to their new names, and return the old stores as they are to be saved under their new
    names. Never over one that is there. Blocking: for the executor."""
    root = Path(config_dir)
    storage, stores = root / ".storage", []
    for old in sorted(storage.glob(f"{OLD}*")) if storage.is_dir() else ():
        new = old.with_name(DOMAIN + old.name[len(OLD):])
        if new.exists() or not old.is_file() or not _STORE_NAME.fullmatch(old.name):
            continue
        try:
            doc = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:   # going on would start the new install without it, and remove the old entry
            raise HomeAssistantError(f"{old} cannot be read, so nothing was taken over: {err}") from err
        if isinstance(doc, dict) and doc.get("key") == old.name and isinstance(doc.get("version"), int):
            data = mapped(doc.get("data"), ids)
            if new.name == DOMAIN:
                own_settings(data)
            stores.append({**doc, "key": new.name, "data": data})
    for folder in FOLDERS:
        old, new = root / folder, root / folder.replace(OLD, DOMAIN)
        if new.is_dir() and not any(new.iterdir()):
            new.rmdir()
        if old.is_dir() and not new.exists():
            part = new.with_name(f"{new.name}.copying")   # under its own name only once it is whole
            shutil.rmtree(part, ignore_errors=True)
            try:
                shutil.copytree(old, part, symlinks=True)
            except BaseException:
                shutil.rmtree(part, ignore_errors=True)
                raise
            part.rename(new)
    # The logs are moved: they are large, the old install does not need them, and a move within the disk costs nothing.
    # Also from the configuration folder itself, where Sextant kept them before they went into the cache.
    old_logs, new_logs = root / OLD_LOG_ROOT, root / LOG_ROOT
    try:
        cached = sorted(old_logs.iterdir()) if old_logs.is_dir() else []
    except OSError as err:
        _LOGGER.warning("%s cannot be read, so its logs stay there: %s", old_logs, err)
        cached = []
    for old in (*cached, *(root / f"{OLD}_{kind}_log" for kind in LOG_KINDS if (root / f"{OLD}_{kind}_log").is_dir())):
        new = new_logs / (DOMAIN + old.name[len(OLD):] if old.name.startswith(OLD) else old.name)
        try:
            if not new.exists():
                new_logs.mkdir(parents=True, exist_ok=True)
                old.rename(new)
        except OSError as err:   # another disk, or something in the way: logs are not worth stopping for
            _LOGGER.warning("%s stays where it is, it could not be moved to %s: %s", old, new, err)
    try:
        old_logs.rmdir()   # only when empty
    except OSError:
        pass
    return stores


SNAPSHOTS = "sextant_snapshots"   # the plan's restore points: files of a plan each, so read for their new names like the plan


def copy_snapshots(config_dir: str, ids: dict) -> bool:
    """Copy the old restore points to the new folder, beside any made since. Never over one that is there.
    False when one could not be written (a full disk): worth another try. Blocking."""
    old, new = Path(config_dir) / SNAPSHOTS, Path(config_dir) / SNAPSHOTS.replace(OLD, DOMAIN)
    whole = True
    for file in sorted(old.glob("*.json")) if old.is_dir() else ():
        to = new / file.name
        if to.exists():
            continue
        try:
            plan = mapped(json.loads(file.read_text(encoding="utf-8")), ids)
        except (OSError, ValueError) as err:   # one that cannot be read is not worth stopping for, or trying again
            _LOGGER.warning("The restore point %s was not copied: %s", file, err)
            continue
        own_settings(plan)
        try:
            new.mkdir(parents=True, exist_ok=True)
            part = to.with_name(f"{to.name}.copying")   # under its own name only once it is whole
            part.write_text(json.dumps(plan, separators=(",", ":"), sort_keys=True), encoding="utf-8")
            part.rename(to)
        except OSError as err:
            _LOGGER.warning("The restore point %s was not copied, it is tried again at the next start: %s", file, err)
            whole = False
    return whole


async def finish(hass, took: bool = False) -> None:
    """End a take-over, also one an earlier version made: the restore points are copied, and the mark goes.

    Without the mark, a Sextant that is set up again later (somebody going back) is an install of its own and is left alone.
    At every start; on an install that has no mark, one look for its file. The mark stays over the start that took the
    install over (``took``): Home Assistant saves the old entry's removal a moment later, and after a crash before that
    Sextant is back and must still be this take-over's.
    """
    if hass.config_entries.async_entries(OLD):   # not taken over yet, or left alone
        return
    if not await hass.async_add_executor_job((Path(hass.config.path()) / ".storage" / MARK).exists):
        return
    ent_reg = er.async_get(hass)
    ids = {}   # by what they were: the ids the registry has now, and those an add-on's take-over will still give
    for entry in ent_reg.entities.values():
        if not isinstance(entry.platform, str):
            continue
        kind, _, name = entry.entity_id.partition(".")
        if entry.platform.startswith(DOMAIN):
            was = f"{kind}.{renamed(name, DOMAIN, OLD)}"
            if was != entry.entity_id and ent_reg.async_get(was) is None:
                ids[was] = entry.entity_id
        elif entry.platform.startswith(OLD) and ent_reg.async_get(now := new_entity_id(entry.entity_id)) is None:
            ids[entry.entity_id] = now
    if await hass.async_add_executor_job(copy_snapshots, hass.config.path(), ids) and not took:
        await Store(hass, 1, MARK).async_remove()


async def _save(hass, store, data) -> None:
    """Save, and see it on the disk: Home Assistant only logs a write that failed (a full disk), and going on would
    remove the old entry with nothing under the new name."""
    await store.async_save(data)
    try:
        await _confirm_written(hass, store, data)
    except OSError as err:
        raise HomeAssistantError(f"{err}: the take-over stopped before anything was moved, and goes on at the next start") from err


@callback
def move_registry(hass, old, new, domain: str) -> None:
    """Make the old entry's devices and entities the new entry's (of ``domain``), under the ids the new name makes."""
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    # The entities first: a device that changes its entry takes the old entry's entities on it out of the registry.
    for entry in list(er.async_entries_for_config_entry(ent_reg, old.entry_id)):
        entity_id = entry.entity_id
        named = renamed(entry.unique_id)
        if ent_reg.async_get_entity_id(entry.domain, domain, named):
            # Two of one unique id under one platform, and Home Assistant loses track of one. This one goes with its entry.
            _LOGGER.warning("%s is not taken over: %s has an entity of that unique id already", entity_id, domain)
            continue
        # A unique id without the old name in it stays: Home Assistant refuses a "new" one the entity has already.
        unique_id = {"new_unique_id": named} if named != entry.unique_id else {}
        ent_reg.async_update_entity_platform(entity_id, domain, new_config_entry_id=new.entry_id, **unique_id)
        if entry.disabled_by is er.RegistryEntryDisabler.CONFIG_ENTRY:   # the old entry was set aside (set_aside_addons)
            ent_reg.async_update_entity(entity_id, disabled_by=None)
        if (wanted := new_entity_id(entity_id)) != entity_id:
            try:
                ent_reg.async_update_entity(entity_id, new_entity_id=wanted)
            except ValueError:
                _LOGGER.warning("%s keeps its entity id: %s is taken", entity_id, wanted)
    for device in list(dr.async_entries_for_config_entry(dev_reg, old.entry_id)):
        # Only where the name comes first is it the integration's word: 'sextant_system', 'sextant_floor_occupancy_ground'.
        named = {(domain if of == old.domain else of, renamed(value) if value.startswith(f"{OLD}_") else value)
                 for of, value in device.identifiers}
        changes = {"new_identifiers": named} if named != device.identifiers else {}
        try:
            dev_reg.async_update_device(device.id, new_config_entry_id=new.entry_id, **changes)
        except TypeError:   # shortcut: a Home Assistant where a device still had a list of entries; not tried on one
            dev_reg.async_update_device(device.id, add_config_entry_id=new.entry_id, remove_config_entry_id=old.entry_id, **changes)


async def update_persons(hass, domain: str) -> None:
    """Point Home Assistant's persons at the trackers of ``domain`` that got a new entity id: they do not follow one.

    It looks at what the registry has now, so a second try also finds what the first had renamed. Persons written in YAML
    are the user's to change. A failure is only warned of."""
    ent_reg = er.async_get(hass)

    def now(tracker: str) -> str:
        wanted = new_entity_id(tracker)
        entry = ent_reg.async_get(wanted)
        return wanted if entry and entry.platform == domain and ent_reg.async_get(tracker) is None else tracker

    try:
        persons = hass.data["person"].storage_collection if "person" in hass.data else None
        for person in persons.async_items() if persons else ():
            was = person["device_trackers"]
            moved = list(map(now, was))
            if moved == was:
                continue
            trackers = []
            for old, new in zip(was, moved):
                if new == old or (new not in trackers and new not in was):   # a renamed one may already be listed
                    trackers.append(new)
            try:
                await persons.async_update_item(person["id"], {"device_trackers": trackers})
            except Exception as err:  # noqa: BLE001 - the others, and the take-over, go on
                _LOGGER.warning("The person %s could not be given its renamed trackers, set them by hand: %s (%s)",
                                person["name"], ", ".join(trackers), err)
    except Exception as err:  # noqa: BLE001 - Home Assistant's own collection: another version may have another shape
        _LOGGER.warning("The persons could not be checked for renamed trackers, set them by hand under Settings > People: %s", err)


async def take_over(hass, entry, domain: str = DOMAIN, files: bool = True) -> bool:
    """Take over what the entry of ``domain``'s old name left, before anything of this one is made.

    The core copies everybody's files (``files``); an add-on only moves its own entry's devices and entities.
    Raises while the old entry is halfway through a setup or an unload: this setup then fails and nothing has moved.
    """
    olds = hass.config_entries.async_entries(OLD + domain.removeprefix(DOMAIN))
    if not olds:
        return False
    if not files and hass.config_entries.async_entries(OLD):
        _LOGGER.warning("The Sextant install was left as it is, so %s stays with it", olds[0].domain)
        return False
    if files and await hass.async_add_executor_job(own_plan, hass.config.path()):
        _LOGGER.warning("PitterPatter has a floor plan of its own here, so the Sextant install is left as it is. "
                        "To take it over instead, remove PitterPatter and its saved files and add it again")
        return False
    for old in olds:
        if old.state in (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS):
            raise HomeAssistantError(f"{old.domain} is still starting or stopping: reload {domain} in a moment")
    if files:   # the old add-ons first, so that what they save as they stop is in what is copied
        for addon in FAMILY[1:]:
            for theirs in hass.config_entries.async_entries(OLD + addon.removeprefix(DOMAIN)):
                if theirs.state is ConfigEntryState.LOADED and not await hass.config_entries.async_unload(theirs.entry_id):
                    _LOGGER.warning("%s could not be stopped: what it had not saved yet is not taken over", theirs.domain)
    for old in olds:   # a loaded entity cannot be moved
        if old.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY) and not await hass.config_entries.async_unload(old.entry_id):
            raise HomeAssistantError(f"{old.domain} could not be unloaded: restart Home Assistant")
    if files:
        # From here a plan under the new name is this take-over's own: a second try goes on where the first stopped.
        # A store of its own, written at once: a mark in the entry is saved a moment later, and a crash could lose it.
        await _save(hass, Store(hass, 1, MARK), {"from": OLD})
        ent_reg = er.async_get(hass)
        ids = {e.entity_id: new_entity_id(e.entity_id) for e in ent_reg.entities.values()
               if isinstance(e.platform, str) and e.platform.startswith(OLD)}
        ids = {was: now for was, now in ids.items() if ent_reg.async_get(now) is None}   # a taken id is not ours to point at
        for doc in await hass.async_add_executor_job(copy_files, hass.config.path(), ids):
            # Through Home Assistant: it does not see a store file that appears beside it until its next start.
            await _save(hass, Store(hass, doc["version"], doc["key"], private=True, minor_version=doc.get("minor_version", 1)), doc["data"])
    for old in olds:
        move_registry(hass, old, entry, domain)
        await update_persons(hass, domain)
        if old.options and not entry.options:
            hass.config_entries.async_update_entry(entry, options=dict(old.options))
        await hass.config_entries.async_remove(old.entry_id)
        _LOGGER.warning("Took over the install of %s: its devices, entities and saved files are %s's now", old.domain, domain)
    return True


async def set_aside_addons(hass, entry) -> None:
    """Disable the add-ons' entries of the old name, until their new versions take them over. At every start.

    Left enabled, Home Assistant would start the old core's code for them at the next restart, beside this one.
    Not while the old core has its entry: that install is whole and was left alone.
    """
    from homeassistant.config_entries import ConfigEntryDisabler  # noqa: PLC0415

    if hass.config_entries.async_entries(OLD):
        return
    for addon in FAMILY[1:]:
        for old in hass.config_entries.async_entries(OLD + addon.removeprefix(DOMAIN)):
            if old.disabled_by is None:
                await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)
                # Remembered, each as it is done: one the user had disabled is theirs to bring back.
                hass.config_entries.async_update_entry(entry, data={**entry.data, "set_aside": sorted({*entry.data.get("set_aside", ()), addon})})


@callback
def to_adopt(hass, entry) -> list[str]:
    """The add-ons that have an entry under the old name which this install set aside, and none under the new one."""
    return [domain for domain in entry.data.get("set_aside", ())
            if hass.config_entries.async_entries(OLD + domain.removeprefix(DOMAIN)) and not hass.config_entries.async_entries(domain)]


async def adopt_addons(hass, entry) -> None:
    """Start the setup of each such add-on that is installed under its new name."""
    from homeassistant import loader  # noqa: PLC0415
    from homeassistant.config_entries import SOURCE_IMPORT  # noqa: PLC0415

    for domain in to_adopt(hass, entry):
        try:
            await loader.async_get_integration(hass, domain)
        except loader.IntegrationNotFound:
            continue
        hass.async_create_task(hass.config_entries.flow.async_init(domain, context={"source": SOURCE_IMPORT}))

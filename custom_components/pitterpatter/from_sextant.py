"""Taking an install over from Sextant, the name PitterPatter had before.

Home Assistant cannot rename an integration. So the first setup of PitterPatter (and of each add-on) takes over what
the entry under the old name left: the saved files, and its devices and entities with their history and the user's
own changes. The old files stay where they are; of the old install only its config entry is removed.
"""
import json
import logging
import os
import shutil
from pathlib import Path

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN, FAMILY

_LOGGER = logging.getLogger(__name__)

OLD = "sextant"
# Besides every store in .storage: the folders under the configuration folder.
FOLDERS = ("sextant_maps", "www/sextant_maps", "www/sextant_icons", ".storage/sextant_history")
# What a saved value may start with that names one of those, or the old web paths.
URLS = ("/local/sextant_icons/", "/local/sextant_maps/", "/api/sextant/", "/sextant/")
SYSTEM = "sextant_system"   # the one device identifier that has the name in it


def renamed(name: str) -> str:
    """An id the old name made, as the new one makes it: 'sextant_people_home', 'pepper_sextant_room'."""
    # shortcut: a room or thing that itself is called "sextant ..." can be read as the integration's word, and then gets
    # new sensors without its history; upgrade to the exact id shapes if anybody has one.
    if name.startswith(OLD):
        return DOMAIN + name[len(OLD):]
    head, word, tail = name.rpartition(OLD)
    return head + DOMAIN + tail if word else name


def new_entity_id(entity_id: str) -> str:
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


def copy_files(config_dir: str, ids: dict) -> None:
    """Copy the old stores and folders to their new names, never over one that is there. Blocking: for the executor."""
    root = Path(config_dir)
    storage = root / ".storage"
    for old in sorted(storage.glob(f"{OLD}*")) if storage.is_dir() else ():
        new = old.with_name(DOMAIN + old.name[len(OLD):])
        if new.exists() or not old.is_file():
            continue
        try:
            doc = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or doc.get("key") != old.name:   # a store is named by its key: not somebody's backup of one
            continue
        doc["key"] = new.name
        doc["data"] = mapped(doc.get("data"), ids)
        tmp = new.with_name(f"{new.name}.tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:   # stores hold keys
            json.dump(doc, out, ensure_ascii=False)
        os.replace(tmp, new)
    for folder in FOLDERS:
        old, new = root / folder, root / folder.replace(OLD, DOMAIN)
        if old.is_dir() and not new.exists():
            shutil.copytree(old, new, symlinks=True)


@callback
def move_registry(hass, old, new, domain: str) -> None:
    """Make the old entry's devices and entities the new entry's (of ``domain``), under the ids the new name makes."""
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    devices = list(dr.async_entries_for_config_entry(dev_reg, old.entry_id))
    for device in devices:   # first: an entity's device must be its entry's
        named = {(domain if of == old.domain else of, renamed(value) if value == SYSTEM else value)
                 for of, value in device.identifiers}
        changes = {"new_identifiers": named} if named != device.identifiers else {}
        dev_reg.async_update_device(device.id, add_config_entry_id=new.entry_id, **changes)
    for entry in list(er.async_entries_for_config_entry(ent_reg, old.entry_id)):
        entity_id = entry.entity_id
        ent_reg.async_update_entity_platform(entity_id, domain, new_config_entry_id=new.entry_id, new_unique_id=renamed(entry.unique_id))
        if entry.disabled_by is er.RegistryEntryDisabler.CONFIG_ENTRY:   # the old entry was set aside (set_aside_addons)
            ent_reg.async_update_entity(entity_id, disabled_by=None)
        if (wanted := new_entity_id(entity_id)) != entity_id:
            try:
                ent_reg.async_update_entity(entity_id, new_entity_id=wanted)
            except ValueError:
                _LOGGER.warning("%s keeps its entity id: %s is taken", entity_id, wanted)
    for device in devices:
        dev_reg.async_update_device(device.id, remove_config_entry_id=old.entry_id)


async def take_over(hass, entry, domain: str = DOMAIN, files: bool = True) -> bool:
    """Take over what the entry of ``domain``'s old name left, before anything of this one is made.

    The core copies everybody's files (``files``); an add-on only moves its own entry's devices and entities.
    Raises while the old entry is halfway through a setup or an unload: this setup then fails and nothing has moved.
    """
    olds = hass.config_entries.async_entries(OLD + domain.removeprefix(DOMAIN))
    if not olds:
        return False
    for old in olds:
        if old.state in (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS):
            raise HomeAssistantError(f"{old.domain} is still starting or stopping: reload {domain} in a moment")
    for old in olds:   # a loaded entity cannot be moved
        if old.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY) and not await hass.config_entries.async_unload(old.entry_id):
            raise HomeAssistantError(f"{old.domain} could not be unloaded: restart Home Assistant")
    if files:
        ids = {e.entity_id: new_entity_id(e.entity_id) for e in er.async_get(hass).entities.values()
               if isinstance(e.platform, str) and e.platform.startswith(OLD)}
        await hass.async_add_executor_job(copy_files, hass.config.path(), ids)
    for old in olds:
        move_registry(hass, old, entry, domain)
        if old.options and not entry.options:
            hass.config_entries.async_update_entry(entry, options=dict(old.options))
        await hass.config_entries.async_remove(old.entry_id)
        _LOGGER.warning("Took over the install of %s: its devices, entities and saved files are %s's now", old.domain, domain)
    return True


async def set_aside_addons(hass) -> None:
    """Disable the add-ons' entries of the old name, until their new versions take them over.

    Left enabled, Home Assistant would start the old core's code for them at the next restart, beside this one.
    """
    from homeassistant.config_entries import ConfigEntryDisabler  # noqa: PLC0415

    for addon in FAMILY[1:]:
        for old in hass.config_entries.async_entries(OLD + addon.removeprefix(DOMAIN)):
            if old.disabled_by is None:
                await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)


async def adopt_addons(hass) -> None:
    """Start the setup of each add-on that is installed under its new name and still has an entry under the old one."""
    from homeassistant import loader  # noqa: PLC0415
    from homeassistant.config_entries import SOURCE_IMPORT  # noqa: PLC0415

    for domain in FAMILY[1:]:
        if not hass.config_entries.async_entries(OLD + domain.removeprefix(DOMAIN)) or hass.config_entries.async_entries(domain):
            continue
        try:
            await loader.async_get_integration(hass, domain)
        except loader.IntegrationNotFound:
            continue
        hass.async_create_task(hass.config_entries.flow.async_init(domain, context={"source": SOURCE_IMPORT}))

"""PitterPatter: Pets, an add-on to PitterPatter.

It imports nothing from PitterPatter: link.py asks the object in hass.data["pitterpatter"]["api"], fetched anew each time,
so a reload of PitterPatter's code never leaves it holding the old one.
"""
import asyncio
import json
import logging
from pathlib import Path

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import engine, link, requires, sleep
from .const import DOMAIN, INTERFACES, MIN_PITTERPATTER, PARENT, PARENT_NAME, PARENT_URL

_LOGGER = logging.getLogger(__name__)

# The version this module's code is, read at import (which runs in the import executor).
_CODE_VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text())["version"]

_PLATFORMS = ["sensor"]
_HALFWAY = (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS)


def _parent_entries(hass) -> list:
    return hass.config_entries.async_entries(PARENT, include_ignore=False, include_disabled=False)


async def check_parent(hass) -> bool:
    """Whether a PitterPatter this add-on can use is running; when not, Repairs says what to do about it."""
    # Read first, so nothing changes between the verdict and what the caller does with it.
    on_disk = await hass.async_add_executor_job(
        requires.read_manifest_version, hass.config.path(f"custom_components/{PARENT}/manifest.json"))
    link.bind(hass)
    entries, api = _parent_entries(hass), link.api()
    if not entries:
        state = "missing"
    # By its state, not the flag "pitterpatter_reloading": that is still set when hot_reload fires.
    elif not any(entry.state is ConfigEntryState.LOADED for entry in entries):
        return False   # starting, or failed, which Home Assistant shows itself: the notice stays as it is
    elif api is not None and api.interface > max(INTERFACES):
        state = "too_new"
    elif (api is None or api.interface not in INTERFACES or requires.verdict(True, api.release, MIN_PITTERPATTER) != "ok"
          or not link.ready(api)):
        have = requires.parse_version(on_disk)
        # The update is there but the old code still runs: updating again would not help.
        state = "not_loaded" if have is not None and have >= requires.parse_version(MIN_PITTERPATTER) else "too_old"
    else:
        state = "ok"
    return requires.report(hass, domain=DOMAIN, needs=PARENT, name=PARENT_NAME, url=PARENT_URL, state=state,
                           installed=on_disk if api is None else api.release, minimum=MIN_PITTERPATTER)


def _clear_marketplace_restart(hass) -> None:
    """Drop Marketplace's "restart to finish the update" repair once that version runs: it cannot see reload_code."""
    for (domain, issue_id), issue in list(ir.async_get(hass).issues.items()):
        if (domain == "marketplace" and issue_id.startswith("restart_required_")
                and issue.issue_domain == DOMAIN and issue_id.endswith(f"/{_CODE_VERSION}")):
            ir.async_delete_issue(hass, domain, issue_id)


def _stop(hass) -> None:
    """Take back what was registered: from here the core answers for the pets again, or waits for this to come back."""
    removers = hass.data.pop(DOMAIN, None) or []
    try:
        while removers:
            removers.pop(0)()
    finally:
        for remove in removers:   # one raised: the other still goes
            remove()
        engine.nights = None


async def async_setup_entry(hass, entry) -> bool:
    """Set up, or wait for PitterPatter: Home Assistant tries again by itself."""
    if not await check_parent(hass):
        raise ConfigEntryNotReady("Waiting for a PitterPatter that this version can use; if PitterPatter is running, see Repairs")
    await hass.data["pitterpatter"]["api"].take_over(DOMAIN, entry)   # an install from before the rename: its entry's devices and entities
    _clear_marketplace_restart(hass)

    async def _check_again() -> None:
        if not await check_parent(hass) and not any(e.state in _HALFWAY for e in _parent_entries(hass)):
            # Halfway through a setup or unload there is no verdict yet, and its end is another change.
            hass.config_entries.async_schedule_reload(entry.entry_id)   # and that setup waits

    @callback
    def _on_entry_change(change, changed) -> None:
        """Any integration's config entry was added, removed or changed state."""
        # An ordinary reload of PitterPatter passes through these states; a disabled one stays there.
        if changed.domain == PARENT and (change is not ConfigEntryChange.UPDATED or changed.disabled_by
                                         or changed.state not in (ConfigEntryState.NOT_LOADED, *_HALFWAY)):
            entry.async_create_background_task(hass, _check_again(), f"{DOMAIN} check {PARENT}")

    @callback
    def _on_hot_reload(event) -> None:
        if event.data.get("domain") == PARENT:
            entry.async_create_background_task(hass, _check_again(), f"{DOMAIN} check {PARENT}")

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _on_entry_change))
    entry.async_on_unload(hass.bus.async_listen("hot_reload", _on_hot_reload))
    removers = hass.data[DOMAIN] = []
    try:
        entry.runtime_data = None   # what sensor.py says of its own setup, not what it said the time before
        await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
        # Home Assistant only logs what a platform raises. The entry would be loaded, with no sensors.
        if entry.runtime_data is None:
            raise ConfigEntryNotReady("Its sensors could not be set up; the log has the cause")
        api = link.api()
        if api is None or api.interface not in INTERFACES or not link.ready(api):   # changed while this waited
            raise ConfigEntryNotReady("Waiting for PitterPatter")
        removers.append(api.register_tuning(DOMAIN, engine.TUNING))
        removers.append(api.register_hook(DOMAIN, "pets", engine.SOURCE))
    # A failed setup is never unloaded, so nothing may be left.
    except (Exception, asyncio.CancelledError):
        _stop(hass)
        try:
            if await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):   # or the next try finds it set up already
                hass.data.pop(f"{DOMAIN}_sensors", None)
        except Exception:  # noqa: BLE001 - it was never set up
            _LOGGER.debug("The sensor's platform was not unloaded after a failed setup", exc_info=True)
        raise
    return True


async def async_unload_entry(hass, entry) -> bool:
    """What it adds to hass.data goes here, as reload_code leaves it to this unload."""
    # The platform first: when Home Assistant cannot unload it the entry stays loaded, and so the add-on stays at work.
    if not await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):
        return False
    hass.data.pop(f"{DOMAIN}_sensors", None)
    _stop(hass)
    return True


async def async_remove_entry(hass, entry) -> None:
    """Drop its notice, which one removed while it waited would leave until a restart, and give the sensors back."""
    ir.async_delete_issue(hass, DOMAIN, f"needs_{PARENT}")
    if DOMAIN in hass.data:   # its unload was refused
        try:
            _stop(hass)
        except Exception:
            _LOGGER.exception("Could not stop Pets while removing it")
    await sleep.give_back(hass)

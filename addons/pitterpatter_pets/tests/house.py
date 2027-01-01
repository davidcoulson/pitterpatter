"""Home Assistant's part: the entries and what it does with the add-on's."""
import asyncio
import types

import pitterpatter_pets
from homeassistant.config_entries import ConfigEntryState
from pitterpatter_pets import sensor
from pitterpatter_pets.const import DOMAIN


class Entry:
    entry_id, domain, disabled_by, state = "pets", DOMAIN, None, ConfigEntryState.LOADED

    def __init__(self):
        self.on_unload, self.runtime_data = [], None

    def async_on_unload(self, stop):
        self.on_unload.append(stop)

    def async_create_background_task(self, hass, coroutine, name):
        asyncio.run(coroutine)


class House:
    def __init__(self, hass):
        self.hass, self.reloads, self.listeners = hass, [], {}
        self.core = types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED, disabled_by=None)
        self.entries = {"pitterpatter": [self.core]}
        hass.bus.async_listen = lambda event, target: (self.listeners.update({event: target}), lambda: self.listeners.pop(event))[1]
        hass.config_entries = types.SimpleNamespace(
            async_entries=lambda domain, include_ignore=True, include_disabled=True: [
                e for e in self.entries.get(domain, ()) if include_disabled or not e.disabled_by],
            async_schedule_reload=self.reloads.append, async_forward_entry_setups=self._forward, async_unload_platforms=self._unload)

    async def _forward(self, entry, _platforms):
        await sensor.async_setup_entry(self.hass, entry, lambda sensors: None)   # what they say is test_slept_in.py's

    async def _unload(self, entry, _platforms):
        return True

    def up(self):
        self.entry = Entry()
        assert asyncio.run(pitterpatter_pets.async_setup_entry(self.hass, self.entry)) is True

    def down(self):
        """In Home Assistant's order."""
        assert asyncio.run(pitterpatter_pets.async_unload_entry(self.hass, self.entry)) is True
        while self.entry.on_unload:
            self.entry.on_unload.pop()()

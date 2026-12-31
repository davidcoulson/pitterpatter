"""A PitterPatter as the add-on sees it, answered by a fake, and enough of Home Assistant's entity platform for its sensors."""
import asyncio
import types

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

PERSON, PET, APP, OTHER = "person.robin", "person.meg", "device_tracker.robin_app", "device_tracker.robin_other"
SLEEP, PET_SLEEP = "sensor.robin_pitterpatter_person_sleep", "sensor.meg_pitterpatter_pet_sleep"


class Api:
    interface, release = 1, "2026.12.29.1"

    async def take_over(self, domain, entry):
        """An install from before the rename: none here."""

    def __init__(self):
        self.registered, self.layout, self.saved, self.released, self.states, self.taps = {}, {"floor": []}, 0, [], {}, {}
        self.values = {"gps_stale_secs": 7200.0, "gps_leave_m": 200.0, "sleep_start_hour": 0.0, "sleep_end_hour": 24.0}

    def _keep(self, name, value):
        assert name not in self.registered, name
        self.registered[name] = value
        return lambda: self.registered.pop(name, None)

    def register_tuning(self, addon, blocks):
        return self._keep("tuning", blocks)

    def register_hook(self, addon, kind, fn):
        assert addon == "pitterpatter_people"
        return self._keep(kind, fn)

    def register_command(self, kind, handler):
        return self._keep(kind, handler)

    def tuning(self, name):
        return self.values[name]

    def state(self, entity_id):
        return self.states.get(entity_id)

    def tap(self, kind, name, fn, **how):
        self.taps[kind, name] = how
        return fn

    async def release_entities(self, entity_ids):
        self.released.append(entity_ids)

    async def edit_sections(self, addon, change):
        if not self.layout:
            raise ValueError("No PitterPatter data saved yet.")
        sections = {k: dict(v) for k, v in self.layout.items() if k == "person_trackers"}
        change(sections)
        self.layout.pop("person_trackers", None)
        self.layout.update(sections)
        self.saved += 1


class Platform:
    """Adds entities as Home Assistant does: under the registry's id if there is one, loaded and written until removed."""

    def __init__(self, hass, domain, entry_id):
        self.hass, self.domain, self.entry_id, self.live = hass, domain, entry_id, []

    def add(self, entities, update_before_add=False):
        registry = er.async_get(self.hass)
        for entity in entities:
            known = registry.async_get_entity_id("sensor", self.domain, entity.unique_id)
            if known is None:
                info = getattr(entity, "_attr_device_info", None)
                device = dr.async_get(self.hass).async_get_device(info["identifiers"]) if info else getattr(entity, "device_entry", None)
                if device is None and info:
                    device = dr.async_get(self.hass).add(info["identifiers"])
                registry.add(entity.entity_id, self.domain, entity.unique_id, device.id)
                registry.entities[entity.entity_id].config_entry_id = self.entry_id
            else:
                entity.entity_id = known
            entity.hass = self.hass
            entity.async_write_ha_state = lambda e=entity: self._write(e)
            entity.async_remove = lambda e=entity: self._remove(e)
            with pytest.raises(StopIteration):   # nothing in it waits
                entity.async_added_to_hass().send(None)
            self.live.append(entity)
            self._write(entity)

    def _write(self, entity):
        value = entity._attr_native_value if hasattr(entity, "_attr_native_value") else entity.state
        er.async_get(self.hass).states[entity.entity_id] = {"value": value}

    async def _remove(self, entity):
        if entity in self.live:
            self.live.remove(entity)
            er.async_get(self.hass).states[entity.entity_id] = {"restored": True}

    async def unload(self):
        for entity in list(self.live):
            await self._remove(entity)


class Entry:
    entry_id, domain, disabled_by, state = "people", "pitterpatter_people", None, "loaded"

    def __init__(self):
        self.on_unload, self.runtime_data = [], None

    def async_on_unload(self, stop):
        self.on_unload.append(stop)

    def async_create_background_task(self, hass, coroutine, name):
        asyncio.run(coroutine)

    def unload(self):
        while self.on_unload:
            self.on_unload.pop()()


def with_platform(hass, platform, entries):
    """hass.config_entries, setting up the add-on's sensors on ``platform``; ``entries``: {domain: [entry]}."""
    from pitterpatter_people import sensor  # noqa: PLC0415

    async def forward(entry, platforms):
        await sensor.async_setup_entry(hass, entry, platform.add)

    async def unload(entry, platforms):
        await platform.unload()
        return True

    async def serve(configs):
        pass

    hass.http = types.SimpleNamespace(async_register_static_paths=serve)
    hass.bus.async_listen = lambda event, target: (lambda: None)
    hass.config_entries = types.SimpleNamespace(
        async_entries=lambda domain, include_ignore=True, include_disabled=True: list(entries.get(domain, ())),
        async_forward_entry_setups=forward, async_unload_platforms=unload)


def fix(state="home", lat=51.50, at=0.0):
    from datetime import datetime, timezone  # noqa: PLC0415
    when = datetime.fromtimestamp(at, timezone.utc)
    return types.SimpleNamespace(state=state, attributes={"latitude": lat, "longitude": -0.10, "gps_accuracy": 15, "source_type": "gps"},
                                 last_updated=when, last_reported=when, last_changed=when)

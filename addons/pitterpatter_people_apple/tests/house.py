"""Home Assistant as the add-on sees it: entries that change state, and a Bluetooth that hears one watch and one iPad."""
import asyncio
import sys
import time
import types

import homeassistant.components as components
from conftest import make_hass
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.core import CoreState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pitterpatter_people_apple import binary_sensor
from pitterpatter_people_apple.const import DOMAIN, PARENT, PEOPLE

APPLE = 0x004C
WATCH, IPAD = "private_ble_robin_watch", "private_ble_robin_ipad"
WATCH_AT, IPAD_AT = "AA:AA:AA:AA:AA:01", "AA:AA:AA:AA:AA:02"
WORN, LOCKED = bytes.fromhex("10052998be4007"), bytes.fromhex("10052918be4007")
IN_USE = bytes.fromhex("1005481daabbcc")


class Done:
    """What an executor job gives, run at once: something to await, or not."""

    def __init__(self, value):
        self.value = value

    def __await__(self):
        return self.value
        yield


class Bluetooth:
    """The parts of homeassistant.components.bluetooth that are read; ``hear`` tells everyone who listens."""

    BluetoothCallbackMatcher, BluetoothScanningMode = dict, types.SimpleNamespace(PASSIVE="passive")

    def __init__(self):
        self.latest, self.listeners, self.followers = {}, [], []

    def _listen(self, among, callback):
        among.append(callback)
        return lambda: among.remove(callback)

    def async_register_callback(self, hass, callback, matcher, mode):
        return self._listen(self.listeners, callback)

    def async_register_advertisement_callback(self, hass, callback, address):
        return self._listen(self.followers, callback)

    def async_last_service_info(self, hass, address, connectable):
        return self.latest.get(address)

    def async_scanner_devices_by_address(self, hass, address, connectable):
        return []

    def hear(self, address, data):
        info = self.latest[address] = types.SimpleNamespace(
            address=address, source="proxy", rssi=-60, time=time.monotonic(), manufacturer_data={APPLE: data})
        for callback in list(self.listeners):
            callback(info, None)


class Entry:
    disabled_by = None

    def __init__(self, domain, state=ConfigEntryState.LOADED):
        self.domain = self.entry_id = domain
        self.state, self.on_unload = state, []

    def async_on_unload(self, stop):
        self.on_unload.append(stop)

    def async_create_background_task(self, hass, coro, name):
        asyncio.run(coro)


class House:
    def __init__(self, tmp_path, monkeypatch, module):
        self.module, self.bluetooth, self.reloads, self.timers = module, Bluetooth(), [], []
        monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", self.bluetooth)
        monkeypatch.setattr(components, "bluetooth", self.bluetooth, raising=False)
        monkeypatch.setitem(sys.modules, PEOPLE, types.SimpleNamespace(_CODE_VERSION="2026.12.29.1"))   # the one running
        self.hass = hass = make_hass(tmp_path)
        self.entries = {PARENT: [Entry(PARENT)], PEOPLE: [Entry(PEOPLE)]}
        self.trackers = {f"device_tracker.{name}": types.SimpleNamespace(
            entity_id=f"device_tracker.{name}", state="home", attributes={"current_address": address})
            for name, address in ((WATCH, WATCH_AT), (IPAD, IPAD_AT))}
        hass.states = types.SimpleNamespace(get=self.trackers.get, async_all=lambda domain=None: list(self.trackers.values()))
        self.heard = {}
        hass.bus = types.SimpleNamespace(async_listen=self._listen)
        hass.state, hass.config.components = CoreState.running, {PARENT, PEOPLE}
        hass.loop = types.SimpleNamespace(call_later=self._later)
        hass.async_add_executor_job = lambda job, *args: Done(job(*args))
        hass.config_entries = types.SimpleNamespace(async_entries=self._entries, async_schedule_reload=self.reloads.append,
                                                    async_forward_entry_setups=self._forward, async_unload_platforms=self._unload)
        self.sensors, self.kept, self.intervals = {}, [], []   # by entity id; the registry entries from before a restart; the timers' callbacks
        monkeypatch.setattr(er, "async_entries_for_config_entry", lambda _registry, _entry_id: self.kept, raising=False)
        monkeypatch.setattr(binary_sensor, "async_track_time_interval", self._every)
        self.logs = tmp_path / ".cache" / "pitterpatter" / "pitterpatter_watch_log"

    async def _forward(self, entry, platforms):
        assert platforms == ["binary_sensor"]
        await binary_sensor.async_setup_entry(self.hass, entry, self._add)

    async def _unload(self, entry, platforms):
        self.sensors.clear()
        return True

    def _add(self, sensors):
        for sensor in sensors:
            assert sensor.entity_id not in self.sensors
            self.sensors[sensor.entity_id] = sensor
            er.async_get(self.hass).add(sensor.entity_id, platform=DOMAIN, unique_id=sensor._attr_unique_id, device_id=sensor.device_entry.id)
            sensor.hass, sensor.enabled, sensor.written = self.hass, True, []
            sensor.async_write_ha_state = lambda sensor=sensor: sensor.written.append((sensor.is_on, dict(sensor.extra_state_attributes)))
            sensor.async_write_ha_state()

    def _every(self, _hass, action, _interval):
        self.intervals.append(action)
        return lambda: self.intervals.remove(action)

    def tick(self):
        for action in list(self.intervals):
            action(None)

    def _listen(self, event, target, event_filter=None):
        self.heard[event] = target
        return lambda: self.heard.pop(event)

    def _later(self, seconds, callback):
        self.timers.append(callback)
        return types.SimpleNamespace(cancel=lambda: self.timers.remove(callback))

    def _entries(self, domain, include_ignore=True, include_disabled=True):
        return [e for e in self.entries.get(domain, ()) if include_disabled or not e.disabled_by]

    def up(self):
        self.entry = Entry(DOMAIN)
        try:
            assert asyncio.run(self.module.async_setup_entry(self.hass, self.entry)) is True
        except ConfigEntryNotReady:   # as Home Assistant does then
            self._taken_back()
            self.entry.state = ConfigEntryState.SETUP_RETRY
            raise

    def _taken_back(self):
        while self.entry.on_unload:
            self.entry.on_unload.pop()()

    def down(self):
        """In Home Assistant's order."""
        assert asyncio.run(self.module.async_unload_entry(self.hass, self.entry)) is True
        self._taken_back()

    def tell(self, domain, state=None, change="UPDATED"):
        """That integration's entry goes to this state, as Home Assistant tells it."""
        entry = self.entries[domain][0]
        if state:
            entry.state = ConfigEntryState[state]
        if change == "REMOVED":
            self.entries[domain] = []
        async_dispatcher_send(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange[change], entry)

    def logged(self):
        """The watch log's lines, in all its files."""
        return [line for file in sorted(self.logs.glob("*.jsonl")) for line in file.read_text().splitlines()] if self.logs.is_dir() else []

    def issues(self):
        return {issue: said["translation_key"] for (domain, issue), said in self.hass.data.get("issues", {}).items() if domain == DOMAIN}

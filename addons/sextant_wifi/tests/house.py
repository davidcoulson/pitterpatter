"""A Sextant as the add-on sees it: the interface link.py asks for, answered by a fake."""
import types

PHONE, WATCH, PERSON = "device_tracker.sam_iphone", "device_tracker.sam_watch", "person.sam"
AP_DOWN, AP_UP = "aa:bb:cc:00:00:01", "aa:bb:cc:00:00:02"


class Api:
    interface, release = 1, "2026.12.27.2"

    def __init__(self):
        self.registered, self.layout, self.trackers, self.saved = {}, {}, [], []
        self.values = {"wifi_floor_weight": 0.25}

    def _keep(self, name, value):
        assert name not in self.registered, name
        self.registered[name] = value
        return lambda: self.registered.pop(name, None)

    def tuning_settings(self, settings):
        return self._keep("tuning", settings)

    def runtime_section(self, name, save, restore):
        return self._keep(f"runtime {name}", (save, restore))

    def add_hook(self, kind, fn):
        return self._keep(kind, fn)

    def presence_source(self, source):
        return self._keep("presence", source)

    def layout_extras(self, fn):
        return self._keep("layout", fn)

    def positions_extras(self, fn):
        return self._keep("positions", fn)

    def register_command(self, kind, handler):
        return self._keep(kind, handler)

    def tuning(self, layout, name):
        return self.values[name]

    def floors(self):
        return self.layout.get("floor", [])

    def rooms(self, layout):
        return {}

    def room_at(self, rings, x, y):
        return None

    def layout_version(self):
        return 1

    def frame_moved_at(self, floor):
        return 0.0

    def state(self, entity_id):
        return types.SimpleNamespace(state="home", attributes={"friendly_name": "Sam Smith"})

    def device_trackers(self):
        return self.trackers

    def read(self, name, fn, default, *args):
        return fn(*args)

    async def edit_sections(self, keys, change):
        sections = {k: self.layout[k] for k in keys if k in self.layout}
        change(sections)
        for k in keys:
            self.layout.pop(k, None)
        self.layout.update(sections)
        self.saved.append(keys)


def tracker(entity, ap, name):
    return (entity, "home", {"source_type": "router", "mac": f"11:22:33:44:55:{len(name):02d}", "ap_mac": ap, "friendly_name": name})

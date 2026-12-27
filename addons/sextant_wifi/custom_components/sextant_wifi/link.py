"""The only module that reaches Sextant: hass.data["sextant"]["api"], fetched anew at every use, so a reload of
Sextant's code never leaves this holding the old one. The method names are the interface this add-on asks for."""

# What the api must have for this add-on to run. The last line is not in Sextant's interface yet, so for now it waits.
NEEDS = ("tuning", "sections", "layout_version", "state", "device_trackers", "tap", "edit_sections", "register_hook",
         "register_tuning", "register_command",
         "rooms", "room_at", "frame_moved_at", "layout_extras", "positions_extras")

_hass = None


def bind(hass) -> None:
    global _hass
    _hass = hass


def api():
    """Sextant's interface while it is set up, else None."""
    return ((_hass.data.get("sextant") if _hass is not None else None) or {}).get("api")


def ready(found) -> bool:
    return all(callable(getattr(found, name, None)) for name in NEEDS)


def tuning(layout, name):
    """The setting as the stored layout has it: ``layout`` is what the core's code read it from, and has none here."""
    return api().tuning(name)


def floors() -> list:
    return api().sections("floor").get("floor") or []


def rooms(layout):
    return api().rooms(layout)


def room_at(rings, x, y):
    return api().room_at(rings, x, y)


def layout_version():
    return api().layout_version()


def frame_moved_at(floor) -> float:
    return api().frame_moved_at(floor)


def state(hass, entity_id):
    return api().state(entity_id)


def device_trackers():
    return api().device_trackers()


def reads(name, default=None):
    """Sextant's recorder tap around a read of this add-on's, under the name the core's group had."""
    def wrap(fn):
        def call(*args):
            return api().tap("reads", name, fn, default=default)(*args)
        return call
    return wrap

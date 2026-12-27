"""The core's own interface, and what of it Sextant Lab still waits for."""
from sextant import api
from sextant import storage as st


class LabApi(api.SextantApi):
    """shortcut: ``rooms`` is a stand-in, drop it once the core hands out the rooms' geometry."""

    @property
    def commands(self):
        return {name: handler for name, (_key, handler) in api._registered(self._hass, "commands").items()}

    def rooms(self):
        layout = st.get_layout(self._hass)
        return [{"name": f.get("name"), "scale": f.get("scale"),
                 "zones": [{"entity_id": z.get("entity_id"), "zone_id": z.get("zone_id"), "no_go": bool(z.get("no_go")),
                            "cords": [{"x": c["x"], "y": c["y"]} for c in z.get("cords") or []]} for z in f.get("zones") or []]}
                for f in (layout.get("floor", []) if isinstance(layout, dict) else [])]

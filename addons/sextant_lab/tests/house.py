"""A core with the interface that Sextant Lab asks for: the reference for the core's own methods, which are not there yet.

shortcut: a copy of what ws_advice gathers, use the real SextantApi once it has the four methods
"""
import time

from sextant import api, election_log, person_log, ws
from sextant import storage as st

import sextant as core
from sextant import calibration as core_calibration


class LabApi(api.SextantApi):
    """The real interface, the four methods this add-on needs, and its command names."""

    def __init__(self, hass):
        super().__init__(hass)
        self.commands = {}

    def register_command(self, name, handler):
        self.commands[name] = handler
        return lambda: self.commands.pop(name, None)

    def _layout(self):
        layout = st.get_layout(self._hass)
        return layout if isinstance(layout, dict) else {}

    def rooms(self):
        return [{"name": f.get("name"), "scale": f.get("scale"),
                 "zones": [{"entity_id": z.get("entity_id"), "zone_id": z.get("zone_id"), "no_go": bool(z.get("no_go")),
                            "cords": [{"x": c["x"], "y": c["y"]} for c in z.get("cords") or []]} for z in f.get("zones") or []]}
                for f in self._layout().get("floor", [])]

    def thing_heights(self):
        layout = self._layout()
        slugs = {*(layout.get("thing_heights") or {}), *(s for s, c in (layout.get("thing_classes") or {}).items() if c == "robot")}
        return {"things": {s: core._thing_height(layout, s) for s in slugs}, "other": core._thing_height(layout)}

    def log_rows(self, since):
        return election_log.iter_rows(election_log.get(self._hass).dirpath, since)

    async def placement_evidence(self):
        hass, layout = self._hass, self._layout()
        samples = core._range_samples(hass)
        placed = {r["entity_id"]: r for f in layout["floor"] for r in f.get("receivers") or []}
        truth, pairs = {"receivers": core_calibration._build_receiver_map(layout)}, []
        for key, vals in samples.items():
            tx, _, rx = key.partition("|")
            if true_m := core_calibration._true_distance_m(truth, tx, rx):
                k = placed[rx].get("correction") or 1.0
                pairs.append((tx, rx, true_m, [v * core._close_range_correction(k, v, layout, core._close_fade_params(layout)) for v in vals]))
        return {"selftest": core.run_selftest(hass, samples), "unplaced": ws._unplaced_scanners(hass, layout),
                "ignored": ws._ignored_scanner_rows(hass, layout), "pins": [], "tracks": {}, "pairs": pairs,
                "room_log": person_log.rows(hass.config.path(person_log.LOG_DIRNAME), time.time() - 48 * 3600)}

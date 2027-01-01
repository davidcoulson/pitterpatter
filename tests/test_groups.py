"""What the engine has attached before any setup: the core has no group of rules (group_*.py) left."""
import pitterpatter
from pitterpatter.const import ADDON_PEOPLE, ADDON_RADAR, ADDON_WIFI


def test_every_group_is_attached_at_import():
    """No setup has run here: a cycle that finds a group missing would sweep the settings of its things."""
    attached = {kind: list(owners) for kind, owners in pitterpatter._engine.hooks.items()}
    # "vacuums" is the core's own, of the layout; Radar's and Wi-Fi's are empty fields, and People speaks for itself
    assert attached == {"things": ["vacuums"], "adjust_fix": [], "forget": [], "floor_moved": [], "floor_renamed": [], "floor_factors": [],
                        "floor_cells": [], "presence": [], "payload": [ADDON_RADAR, ADDON_WIFI], "people": [ADDON_PEOPLE], "adverts": [], "pets": []}

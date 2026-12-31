DOMAIN = "sextant"

# Sextant's own log folders sit under config/.cache/sextant: Home Assistant's backups skip config/.cache,
# and the logs run to gigabytes. storage.migrate_logs_into_cache moves the old config/sextant_* folders.
LOG_ROOT = ".cache/sextant"

# Config-entry options (config_flow.py edits them, __init__.py reads them).
OPTION_SHOW_SIDEBAR_PANEL = "show_sidebar_panel"
OPTION_UPDATE_INTERVAL = "update_interval"
# Trilateration (numpy least squares, multi-start) is real CPU work. 1s was
# fine for a handful of things but scales linearly with thing count and
# adds up fast - profiling showed it as the largest chunk of custom-component
# CPU time on a live instance. 15s still updates a thing's room/position
# fast enough for presence automations while cutting recompute volume ~15x.
DEFAULT_UPDATE_INTERVAL = 15

# The features of the Bermuda fork's API that Sextant reads: a loaded fork without one of them is too old.
BERMUDA_FEATURES = frozenset({
    "device_management", "rssi_history", "rssi_history_columns", "rssi_offsets", "scanner_ranging", "scanners",
    "tile_identity", "tracked_devices", "tracked_only",
})
# The first release with all of them, which the notice says to update to: the oldest tag of the fork whose api.py
# lists every one in SNAPSHOT_FEATURES. Work it out again when the list above changes, or a fork that is new
# enough by this but lacks the added feature is told to restart, which would not help.
MIN_BERMUDA_FORK = "2026.12.16.1"
BERMUDA_URL = "https://github.com/davidcoulson/bermuda"

# Global diagnostic sensor: receiver self-localization accuracy (CEP95, m).
# Shared by sensor.py (the entity) and __init__.py (the periodic publisher).
ACCURACY_ENTITY_ID = "sensor.sextant_position_accuracy"
# Global sensor: people the mmWave radars see that no tracked thing accounts for.
UNTRACKED_ENTITY_ID = "sensor.sextant_untracked_people"
# Global sensor: how many people Sextant hears in the house (rooms.people_home).
PEOPLE_HOME_ENTITY_ID = "sensor.sextant_people_home"
# Sextant's own sensors that belong to no thing: never pruned as orphans.
# Global sensor: the one floor everyone at home is on (rooms.household_floor).
HOUSEHOLD_FLOOR_ENTITY_ID = "sensor.sextant_household_floor"
# Global sensor: how many habit pauses are running (sextant.pause_habits).
HABIT_PAUSES_ENTITY_ID = "sensor.sextant_habit_pauses"
# Global sensor: how often the shadow floor asked, and who was right (shadow.py).
SHADOW_ANSWERS_ENTITY_ID = "sensor.sextant_shadow_answers"
# Sextant: Pets Toybox, by its integration domain: the cat board, the holiday sensor, the holiday and away pictures.
ADDON_TOYBOX = "sextant_pets_toybox"
# Its two sensors, which the core made until 2026.12: it makes neither now, and never deletes a registry entry
# it made for one, which the add-on takes over with its history when it is installed.
CAT_ACTIVITY_ENTITY_ID = "sensor.sextant_cat_activity"
HOLIDAY_ENTITY_ID = "sensor.sextant_holiday"
TOYBOX_ENTITY_IDS = frozenset({CAT_ACTIVITY_ENTITY_ID, HOLIDAY_ENTITY_ID})
# The add-on that measures the proxies against each other and corrects their ranges.
ADDON_CALIBRATION = "sextant_calibration"
# Each has a group of rules the core had once (HANDED_OVER).
ADDON_VACUUMS = "sextant_vacuums"
ADDON_RADAR = "sextant_radar"
ADDON_WIFI = "sextant_wifi"
ADDON_PEOPLE = "sextant_people"
ADDON_PEOPLE_APPLE = "sextant_people_apple"
ADDON_PETS = "sextant_pets"
# The diagnostic tools: only commands and pages, no rule of the cycle.
ADDON_LAB = "sextant_lab"
# What the user knows each as.
ADDON_NAMES = {ADDON_TOYBOX: "Sextant: Pets Toybox", ADDON_CALIBRATION: "Sextant: Calibration",
               ADDON_VACUUMS: "Sextant: Vacuums", ADDON_RADAR: "Sextant: Radar", ADDON_WIFI: "Sextant: Wi-Fi",
               ADDON_LAB: "Sextant: Lab", ADDON_PEOPLE: "Sextant: People", ADDON_PEOPLE_APPLE: "Sextant: Apple Devices",
               ADDON_PETS: "Sextant: Pets"}
# Sextant itself first, then its add-ons: all that sextant.reload_code will reload.
FAMILY = ("sextant", ADDON_TOYBOX, ADDON_CALIBRATION, ADDON_VACUUMS, ADDON_RADAR, ADDON_WIFI, ADDON_LAB, ADDON_PEOPLE,
          ADDON_PEOPLE_APPLE, ADDON_PETS)
# The groups are these add-ons', installed or not. What one registers counts while it has an entry (api.in_force); hooks
# and settings of any other add-on are refused.
HANDED_OVER = frozenset({ADDON_VACUUMS, ADDON_LAB, ADDON_RADAR, ADDON_WIFI, ADDON_PEOPLE, ADDON_PEOPLE_APPLE, ADDON_PETS})
# The websocket commands an add-on may answer (api.py), and whose each is: no others.
ADDON_COMMANDS = {
    "sextant/calibration/status": ADDON_CALIBRATION, "sextant/calibration/action": ADDON_CALIBRATION,
    "sextant/robot/list": ADDON_VACUUMS, "sextant/robot/align": ADDON_VACUUMS,
    "sextant/robot/dock": ADDON_VACUUMS, "sextant/robot/remove": ADDON_VACUUMS,
    "sextant/radar/devices": ADDON_RADAR, "sextant/radar/targets": ADDON_RADAR,
    "sextant/person/wifi/set": ADDON_WIFI, "sextant/wifi/heat": ADDON_WIFI, "sextant/wifi/heat/clear": ADDON_WIFI,
    "sextant/person/trackers/set": ADDON_PEOPLE,
    "sextant/kpi": ADDON_LAB, "sextant/kpi/baselines": ADDON_LAB, "sextant/kpi/baseline/save": ADDON_LAB,
    "sextant/kpi/baseline/delete": ADDON_LAB, "sextant/receiver_report": ADDON_LAB, "sextant/advice": ADDON_LAB,
}
# The fields a "payload" hook may fill, of "positions" (the live push) and "layout" (sextant/layout/get), and what the
# pages get while the add-on gives none.
ADDON_PAYLOAD = {
    ADDON_RADAR: {"positions": {"radar_targets": []}},
    ADDON_WIFI: {"positions": {"wifi_aps": {}},
                 "layout": {"wifi": {"candidates": {}, "aps": {}, "assigned": {}, "footprints": {}}, "access_points": None}},
}
# What the groups' ticks, pushes and reads are called in a recording of the cycle: an add-on goes on using the names.
GROUP_TAPS = frozenset({
    "robot", "ecovacs", "registry.robot_map", "service.ecovacs.raw_get_positions",
    "service.roborock.get_vacuum_current_position", "entries.roborock", "radar", "registry.radars",
    "registry.device_count", "registry.access_points", "entries.unifi", "registry.wifi", "store.wifi_heat",
    "registry.entities", "registry.phones", "entries.mobile_app", "adverts.worn_now", "adverts.in_use_now",
})
# The sections of the layout an add-on may be shown, never thing_ids (Bermuda's device ids and IRKs), and those it may
# write with what each is. A floor's radars and access points are saved with the floor, by the panel.
SHARED_SECTIONS = ("floor", "robots", "thing_classes", "thing_owners", "person_wifi", "wifi_ignored", "person_trackers")
ADDON_SECTIONS = {ADDON_VACUUMS: {"robots": dict, "thing_classes": dict}, ADDON_WIFI: {"person_wifi": dict, "wifi_ignored": list},
                  ADDON_PEOPLE: {"person_trackers": dict}}
# What an add-on may add to the row and to the location sensor of a thing it places, text or None each: every user sees both.
PLACED_FIELDS = {ADDON_VACUUMS: {"row": ("robot", "robot_state"), "location": ("vacuum_state", "trail_d")}}
# The sextant.* services an add-on may answer (api.py): no others.
ADDON_SERVICES = frozenset({"start_calibration", "cancel_calibration", "apply_corrections", "reset_corrections", "set_auto_calibration"})
# On while a calibration run samples, which the light proxies follow.
CALIBRATING_ENTITY_ID = "binary_sensor.sextant_calibrating"
GLOBAL_ENTITY_IDS = frozenset({ACCURACY_ENTITY_ID, UNTRACKED_ENTITY_ID, PEOPLE_HOME_ENTITY_ID, HOUSEHOLD_FLOOR_ENTITY_ID, HABIT_PAUSES_ENTITY_ID,
                               SHADOW_ANSWERS_ENTITY_ID})
# The iBeacon UUID every calibration probe advertises (README, "make each probe advertise"), lower-case
# hex without dashes. Bermuda names such a beacon <uuid>_<major>_<minor>; it is never a device to track.
PROBE_BEACON_UUID = "fde3b1502f6443baaee9867f75ee4a6f"
# What the fit looked like, published on the location sensors so "outside the
# house" can be told from "by a wall". They move with BLE noise every cycle a
# thing is heard, so they are neither recorded (sensor.py) nor on their own a
# reason to write (update_sextant_sensor_state).
# since / spot_since (epoch, kept over a restart) ride along: the Occupancy popup shows how long it has been there.
# settled_conf is conf lifted by that stay (rooms.settled_conf_of); it creeps up every cycle, so it rides here too.
FIT_ATTRIBUTES = ("outside_m", "outside_raw_m", "rms_m", "conf", "n_prox", "nearest_m", "since", "spot_since", "settled_conf")

# No RSSI model reads a thing this close: under it a range is a sentinel (an Android proxy's
# 127 = "no RSSI" relayed as +127 dBm is ~1e-6 m), not a measurement. A raw-input cutoff.
INVALID_RANGE_M = 0.05

# Two rooms on one floor are neighbours when their outlines come within this many metres: touching rooms, and rooms
# either side of a hallway or a doorway strip too narrow to register as a room of its own. A move between rooms that are
# further apart than that, on the same floor, is a "far move". Walked, it takes long enough that the thing should have
# been seen somewhere between; one that was not is a position that jumped. Sextant: Lab counts them by the same reach.
NEIGHBOUR_REACH_M = 2.5

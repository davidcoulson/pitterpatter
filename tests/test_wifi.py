"""Wi-Fi's word on a person beside BLE's and GPS's (persons.py)."""
import pitterpatter  # noqa: F401
from pitterpatter import persons


def test_wifi_keeps_a_person_home_between_ble_and_gps():
    gps_away = {"entity": "device_tracker.t", "zone": "Hill College Dorm", "latitude": 51.6, "longitude": 0.0}
    w = {"entity": "device_tracker.iphone", "home": True, "ap": "aa:bb:cc:00:01:01", "ap_name": "Kitchen E7", "floor": "Ground Floor", "room": "Kitchen", "area_id": "kitchen", "floor_id": "ground"}
    assert persons.home_via("away", gps_away, w) == "wifi"
    assert persons.home_via("away", gps_away, {**w, "home": False}) is None
    assert persons.home_via("quiet", None, w) == "ble"                    # BLE first
    fix = persons.tracker_fix("away", gps_away, None, w)
    assert fix["location_name"] == "home" and fix["source_type"] == "router" and fix["source"] == "wifi" and fix["tracker"] == "device_tracker.iphone"
    out = persons.fuse(None, [], "away", None, gps_away, [], None, w)
    state, attrs = out["pitterpatter_person_location"]
    assert state == "home" and attrs["source"] == "wifi" and attrs["kind"] == "room" and attrs["access_point"] == "Kitchen E7"
    assert attrs["zone"] == "Hill College Dorm"                              # the GPS side still rides along
    assert out["pitterpatter_person_room"][0] == "unknown" and out["pitterpatter_person_floor"][0] == "Ground Floor"
    # Not home on Wi-Fi: GPS as before.
    assert persons.fuse(None, [], "away", None, gps_away, [], None, {**w, "home": False})["pitterpatter_person_location"][0] == "Hill College Dorm"

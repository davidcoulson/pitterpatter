"""The repair for a low battery: tags and collars, not what is charged every day."""
import time
import types

import pitterpatter
from conftest import make_hass

KEY = ("pitterpatter", "low_battery_primrose")
OWN = "sensor.primrose_pitterpatter_battery"


def _setup(**states):
    hass = make_hass()
    held = {k.replace("__", "."): types.SimpleNamespace(state=v) for k, v in states.items()}
    hass.states = types.SimpleNamespace(get=held.get)
    pitterpatter._last_seen.clear()
    pitterpatter._last_seen["primrose"] = {"updated": time.time()}
    return hass, held


def _level(held, value, sensor=OWN):
    held[sensor] = types.SimpleNamespace(state=value)


def test_raised_at_20_kept_to_25_and_cleared_above():
    hass, held = _setup()
    for value, raised in (("21", False), ("20", True), ("24", True), ("unavailable", True), ("26", False), ("24", False)):
        _level(held, value)
        pitterpatter._update_battery_issues(hass, {"thing_names": {"primrose": "Primrose"}})
        assert (KEY in hass.data.get("issues", {})) is raised, value
    _level(held, "18.4")
    pitterpatter._update_battery_issues(hass, {"thing_names": {"primrose": "Primrose"}})
    assert hass.data["issues"][KEY]["translation_placeholders"] == {"name": "Primrose", "level": "18"}
    pitterpatter._last_seen.clear()   # forgotten
    pitterpatter._update_battery_issues(hass, {})
    assert not hass.data["issues"]


def test_not_for_a_phones_own_sensor_nor_on_a_charger_nor_beside_the_dead_repair():
    for layout, raised in (({"thing_classes": {"primrose": "phone"}, "thing_battery_entity": {"primrose": "sensor.phone"}}, False),
                           ({"thing_classes": {"primrose": "cat"}, "thing_battery_entity": {"primrose": "sensor.phone"}}, True),
                           ({"thing_battery_entity": {"primrose": "sensor.phone"}, "thing_charging_entity": {"primrose": "sensor.charger"}}, False)):
        hass, _held = _setup(sensor__phone="5", sensor__charger="Charging")
        pitterpatter._update_battery_issues(hass, layout)
        assert (KEY in hass.data.get("issues", {})) is raised, layout
    hass, held = _setup()
    _level(held, "5")
    hass.data["issues"] = {("pitterpatter", "dead_thing_primrose"): {}, KEY: {}}
    pitterpatter._update_battery_issues(hass, {})
    assert KEY not in hass.data["issues"], "the dead-thing repair says it already"


def test_charging_clears_it_with_no_reading_and_nan_is_no_reading():
    layout = {"thing_charging_entity": {"primrose": "sensor.charger"}}
    hass, _held = _setup(sensor__charger="Charging")
    hass.data["issues"] = {KEY: {}}
    pitterpatter._update_battery_issues(hass, layout)
    assert KEY not in hass.data["issues"]
    hass, held = _setup()
    _level(held, "nan")
    pitterpatter._update_battery_issues(hass, {})
    assert not hass.data.get("issues")
    held["sensor.tag"] = types.SimpleNamespace(state="nan")
    _level(held, "50")
    assert pitterpatter._battery_of(hass, "primrose", "sensor.tag") == (50.0, OWN)


def test_not_for_an_ignored_warning():
    hass, held = _setup()
    _level(held, "5")
    pitterpatter._update_battery_issues(hass, {})
    assert KEY in hass.data["issues"]
    pitterpatter._update_battery_issues(hass, {"ignored_warnings": ["battery:primrose"]})
    assert not hass.data["issues"]

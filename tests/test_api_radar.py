"""What api.py has for Sextant: Radar alone: the last cycle's fixes, its say on the rooms, and an automatic pin."""
import time
import types

import pytest

import sextant
from sextant import api, sensor, storage, truth
from sextant.const import ADDON_RADAR, UNTRACKED_ENTITY_ID
from test_core_drops_calibration import _hass as _house
from test_radars import _hass, _thing, run


def _api(tmp_path):
    hass, _ = _hass(tmp_path)
    return hass, api.SextantApi(hass)


def test_fixes_are_the_last_cycle_s_rows_in_the_floor_s_frame(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    now = time.time()
    moved = _thing("watch", (100, 100), at=now - 30)
    sextant.apitricords = [_thing("phone", (560, 830), speed=0.1, at=now), _thing("robo", (1, 2), robot=True, at=now),
                           {**moved, "floor": "Moved"}, "junk"]
    monkeypatch.setitem(sextant._frame_moved_at, "Moved", now - 10)
    rows = core.fixes()
    assert rows == [
        {"ent": "phone", "floor": "Office Floor", "raw": [560, 830], "cords": [560, 830], "updated": now, "speed": 0.1,
         "robot": False, "class": sextant.thing_class(storage.get_layout(hass), "phone")},
        {"ent": "robo", "floor": "Office Floor", "raw": [1, 2], "cords": [1, 2], "updated": now, "speed": 0.0,
         "robot": True, "class": sextant.thing_class(storage.get_layout(hass), "robo")}]
    rows[0]["raw"][0] = 0
    assert sextant.apitricords[0]["raw"][0] == 560, "copies"


def _hand_over(monkeypatch, owned=True):
    monkeypatch.setattr(api, "addon_owns", lambda _hass, domain: owned and domain == ADDON_RADAR)


@pytest.mark.parametrize("addon, owned", [(ADDON_RADAR, False), ("sextant_vacuums", True)])
def test_only_the_radar_add_on_that_has_the_group_says_the_rooms_and_pins(pinnable, monkeypatch, addon, owned):
    hass, core, now = pinnable
    _hand_over(monkeypatch, owned)
    published = []
    monkeypatch.setattr(sextant, "_publish_rooms", published.append)
    with pytest.raises(ValueError, match="radar"):
        core.room_presence(addon, {("Office Floor", "Office"): {"count": 1, "held": 0}})
    with pytest.raises(ValueError, match="radar"):
        run(core.add_pin(addon, "phone", "Office Floor", 500.0, 500.0, source="mmwave:a", since=now - 90, frame=0))
    assert not published and not run(storage.load_truth(hass))["marks"]


def test_no_rooms_is_taken_from_the_radar_add_on_whose_entry_has_gone(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch, owned=False)
    published = []
    monkeypatch.setattr(sextant, "_publish_rooms", lambda h: published.append(dict(h.data["sextant_radar_rooms"])))
    core.room_presence(ADDON_RADAR, {})
    assert published == [{}]
    with pytest.raises(ValueError, match="radar"):
        core.room_presence("sextant_vacuums", {})


@pytest.mark.parametrize("frame", [None, "0", 0.0, True])
def test_a_pin_needs_the_floor_frame_it_was_read_in(pinnable, frame):
    hass, core, now = pinnable
    with pytest.raises(ValueError, match="frame"):
        _pin(core, now, frame=frame)
    assert run(storage.load_truth(hass))["marks"] == []


@pytest.mark.parametrize("seen", [{"held": 0}, {"count": "1", "held": 0}, {"count": 1}, {"count": 1, "held": None},
                                  {"count": float("nan"), "held": 0}, {"count": 1, "held": 0, "pets": "x"},
                                  {"count": 1, "held": 0, "unknown": []}, {"count": 0, "held": 0, "pets": -1}])
def test_a_room_without_numbers_is_refused_whole(tmp_path, monkeypatch, seen):
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch)
    published = []
    monkeypatch.setattr(sextant, "_publish_rooms", published.append)
    good = {"count": 1, "held": 0}
    with pytest.raises(ValueError):
        core.room_presence(ADDON_RADAR, {("Office Floor", "Hall"): good, ("Office Floor", "Office"): seen})
    assert not published and "sextant_radar_rooms" not in hass.data


def test_a_pin_s_source_has_a_length_limit(pinnable):
    hass, core, now = pinnable
    with pytest.raises(ValueError, match="source"):
        _pin(core, now, source="mmwave:" + "a" * api.SOURCE_MAX)
    assert _pin(core, now, source=("mmwave:" + "a" * api.SOURCE_MAX)[:api.SOURCE_MAX])


def test_an_add_on_s_say_on_the_rooms_is_published(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch)
    published = []
    monkeypatch.setattr(sextant, "_publish_rooms", lambda h: published.append(dict(h.data["sextant_radar_rooms"])))
    seen = {("Office Floor", "Office"): {"count": 1, "held": 0, "unknown": 1, "pets": 0}}
    core.room_presence(ADDON_RADAR, seen)
    core.room_presence(ADDON_RADAR, {})
    assert published == [seen, {}]


@pytest.fixture
def pinnable(tmp_path, monkeypatch):
    """A thing with five recorded cycles at (500, 500), after twelve elsewhere."""
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch)
    now = time.time()
    buf = truth.Buffer()
    jobs = [{"floor": "Office Floor", "weighted": ((0.0, 0.0, 5.0, 1.0, 5.0),), "bounds": None, "min_wr": 50.0, "scale": 100.0}]
    for i in range(12):
        buf.remember("phone", jobs, {"a": 2.0}, 1.0, "fused", now=now - 150 + i * 5)
    for i in range(5):
        buf.remember("phone", jobs, {"a": 4.0}, 1.0, "fused", now=now - 80 + i * 15)
    monkeypatch.setattr(sextant, "_truth_buffer", buf)
    return hass, core, now


def _pin(core, now, **change):
    args = {"source": "mmwave:Office Presence", "since": now - 90, "frame": 0, **change}
    floor, x, y = args.pop("floor", "Office Floor"), args.pop("x", 500.0), args.pop("y", 500.0)
    return run(core.add_pin(ADDON_RADAR, "phone", floor, x, y, **args))


def test_an_add_on_s_pin_takes_the_cycles_since_it_saw_the_thing_settle(pinnable):
    hass, core, now = pinnable
    assert _pin(core, now)
    [mark] = run(storage.load_truth(hass))["marks"]
    assert mark["source"] == "mmwave:Office Presence" and (mark["x"], mark["y"]) == (500.0, 500.0)
    assert len(mark["samples"]) == 5 and all(s["thing_vec"]["a"] == 4.0 for s in mark["samples"])
    assert not _pin(core, now), "a pin this close is there already"


def test_no_pin_over_a_floor_that_moved_since(pinnable, monkeypatch):
    hass, core, now = pinnable
    monkeypatch.setitem(sextant._frame_epoch, "Office Floor", 1)
    assert not _pin(core, now)
    assert run(storage.load_truth(hass)).get("marks", []) == []


@pytest.mark.parametrize("change", [{"source": "manual"}, {"source": "mmwave"}, {"floor": "Attic"},
                                    {"x": float("nan")}, {"since": float("inf")}])
def test_a_pin_the_core_cannot_trust_is_refused(pinnable, change):
    hass, core, now = pinnable
    with pytest.raises(ValueError):
        _pin(core, now, **change)
    assert run(storage.load_truth(hass)).get("marks", []) == []


@pytest.mark.parametrize("owned", [False, True])
def test_the_untracked_sensor_is_not_made_while_sextant_radar_has_an_entry(tmp_path, monkeypatch, owned):
    hass = _house(tmp_path)[0]
    monkeypatch.setattr(api, "addon_owns", lambda _hass, domain: owned and domain == ADDON_RADAR)
    monkeypatch.setattr(sensor, "get_filtered_entities", lambda _hass: [])
    hass.bus.async_listen = lambda *_a: lambda: None
    added = []
    entry = types.SimpleNamespace(entry_id="core", options={}, async_on_unload=lambda f: None)
    run(sensor.async_setup_entry(hass, entry, lambda new, *_a, **_k: added.extend(new)))
    assert (UNTRACKED_ENTITY_ID in hass.data["sextant_sensors"]) is not owned
    assert any(e.entity_id == UNTRACKED_ENTITY_ID for e in added) is not owned

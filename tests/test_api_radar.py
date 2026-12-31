"""What api.py has for PitterPatter: Radar alone: the last cycle's fixes, its say on the rooms, and an automatic pin."""
import asyncio
import time
import types

import pytest

import pitterpatter
from pitterpatter import api, hooks, rooms, storage, truth, ws
from pitterpatter.const import ADDON_RADAR
from conftest import make_hass


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _hass(tmp_path):
    hass = make_hass(tmp_path)
    run(storage.save_layout(hass, {"floor": [{
        "name": "Office Floor", "scale": 100.0, "receivers": [], "subzones": [],
        "zones": [{"entity_id": "Office", "poly": True, "cords": [{"x": 0, "y": 0}, {"x": 1000, "y": 0}, {"x": 1000, "y": 1000}, {"x": 0, "y": 1000}]}]}]}))
    pitterpatter._set_truth_marks([])   # as at a start with no pins
    pitterpatter.apitricords = []
    return hass


def _thing(ent, raw, speed=0.0, robot=None, at=None):
    row = {"ent": ent, "floor": "Office Floor", "raw": list(raw), "cords": list(raw), "updated": at or time.time(), "speed": speed}
    if robot:
        row["robot"] = robot
    return row


def _api(tmp_path):
    hass = _hass(tmp_path)
    return hass, api.PitterPatterApi(hass)


def test_fixes_are_the_last_cycle_s_rows_in_the_floor_s_frame(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    now = time.time()
    moved = _thing("watch", (100, 100), at=now - 30)
    pitterpatter.apitricords = [_thing("phone", (560, 830), speed=0.1, at=now), _thing("robo", (1, 2), robot=True, at=now),
                           {**moved, "floor": "Moved"}, "junk"]
    monkeypatch.setitem(pitterpatter._frame_moved_at, "Moved", now - 10)
    rows = core.fixes()
    assert rows == [
        {"ent": "phone", "floor": "Office Floor", "raw": [560, 830], "cords": [560, 830], "updated": now, "speed": 0.1,
         "robot": False, "class": pitterpatter.thing_class(storage.get_layout(hass), "phone")},
        {"ent": "robo", "floor": "Office Floor", "raw": [1, 2], "cords": [1, 2], "updated": now, "speed": 0.0,
         "robot": True, "class": pitterpatter.thing_class(storage.get_layout(hass), "robo")}]
    rows[0]["raw"][0] = 0
    assert pitterpatter.apitricords[0]["raw"][0] == 560, "copies"


def _hand_over(monkeypatch, owned=True):
    monkeypatch.setattr(api, "addon_owns", lambda _hass, domain: owned and domain == ADDON_RADAR)


@pytest.mark.parametrize("addon, owned", [(ADDON_RADAR, False), ("pitterpatter_vacuums", True)])
def test_only_the_radar_add_on_that_has_the_group_says_the_rooms_and_pins(pinnable, monkeypatch, addon, owned):
    hass, core, now = pinnable
    _hand_over(monkeypatch, owned)
    published = []
    monkeypatch.setattr(pitterpatter, "_publish_rooms", published.append)
    with pytest.raises(ValueError, match="radar"):
        core.room_presence(addon, {("Office Floor", "Office"): {"count": 1, "held": 0}})
    with pytest.raises(ValueError, match="radar"):
        run(core.add_pin(addon, "phone", "Office Floor", 500.0, 500.0, source="mmwave:a", since=now - 90, frame=0))
    assert not published and not run(storage.load_truth(hass))["marks"]


def test_no_rooms_is_taken_from_the_radar_add_on_whose_entry_has_gone(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch, owned=False)
    published = []
    monkeypatch.setattr(pitterpatter, "_publish_rooms", lambda h: published.append(dict(h.data["pitterpatter_radar_rooms"])))
    core.room_presence(ADDON_RADAR, {})
    assert published == [{}]
    with pytest.raises(ValueError, match="radar"):
        core.room_presence("pitterpatter_vacuums", {})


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
    monkeypatch.setattr(pitterpatter, "_publish_rooms", published.append)
    good = {"count": 1, "held": 0}
    with pytest.raises(ValueError):
        core.room_presence(ADDON_RADAR, {("Office Floor", "Hall"): good, ("Office Floor", "Office"): seen})
    assert not published and "pitterpatter_radar_rooms" not in hass.data


def test_a_pin_s_source_has_a_length_limit(pinnable):
    hass, core, now = pinnable
    with pytest.raises(ValueError, match="source"):
        _pin(core, now, source="mmwave:" + "a" * api.SOURCE_MAX)
    assert _pin(core, now, source=("mmwave:" + "a" * api.SOURCE_MAX)[:api.SOURCE_MAX])


def test_an_add_on_s_say_on_the_rooms_is_published(tmp_path, monkeypatch):
    hass, core = _api(tmp_path)
    _hand_over(monkeypatch)
    published = []
    monkeypatch.setattr(pitterpatter, "_publish_rooms", lambda h: published.append(dict(h.data["pitterpatter_radar_rooms"])))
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
    monkeypatch.setattr(pitterpatter, "_truth_buffer", buf)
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
    monkeypatch.setitem(pitterpatter._frame_epoch, "Office Floor", 1)
    assert not _pin(core, now)
    assert run(storage.load_truth(hass)).get("marks", []) == []


@pytest.mark.parametrize("change", [{"source": "manual"}, {"source": "mmwave"}, {"floor": "Attic"},
                                    {"x": float("nan")}, {"since": float("inf")}])
def test_a_pin_the_core_cannot_trust_is_refused(pinnable, change):
    hass, core, now = pinnable
    with pytest.raises(ValueError):
        _pin(core, now, **change)
    assert run(storage.load_truth(hass)).get("marks", []) == []


_CONN = types.SimpleNamespace(send_result=lambda *args: None, send_error=lambda *args: None)


def _delete(hass, mark):   # in the Tune page
    return ws.ws_truth_delete(hass, _CONN, {"id": 1, "type": "pitterpatter/truth/delete", "mark_id": mark["id"]})


@pytest.mark.parametrize("in_memory", [True, False], ids=["pins in memory", "memory out of step with the file"])
def test_a_declined_auto_pin_does_not_load_the_pin_store_on_every_radar_tick(pinnable, monkeypatch, in_memory):
    hass, core, now = pinnable
    assert _pin(core, now)
    loads = []

    async def load(hass, strict=False):
        loads.append(1)
        return await storage.load_truth(hass, strict)

    monkeypatch.setattr(pitterpatter, "load_truth", load)
    if not in_memory:
        pitterpatter._truth_marks.clear()   # as after a start that could not read the file
    assert not any(_pin(core, now) for _ in range(20)), "within a metre of the last one"
    assert len(loads) == (0 if in_memory else 1), "memory decides it; where it cannot, the file does, once"
    assert len(run(storage.load_truth(hass))["marks"]) == 1


@pytest.mark.parametrize("in_memory", [True, False], ids=["pins in memory", "memory out of step with the file"])
def test_a_declined_auto_pin_is_taken_once_the_pins_or_the_spot_allow_it(pinnable, in_memory):
    hass, core, now = pinnable
    assert _pin(core, now)
    if not in_memory:
        pitterpatter._truth_marks.clear()
    assert not _pin(core, now)
    [old] = run(storage.load_truth(hass))["marks"]
    run(_delete(hass, old))
    assert _pin(core, now)
    [new] = run(storage.load_truth(hass))["marks"]
    assert new["id"] != old["id"], "no pin within a metre any more"
    if not in_memory:
        pitterpatter._truth_marks.clear()
    assert not _pin(core, now) and _pin(core, now, y=700.0), "two metres from it"
    assert len(run(storage.load_truth(hass))["marks"]) == 2


def test_a_pin_deleted_while_another_arrives_does_not_cost_that_one(pinnable, monkeypatch):
    """The Tune page holds the lock while it saves: the add-on's pin waits for it, and is weighed against the pins left."""
    hass, core, now = pinnable
    assert _pin(core, now)
    [old] = run(storage.load_truth(hass))["marks"]

    async def scenario():
        lock, saving, go_on = asyncio.Lock(), asyncio.Event(), asyncio.Event()   # of this loop
        for module in (pitterpatter, storage, ws):
            monkeypatch.setattr(module, "TRUTH_LOCK", lock)

        async def slow(hass, data):
            saving.set()
            await go_on.wait()
            await storage.save_truth(hass, data)

        monkeypatch.setattr(ws, "save_truth", slow)
        delete = asyncio.create_task(_delete(hass, old))
        await saving.wait()
        pin = asyncio.create_task(core.add_pin(ADDON_RADAR, "phone", "Office Floor", 500.0, 500.0, source="mmwave:a", since=now - 90, frame=0))
        for _ in range(5):
            await asyncio.sleep(0)
        go_on.set()
        await asyncio.gather(delete, pin)

    run(scenario())
    [new] = run(storage.load_truth(hass))["marks"]
    assert new["id"] != old["id"]


def _solved(monkeypatch, claimed, conf=0.5, fix=True):
    """One positioning cycle of a phone between four proxies, its solve this sure (without a fix: no usable one), and claimed a target or not:
    (its row or None, what the election log was given, what the hook was asked)."""
    hass = make_hass()
    corners = ((0, 0), (600, 0), (0, 800), (600, 800))
    data = {"floor": [{"name": "F", "scale": 100.0, "zones": [], "subzones": [], "receivers": [
        {"entity_id": f"r{i}", "distance": 5.0, "cords": {"x": x, "y": y, "r": 500.0}} for i, (x, y) in enumerate(corners)]}],
        "tuning": {"election_log_hours": 1.0}}
    logged, solve = [], pitterpatter._solve_floor_jobs
    monkeypatch.setattr(pitterpatter.election_log, "get", lambda hass: types.SimpleNamespace(add=lambda row, stamp: logged.append(row)))
    monkeypatch.setattr(pitterpatter, "_solve_floor_jobs", lambda jobs: [
        (out[0] if fix else (float("nan"), float("nan")), conf, *out[2:]) for out in solve(jobs)])
    monkeypatch.setattr(pitterpatter, "apitricords", [])
    claim = {"cords": [100.0, 200.0], "conf": pitterpatter.ANCHOR_CONF, "by": "Hall radar"} if claimed else None
    monkeypatch.setattr(pitterpatter, "_engine", pitterpatter.EngineState())
    asked = []
    hooks.add(pitterpatter._engine.hooks, "adjust_fix", ADDON_RADAR, lambda entity, floor, _layout: asked.append((entity, floor)) or claim)
    run(pitterpatter.update_trilateration_and_zone(pitterpatter._engine, hass, [{"entity": "phone", "data": data}], "phone"))
    return next(iter(pitterpatter.apitricords), None), logged, asked


def test_a_claimed_thing_is_placed_on_its_track(monkeypatch):
    own, _logged, _asked = _solved(monkeypatch, False)
    assert own["radar"] is None and own["conf"] == 0.5 and own["cords"] == pytest.approx([300.0, 400.0], abs=5.0)
    row, [line], _asked = _solved(monkeypatch, True)
    assert row["cords"] == [100.0, 200.0] and row["raw"] == own["raw"], "the Bluetooth fix stays as raw"
    assert row["conf"] == pitterpatter.ANCHOR_CONF and line["conf"] == pitterpatter.ANCHOR_CONF
    assert row["radar"] == line["radar"] == "Hall radar"
    assert _solved(monkeypatch, True, conf=0.97)[0]["conf"] == 0.97, "never lowered"


def test_the_claim_is_asked_for_on_a_cycle_without_a_fix(monkeypatch):
    assert _solved(monkeypatch, True, fix=False) == (None, [], [("phone", "F")])


def test_the_things_answer_and_the_radars_combine(tmp_path):
    hass = _hass(tmp_path)
    hass.data["pitterpatter_room_keys"] = rooms.room_keys(storage.get_layout(hass))
    calls = []
    hass.data["pitterpatter_room_sensors"] = {("Office Floor", "Office"): types.SimpleNamespace(set_occupancy=lambda *call: calls.append(call))}
    by_things = {"room": "Office", "floor": "Office Floor", "area_id": None, "floor_id": None, "count": 1,
                 "people": ["Ada"], "pets": [], "things": ["Ada's phone"], "spots": [], "presence": "here"}
    hass.data["pitterpatter_room_answers"] = {("Office Floor", "Office"): (True, by_things)}
    pitterpatter._publish_rooms(hass)
    assert calls[-1][0] is True and {k: v for k, v in calls[-1][1].items() if k in {**by_things, "radar": 0, "held": False}} == {**by_things, "radar": 0, "held": False}
    hass.data["pitterpatter_radar_rooms"] = {("Office Floor", "Office"): {"count": 1, "held": 1}}
    pitterpatter._publish_rooms(hass)
    assert calls[-1][0] is True and calls[-1][1]["held"] is False, "on by the things: the hold is beside the point"
    hass.data["pitterpatter_room_answers"] = {}
    pitterpatter._publish_rooms(hass)
    is_on, attrs = calls[-1]
    assert is_on is True and attrs["held"] is True and attrs["count"] == 0 and attrs["people"] == []


def test_the_push_names_the_layout_version_so_a_card_can_reload(tmp_path):
    hass = _hass(tmp_path)
    assert pitterpatter._slim_payload(pitterpatter._push_payload(hass))["layout_version"] == storage.get_layout_version(hass)

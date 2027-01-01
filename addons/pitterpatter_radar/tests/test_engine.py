"""What the radars do, through the core's interface only (moved from tests/test_radars.py)."""
import asyncio
import time
import types

import pytest

from house import fix, house, office, run, state
from pitterpatter import hooks
from pitterpatter.const import ADDON_RADAR
from pitterpatter_radar import commands, engine, radars


def _cycle(hass, at=None):
    return run(engine._radar_cycle(hass, at))


def test_a_thing_near_a_target_claims_it_and_is_placed_on_it(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("phone", (560, 830)), fix("watch", (900, 200))]
    assert _cycle(hass) is True
    assert engine._radar_frame["targets"][0]["thing"] == "phone"
    assert engine.adjust_fix(hass, "phone", "Office Floor") == {"cords": [500.0, 800.0], "conf": 0.9, "by": "Office Presence"}
    assert engine.adjust_fix(hass, "watch", "Office Floor") is None
    core.tuned["mmwave_fusion"] = False
    assert engine.adjust_fix(hass, "phone", "Office Floor") is None


def test_a_newcomer_nearer_the_target_does_not_take_it_from_the_thing_that_has_it(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("watch", (560, 830), cls="watch")]
    _cycle(hass)
    assert engine._radar_frame["targets"][0]["thing"] == "watch"
    core.rows = [fix("watch", (560, 830), cls="watch"), fix("phone", (510, 805))]
    _cycle(hass)
    assert engine._radar_frame["targets"][0]["thing"] == "watch"
    engine.reset()
    assert engine._radar_held == {}, "nothing is kept over a new setup"


def test_someone_lost_and_seen_again_a_step_away_takes_their_phone_along(tmp_path):
    hass, core, states = house(tmp_path)
    core.tuned["mmwave_pair_m"] = 3.0
    t0 = 1_800_000_000.0
    core.rows = [fix("phone", (520, 815), at=t0)]
    _cycle(hass, t0)
    states["sensor.t1y"] = state(39.37 * 3, "in")   # two metres on: past the tracker's reach, so a new track
    core.rows = [fix("phone", (520, 610), at=t0 + 2)]
    _cycle(hass, t0 + 2)
    assert {t["state"]: t["thing"] for t in engine._radar_frame["targets"]} == {"held": None, "live": "phone"}


def test_someone_walking_in_keeps_their_phone_while_the_radar_verifies_them(tmp_path):
    hass, core, states = house(tmp_path)
    core.tuned.update(mmwave_pair_m=3.0, mmwave_verify_s=2.0)
    t0 = 1_800_000_000.0
    for dt in (0, 3):                 # someone with no device, sitting: verified
        _cycle(hass, t0 + dt)
    states.update({"sensor.t2x": state(0, "in"), "sensor.t2y": state(118.1, "in")})   # the newcomer, two metres on
    for dt in (4, 7):                 # not verified yet, then verified
        core.rows = [fix("phone", (500, 600), at=t0 + dt)]
        _cycle(hass, t0 + dt)
        assert {t["thing"]: t["cords"] for t in engine._radar_frame["targets"]} == {None: [500.0, 800.0], "phone": [500.0, 600.0]}, dt


def test_one_person_s_phone_and_watch_take_one_target_between_them(tmp_path):
    hass, core, states = house(tmp_path)
    core.layout["thing_owners"] = {"watch": "unknown", "phone": "unknown"}   # no person: each for itself
    states.update({"sensor.t2x": state(0, "in"), "sensor.t2y": state(118.1, "in")})   # someone else, two metres on
    core.rows = [fix("watch", (510, 805), cls="watch"), fix("phone", (510, 610)), fix("guest", (560, 640))]
    _cycle(hass)
    assert {t["thing"]: t["cords"] for t in engine._radar_frame["targets"]} == {"watch": [500.0, 800.0], "phone": [500.0, 600.0]}
    hass, core, states = house(tmp_path)
    states.update({"sensor.t2x": state(0, "in"), "sensor.t2y": state(118.1, "in")})
    core.rows = [fix("watch", (510, 805), cls="watch"), fix("phone", (510, 610)), fix("guest", (560, 640))]
    core.layout["thing_owners"] = {"watch": "person.sam", "phone": "person.sam", "tile": None}
    _cycle(hass)
    assert {t["thing"]: t["cords"] for t in engine._radar_frame["targets"]} == {"watch": [500.0, 800.0], "guest": [500.0, 600.0]}


def test_only_what_goes_with_a_body_claims_and_a_robot_never_takes_the_fix(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("tile", (500, 800), cls="tag")]
    _cycle(hass)
    assert engine._radar_frame["claims"] == {}
    core.rows = [fix("robo", (500, 800), robot=True, cls="vacuum")]
    _cycle(hass)
    assert engine._radar_frame["targets"][0]["thing"] == "robo" and engine._radar_frame["claims"] == {}


def test_a_target_nobody_claims_is_untracked_and_its_room_occupied(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("watch", (900, 200))]
    _cycle(hass)
    count, attrs = engine.untracked
    assert count == 1 and attrs["rooms"] == ["Office"] and attrs["targets"][0]["radar"] == "Office Presence"
    assert core.rooms[-1] == {("Office Floor", "Office"): {"count": 1, "held": 0, "unknown": 1, "pets": 0}}
    [push] = core.pushed
    assert push[0]["cords"] == [500.0, 800.0]
    _cycle(hass)
    assert len(core.pushed) == 1, "only changes are pushed"


def test_a_pet_s_track_is_not_a_person(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("cat", (500, 810), cls="cat")]
    _cycle(hass)
    assert engine.untracked[0] == 0 and core.rooms[-1][("Office Floor", "Office")]["pets"] == 1


def test_a_target_in_a_no_go_area_or_through_the_wall_is_nobody(tmp_path):
    stairs = {"entity_id": "Stairs", "poly": True, "no_go": True,
              "cords": [{"x": 400, "y": 700}, {"x": 600, "y": 700}, {"x": 600, "y": 850}, {"x": 400, "y": 850}]}
    layout = office()
    layout["floor"][0]["zones"].append(stairs)
    hass, core, _ = house(tmp_path, layout)
    _cycle(hass)
    assert engine._radar_frame["targets"] == []


def test_a_room_s_presence_sensor_counts_with_no_radar_placed(tmp_path):
    layout = office(radars=[])
    layout["floor"][0]["zones"][0]["presence_entity"] = "binary_sensor.p"
    hass, core, states = house(tmp_path, layout)
    states["binary_sensor.p"] = state("on")
    assert _cycle(hass) is True
    assert core.rooms[-1][("Office Floor", "Office")]["count"] == 1
    core.layout = office(radars=[])
    assert _cycle(hass) is False and core.rooms[-1] == {}


def test_no_layout_is_nothing_to_do(tmp_path):
    hass, core, _ = house(tmp_path)
    core.layout = None
    assert _cycle(hass) is False and core.rooms == []


def test_a_still_target_and_a_still_thing_make_one_pin(tmp_path):
    hass, core, _ = house(tmp_path)
    core.frames["Office Floor"] = 3
    t0 = time.time()
    for dt in (0, 61, 62):
        core.rows = [fix("phone", (520, 815), at=t0 + dt)]
        _cycle(hass, t0 + dt)
    [pin] = core.pins
    assert pin == {"entity": "phone", "floor": "Office Floor", "x": 500.0, "y": 800.0, "source": "mmwave:Office Presence",
                   "since": t0, "frame": 3}


def test_a_declined_pin_is_asked_for_again_and_somewhere_else_after_a_minute_there(tmp_path):
    hass, core, states = house(tmp_path)
    asked = []

    async def declines(_addon, _entity, _floor, x, y, *, since, **_more):
        asked.append((x, y, since - t0))
        return False

    core.add_pin = declines
    t0 = 1_800_000_000.0
    for dt in (0, 61, 62):
        core.rows = [fix("phone", (520, 815), at=t0 + dt)]
        _cycle(hass, t0 + dt)
    assert asked == [(500.0, 800.0, 0.0)] * 2, "a pin PitterPatter did not take is no pin of the last half hour"
    states["sensor.t1y"] = state(39.37 * 3, "in")   # two metres on
    for dt in (70, 129, 131):
        core.rows = [fix("phone", (520, 610), at=t0 + dt)]
        _cycle(hass, t0 + dt)
    assert asked[2:] == [(500.0, 600.0, 70.0)], "a new minute, from when they sat down there"


def test_a_pin_seen_by_radars_with_long_names_stays_within_the_core_s_limit(tmp_path, monkeypatch):
    hass, core, _ = house(tmp_path)
    monkeypatch.setattr(engine, "_radar_names", lambda _target: ["a" * 255] * 3)
    t0 = time.time()
    for dt in (0, 61, 62):
        core.rows = [fix("phone", (520, 815), at=t0 + dt)]
        _cycle(hass, t0 + dt)
    [pin] = core.pins
    assert len(pin["source"]) == 500 and pin["source"].startswith("mmwave:a")


def test_no_pin_while_it_moves_or_with_pins_off(tmp_path):
    hass, core, _ = house(tmp_path)
    t0 = time.time()
    for dt, speed in ((0, 3.0), (61, 3.0), (122, 3.0)):
        core.rows = [fix("phone", (520, 815), speed=speed, at=t0 + dt)]
        _cycle(hass, t0 + dt)
    core.tuned["mmwave_auto_pins"] = False
    for dt in (200, 261):
        core.rows = [fix("phone", (520, 815), at=t0 + dt)]
        _cycle(hass, t0 + dt)
    assert core.pins == []


def test_a_floor_that_moved_leaves_nothing_in_the_old_frame(tmp_path):
    hass, core, _ = house(tmp_path)
    core.rows = [fix("phone", (520, 815))]
    _cycle(hass)
    engine.floor_moved("Office Floor")
    assert engine.fresh_targets(time.time()) == [] and engine.adjust_fix(hass, "phone", "Office Floor") is None
    engine.forget("phone")


def test_the_edit_page_s_two_commands(tmp_path):
    hass, core, _ = house(tmp_path)
    engine._radar_specs_cache["specs"]["dev1"]["angle_entity"] = None
    (device,) = run(commands.devices(hass, {}))["devices"]
    assert (device["device_id"], device["name"], device["fov_deg"]) == ("dev1", "Office Presence", radars.FOV_DEG)
    msg = {"device_id": "dev1", "floor": "Office Floor", "x": 500.0, "y": 900.0, "heading": 0.0, "flip": False}
    shown = run(commands.targets(hass, msg))
    assert shown["room"] == "Office" and [t["cords"] for t in shown["targets"]] == [[500.0, 800.0]]
    assert run(commands.targets(hass, {**msg, "device_id": "other"})) == {"targets": []}


def test_the_radars_are_those_devices_that_report_targets(tmp_path, monkeypatch):
    hass, _core, _ = house(tmp_path)
    entries = [types.SimpleNamespace(device_id="d", disabled_by=None, entity_id=f"sensor.p_target_1_{a}") for a in "xy"]
    device = types.SimpleNamespace(name_by_user=None, name="Presence", model="LD2450", area_id="office",
                                   connections={("mac", "aa:bb"), ("upnp", "no")})
    monkeypatch.setattr(engine.er, "async_get", lambda h: types.SimpleNamespace(entities={e.entity_id: e for e in entries}))
    monkeypatch.setattr(engine.dr, "async_get", lambda h: types.SimpleNamespace(async_get=lambda i: device))
    spec = engine._find_radars(hass)["d"]
    assert (spec["name"], spec["model"], spec["area_id"], spec["macs"]) == ("Presence", "LD2450", "office", ["aa:bb"])


def test_no_pin_from_a_frame_read_before_pitterpatter_was_reloaded(tmp_path):
    """Its frame numbers start again at 0, so an old one cannot be told from a new one."""
    hass, core, _ = house(tmp_path)
    target = {"floor": "Office Floor", "cords": [500.0, 800.0], "radar": "dev1", "radar_name": "Office Presence"}
    assert run(engine._add_auto_pin(hass, "phone", target, object(), 0)) is False and core.pins == []
    assert run(engine._add_auto_pin(hass, "phone", target, core, 0)) is True


def test_what_it_puts_in_the_pages_payload_is_plain_json(tmp_path):
    """The core drops a field that is not the type it shows, or not plain JSON (orjson takes no subclass or shape)."""
    hass, core, _ = house(tmp_path)
    core.rows = [fix("phone", (520, 815))]
    _cycle(hass)
    tracks = engine.fresh_targets(time.time())

    def odd(value):
        if type(value) is dict:
            return [o for k, v in value.items() for o in (odd(k) + odd(v))]
        if type(value) is list:
            return [o for v in value for o in odd(v)]
        return [] if type(value) in (str, int, float, bool, type(None)) else [type(value).__name__]

    assert tracks and tracks[0]["thing"] == "phone" and odd(tracks) == []
    made = hooks.new()
    hooks.add(made, "payload", ADDON_RADAR, lambda _what: {"radar_targets": tracks})
    assert hooks.payload(made, "positions") == {"radar_targets": tracks}


def test_while_pitterpatter_is_away_it_looks_again_at_its_own_tick(tmp_path, monkeypatch):
    """Sleeping the idle time, a reload of PitterPatter left a room off for seconds after it was back."""
    hass, core, _ = house(tmp_path)
    core.tuned["mmwave_tick_s"] = 0.5
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        hass.data["pitterpatter"] = {}
        if len(slept) == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(engine.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        run(engine._radar_loop(hass))
    assert slept == [0.5, 0.5, 0.5]


def _keeping(hass):
    """As after a reload: a kept answer on the rooms, waiting for this one's."""
    hass.data[engine.ROOMS_UNTIL] = types.SimpleNamespace(cancel=lambda: None)


def test_a_kept_answer_waits_for_a_target_that_shows_a_tick_late(tmp_path):
    hass, core, states = house(tmp_path)
    core.tuned["mmwave_verify_s"] = 2.0
    _keeping(hass)
    on = states["binary_sensor.t1a"]
    states["binary_sensor.t1a"] = state("off")
    at = time.time()
    _cycle(hass, at)
    states["binary_sensor.t1a"] = on
    _cycle(hass, at + 1)
    _cycle(hass, at + 2.5)   # the window is over, the target not yet verified
    assert core.rooms == []
    _cycle(hass, at + 3.5)
    assert core.rooms[-1][("Office Floor", "Office")]["count"] == 1


def test_a_kept_answer_is_replaced_when_the_radar_went_during_the_reload(tmp_path):
    hass, core, _ = house(tmp_path, office(radars=[]))
    _keeping(hass)
    _cycle(hass)
    assert core.rooms == [{}]


def test_a_renamed_floor_keeps_what_the_rooms_hold(monkeypatch):
    monkeypatch.setattr(engine, "_room_presence_on", {("Ground", "Den"): 1.0, ("Upstairs", "Den"): 2.0})
    engine.floor_renamed("Ground", "Main")
    assert engine._room_presence_on == {("Upstairs", "Den"): 2.0, ("Main", "Den"): 1.0}

"""model3d: one range model over every proxy of a made-up two-storey house."""
import math

import numpy as np
import pytest
import pitterpatter.model3d as m3

PX = 50.0   # pixels a metre
W, D, UP = 12.0, 8.0, 3.0
PINS = [(0.0, 0.0), (W, 0.0), (0.0, D), (W, D)]
SPOTS = [(2, 2), (6, 2), (10, 2), (2, 6), (6, 6), (10, 6), (4, 4), (8, 4)]


def _room(name, x0, y0, x1, y1, **more):
    return {"entity_id": name, "poly": True, "cords": [{"x": x * PX, "y": y * PX} for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], **more}


def _floor(name, level, rooms, **proxy):
    return {"name": name, "level": level, "elevation": level * UP, "scale": PX, "zones": rooms,
            "pins": [{"name": f"p{i}", "cords": {"x": x * PX, "y": y * PX}} for i, (x, y) in enumerate(PINS)],
            "receivers": [{"entity_id": f"{name}_{i}", "address": f"{name}:{i}".upper(), "height": 1.0,
                           "cords": {"x": x * PX, "y": y * PX}, **proxy} for i, (x, y) in enumerate(SPOTS)]}


def _layout():
    return {"floor": [_floor("down", 0, [_room("Kitchen", 0, 0, 6, D), _room("Hall", 6, 0, W, D)]),
                      _floor("up", 1, [_room("Bedroom", 0, 0, 6, D), _room("Office", 6, 0, W, D)])]}


def _at(floor, x, y, h=1.0, level=0.0, only=None):
    """What every proxy reads (metres) from a thing at a spot: the shipped curve, and the thing's own level."""
    z = UP * (floor == "up") + h
    raw = {}
    for f, up in (("down", 0), ("up", 1)):
        for i, (px, py) in enumerate(SPOTS):
            ln = math.log(max(0.3, math.dist((x, y, z), (px, py, UP * up + 1.0))))
            table = m3.SAME_STOREY if (f == floor) else m3.THROUGH_SLAB
            raw[f"{f}:{i}"] = math.exp(float(np.interp(ln, m3.CURVE_LN_M, table)) + level)
    return raw


def _probes(long=()):
    """Every proxy's beacon as the others hear it; those in `long` read everything twice too far."""
    out = {}
    for f in ("down", "up"):
        for i, (x, y) in enumerate(SPOTS):
            heard = _at(f, x, y)
            del heard[f"{f}:{i}"]
            out[f"{f}:{i}"] = {k: v * (2.0 if k in long else 1.0) for k, v in heard.items()}
    return out


def _best(answer):
    return min(answer, key=lambda f: answer[f][0])


@pytest.mark.parametrize("floor,x,y,room", [("down", 3, 5, "Kitchen"), ("down", 9, 3, "Hall"), ("up", 3, 3, "Bedroom"), ("up", 10, 6, "Office")])
@pytest.mark.parametrize("level", [0.0, 0.4, -0.3])
def test_a_thing_is_put_on_its_floor_in_its_room_whatever_its_signal_level(floor, x, y, room, level):
    model = m3.Model(_layout(), _probes())
    answer = model.solve(_at(floor, x, y, level=level))
    assert set(answer) == {"down", "up"}
    assert _best(answer) == floor
    cost, ax, ay, where = answer[floor]
    assert cost < 0.02 and math.dist((ax, ay), (x, y)) <= 1.0 and where == room


def test_fewer_than_three_readings_say_nothing():
    model = m3.Model(_layout(), {})
    raw = _at("down", 3, 5)
    assert model.solve({k: raw[k] for k in ("down:0", "down:1")}) == {}
    assert model.solve({"down:0": 2.0, "down:1": float("nan"), "down:2": 0, "gone:9": 3.0, "up:1": True}) == {}


def test_what_a_proxy_always_reads_too_far_is_learned_from_the_other_proxies():
    long = {f"down:{i}" for i in (0, 3, 6)}
    raw = {k: v * (2.0 if k in long else 1.0) for k, v in _at("down", 2, 4).items()}
    told, untold = m3.Model(_layout(), _probes(long)).solve(raw), m3.Model(_layout(), {}).solve(raw)
    assert told["down"][0] < untold["down"][0] / 3
    assert _best(told) == "down" and math.dist(told["down"][1:3], (2, 4)) <= 1.0


def test_a_proxy_too_few_probes_hear_changes_nothing():
    few = {"down:0": {"down:1": 3.0}}
    raw = _at("up", 3, 3)
    assert m3.Model(_layout(), few).solve(raw) == m3.Model(_layout(), {}).solve(raw) != {}


def test_a_proxy_that_does_not_vote_counts_as_any_other():
    silent = _layout()
    for r in silent["floor"][0]["receivers"]:
        r["floor_vote"] = False
    raw = _at("down", 3, 5)
    assert m3.Model(silent, {}).solve(raw) == m3.Model(_layout(), {}).solve(raw) != {}


def test_a_near_only_proxy_learns_only_from_beacons_that_near():
    layout, probes = _layout(), _probes({"down:0"})
    layout["floor"][0]["receivers"][0]["near_only_m"] = 5.0
    fewer = {b: {k: v for k, v in heard.items() if k != "down:0" or v < 5.0} for b, heard in probes.items()}
    assert fewer != probes
    raw = _at("down", 3, 5)   # a thing's readings come after the engine has dropped what is too far
    assert m3.Model(layout, probes).solve(raw) == m3.Model(_layout(), fewer).solve(raw) != m3.Model(_layout(), probes).solve(raw)


def test_a_correction_is_applied_and_its_stretch_fades_up_close():
    layout = _layout()
    layout["floor"][0]["receivers"][0]["correction"] = 2.0
    model = m3.Model(layout, {}, fade=(True, 1.0, 2.5))
    assert model.corrected({"down:0": 4.0, "down:1": 4.0})[1].tolist() == [8.0, 4.0]
    assert model.corrected({"down:0": 0.9})[1].tolist() == [0.9]
    assert model.corrected({"down:0": 1.75})[1][0] == pytest.approx(1.75 * 2 ** 0.5)
    assert m3.Model(layout, {}, fade=(False, 1.0, 2.5)).corrected({"down:0": 0.9})[1].tolist() == [1.8]


def test_a_low_thing_is_looked_for_at_its_height():
    model = m3.Model(_layout(), {})
    raw = _at("up", 9, 5, h=0.2)
    assert model.solve(raw, height=0.2)["up"][0] < model.solve(raw, height=1.6)["up"][0]


def test_the_quality_of_a_reading_weighs_it():
    model = m3.Model(_layout(), {})
    raw = {**_at("down", 3, 5), "down:0": 12.0}
    assert model.solve(raw, quality={"down:0": 0.05})["down"][0] < model.solve(raw)["down"][0] / 2


def test_a_floor_out_of_the_frame_or_without_rooms_has_no_answer():
    layout = _layout()
    layout["floor"].append({**_floor("attic", 2, [_room("Loft", 0, 0, 6, D)]), "pins": []})
    layout["floor"].append(_floor("roof", 3, []))
    layout["floor"].append(_floor("yard", 4, [_room("Void", 0, 0, 6, D, no_go=True)]))
    assert set(m3.Model(layout, {}).solve(_at("up", 3, 3))) == {"down", "up"}
    assert m3.Model({"floor": []}, {}).solve(_at("up", 3, 3)) == {}
    assert m3.Model({}, {}).solve({}) == {}


def test_an_old_rectangle_with_crossed_corners_is_a_room():
    layout = _layout()
    zone = layout["floor"][0]["zones"][0]
    zone.pop("poly")
    zone["cords"] = [zone["cords"][i] for i in (0, 1, 3, 2)]
    assert m3.Model(layout, {}).solve(_at("down", 3, 5)) == m3.Model(_layout(), {}).solve(_at("down", 3, 5)) != {}


def test_a_spot_between_rooms_is_in_the_nearest_one():
    layout = _layout()
    layout["floor"][0]["zones"] = [_room("Kitchen", 0, 0, 5.5, D), _room("Hall", 6.2, 0, W, D)]
    rooms = m3.Model(layout, {}).floors[0]
    assert rooms.room(5.7, 4) == "Kitchen" and rooms.room(6.1, 4) == "Hall" and rooms.room(3, 3) == "Kitchen"


def test_a_floor_with_no_room_for_a_spot_is_left_out_and_the_others_answer():
    layout = _layout()
    layout["floor"].append(_floor("Loft", 2, [_room("Nook", 0, 0, 0.1, 0.1)]))
    answer = m3.Model(layout, {}).solve(_at("down", 3, 5))
    assert answer and "Loft" not in answer


def test_a_plan_with_the_wrong_scale_is_refused_not_worked_out():
    layout = _layout()
    layout["floor"][0]["zones"] = [_room("Field", 0, 0, 3000, 3000)]
    with pytest.raises(ValueError, match="scale"):
        m3.Model(layout, {})


def test_a_thing_on_the_floor_itself_is_above_the_slab():
    model = m3.Model(_layout(), {})
    raw = _at("up", 3, 3, h=0.0)
    on, over = (model.solve(raw, height=h)["up"][0] for h in (0.0, 0.001))
    assert on == pytest.approx(over, abs=1e-3)


def test_a_proxy_in_the_slab_has_no_floor_between_it_and_either_storey():
    """A light in the ceiling, drawn at height 0 of the floor above."""
    layout = _layout()
    layout["floor"][1]["receivers"][0]["height"] = 0.0
    model = m3.Model(layout, {})
    lamp = model.index["up:0"]
    for floor in model.floors:
        expected, ln_m, _nearest = model._expect(floor, 1.0)
        assert expected[:, lamp] == pytest.approx(np.interp(ln_m[:, lamp], m3.CURVE_LN_M, m3.SAME_STOREY)), floor.name


def test_a_reading_beyond_all_numbers_is_no_reading():
    layout, raw = _layout(), _at("down", 3, 5)
    key = next(iter(raw))
    for floor in layout["floor"]:
        for proxy in floor["receivers"]:
            proxy["correction"] = 2.0
    wild = m3.Model(layout, {}).solve({**raw, key: 1e308})
    assert wild == m3.Model(layout, {}).solve({k: v for k, v in raw.items() if k != key})
    assert m3.Model(_layout(), {}).solve(dict.fromkeys(raw, 1e308)) == {}, "so far that they weigh nothing"


def test_readings_that_weigh_nothing_say_nothing():
    raw = _at("down", 3, 5)
    assert m3.Model(_layout(), {}).solve(raw, dict.fromkeys(raw, 0.0)) == {}


# A long house, one proxy every 4 m on both sides, all of them hearing each other's beacons.
LONG = [(x, y) for x in range(2, 48, 4) for y in (2, 6)]


def _long_house(**proxies):
    """(layout, vectors); ``proxies``: what to add to a proxy, by its number as n5."""
    receivers = [{"entity_id": f"p{i}", "address": f"p{i}", "height": 1.0, "cords": {"x": x * PX, "y": y * PX}, **proxies.get(f"n{i}", {})}
                 for i, (x, y) in enumerate(LONG)]
    floor = {**_floor("down", 0, [_room("West", 0, 0, 24, 8), _room("East", 24, 0, 48, 8)]), "receivers": receivers}
    return {"floor": [floor]}, {f"p{i}": {k: m for k, m in _reads(a).items() if k != f"p{i}"} for i, a in enumerate(LONG)}


def _reads(spot, hearing=None):
    return {f"p{i}": math.exp(float(np.interp(math.log(max(0.3, math.dist(spot, LONG[i]))), m3.CURVE_LN_M, m3.SAME_STOREY)))
            for i in (range(len(LONG)) if hearing is None else hearing)}


def test_weak_readings_all_alike_do_not_put_a_thing_where_nobody_near_hears_it():
    # A cat curled up on its tag at (5, 4): only the proxies round it hear it, all at much the same range, as from far away.
    layout, vectors = _long_house()
    muffled = {k: 5.0 * (m / 5.0) ** 0.4 for k, m in _reads((5.0, 4.0), range(6)).items()}
    _cost, x, _y, room = m3.Model(layout, vectors).solve(muffled)["down"]
    assert room == "West" and x < 12


def test_some_near_proxies_that_do_not_hear_a_thing_change_nothing(monkeypatch):
    layout, vectors = _long_house()
    model, spot = m3.Model(layout, vectors), (10.0, 3.0)
    raw = {k: v for k, v in _reads(spot, range(12)).items() if k not in ("p3", "p4", "p5")}   # three of the nearest four
    answer = model.solve(raw)
    monkeypatch.setattr(m3, "SILENT", 0.0)
    assert answer == model.solve(raw) and math.dist(answer["down"][1:3], spot) <= 1.0


@pytest.mark.parametrize("why", ["not used in positioning", "near only", "hears nobody"])
def test_a_proxy_nothing_was_to_be_heard_from_is_not_silent(why):
    quiet = {"not used in positioning": {"solve": False}, "near only": {"near_only_m": 1.0}, "hears nobody": {}}[why]
    west = set(range(8))
    layout, vectors = _long_house(**{f"n{i}": quiet for i in west})
    if why == "hears nobody":
        vectors = {b: {k: m for k, m in heard.items() if int(k[1:]) not in west} for b, heard in vectors.items()}
    assert set(m3.Model(layout, vectors)._counted.tolist()) == set(range(len(LONG))) - west


def test_in_a_house_of_a_few_proxies_silence_says_nothing():
    layout, vectors = _long_house(**{f"n{i}": {"solve": False} for i in range(14, len(LONG))})   # 14 left: a third is 4
    assert m3.Model(layout, vectors)._expect(m3.Model(layout, vectors).floors[0], 1.0)[2].shape[1] == 0

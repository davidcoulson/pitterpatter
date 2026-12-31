"""Fingerprint positioning: receivers as free reference points (fingerprint.py)."""
import copy
import math
import random

import pytest
import pitterpatter
from pitterpatter import fingerprint as fp

from conftest import make_hass
from test_positioning import _Sensor, _reset_thing_state, _square_layout, run

# Four receivers on the corners of a 10 m square, 100 px/m, all advertising.
ADDR = {"a": "aa:00:00:00:00:01", "b": "aa:00:00:00:00:02", "c": "aa:00:00:00:00:03", "d": "aa:00:00:00:00:04"}
POS = {"a": (0.0, 0.0), "b": (10.0, 0.0), "c": (10.0, 10.0), "d": (0.0, 10.0)}


def _ranging(noise=0.0):
    scanners = {}
    for tx, (tx_x, tx_y) in POS.items():
        heard = {}
        for rx, (rx_x, rx_y) in POS.items():
            if rx == tx:
                continue
            d = math.hypot(tx_x - rx_x, tx_y - rx_y) * (1.0 + noise)
            heard[ADDR[rx]] = {"distance": d * 0.9, "distance_raw": d, "rssi": -70, "age": 1.0}
        scanners[ADDR[tx]] = heard
    return {"version": 1, "stamp": 100.0, "scanners": scanners}


def _layout_with_addresses():
    layout = _square_layout({"position_estimator": "fused"})
    for i, rx in enumerate(layout["floor"][0]["receivers"]):
        rx["address"] = list(ADDR.values())[i]
    return layout


def _vector_at(x_m, y_m):
    return {ADDR[k]: max(0.3, math.hypot(px - x_m, py - y_m)) for k, (px, py) in POS.items()}


def test_reference_db_medians_raw_ranges_and_skips_stale():
    db = fp.ReferenceDB(samples=3)
    for raw in (4.0, 100.0, 4.2):
        r = _ranging()
        r["scanners"][ADDR["a"]][ADDR["b"]]["distance_raw"] = raw
        db.ingest(r)
    assert db.vectors()[ADDR["a"]][ADDR["b"]] == 4.2          # median, the outlier is gone
    stale = _ranging()
    stale["scanners"][ADDR["a"]][ADDR["b"]] = {"distance_raw": 50.0, "age": 500.0}
    db.ingest(stale)
    assert db.vectors()[ADDR["a"]][ADDR["b"]] == 4.2          # stale sample not taken
    assert db.pairs() == 12


def test_build_references_uses_placed_receivers_only_and_adds_self():
    db = fp.ReferenceDB()
    r = _ranging()
    r["scanners"][ADDR["a"]]["ff:ff:ff:ff:ff:ff"] = {"distance_raw": 1.0, "age": 0.0}  # unplaced scanner
    db.ingest(r)
    layout = _layout_with_addresses()
    layout["floor"][0]["receivers"][1]["correction"] = 2.0     # receiver b reads everything double
    refs = fp.build_references(layout, db.vectors())
    floor = refs[layout["floor"][0]["name"]]
    assert [ref["slug"] for ref in floor] == [rx["entity_id"] for rx in layout["floor"][0]["receivers"]]
    a = next(ref for ref in floor if ref["address"] == ADDR["a"])
    assert "ff:ff:ff:ff:ff:ff" not in a["vector"]
    assert a["vector"][ADDR["a"]] == fp.SELF_DISTANCE_M
    assert abs(a["vector"][ADDR["b"]] - 20.0) < 1e-9           # 10 m x correction 2
    assert abs(a["vector"][ADDR["c"]] - math.hypot(10, 10)) < 1e-9
    # Gain scales every reference range.
    refs2 = fp.build_references(layout, db.vectors(), gain=0.5)
    a2 = next(ref for ref in refs2[layout["floor"][0]["name"]] if ref["address"] == ADDR["a"])
    assert abs(a2["vector"][ADDR["c"]] - 0.5 * math.hypot(10, 10)) < 1e-9


def test_match_lands_on_the_receiver_the_thing_stands_at():
    db = fp.ReferenceDB(); db.ingest(_ranging())
    refs = fp.build_references(_layout_with_addresses(), db.vectors())["F"]
    m = fp.match(_vector_at(0.0, 0.0), refs, k=3)
    assert m["refs"][0][0] == refs[0]["slug"]
    assert math.hypot(m["x"] - 0.0, m["y"] - 0.0) < 150            # px: within 1.5 m of receiver a
    assert m["conf"] > 0.6
    # Between a and b: the fix sits between them, nearer than any other corner.
    m = fp.match(_vector_at(5.0, 0.0), refs, k=2)
    assert 200 < m["x"] < 800 and m["y"] < 300


def test_a_clearly_worse_third_reference_does_not_drag_the_match():
    """Two proxies share a room and match well; the third best, far off, scores about 1.5x the best."""
    def ref(slug, x, off):
        return {"slug": slug, "address": None, "x": x, "y": 0.0, "vector": {"a": 2.0 * math.exp(off), "b": 3.0 * math.exp(off)}}
    thing = {"a": 2.0, "b": 3.0}
    near = [ref("near", 0.0, 0.50), ref("beside", 100.0, 0.55)]
    m = fp.match(thing, [*near, ref("far", 900.0, 0.74)], k=3)
    assert [slug for slug, _ in m["refs"]] == ["near", "beside"]
    assert 0.0 < m["x"] < 100.0
    # A third that matches nearly as well still counts.
    m = fp.match(thing, [*near, ref("third", 200.0, 0.60)], k=3)
    assert [slug for slug, _ in m["refs"]] == ["near", "beside", "third"]
    # The limit itself, 1.3 times the best: 0.65 is in, just above it is out.
    for off, kept in ((0.65, 3), (0.66, 2)):
        assert len(fp.match(thing, [*near, ref("third", 200.0, off)], k=3)["refs"]) == kept


def test_match_uses_missing_receivers_as_evidence_and_tolerates_nothing():
    db = fp.ReferenceDB(); db.ingest(_ranging())
    refs = fp.build_references(_layout_with_addresses(), db.vectors())["F"]
    # Only receiver a hears the thing, close: nothing else can place it.
    m = fp.match({ADDR["a"]: 1.0}, refs, k=3, missing_m=12.0)
    assert m["refs"][0][0] == refs[0]["slug"]
    assert fp.match({}, refs) is None
    assert fp.match({ADDR["a"]: 1.0}, []) is None
    assert fp.match({"a": 1.0}, [{"slug": "r", "address": None, "x": 0.0, "y": 0.0, "vector": {"a": 0.0}}]) is None   # no score, no fix


def test_the_score_is_zero_for_identical_vectors_and_grows_with_disagreement():
    v = _vector_at(3.0, 4.0)
    ref = {"slug": "r", "address": None, "x": 0.0, "y": 0.0}
    assert fp.match(v, [{**ref, "vector": dict(v)}])["score"] == 0.0
    off = {k: d * 2 for k, d in v.items()}
    assert abs(fp.match(v, [{**ref, "vector": off}])["score"] - math.log(2)) < 1e-9


# The match as it was, one reference at a time: what the one over all of them must agree with.
def _similarity(thing, reference, missing_m):
    """Weighted RMS log-ratio between two range vectors; lower is closer.

    Over the union of receivers: a receiver hearing only one of the two
    counts as hearing the other at ``missing_m`` (out of range is
    information - a receiver hearing the thing at 3 m but not the
    reference says the reference is far from it). Near receivers weigh
    more: they carry the geometry, far ones mostly carry the noise. None
    when there is nothing to compare.
    """
    log = math.log
    get = thing.get
    num = den = 0.0
    for rx, dr in reference.items():
        dt = get(rx)
        if dt is None:
            if dr is None:
                continue
            w = 1.0 / (1.0 + dr)
            if dr < missing_m:
                e = log(missing_m / dr)
                num += w * e * e
        elif dr is None:
            w = 1.0 / (1.0 + dt)
            if dt < missing_m:
                e = log(dt / missing_m)
                num += w * e * e
        else:
            e = log(dt / dr)
            w = 1.0 / (1.0 + (dt if dt < dr else dr))
            num += w * e * e
        den += w
    for rx, dt in thing.items():
        if dt is None or rx in reference:
            continue
        w = 1.0 / (1.0 + dt)
        if dt < missing_m:
            e = log(dt / missing_m)
            num += w * e * e
        den += w
    if den <= 0:
        return None
    return math.sqrt(num / den)


def _match_one_by_one(thing, refs, k=3, missing_m=12.0):
    if not thing or not refs:
        return None
    scored = []
    for ref in refs:
        s = _similarity(thing, ref["vector"], missing_m)
        if s is not None:
            scored.append((s, ref))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0])
    best = scored[0][0]
    chosen = [(s, r) for s, r in scored[: max(1, int(k))] if s <= best * fp.NEIGHBOUR_SCORE_RATIO + 1e-9]
    wsum = x = y = 0.0
    for s, r in chosen:
        w = 1.0 / (s + 0.05) ** 2
        wsum += w
        x += w * r["x"]
        y += w * r["y"]
    conf = 1.0 / (1.0 + (best / fp.SCORE_SCALE) ** 2)
    # Gain evidence: over the receivers that heard BOTH the thing and the
    # best reference (never the reference's own self entry), the median of
    # thing / reference. Independent of the score's weighting on purpose.
    best_ref = scored[0][1]
    logs = [
        math.log(thing[rx] / best_ref["vector"][rx])
        for rx in thing
        if rx in best_ref["vector"] and rx != best_ref.get("address") and best_ref["vector"][rx] > 0
    ]
    ratio = math.exp(fp._median(logs)) if len(logs) >= fp.MIN_SHARED_FOR_RATIO else None
    return {
        "x": x / wsum,
        "y": y / wsum,
        "conf": conf,
        "score": best,
        "refs": [(r.get("slug"), round(s, 3)) for s, r in chosen],
        "ratio": ratio,
        "shared": len(logs),
    }


@pytest.mark.parametrize("seed", range(40))
def test_the_match_over_all_references_agrees_with_one_at_a_time(seed):
    """Random houses: gaps on both sides, readings past missing_m, marks, a copy of a mark, a gain."""
    rnd = random.Random(seed)
    names = [f"rx{i}" for i in range(rnd.randint(4, 40))]

    def ranged(share):
        return {rx: round(rnd.uniform(0.3, 20.0), 2) for rx in names if rnd.random() < share}
    layout = {"floor": [{"name": f, "scale": 100.0, "receivers": [
        {"entity_id": rx, "address": rx, "cords": {"x": rnd.uniform(0, 900), "y": rnd.uniform(0, 900)},
         "correction": rnd.choice([None, 1.3])} for rx in names[i::2]]} for i, f in enumerate(("F", "G"))]}
    vectors = {rx: ranged(0.6) for rx in names}
    marks = [{"slug": f"mark:{i}", "floor": rnd.choice("FG"), "x": i * 10.0, "y": 5.0, "vector": ranged(0.5)} for i in range(12)]
    marks += [{**marks[0], "slug": "mark:copy"}]
    for _ in range(5):
        thing = {**ranged(0.4), "unplaced": 3.0}
        gain, missing = rnd.uniform(0.5, 2.0), rnd.choice([8.0, 12.0])
        for refs in fp.build_references(layout, vectors, gain, extra=marks).values():
            want = _match_one_by_one(thing, list(refs), 3, missing)
            for got in (fp.match(thing, refs, 3, missing), fp.match(thing, list(refs), 3, missing)):   # and from plain dicts
                assert got["refs"] == want["refs"] and got["shared"] == want["shared"] and got["ratio"] == want["ratio"]
                assert [got[n] for n in ("x", "y", "conf", "score")] == pytest.approx([want[n] for n in ("x", "y", "conf", "score")], rel=1e-9)


def test_references_as_far_off_by_the_same_factor_tie_and_the_first_one_wins():
    """Twice as near and twice as far are the same distance off: the order decides, not a rounding."""
    for d in (4.0, 3.0, 1.7, 0.9):
        refs = [{"slug": s, "address": None, "x": x, "y": 0.0, "vector": {"rx": d * by}} for s, x, by in (("near", 0.0, 0.5), ("far", 900.0, 2.0))]
        for some in (refs, refs[::-1]):
            assert fp.match({"rx": d}, some, k=1)["refs"] == _match_one_by_one({"rx": d}, some, k=1)["refs"]
            assert fp.match({"rx": d}, some, k=1)["refs"][0][0] == some[0]["slug"]


def test_equally_far_off_over_several_proxies_ties_too():
    """The same three differences on other proxies: added up in another order the last digits differ."""
    for far in (16.0, 7.0, 3.3, 0.6):
        one, other = {"a": 2.0, "b": 2.0, "c": far}, {"c": 2.0, "b": 2.0, "a": far}
        refs = [{"slug": s, "address": None, "x": x, "y": 0.0, "vector": v} for s, x, v in (("one", 0.0, one), ("other", 900.0, other))]
        for some in (refs, refs[::-1]):
            for d in (1.0, 1.3, 5.0):
                assert fp.match({"a": d, "b": d, "c": d}, some, k=1)["refs"][0][0] == some[0]["slug"]


def test_another_layout_asked_for_half_way_does_not_swap_the_references():
    """The truth evaluation asks from a worker while the cycle does. Here the other one comes in
    just as the kept references are found to fit: the answer must still be this layout's."""
    def house(n, name="a"):
        return {"floor": [{"name": "F", "scale": 1.0, "receivers": [
            {"entity_id": rx, "address": rx, "cords": {"x": n, "y": n}} for rx in (name, "b")]}]}
    vectors, asked = {"a": {"b": 1.0}, "b": {"a": 1.0}}, []

    class Interrupted(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            if not asked:
                asked.append(1)
                fp.build_references(house(2.0), {"a": {"b": 2.0}, "b": {"a": 2.0}})
            return str.__eq__(self, other)
    fp.build_references(house(1.0), vectors)
    refs = fp.build_references(house(1.0, Interrupted("a")), vectors)["F"]
    assert asked and [r["x"] for r in refs] == [1.0, 1.0]


def test_the_references_table_follows_the_marks_and_the_floors_names():
    db = fp.ReferenceDB()
    db.ingest(_ranging())
    layout = _layout_with_addresses()
    name = layout["floor"][0]["name"]
    mark = {"slug": "mark:1", "floor": name, "x": 1.0, "y": 2.0, "vector": {ADDR["a"]: 4.0}}
    plain = fp.build_references(layout, db.vectors())[name]
    marked = fp.build_references(layout, db.vectors(), 0.5, extra=[mark])[name]
    assert len(marked) == len(plain) + 1 and marked[len(plain)]["vector"] == {ADDR["a"]: 2.0}
    assert fp.build_references(layout, db.vectors(), 2.0, extra=[mark])[name].table is marked.table   # shared; the gain is each thing's own
    assert fp.build_references(layout, db.vectors(), extra=[{**mark, "x": 9.0}])[name][len(plain)]["x"] == 9.0
    layout["floor"][0]["name"] = "Renamed"
    assert len(fp.build_references(layout, db.vectors(), extra=[mark])["Renamed"]) == len(plain)   # the mark is on the old floor
    for _ in range(3 * fp._MAX_TABLES):
        fp.build_references(layout, db.vectors(), extra=[dict(mark)])
    assert len(fp._base["tables"]) <= fp._MAX_TABLES


def test_fuse_blends_fix_and_confidence_and_falls_back():
    db = fp.ReferenceDB(); db.ingest(_ranging())
    refs = fp.build_references(_layout_with_addresses(), db.vectors())["F"]
    spec = {"mode": "fused", "thing": _vector_at(0.0, 0.0), "refs": refs,
            "k": 3, "missing_m": 12.0, "weight": 0.5, "floor_weight": 0.5}
    fix, conf, tele = pitterpatter._fuse_fingerprint(spec, (1000.0, 1000.0), 0.2)
    assert tele["refs"] and 0 < fix[0] < 1000 and conf > 0.2
    # No geometric fix at all: the fingerprint carries the floor.
    fix2, conf2, _ = pitterpatter._fuse_fingerprint(spec, None, None)
    assert fix2 == (tele["fix"][0], tele["fix"][1]) or math.hypot(fix2[0] - tele["fix"][0], fix2[1] - tele["fix"][1]) < 1
    assert abs(conf2 - tele["conf"]) < 1e-3
    # Fingerprint mode replaces the fit.
    spec["mode"] = "fingerprint"
    fix3, _, _ = pitterpatter._fuse_fingerprint(spec, (1000.0, 1000.0), 0.2)
    assert abs(fix3[0] - fix2[0]) < 1e-9
    # No spec, or no match: geometric passes through untouched.
    assert pitterpatter._fuse_fingerprint(None, (1.0, 2.0), 0.3) == ((1.0, 2.0), 0.3, None)
    spec["thing"] = {}
    assert pitterpatter._fuse_fingerprint(spec, (1.0, 2.0), 0.3) == ((1.0, 2.0), 0.3, None)


def test_full_cycle_fused_mode_publishes_and_places_with_one_receiver(monkeypatch):
    _reset_thing_state()
    hass = make_hass()
    hass.data["pitterpatter_sensors"] = {f"sensor.e_pitterpatter_{k}": _Sensor() for k in ("zone", "nearest_zone", "floor", "sub_zone")}
    monkeypatch.setattr(pitterpatter, "_fingerprint_db", fp.ReferenceDB())
    pitterpatter._fingerprint_db.ingest(_ranging())
    layout = _layout_with_addresses()
    layout["tuning"]["zone_hysteresis"] = False

    def cycle(x_m, y_m, only_first=False):
        data = copy.deepcopy(layout)
        for i, rx in enumerate(data["floor"][0]["receivers"]):
            if only_first and i > 0:
                continue
            d = max(0.3, math.hypot(rx["cords"]["x"] / 100.0 - x_m, rx["cords"]["y"] / 100.0 - y_m))
            rx["distance"] = d
            rx["cords"]["r"] = d * 100.0
        run(pitterpatter.update_trilateration_and_zone(pitterpatter._engine, hass, [{"entity": "e", "data": data}], "e"))
        return next(i for i in pitterpatter.apitricords if i["ent"] == "e")

    entry = cycle(2.0, 5.0)
    assert entry["estimator"] == "fused"
    assert entry["fp"]["refs"] and entry["fp"]["conf"] > 0
    assert entry["zone"] == "Kitchen"
    # A single receiver hearing the thing cannot be trilaterated, but the
    # fingerprint still places it (at that receiver) instead of going dark.
    _reset_thing_state()
    hass.data["pitterpatter_sensors"] = {f"sensor.e_pitterpatter_{k}": _Sensor() for k in ("zone", "nearest_zone", "floor", "sub_zone")}
    entry = cycle(0.5, 0.5, only_first=True)
    assert entry["rms_m"] is None and entry["fp"]["refs"][0][0] == layout["floor"][0]["receivers"][0]["entity_id"]
    # The same lone receiver hearing it from 9 m says only "somewhere within
    # 9 m": no fix (a phone in the drive read Couch off the garage proxy).
    _reset_thing_state()
    pitterpatter.apitricords.clear()
    data = copy.deepcopy(layout)
    rx = data["floor"][0]["receivers"][0]
    rx["distance"], rx["cords"]["r"] = 9.0, 900.0
    for other in data["floor"][0]["receivers"][1:]:
        other.pop("distance", None)
        other["cords"].pop("r", None)
    run(pitterpatter.update_trilateration_and_zone(pitterpatter._engine, hass, [{"entity": "e", "data": data}], "e"))
    assert not any(i["ent"] == "e" for i in pitterpatter.apitricords)


def test_fingerprint_only_fix_far_from_the_nearest_receiver_is_dropped():
    # Two receivers reading 2 m, and the only reference that matches at all
    # sits 13 m away: no fix. The same match beside the receivers stands.
    def solve(ref_x):
        spec = {"thing": {"a": 2.0, "b": 2.0}, "k": 3, "missing_m": 12.0, "mode": "fused",
                "weight": 0.5, "floor_weight": 0.5,
                "refs": [{"slug": "far", "address": "c", "x": ref_x, "y": 0.0, "vector": {"a": 9.0, "b": 9.0}}]}
        job = {"weighted": [(0.0, 0.0, 200.0, 1.0), (300.0, 0.0, 200.0, 1.0)], "scale": 100.0, "fingerprint": spec}
        return pitterpatter._solve_floor_jobs([job])[0]

    assert solve(1300.0) is None
    assert solve(150.0)[0] == (150.0, 0.0)


def test_geometric_mode_never_touches_the_reference_db(monkeypatch):
    _reset_thing_state()
    hass = make_hass()
    calls = []
    monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_scanner_ranging", lambda *a, **k: calls.append(1))
    pitterpatter._refresh_fingerprint_references.last = 0.0
    pitterpatter._refresh_fingerprint_references(hass, _square_layout(), 1e9)
    assert calls == []
    pitterpatter._refresh_fingerprint_references(hass, _square_layout({"position_estimator": "fused"}), 2e9)
    assert calls == [1]


# --- Auto-gain: the thing/reference range ratio and the learned gain -------

def test_match_reports_the_thing_to_reference_range_ratio():
    refs = [{"slug": "a", "address": ADDR["a"], "x": 0.0, "y": 0.0,
             "vector": {ADDR["a"]: fp.SELF_DISTANCE_M, ADDR["b"]: 5.0, ADDR["c"]: 7.0, ADDR["d"]: 5.0}}]
    # The thing sits on receiver a and reads every range twice as long as the
    # reference does: the references are built too short by a factor of two.
    thing = {ADDR["a"]: 1.0, ADDR["b"]: 10.0, ADDR["c"]: 14.0, ADDR["d"]: 10.0}
    m = fp.match(thing, refs)
    assert m["shared"] == 3                      # the reference's own self entry is not evidence
    assert abs(m["ratio"] - 2.0) < 1e-9
    # Too few receivers in common: no ratio, but still a fix.
    m2 = fp.match({ADDR["b"]: 10.0, ADDR["c"]: 14.0}, refs)
    assert m2["ratio"] is None and m2["shared"] == 2 and m2["x"] == 0.0


def test_reference_db_learns_the_gain_slowly_and_within_bounds():
    db = fp.ReferenceDB()
    assert db.learned_gain == 1.0
    for _ in range(50):
        db.learn(2.0, conf=1.0)
    assert abs(db.learned_gain - 2.0) < 0.01       # 2 ** (0.02 * 50)
    for _ in range(1000):
        db.learn(2.0, conf=1.0)
    assert db.learned_gain == fp.LEARNED_GAIN_MAX  # clamped, never runs away
    db = fp.ReferenceDB()
    for bad in (None, 0.0, -1.0, float("inf"), float("nan"), True):
        assert db.learn(bad) == 1.0
    assert db.learn(2.0, conf=0.0) == 1.0          # a worthless match moves nothing
    db.learn(0.5, conf=0.5)
    assert db.learned_gain < 1.0                    # references too long -> gain falls


def test_learned_gain_converges_on_references_that_read_short():
    """Probes advertising hotter than the things: every reference range is
    half the truth. Closing the loop (references rebuilt with the learned
    gain each cycle) walks the gain to 2 and holds it there."""
    layout = {"floor": [{"name": "F", "scale": 100.0, "receivers": [
        {"entity_id": k, "address": ADDR[k], "cords": {"x": POS[k][0] * 100, "y": POS[k][1] * 100}} for k in ADDR
    ], "zones": [], "subzones": []}]}
    truth = {}
    for a in ADDR:
        for b in ADDR:
            if a != b:
                truth[(ADDR[a], ADDR[b])] = math.dist(POS[a], POS[b])
    vectors = {}
    for (tx, rx), d in truth.items():
        vectors.setdefault(tx, {})[rx] = d * 0.5    # the probes read short
    thing = {ADDR["a"]: 0.8, ADDR["b"]: 10.0, ADDR["c"]: 14.1, ADDR["d"]: 10.0}  # on receiver a, true ranges
    db = fp.ReferenceDB()
    for _ in range(400):
        refs = fp.build_references(layout, vectors, gain=db.learned_gain)
        m = fp.match(thing, refs["F"])
        db.learn(m["ratio"], m["conf"])
    assert abs(db.learned_gain - 2.0) < 0.1
    refs = fp.build_references(layout, vectors, gain=db.learned_gain)
    assert abs(fp.match(thing, refs["F"])["ratio"] - 1.0) < 0.05


def test_each_thing_learns_its_own_gain_on_top_of_the_shared_one():
    db = fp.ReferenceDB()
    for _ in range(20):
        db.learn(2.0, conf=1.0, entity="tile")
    shared = db.learned_gain
    assert 1.0 < shared < 2.0                          # the shared gain moves slowly (2 ** (0.02 * 20))
    assert db.gain_for("tile") > shared * 1.5           # the tile's own multiplier moves fast (2 ** (0.1 * 20))
    assert db.gain_for("phone") == shared               # nobody else is touched
    for _ in range(200):
        db.learn(2.0, conf=1.0, entity="tile")
    assert db.gain_for("tile") <= fp.LEARNED_GAIN_MAX * fp.LEARNED_GAIN_MAX  # both factors clamp


def test_trust_falls_with_scale_disagreement():
    assert fp.trust(None) == 1.0 and fp.trust(1.0) == 1.0
    assert 0.6 < fp.trust(1.5) < 0.7 and abs(fp.trust(1.5) - fp.trust(1 / 1.5)) < 1e-9
    assert fp.trust(3.0) == 0.0 and fp.trust(9.0) == 0.0


def test_fused_fix_discounts_a_mis_scaled_match(monkeypatch):
    spec = {"mode": "fused", "thing": {"a": 1.0}, "refs": [], "k": 3, "missing_m": 12.0, "weight": 0.5, "floor_weight": 0.5, "gain": 1.0}
    geo = (0.0, 0.0)
    match = {"x": 100.0, "y": 0.0, "conf": 0.5, "score": 0.3, "refs": [], "ratio": 1.0}
    monkeypatch.setattr(pitterpatter.fingerprint, "match", lambda *a, **k: dict(match))
    fix, conf, tel = pitterpatter._fuse_fingerprint(spec, geo, 0.5)
    assert fix[0] == 50.0 and tel["trust"] == 1.0           # a matched scale: the plain 50/50 blend
    match["ratio"] = 3.0
    fix, conf, tel = pitterpatter._fuse_fingerprint(spec, geo, 0.5)
    assert fix[0] == 0.0 and tel["trust"] == 0.0            # a factor-of-three disagreement: geometric only


def test_thing_estimator_override(monkeypatch):
    layout = {"tuning": {"position_estimator": "fused"}, "thing_estimators": {"tile": "geometric", "bad": "nope"}}
    assert pitterpatter._thing_estimator(layout, "tile") == "geometric"
    assert pitterpatter._thing_estimator(layout, "phone") == "fused"
    assert pitterpatter._thing_estimator(layout, "bad") == "fused"     # an unknown value falls back to the tuning
    assert pitterpatter._fingerprint_wanted({"tuning": {"position_estimator": "geometric"}, "thing_estimators": {"tile": "fused"}})
    assert not pitterpatter._fingerprint_wanted({"tuning": {"position_estimator": "geometric"}})


def test_saved_gains_seed_a_fresh_database_but_never_a_learned_one():
    db = fp.ReferenceDB()
    saved = pitterpatter._fingerprint_db
    pitterpatter._fingerprint_db = db
    try:
        pitterpatter._restore_fp_gains({"learned_gain": 0.41, "thing_gain": {"tile": 0.9, "bad": "x"}})
        assert db.learned_gain == 0.41 and db.gain_for("tile") == 0.41 * 0.9 and "bad" not in db.thing_gain
        db.learn(2.0, conf=1.0, entity="tile")
        before = (db.learned_gain, db.thing_gain["tile"])
        pitterpatter._restore_fp_gains({"learned_gain": 3.0, "thing_gain": {"tile": 3.0}})
        assert (db.learned_gain, db.thing_gain["tile"]) == before      # already learned this run: kept
    finally:
        pitterpatter._fingerprint_db = saved


def test_vectors_are_computed_once_per_ingest_not_once_per_thing(monkeypatch):
    """Every thing asks for the vectors every cycle; the answer only changes
    when ranging is ingested. It must be computed once per ingest - and must
    change the moment an ingest brings a new sample."""
    db = fp.ReferenceDB(samples=3)
    db.ingest(_ranging())
    calls = []
    real = fp._median
    monkeypatch.setattr(fp, "_median", lambda v: calls.append(1) or real(v))
    first = db.vectors()
    medians_per_build = len(calls)
    for _ in range(17):                                         # the other seventeen things this cycle
        assert db.vectors() is first
    assert len(calls) == medians_per_build
    r = _ranging()
    r["scanners"][ADDR["a"]][ADDR["b"]]["distance_raw"] = 9.0
    db.ingest(r)
    db.ingest(r)
    assert db.vectors()[ADDR["a"]][ADDR["b"]] == 9.0           # the new samples are seen
    assert len(calls) == 2 * medians_per_build                 # one rebuild, not one per call


def test_the_receiver_references_are_built_once_and_follow_the_layout_and_the_vectors():
    """Every thing asks for the references every cycle with its own gain; the
    receiver part is shared until a receiver moves or ranging is ingested."""
    db = fp.ReferenceDB()
    db.ingest(_ranging())
    layout = _layout_with_addresses()
    name = layout["floor"][0]["name"]
    base = fp._base_references(layout["floor"], db.vectors())
    other = copy.deepcopy(layout)                               # each thing's layout is its own copy
    assert fp._base_references(other["floor"], db.vectors()) is base
    assert fp.build_references(other, db.vectors(), gain=0.5)[name][0]["vector"][ADDR["c"]] == 0.5 * math.hypot(10, 10)
    assert fp.build_references(other, db.vectors())[name][0]["vector"][ADDR["c"]] == math.hypot(10, 10)   # the gain never sticks
    other["floor"][0]["receivers"][1]["correction"] = 2.0       # a calibration lands
    assert fp.build_references(other, db.vectors())[name][0]["vector"][ADDR["b"]] == 20.0
    r = _ranging()
    r["scanners"][ADDR["a"]][ADDR["b"]]["distance_raw"] = 4.0
    for _ in range(fp.REF_SAMPLES):
        db.ingest(r)
    assert fp.build_references(other, db.vectors())[name][0]["vector"][ADDR["b"]] == 8.0   # the new ranging is seen


def _saved(db, now=1000.0):
    import json
    return json.loads(json.dumps(fp.build_snapshot(*db.snapshot_rows(), now)))   # what the Store writes and reads back


def _moved_layout(layout, dx=50):
    moved = copy.deepcopy(layout)
    moved["floor"][0]["receivers"][0]["cords"]["x"] += dx         # proxy a moved
    return moved


def test_references_survive_a_restart_but_not_a_moved_proxy():
    layout = _layout_with_addresses()
    pos = fp.receiver_positions(layout)
    db = fp.ReferenceDB(samples=3)
    db.ingest(_ranging(), positions=pos, now=0.0)                 # saved at once: no later refresh needed
    db.ingest(_ranging(noise=0.1), positions=pos, now=20.0)
    snap = _saved(db)
    assert len(snap["pairs"]) == 12

    fresh = fp.ReferenceDB(samples=3)
    assert fresh.restore(snap, pos) == (12, 0)
    assert {tx: {rx: round(d, 3) for rx, d in v.items()} for tx, v in db.vectors().items()} == fresh.vectors()   # to the mm

    moved = fp.receiver_positions(_moved_layout(layout))
    fresh = fp.ReferenceDB(samples=3)
    assert fresh.restore(snap, moved, now=500.0) == (6, 6)        # every pair with a in it dropped
    assert ADDR["a"] not in fresh.vectors() and all(ADDR["a"] not in v for v in fresh.vectors().values())
    fresh.ingest(_ranging(), positions=moved, now=520.0)          # Bermuda's cached pre-move readings
    assert fresh.pairs() == 6

    # Moved while running: dropped, and Bermuda's readings from before the move are not taken back.
    rev = db.revision
    assert db.forget_moved(moved, now=100.0) == 6 and db.revision > rev
    db.ingest(_ranging(), positions=moved, now=120.0)             # ages 1 s, but a moved 20 s ago
    assert fp.ReferenceDB(samples=3).restore(_saved(db), moved) == (6, 0)
    db.ingest(_ranging(), positions=moved, now=200.0)             # quiet time over: a's new ranges count
    assert db.pairs() == 12

    # A run that already heard a pair keeps its own samples and gets the rest.
    live = fp.ReferenceDB(samples=3)
    live.ingest({"stamp": 1.0, "scanners": {ADDR["a"]: {ADDR["b"]: {"distance_raw": 3.0, "age": 1.0}}}}, positions=pos, now=0.0)
    assert live.restore(snap, pos) == (11, 0)
    assert live.vectors()[ADDR["a"]][ADDR["b"]] == 3.0
    rev = live.revision
    assert live.restore(snap, pos) == (0, 0) and live.revision == rev   # an options reload: nothing new, no write
    junk = {"pairs": [["x", "y"], [1, 2, [3]], [ADDR["a"], ADDR["b"], ["nan", -1, None]]], "at": {}}
    assert fp.ReferenceDB().restore(junk, pos) == (0, 1)           # no recorded spot: dropped
    assert fp.ReferenceDB().restore(None, pos) == (0, 0)


def test_only_receivers_on_the_layout_are_sampled():
    layout = _layout_with_addresses()
    pos = fp.receiver_positions(layout)
    del pos[ADDR["d"]]                                            # d is not on the layout
    db = fp.ReferenceDB()
    db.ingest(_ranging(), positions=pos, now=0.0)
    assert db.pairs() == 6 and ADDR["d"] not in db.at
    db.ingest(_ranging(), positions=fp.receiver_positions(layout), now=20.0)   # placed now: only new ranges count
    assert all(len(db._samples[k]) == 1 for k in db._samples if ADDR["d"] in k)


def test_a_proxy_on_two_floors_is_one_placement_set():
    layout = _layout_with_addresses()
    upper = copy.deepcopy(layout["floor"][0])
    upper["name"] = "Upper"
    upper["receivers"] = [copy.deepcopy(layout["floor"][0]["receivers"][0])]   # a on both floors
    layout["floor"].append(upper)
    pos = fp.receiver_positions(layout)
    assert len(pos[ADDR["a"]]) == 2
    db = fp.ReferenceDB()
    db.ingest(_ranging(), positions=pos, now=0.0)
    flipped = copy.deepcopy(layout)
    flipped["floor"].reverse()                                    # order alone is no move
    assert db.forget_moved(fp.receiver_positions(flipped), now=10.0) == 0
    upper_moved = copy.deepcopy(layout)
    upper_moved["floor"][1]["receivers"][0]["cords"]["x"] += 50   # moved on one floor only
    assert db.forget_moved(fp.receiver_positions(upper_moved), now=20.0) == 6


def test_an_empty_poll_is_not_a_change():
    db = fp.ReferenceDB()
    db.ingest(_ranging())
    rev = db.revision
    db.ingest({"stamp": 999.0, "scanners": {}})
    assert db.revision == rev


def _refs_lifecycle(monkeypatch, backing=None, raise_on_load=False):
    import asyncio
    from pitterpatter import storage as storage_mod
    monkeypatch.setattr(storage_mod, "_bucket", lambda h: h.__dict__.setdefault("_test_bucket", {}))
    hass = make_hass()
    hass.async_create_task = lambda coro: asyncio.get_running_loop().create_task(coro)
    if backing is not None:
        hass._store_backing = {"pitterpatter_fingerprint_refs": backing}
    if raise_on_load:
        hass._store_raise_on_load = {"pitterpatter_fingerprint_refs"}
    monkeypatch.setattr(pitterpatter, "_fingerprint_db", fp.ReferenceDB(samples=3))
    monkeypatch.setattr(pitterpatter, "_fp_refs_state", "unloaded")
    for k in ("last", "task", "saved_revision"):
        monkeypatch.setattr(pitterpatter._persist_fp_refs, k, None if k != "last" else 0.0, raising=False)
    return hass, asyncio


def test_restart_restores_saved_references_and_never_saves_over_them_first(monkeypatch):
    layout = _layout_with_addresses()
    pos = fp.receiver_positions(layout)
    src = fp.ReferenceDB(samples=3)
    src.ingest(_ranging(), positions=pos, now=0.0)
    hass, asyncio = _refs_lifecycle(monkeypatch, backing=_saved(src))

    async def go():
        db = pitterpatter._fingerprint_db
        db.ingest({"stamp": 5.0, "scanners": {ADDR["a"]: {ADDR["b"]: {"distance_raw": 3.0, "age": 1.0}}}}, positions=pos, now=0.0)
        assert pitterpatter._persist_fp_refs(hass, 9999.0, force=True) is None      # not loaded yet: no save
        pitterpatter._set_pending_fp_refs(await pitterpatter.load_fp_refs(hass))
        assert pitterpatter._persist_fp_refs(hass, 9999.0, force=True) is None      # loaded, not merged: no save
        pitterpatter._restore_fp_refs(layout)
        assert db.pairs() == 12 and db.vectors()[ADDR["a"]][ADDR["b"]] == 3.0
        await pitterpatter._persist_fp_refs(hass, 9999.0, force=True)              # this run's sample is new: saved
        assert len(hass._store_backing["pitterpatter_fingerprint_refs"]["pairs"]) == 12
        assert pitterpatter._persist_fp_refs(hass, 99999.0, force=True) is None     # nothing new: no write

    asyncio.run(go())


def test_a_clean_restore_is_not_written_back(monkeypatch):
    layout = _layout_with_addresses()
    src = fp.ReferenceDB(samples=3)
    src.ingest(_ranging(), positions=fp.receiver_positions(layout), now=0.0)
    hass, asyncio = _refs_lifecycle(monkeypatch, backing=_saved(src))

    async def go():
        pitterpatter._set_pending_fp_refs(await pitterpatter.load_fp_refs(hass))
        pitterpatter._restore_fp_refs(layout)
        assert pitterpatter._fingerprint_db.pairs() == 12
        assert pitterpatter._persist_fp_refs(hass, 9999.0, force=True) is None

    asyncio.run(go())


def test_an_unreadable_store_is_never_overwritten(monkeypatch):
    layout = _layout_with_addresses()
    hass, asyncio = _refs_lifecycle(monkeypatch, backing={"pairs": [["keep", "me", [1.0]]], "at": {}}, raise_on_load=True)

    async def go():
        pitterpatter._set_pending_fp_refs(await pitterpatter.load_fp_refs(hass))
        pitterpatter._fingerprint_db.ingest(_ranging(), positions=fp.receiver_positions(layout), now=0.0)
        pitterpatter._restore_fp_refs(layout)
        assert pitterpatter._persist_fp_refs(hass, 9999.0, force=True) is None
        assert hass._store_backing["pitterpatter_fingerprint_refs"]["pairs"] == [["keep", "me", [1.0]]]

    asyncio.run(go())


def test_the_first_samples_after_an_empty_start_are_saved_at_once(monkeypatch):
    layout = _layout_with_addresses()
    hass, asyncio = _refs_lifecycle(monkeypatch)

    async def go():
        pitterpatter._set_pending_fp_refs(await pitterpatter.load_fp_refs(hass))
        pitterpatter._restore_fp_refs(layout)
        assert pitterpatter._persist_fp_refs(hass, 10000.0) is None             # nothing yet: the hour does not start
        pitterpatter._fingerprint_db.ingest(_ranging(), positions=fp.receiver_positions(layout), now=10020.0)
        await pitterpatter._persist_fp_refs(hass, 10020.0)
        assert len(hass._store_backing["pitterpatter_fingerprint_refs"]["pairs"]) == 12
        pitterpatter._fingerprint_db.ingest(_ranging(noise=0.1), positions=fp.receiver_positions(layout), now=10040.0)
        assert pitterpatter._persist_fp_refs(hass, 10040.0) is None             # then hourly

    asyncio.run(go())

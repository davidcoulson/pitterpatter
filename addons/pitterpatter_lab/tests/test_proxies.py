"""The proxy report and the advice, set against what the core's own commands answered for the same house (core_results.json)."""
import asyncio
import json
import math
import time
from pathlib import Path

import pytest

import pitterpatter_lab
from conftest import make_hass
from house import LabApi
from pitterpatter import api, bermuda_source, election_log, person_log
from pitterpatter import storage as st
from pitterpatter_lab import advice, link

IRK = "00112233445566778899aabbccddeeff"
CORE = json.loads((Path(__file__).parent / "core_results.json").read_text())
PLACES = {"a": (20, 20), "b": (380, 20), "c": (200, 380), "d": (380, 380)}


def _zone(name, dx=0):
    return {"zone_id": f"z_{name}", "entity_id": name, "poly": True,
            "cords": [{"x": x + dx, "y": y} for x, y in ((0, 0), (400, 0), (400, 400), (0, 400))]}


LAYOUT = {
    "floor": [{"name": "F", "scale": 100.0, "subzones": [], "zones": [_zone("Hall"), _zone("Far", 1200)],
               "receivers": [{"entity_id": s, "cords": {"x": x, "y": y}, "correction": 0.9} for s, (x, y) in PLACES.items()]
               + [{"entity_id": "unplaced", "cords": {}}]}],
    "thing_ids": {"phone": IRK}, "thing_heights": {"phone": 1.2}, "thing_classes": {"rocky": "robot"}, "ignored_scanners": ["ee:05"],
}


class _Conn:
    def __init__(self):
        self.result = self.error = None

    def send_result(self, _id, result=None):
        self.result = result

    def send_error(self, _id, _code, message):
        self.error = message


@pytest.fixture
def hass(tmp_path, monkeypatch):
    monkeypatch.setattr(bermuda_source, "async_get_scanner_directory", lambda _h: {
        "cc:03": {"slug": "spare", "name": "Spare", "last_seen_age": 40.0}, "ee:05": {"slug": "kiosk", "name": "Kiosk", "last_seen_age": 1.0}})
    hass = make_hass(tmp_path)
    hass.states.async_all = lambda domain=None: []
    hass.data["pitterpatter"] = {}
    asyncio.run(st.save_layout(hass, LAYOUT))
    hass.data["pitterpatter"]["api"] = LabApi(hass)
    return hass


def mine(hass, command, **msg):
    return asyncio.run(pitterpatter_lab._COMMANDS[command](hass, {"id": 1, "type": command, **msg}))


def _log(hass, folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    (folder / election_log.file_for(now)).write_text("".join(json.dumps(r) + "\n" for r in rows))


@pytest.mark.parametrize("sampled", [True, False])
def test_the_advice_is_what_the_core_said(hass, tmp_path, sampled):
    if sampled:   # with PitterPatter: Calibration; without it there is no pair and no self-test
        samples = {f"{t}|{r}": [math.dist(PLACES[t], PLACES[r]) / 100 * 1.2] * 10 for t in PLACES for r in PLACES if t != r}
        api._registered(hass, "window")[object()] = lambda: samples
    now = time.time()
    _log(hass, tmp_path / ".cache" / "pitterpatter" / person_log.LOG_DIRNAME, [{"t": now - s, "p": "ann", "place": [p, "F"]}
                                                   for s, p in ((900, "Hall"), (600, "Far"), (550, "Hall"), (10, "Hall"))])
    out = mine(hass, "pitterpatter/advice")
    assert json.loads(json.dumps(out)) == CORE["advice"]["sampled" if sampled else "not sampled"]
    assert {r["room"]: r["time_share"] for r in out["rooms"]} == pytest.approx({"Hall": 12 / 13, "Far": 1 / 13}, abs=0.001)   # a step counts for five minutes at most
    assert out["model"]["calibrated"] is sampled and out["maps"]["F"]["grid"]
    assert [u["name"] for u in out["unplaced"]] == ["Spare"] and [u["name"] for u in out["ignored"]] == ["Kiosk"]


def test_the_report_is_what_the_core_said(hass):
    now = time.time()
    assert mine(hass, "pitterpatter/receiver_report", hours=6.0) == {"hours": 6.0, "rows": [], "silent": []}
    rows = [{"settings": LAYOUT, "t": now}] + [
        {"t": now - i, "ent": ent, "floor": "F", "floor_cands": {"F": {
            "fix": [200.0, 200.0], "heard": [[s, math.dist((200, 200), PLACES[s]) / 100 + off] for s, off in (("a", 0.0), ("b", 3.0))]}}}
        for i in range(200) for ent in ("phone", "rocky", "tag")]
    _log(hass, Path(election_log.get(hass).dirpath), rows)
    out = mine(hass, "pitterpatter/receiver_report", hours=6.0)
    assert out == CORE["report"]
    assert out["rows"][0]["receiver"] == "b" and out["rows"][0]["heard"] == 600
    assert [s["receiver"] for s in out["silent"]] == ["c", "d"]



def test_the_core_hands_out_no_line_of_settings_and_no_identity(hass, tmp_path):
    """The election log's settings lines hold the whole layout, with the things' ids."""
    now = time.time()
    _log(hass, Path(election_log.get(hass).dirpath), [{"settings": LAYOUT, "t": now}, {"fp": {"phone": IRK}, "t": now}, {"t": now, "ent": "phone"}])
    _log(hass, tmp_path / ".cache" / "pitterpatter" / person_log.LOG_DIRNAME, [{"t": now, "p": "ann", "place": ["Hall", "F"], "x": 1.0, "why": IRK}])
    core = api.get(hass)
    assert [row["ent"] for row in core.log_rows(now - 60)] == ["phone"]
    found = asyncio.run(core.placement_evidence())
    assert (found := {**found, "room_log": list(found["room_log"])})["room_log"] == [{"t": now, "p": "ann", "place": ["Hall", "F"]}]
    assert set(found) == {"selftest", "unplaced", "ignored", "pins", "tracks", "pairs", "room_log"}
    assert IRK not in json.dumps([found, core.thing_heights()], default=str)


def test_no_plan_is_a_refusal(tmp_path):
    hass = make_hass(tmp_path)
    hass.data["pitterpatter"] = {}
    asyncio.run(st.load_layout(hass))
    hass.data["pitterpatter"]["api"] = LabApi(hass)
    for command in ("pitterpatter/advice", "pitterpatter/receiver_report"):
        with pytest.raises(ValueError, match="floor plan"):
            mine(hass, command, hours=6.0)


def test_the_plan_it_builds_has_no_identity_and_no_place_for_an_unplaced_proxy(hass):
    plan = link.plan(hass)
    assert IRK not in json.dumps(plan) and set(plan) == {"floor", "thing_heights", "thing_height"}
    assert {r["entity_id"]: r["cords"] for r in plan["floor"][0]["receivers"]}["unplaced"] == {}
    assert plan["thing_heights"] == {"phone": 1.2, "rocky": 0.1} and plan["thing_height"] == 1.0


def test_the_plan_has_the_core_s_rooms_as_the_core_reads_them(hass):
    """The core sorts the corners of an old rectangle and repairs an outline that crosses itself; a room with no area is none."""
    square = [(0, 0), (400, 0), (0, 400), (400, 400)]   # an old one's scan order, which crosses itself as drawn
    def zone(name, points, **more):
        return {"zone_id": name, "entity_id": name, "cords": [{"x": x, "y": y} for x, y in points], **more}
    asyncio.run(st.save_layout(hass, {**LAYOUT, "floor": [
        {"name": "F", "scale": 100.0, "receivers": [], "zones": [
            zone("Old", square), zone("Bow", [(0, 0), (400, 400), (400, 0), (0, 200)], poly=True), zone("Line", square[:2], poly=True), zone("Flat", [(0, 0), (90, 0), (200, 0)], poly=True),
            zone("Void", [(0, 0), (90, 0), (90, 90)], poly=True, no_go=True)]},
        {"name": "Bare", "receivers": []}]}))
    floor, bare = link.plan(hass)["floor"]
    assert bare == {"name": "Bare", "scale": None, "zones": [], "receivers": []}
    assert {z["entity_id"]: z["no_go"] for z in floor["zones"]} == {"Old": False, "Bow": False, "Void": True}
    rooms = dict(advice._rooms_of(floor))
    assert set(rooms) == {"Old", "Bow"} and rooms["Old"].area == 400 * 400
    lobes = {n: p for n, p, _ in api.PitterPatterApi(hass).room_polygons("F")}["Bow"]
    assert lobes.geom_type == "MultiPolygon" and rooms["Bow"].area == pytest.approx(max(g.area for g in lobes.geoms))

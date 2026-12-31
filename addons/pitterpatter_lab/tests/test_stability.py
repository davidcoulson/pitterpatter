"""The stability figures and their baselines, through the commands a set-up add-on answers."""
import asyncio
import importlib
import json
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import pitterpatter
import pitterpatter_lab
from house import LabApi
from conftest import make_hass
from pitterpatter import storage as st
from pitterpatter_lab import stability
from pitterpatter_lab.const import STORE_KEY

SQUARE = [(0, 0), (400, 0), (400, 400), (0, 400)]


def _zone(name, dx=0):
    return {"entity_id": name, "zone_id": name, "poly": True, "cords": [{"x": x + dx, "y": y} for x, y in SQUARE]}


LAYOUT = {"floor": [{"name": "F", "scale": 100.0, "subzones": [], "receivers": [{"entity_id": "r0", "cords": {"x": 0, "y": 0}}],
                     "zones": [_zone("Hall"), _zone("Den", 400), _zone("Far", 1200)]}]}


@pytest.fixture
def hass(tmp_path, monkeypatch):
    """A house whose recorder holds one room sensor going Hall, Den, Far, Hall."""
    hass = make_hass(tmp_path)
    hass.data["pitterpatter"] = {}
    asyncio.run(st.save_layout(hass, LAYOUT))
    hass.data["pitterpatter"]["api"] = LabApi(hass)
    hass.states.async_all = lambda domain=None: [types.SimpleNamespace(entity_id=e) for e in ("sensor.fry_pitterpatter_room", "sensor.other")]
    now = datetime.now(UTC)
    hass.asked = []

    def states(hass_, start, end, ids, *_flags):
        hass_.asked.append((round((end - start).total_seconds() / 3600, 2), ids))
        return {"sensor.fry_pitterpatter_room": [{"state": room, "last_changed": (now - timedelta(minutes=m)).isoformat()}
                                            for m, room in ((50, "Hall"), (40, "Den"), (30, "Far"), (20, "Hall"))]}

    async def job(func, *args):
        return func(*args)

    recorder = types.ModuleType("homeassistant.components.recorder")
    recorder.history = types.SimpleNamespace(get_significant_states=states)
    recorder.get_instance = lambda _hass: types.SimpleNamespace(async_add_executor_job=job)
    monkeypatch.setitem(sys.modules, "homeassistant.components.recorder", recorder)
    return hass


def ask(hass, command, **msg):
    return asyncio.run(pitterpatter_lab._COMMANDS[command](hass, {"id": 1, "type": command, **msg}))


def test_the_window_is_what_the_core_answered(hass):
    mine = ask(hass, "pitterpatter/kpi", hours=12.0)
    assert datetime.now(UTC) - datetime.fromisoformat(mine.pop("generated_at")) < timedelta(minutes=1)
    assert mine == json.loads((Path(__file__).parent / "core_results.json").read_text())["kpi"]
    assert mine["entities"]["sensor.fry_pitterpatter_room"]["far_moves_per_day"] > 0   # Far is no neighbour of Den's


@pytest.mark.parametrize(("asked", "taken"), [(0.01, 0.25), (0, 12.0), (9999, 336.0)])
def test_the_window_is_kept_within_a_quarter_hour_and_two_weeks(hass, asked, taken):
    assert ask(hass, "pitterpatter/kpi", hours=asked)["hours"] == taken
    assert hass.asked == [(taken, ["sensor.fry_pitterpatter_room"])]


def test_baselines_are_saved_listed_compared_and_deleted(hass):
    assert ask(hass, "pitterpatter/kpi/baselines") == {"baselines": []}
    for bad in ("  ", "x" * 61):
        with pytest.raises(ValueError, match="1-60"):
            ask(hass, "pitterpatter/kpi/baseline/save", name=bad)
    saved = ask(hass, "pitterpatter/kpi/baseline/save", name=" before ", hours=6.0)
    assert (saved["name"], saved["things"]) == ("before", 1)
    (row,) = ask(hass, "pitterpatter/kpi/baselines")["baselines"]
    assert (row["name"], row["hours"], row["things"], row["saved_at"]) == ("before", 6.0, 1, saved["saved_at"])
    out = ask(hass, "pitterpatter/kpi", hours=6.0, baseline="before")
    assert out["baseline"]["name"] == "before" and out["deltas"]["entities"]["sensor.fry_pitterpatter_room"]["changes_per_hour"] == 0
    with pytest.raises(ValueError, match="no KPI baseline"):
        ask(hass, "pitterpatter/kpi", baseline="nope")
    assert asyncio.run(st.load_kpi_baselines(hass))["before"]["hours"] == 6.0   # the core reads the same file
    assert ask(hass, "pitterpatter/kpi/baseline/delete", name="before") == {"deleted": "before"}
    with pytest.raises(ValueError, match="no KPI baseline"):
        ask(hass, "pitterpatter/kpi/baseline/delete", name="before")


def test_a_baseline_from_before_things_were_things_still_compares(hass):
    hass._store_backing[STORE_KEY] = {"old": {"saved_at": "2026-09-17", "hours": 12, "entities": {},
                                              "summary": {"pitterpatter_zone": {"changes_per_tracker_hour": 1.0}}}}
    out = ask(hass, "pitterpatter/kpi", baseline="old")
    assert "changes_per_thing_hour" in out["deltas"]["summary"]["pitterpatter_room"]


@pytest.mark.parametrize("broken", ["unreadable", "another shape"])
def test_baselines_that_cannot_be_read_are_never_overwritten(hass, broken):
    hass._store_backing[STORE_KEY] = ["?"]
    if broken == "unreadable":
        hass._store_raise_on_load.add(STORE_KEY)
    for command, msg in (("pitterpatter/kpi/baseline/save", {"name": "new"}), ("pitterpatter/kpi/baseline/delete", {"name": "new"}), ("pitterpatter/kpi/baselines", {})):
        with pytest.raises(ValueError, match="could not be read"):
            ask(hass, command, **msg)
    assert hass._store_backing[STORE_KEY] == ["?"]


def test_a_house_without_the_recorder_or_without_sensors(hass, monkeypatch):
    monkeypatch.setitem(sys.modules, "homeassistant.components.recorder", None)
    with pytest.raises(ValueError, match="recorder is not available"):
        ask(hass, "pitterpatter/kpi")
    hass.states.async_all = lambda domain=None: []
    assert ask(hass, "pitterpatter/kpi")["entities"] == {}
    with pytest.raises(ValueError, match="nothing to save"):
        ask(hass, "pitterpatter/kpi/baseline/save", name="empty")


def test_a_window_the_recorder_has_nothing_of_replaces_no_baseline(hass, monkeypatch):
    ask(hass, "pitterpatter/kpi/baseline/save", name="before")
    kept = json.dumps(hass._store_backing[STORE_KEY])
    for rows in ([], [{"state": "unavailable", "last_changed": "2026-12-27T00:00:00+00:00"}]):
        monkeypatch.setattr(sys.modules["homeassistant.components.recorder"].history, "get_significant_states",
                            lambda *_a, rows=rows: {"sensor.fry_pitterpatter_room": rows})
        with pytest.raises(ValueError, match="nothing to save"):
            ask(hass, "pitterpatter/kpi/baseline/save", name="before")
    assert json.dumps(hass._store_backing[STORE_KEY]) == kept


def test_todays_key_wins_over_the_old_one():
    for keys in (("changes_per_tracker_hour", "changes_per_thing_hour"), ("changes_per_thing_hour", "changes_per_tracker_hour")):
        assert stability._renamed({k: k for k in keys})["changes_per_thing_hour"] == "changes_per_thing_hour"


def test_the_lock_outlives_a_reload_of_the_code(hass):
    lock = stability._lock(hass)
    importlib.reload(stability)
    assert stability._lock(hass) is lock
    asyncio.run(pitterpatter._reset_runtime_state(hass))   # a reload of the core's
    assert stability._lock(hass) is lock


def test_two_saves_at_once_keep_both(hass, monkeypatch):
    load = stability._load

    async def slowly(hass_):
        kept = await load(hass_)
        await asyncio.sleep(0)   # the other save's turn
        return kept

    monkeypatch.setattr(stability, "_load", slowly)

    async def both():
        await asyncio.gather(*(stability.save(hass, {"name": n}) for n in ("a", "b")))
    asyncio.run(both())
    assert set(hass._store_backing[STORE_KEY]) == {"a", "b"}


def test_without_the_core_it_refuses(hass):
    del hass.data["pitterpatter"]["api"]
    with pytest.raises(ValueError, match="not running"):
        ask(hass, "pitterpatter/kpi")

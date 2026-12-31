"""The Lab group is PitterPatter: Lab's: the core only checks who asks and with what, and keeps the saved baselines where they are."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

import cycle_house
import pitterpatter
from pitterpatter import api, storage as st, ws
from pitterpatter.const import ADDON_COMMANDS, ADDON_LAB

from test_addon_notice import _to, _with_addon
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import run
from test_ws import _Conn

_ADDON = Path(__file__).resolve().parents[1] / "addons/pitterpatter_lab/custom_components"
sys.path.append(str(_ADDON))
import pitterpatter_lab as lab  # noqa: E402

MOVED = ("pitterpatter", f"moved_{ADDON_LAB}")
DOWN = "PitterPatter: Lab is not installed, or not running"
HANDLERS = {name: getattr(ws, "ws_" + name.removeprefix("pitterpatter/").replace("/", "_")) for name, addon in ADDON_COMMANDS.items() if addon == ADDON_LAB}
SAVED = {"before": {"saved_at": "2026-12-01T00:00:00+00:00", "hours": 12.0, "entities": {"sensor.a_pitterpatter_room": {"states": 1}},
                    "summary": {"pitterpatter_room": {"changes_per_tracker_hour": 1.0}}}}
CORNERS = [{"x": 0, "y": 0}, {"x": 400, "y": 0}, {"x": 400, "y": 400}, {"x": 0, "y": 400}]
FLOOR = {"name": "F", "scale": 100.0, "subzones": [], "receivers": [{"entity_id": "r0", "cords": {"x": 20, "y": 20}}],
         "zones": [{"zone_id": "z", "entity_id": "Hall", "poly": True, "cords": CORNERS}]}


@pytest.fixture
def core(house, monkeypatch):  # noqa: F811
    """A house that saved a baseline, running this core as a release the add-on takes, with no add-on yet."""
    house = _with_addon(house, monkeypatch, ADDON_LAB)
    house.lab = house.addons.pop()
    monkeypatch.setattr(pitterpatter, "_CODE_VERSION", "2999.1.1.1")
    run(st.save_layout(house.hass, {"floor": [FLOOR]}))
    house.hass._store_backing[st.STORAGE_KEY_KPI] = json.loads(json.dumps(SAVED))
    entries, house.entry.state = house.hass.config_entries.async_entries, lab.ConfigEntryState.LOADED
    house.hass.config_entries.async_entries = lambda domain, **_kw: entries(domain)
    monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_scanner_directory", lambda _hass: {})
    house.static = []

    async def serve(configs):
        house.static.extend(configs)
    house.hass.http.async_register_static_paths = serve
    house.lab.on_unload = []
    house.lab.async_on_unload = house.lab.on_unload.append
    run(pitterpatter.async_setup_entry(house.hass, house.entry))
    return house


def _ask(hass, name, **msg):
    conn = _Conn()
    run(HANDLERS[name](hass, conn, {"id": 1, "type": name, "name": "before", "hours": 6.0, **msg}))
    return conn


def _nobody_answers(hass):
    return {name for name in HANDLERS if (conn := _ask(hass, name)).results or conn.errors != [(1, "pitterpatter_error", DOWN)]} == set()


def _install(house):  # noqa: F811
    house.addons.append(house.lab)
    _to(house, "LOADED", change="ADDED")
    assert run(lab.async_setup_entry(house.hass, house.lab)) is True


def _stop(house):  # noqa: F811
    while house.lab.on_unload:
        house.lab.on_unload.pop()()


def test_the_code_is_gone_and_the_add_on_has_it():
    assert len(HANDLERS) == 6
    for name in ("advice", "error_map", "kpi", "receiver_report"):
        assert not (Path(pitterpatter.__file__).parent / f"{name}.py").exists() and (_ADDON / f"pitterpatter_lab/{name}.py").exists()


def test_a_house_without_the_add_on_is_told_and_keeps_its_baselines(core):
    assert issues(core.hass)[MOVED]["learn_more_url"] == "https://github.com/davidcoulson/pitterpatter-lab"
    assert _nobody_answers(core.hass)
    conn = _Conn()
    run(ws.ws_layout_save(core.hass, conn, {"id": 2, "type": "pitterpatter/layout/save", "layout": {"floor": [{**FLOOR, "scale": 90.0}]}}))
    assert conn.results and not conn.errors
    run(pitterpatter.async_unload_entry(core.hass, core.entry))
    core.hass.data.pop("pitterpatter")
    run(pitterpatter.async_setup_entry(core.hass, core.entry))   # a restart
    assert core.hass._store_backing[st.STORAGE_KEY_KPI] == SAVED and st.STORAGE_KEY_KPI not in {key for key, _ in core.hass._store_saves}
    assert MOVED in issues(core.hass)


def test_the_add_on_a_week_later_answers_with_the_old_baselines(core):
    _install(core)
    assert MOVED not in issues(core.hass) and core.reloads == [] and core.static, "its pages are served"
    assert set(api._registered(core.hass, "commands")) == set(HANDLERS)
    (_, payload), = _ask(core.hass, "pitterpatter/kpi/baselines").results
    assert [(b["name"], b["summary"]) for b in payload["baselines"]] == [("before", {"pitterpatter_room": {"changes_per_thing_hour": 1.0}})]
    (_, advice), = _ask(core.hass, "pitterpatter/advice").results
    assert [r["room"] for r in advice["rooms"]] == ["Hall"] and "F" in advice["maps"]
    assert _ask(core.hass, "pitterpatter/receiver_report").results == [(1, {"hours": 6.0, "rows": [], "silent": []})]
    assert _ask(core.hass, "pitterpatter/kpi").results[0][1]["entities"] == {}
    assert _ask(core.hass, "pitterpatter/kpi/baseline/delete").results == [(1, {"deleted": "before"})]
    assert core.hass._store_backing[st.STORAGE_KEY_KPI] == {}


def test_an_add_on_that_is_not_running_and_one_that_is_removed(core):
    _install(core)
    _stop(core)
    assert _nobody_answers(core.hass)
    _to(core, "NOT_LOADED", disabled_by="user")
    assert _nobody_answers(core.hass) and MOVED not in issues(core.hass), "the notice for a stopped add-on is another"
    core.addons.clear()
    _to(core, "NOT_LOADED", change="REMOVED", entry=core.lab)
    assert _nobody_answers(core.hass) and MOVED in issues(core.hass)
    assert core.hass._store_backing[st.STORAGE_KEY_KPI] == SAVED


def test_a_reload_of_the_code_keeps_the_add_on_s_lock_and_commands(core):
    _install(core)
    lock = lab.stability._lock(core.hass)
    core.hass.data["pitterpatter"]["_kpi_store"] = object()   # what a version with the baselines kept
    run(pitterpatter._reset_runtime_state(core.hass))
    assert "pitterpatter" not in core.hass.data and lab.stability._lock(core.hass) is lock
    run(pitterpatter.async_setup_entry(core.hass, core.entry))
    assert _ask(core.hass, "pitterpatter/kpi/baselines").results


def test_a_cycle_places_the_house_s_things_without_the_add_on(tmp_path, monkeypatch):
    async def live():
        hass, _bermuda, _asked = await cycle_house.open_house(tmp_path, monkeypatch)
        hass._store_backing[st.STORAGE_KEY_KPI] = SAVED
        await cycle_house.start(hass)
        assert not await pitterpatter._cycle_once(hass)
        return {row["ent"] for row in pitterpatter.apitricords}
    assert "phone" in asyncio.run(live())

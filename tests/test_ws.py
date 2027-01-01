"""Websocket commands behind the rebuilt panel (pitterpatter/ws.py)."""
import asyncio
import json
import sys
import types

import pytest

import pitterpatter
from pitterpatter import ws
from pitterpatter import storage as st

from conftest import make_hass


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class _Conn:
    def __init__(self):
        self.results = []
        self.errors = []
        self.user = types.SimpleNamespace(is_admin=True)

    def send_result(self, msg_id, result=None):
        self.results.append((msg_id, result))

    def send_error(self, msg_id, code, message):
        self.errors.append((msg_id, code, message))


def _hass_with_layout(tmp_path, layout=None):
    hass = make_hass(tmp_path)
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [])
    hass.data["pitterpatter"] = {}
    if layout is not None:
        run(st.save_layout(hass, layout))
    else:
        run(st.load_layout(hass))
    return hass


def tuning_page(hass):
    """The Tuning page as it is drawn now: the settings as pitterpatter/layout/get gives them, and what is stored."""
    return ws._tuning_spec_json(pitterpatter.TUNING_SPEC), dict(st.get_layout(hass).get("tuning") or {})


async def tuning_page_sends(hass, page, changed=None):
    """Apply on that page with these values changed, or Restore defaults: as pitterpatter-health.js sends it
    (tests/frontend/tuning-page.test.mjs holds it to that). The settings stored after it."""
    spec, stored = page
    msg = {"id": 2, "type": "pitterpatter/tuning/set", "reset": True, "shown": list(spec)}
    if changed is not None:
        values = {**stored, **changed}
        msg |= {"keep_maps": True, "settings": {k: v for k, v in values.items() if k in spec and spec[k]["type"] != "map" and v != spec[k]["default"]}}
    conn = _Conn()
    await ws.ws_tuning_set(hass, conn, msg)
    assert conn.errors == [], conn.errors
    return st.get_layout(hass).get("tuning")


def _layout():
    return {"floor": [{"name": "F", "scale": 100.0, "receivers": [{"entity_id": "r0", "cords": {"x": 0, "y": 0}}],
                       "zones": [], "subzones": []}], "tuning": {"zone_switch_secs": 30}}


def test_layout_get_reports_layout_maps_and_tuning_spec(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    maps = tmp_path / "pitterpatter_maps"
    maps.mkdir(parents=True)
    (maps / "F.png").write_bytes(b"png")
    (maps / "notes.txt").write_text("x")
    conn = _Conn()
    run(ws.ws_layout_get(hass, conn, {"id": 1, "type": "pitterpatter/layout/get"}))
    _id, result = conn.results[0]
    assert result["layout"]["floor"][0]["name"] == "F"
    assert result["maps"] == ["F.png"]
    assert result["tuning_spec"]["zone_switch_secs"]["type"] == "float"
    assert result["tuning_spec"]["position_estimator"]["choices"] == ["geometric", "fingerprint", "fused"]
    assert result["entities"] == [] and result["features"] == []
    # Installed (on disk) and running (loaded at start-up) are both reported,
    # so the panel can tell "restart Home Assistant" from "reload the page".
    assert result["running_version"] == ws.RUNNING_VERSION


# Stands in for a Bermuda device id; a phone's or a watch's is the key that identifies it anywhere.
_DEVICE_ID = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"


def _layout_with_ids():
    return {**_layout(), "thing_ids": {"davids_iphone": _DEVICE_ID}, "thing_names": {"davids_iphone": "Phone"}}


def test_layout_get_never_sends_the_device_ids(tmp_path):
    """thing_ids remembers which Bermuda device each thing is. No page reads it, and any signed-in user may
    ask for the layout, so it stays on the server."""
    hass = _hass_with_layout(tmp_path, _layout_with_ids())
    conn = _Conn()
    run(ws.ws_layout_get(hass, conn, {"id": 1, "type": "pitterpatter/layout/get"}))
    sent = conn.results[0][1]
    assert "thing_ids" not in sent["layout"] and _DEVICE_ID not in json.dumps(sent, default=str)
    assert sent["layout"]["thing_names"] == {"davids_iphone": "Phone"}, "the other thing tables still go"
    assert st.get_layout(hass)["thing_ids"] == {"davids_iphone": _DEVICE_ID}, "the stored layout keeps them"


def test_saving_the_copy_the_panel_was_sent_keeps_the_device_ids(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout_with_ids())
    conn = _Conn()
    run(ws.ws_layout_get(hass, conn, {"id": 1, "type": "pitterpatter/layout/get"}))
    copy = json.loads(json.dumps(conn.results[0][1]["layout"]))
    assert "thing_ids" not in copy
    run(ws.ws_layout_save(hass, conn, {"id": 2, "type": "pitterpatter/layout/save", "layout": copy}))
    assert not conn.errors, conn.errors
    assert st.get_layout(hass)["thing_ids"] == {"davids_iphone": _DEVICE_ID}


def test_no_command_open_to_every_user_sends_a_device_id(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout_with_ids())
    hass.config.components = set()
    hass.states.get = lambda entity_id: None
    fields = {"ws_thing_readings": {"entity": "davids_iphone"}, "ws_feedback_get": {"things": ["davids_iphone"], "classes": []},
              "ws_proxy_info": {"proxy": "r0"}, "ws_history_timeline": {"entity": "davids_iphone"}}
    open_ = [f for f in ws.COMMANDS if not getattr(f, "_ws_admin", False)]
    assert len(open_) >= 5
    for handler in open_:
        conn = _Conn()
        run(handler(hass, conn, {"id": 1, "type": "x", **fields.get(handler.__name__, {})}))
        assert conn.results or conn.errors, handler.__name__
        assert _DEVICE_ID not in json.dumps([conn.results, conn.errors], default=str), handler.__name__


def test_layout_get_gives_each_proxy_its_wifi_mac(tmp_path, monkeypatch):
    """The Edit page's Find box matches a proxy by its Wi-Fi MAC as well as its Bluetooth address."""
    hass = _hass_with_layout(tmp_path, _layout())
    monkeypatch.setattr(ws.bermuda_source, "async_get_scanner_directory", lambda h: {
        "aa:bb:cc:dd:ee:01": {"slug": "hall", "name": "Hall", "address_wifi_mac": "aa:bb:cc:dd:ee:00"}})
    conn = _Conn()
    run(ws.ws_layout_get(hass, conn, {"id": 1, "type": "pitterpatter/layout/get"}))
    assert conn.results[0][1]["scanners"]["aa:bb:cc:dd:ee:01"]["wifi_mac"] == "aa:bb:cc:dd:ee:00"


def test_layout_save_validates_then_persists(tmp_path):
    hass = _hass_with_layout(tmp_path)
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 2, "type": "pitterpatter/layout/save", "layout": {"floor": "nope"}}))
    assert conn.errors and "floor" in conn.errors[0][2]
    run(ws.ws_layout_save(hass, conn, {"id": 3, "type": "pitterpatter/layout/save", "layout": _layout()}))
    assert conn.results[-1][1]["version"] >= 1
    assert st.get_layout(hass)["floor"][0]["name"] == "F"


def test_layout_save_clips_each_spot_to_its_one_room(tmp_path):
    hass = _hass_with_layout(tmp_path)
    layout = _layout()
    square = lambda x0, x1: [{"x": x0, "y": 0}, {"x": x1, "y": 0}, {"x": x1, "y": 100}, {"x": x0, "y": 100}]  # noqa: E731
    layout["floor"][0]["zones"] = [{"zone_id": "gr", "entity_id": "Great Room", "poly": True, "cords": square(0, 400)}]
    layout["floor"][0]["subzones"] = [{"sub_zone_id": "c", "entity_id": "Couch", "parent": "gr", "poly": True,
                                       "cords": square(300, 500)}]
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 3, "type": "pitterpatter/layout/save", "layout": layout}))
    assert conn.results[-1][1]["confined"] == ["Couch"]
    xs = {c["x"] for c in st.get_layout(hass)["floor"][0]["subzones"][0]["cords"]}
    assert xs == {300, 400}


def test_the_panels_apply_with_a_stored_removed_setting_succeeds(tmp_path):
    """The Tuning page sends every stored key back (pitterpatter-health.js _saveTuning): one that is no longer a setting too."""
    hass = _hass_with_layout(tmp_path, _layout())
    hass.data["pitterpatter"]["layout"]["tuning"] = {"zone_cross_secs": 4, "zone_circle_exit_secs": 45, "zone_switch_secs": 30}   # as an older store holds it
    conn = _Conn()
    run(ws.ws_tuning_set(hass, conn, {"id": 4, "type": "pitterpatter/tuning/set", "settings": {"zone_cross_secs": 4, "zone_circle_exit_secs": 45, "zone_switch_secs": 30},
                                      "reset": True, "keep_maps": True}))
    assert not conn.errors and conn.results[-1][1]["tuning"] == {"zone_switch_secs": 30}
    assert st.get_layout(hass)["tuning"] == {"zone_switch_secs": 30}


def test_tuning_set_and_thing_tune_write_the_layout(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    run(ws.ws_tuning_set(hass, conn, {"id": 4, "type": "pitterpatter/tuning/set", "settings": {"position_estimator": "fused"}}))
    assert conn.results[-1][1]["tuning"] == {"zone_switch_secs": 30, "position_estimator": "fused"}
    run(ws.ws_tuning_set(hass, conn, {"id": 5, "type": "pitterpatter/tuning/set", "settings": {"nope": 1}}))
    assert "unknown tuning key" in conn.errors[-1][2]
    run(ws.ws_thing_tune(hass, conn, {"id": 6, "type": "pitterpatter/thing/tune", "entity": "fry",
                                        "ref_offset_db": 3.0, "height": 0.3, "icon": "/local/pitterpatter_icons/cat.png"}))
    layout = st.get_layout(hass)
    assert layout["thing_ref_offsets"] == {"fry": 3.0} and layout["thing_heights"] == {"fry": 0.3}
    assert layout["thing_icons"] == {"fry": "/local/pitterpatter_icons/cat.png"}
    run(ws.ws_thing_tune(hass, conn, {"id": 7, "type": "pitterpatter/thing/tune", "entity": "fry", "ref_offset_db": None, "height": None}))
    layout = st.get_layout(hass)
    assert layout["thing_ref_offsets"] == {} and layout["thing_heights"] == {}
    run(ws.ws_thing_tune(hass, conn, {"id": 8, "type": "pitterpatter/thing/tune", "entity": "fry", "height": 9.0}))
    assert "height" in conn.errors[-1][2]


def test_bermuda_commands_pass_through_the_management_api(tmp_path, monkeypatch):
    hass = _hass_with_layout(tmp_path)
    calls = []
    api = types.ModuleType("custom_components.bermuda.api")
    api.SNAPSHOT_VERSION = 1
    api.SNAPSHOT_FEATURES = frozenset({"device_management", "tracked_devices", "tile_identity"})
    api.async_get_tile_identities = lambda _h: {"cafe01": {"uid": "cafe01", "addresses": ["aa"], "tile_id": None}}

    async def bind_tile(_h, tile_id, uid):
        if uid == "taken":
            raise ValueError("Tile ID taken is already declared as tile_x")
        calls.append(("bind", tile_id, uid))
        return {"tile_id": tile_id, "uid": uid, "address": "aa"}

    api.async_bind_tile = bind_tile
    api.async_get_advert_snapshot = lambda *a, **k: None
    api.async_get_coordinator = lambda _h: types.SimpleNamespace(tile_manager=types.SimpleNamespace(diagnostics=lambda: {"handovers": 2}))
    api.async_get_device_candidates = lambda _h, **kw: [{"address": "aa", "config_value": "AA"}]
    api.async_get_tracked_devices = lambda _h: {"aa": {"name": "A"}}

    async def set_tracked(_h, add=(), remove=()):
        calls.append(("track", list(add), list(remove)))
        return ["AA"]

    api.async_set_tracked_devices = set_tracked
    api.async_get_findmy_accessories = lambda _h: []
    api.async_get_options = lambda _h: {"ref_power": -55}

    async def set_options(_h, changes):
        if "bad" in changes:
            raise ValueError("not a managed option: bad")
        return {"ref_power": changes.get("ref_power", -55)}

    api.async_set_options = set_options
    pkg = types.ModuleType("custom_components.bermuda"); pkg.api = api
    parent = sys.modules.get("custom_components") or types.ModuleType("custom_components"); parent.bermuda = pkg
    monkeypatch.setitem(sys.modules, "custom_components", parent)
    monkeypatch.setitem(sys.modules, "custom_components.bermuda", pkg)
    monkeypatch.setitem(sys.modules, "custom_components.bermuda.api", api)

    conn = _Conn()
    run(ws.ws_bermuda_candidates(hass, conn, {"id": 1, "type": "pitterpatter/bermuda/candidates"}))
    assert conn.results[-1][1]["candidates"][0]["config_value"] == "AA"
    run(ws.ws_bermuda_track(hass, conn, {"id": 2, "type": "pitterpatter/bermuda/track", "add": ["aa"], "remove": []}))
    assert calls == [("track", ["aa"], [])] and conn.results[-1][1]["configured_devices"] == ["AA"]
    # Untracking takes the device's PitterPatter sensors and device with it, resolved
    # from the address the Things page sends to the slug the sensors carry.
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    api.async_get_tracked_devices = lambda _h: {"aa": {"name": "A", "slug": "phone"}, "bb": {"name": "B", "slug": "watch"}}
    for slug in ("phone", "watch"):
        dr.async_get(hass).add({("pitterpatter", slug)}, device_id=f"dev_{slug}")
        for suffix in ("pitterpatter_room", "pitterpatter_floor", "pitterpatter_nearest_room", "pitterpatter_spot"):
            er.async_get(hass).add(f"sensor.{slug}_{suffix}", unique_id=f"{suffix}_{slug}", device_id=f"dev_{slug}")
    run(ws.ws_bermuda_track(hass, conn, {"id": 20, "type": "pitterpatter/bermuda/track", "add": [], "remove": ["AA"]}))
    assert calls[-1] == ("track", [], ["AA"])
    assert not any(e.startswith("sensor.phone_") for e in er.async_get(hass).entities)
    assert dr.async_get(hass).async_get_device(identifiers={("pitterpatter", "phone")}) is None
    assert sum(e.startswith("sensor.watch_") for e in er.async_get(hass).entities) == 4
    run(ws.ws_bermuda_options_set(hass, conn, {"id": 3, "type": "pitterpatter/bermuda/options/set", "options": {"bad": 1}}))
    assert "managed option" in conn.errors[-1][2]
    run(ws.ws_bermuda_tiles(hass, conn, {"id": 4, "type": "pitterpatter/bermuda/tiles"}))
    assert conn.results[-1][1]["tiles"] == {"handovers": 2}
    run(ws.ws_bermuda_tile_identities(hass, conn, {"id": 5, "type": "pitterpatter/bermuda/tile_identities"}))
    assert conn.results[-1][1]["identities"]["cafe01"]["addresses"] == ["aa"]
    run(ws.ws_bermuda_tile_bind(hass, conn, {"id": 6, "type": "pitterpatter/bermuda/tile/bind", "tile_id": "tile_1", "uid": "cafe01"}))
    assert calls[-1] == ("bind", "tile_1", "cafe01") and conn.results[-1][1]["address"] == "aa"
    run(ws.ws_bermuda_tile_bind(hass, conn, {"id": 7, "type": "pitterpatter/bermuda/tile/bind", "tile_id": "tile_1", "uid": "taken"}))
    assert "already declared" in conn.errors[-1][2]


def test_bermuda_commands_explain_a_missing_api(tmp_path, monkeypatch):
    hass = _hass_with_layout(tmp_path)
    monkeypatch.setitem(sys.modules, "custom_components.bermuda.api", None)
    conn = _Conn()
    run(ws.ws_bermuda_candidates(hass, conn, {"id": 1, "type": "pitterpatter/bermuda/candidates"}))
    assert "update Bermuda" in conn.errors[-1][2]


def test_scanner_ranging_passes_through_and_explains_a_missing_api(tmp_path, monkeypatch):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    payload = {"stamp": 1.0, "scanners": {"aa": {"bb": {"distance": 3.2, "age": 1.0}}}}
    monkeypatch.setattr(ws.bermuda_source, "async_get_scanner_ranging", lambda hass, max_age=None: payload)
    run(ws.ws_bermuda_scanner_ranging(hass, conn, {"id": 1, "type": "pitterpatter/bermuda/scanner_ranging", "max_age": 30}))
    assert conn.results[-1][1] == payload
    monkeypatch.setattr(ws.bermuda_source, "async_get_scanner_ranging", lambda hass, max_age=None: None)
    run(ws.ws_bermuda_scanner_ranging(hass, conn, {"id": 2, "type": "pitterpatter/bermuda/scanner_ranging"}))
    assert "scanner_ranging" in conn.errors[-1][2]


def test_thing_names_come_from_bermuda_tidied_and_user_renames_win(tmp_path, monkeypatch):
    hass = _hass_with_layout(tmp_path, _layout())
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_devices", lambda _h: {
        "aa": {"slug": "fry", "name": "Fry"},
        "bb": {"slug": "private_ble_device_alex_s_phone", "name": "Private BLE Device Alex's Phone"},
        "cc": {"slug": "private_ble_jamie_watch", "name": "Private BLE Jamie Watch"},
    })
    names = ws._thing_names(hass, ["fry", "private_ble_device_alex_s_phone", "private_ble_jamie_watch"])
    assert names == {"fry": "Fry", "private_ble_device_alex_s_phone": "Alex's Phone", "private_ble_jamie_watch": "Jamie Watch"}
    assert ws._tidy_device_name("Private BLE Device ").strip()   # a prefix alone never tidies to nothing
    assert ws._tidy_device_name("Fry") == "Fry"


def test_pin_health_names_the_pin_that_drags_its_neighbours(tmp_path, monkeypatch):
    import math
    import time as _time
    from pitterpatter import truth
    pts = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
    layout = {"floor": [{"name": "F", "scale": 100.0, "receivers": [{"entity_id": f"r{i}", "cords": {"x": x, "y": y}} for i, (x, y) in enumerate(pts)],
                         "zones": [], "subzones": []}], "thing_fp_weights": {"phone": 1.0}}
    hass = _hass_with_layout(tmp_path, layout)
    hass.async_add_executor_job = lambda fn, *a: asyncio.sleep(0, result=fn(*a))
    buf = truth.Buffer()
    monkeypatch.setattr(pitterpatter, "_truth_buffer", buf)
    conn, start = _Conn(), _time.time() - 100
    weighted = [(px, py, math.hypot(px - 500, py - 500), 1.0, math.hypot(px - 500, py - 500)) for px, py in pts]
    # The phone never leaves the middle of the floor. It is pinned there, then 2.8 m off, then there again.
    for n, (x, y) in enumerate([(500.0, 500.0), (700.0, 700.0), (500.0, 500.0)]):
        for i in range(4):
            buf.remember("phone", [{"floor": "F", "weighted": weighted, "bounds": (-100, -100, 1100, 1100), "min_wr": 50.0, "scale": 100.0}],
                         {"a": 5.0, "b": 5.0}, 1.0, "fingerprint", now=start + n * 10 + i)
        run(ws.ws_truth_mark(hass, conn, {"id": n, "type": "pitterpatter/truth/mark", "entity": "phone", "floor": "F", "x": x, "y": y, "window_secs": 300}))
    assert not conn.errors, conn.errors
    assert [m["id"] for m in pitterpatter._truth_marks] == [1, 2, 3]      # the same point from new cycles is a new pin
    run(ws.ws_truth_health(hass, conn, {"id": 9, "type": "pitterpatter/truth/health"}))
    health = conn.results[-1][1]
    # Pins 1 and 3 each land 1.4 m off with pin 2 among their matches and on the spot without it.
    assert [(p["id"], p["reasons"], p["hurts"], p["helps"], p["used_by"]) for p in health["pins"]] == [(2, ["hurts"], 2, 0, 2)]
    assert 1.3 < health["pins"][0]["net_m"] < 1.5 and health["checked"] == 3 and health["gaps"] == []
    pitterpatter._set_truth_marks([])


def test_truth_marks_are_recorded_evaluated_listed_applied_and_deleted(tmp_path, monkeypatch):
    import math
    from pitterpatter import truth
    layout = {"floor": [{"name": "F", "scale": 100.0, "receivers": [{"entity_id": f"r{i}", "cords": {"x": x, "y": y}} for i, (x, y) in enumerate([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])],
                         "zones": [{"entity_id": "Room", "cords": [{"x": 300, "y": 300}, {"x": 700, "y": 300}, {"x": 700, "y": 700}, {"x": 300, "y": 700}]}], "subzones": []}]}
    hass = _hass_with_layout(tmp_path, layout)
    hass.async_add_executor_job = lambda fn, *a: asyncio.sleep(0, result=fn(*a))
    buf = truth.Buffer()
    monkeypatch.setattr(pitterpatter, "_truth_buffer", buf)
    pts = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
    for i in range(4):
        weighted = [(px, py, math.hypot(px - 500, py - 500), 1.0, math.hypot(px - 500, py - 500)) for px, py in pts]
        buf.remember("phone", [{"floor": "F", "weighted": weighted, "bounds": (-100, -100, 1100, 1100), "min_wr": 50.0, "scale": 100.0}], {"a": 1.0}, 1.0, "geometric")
    conn = _Conn()
    run(ws.ws_truth_mark(hass, conn, {"id": 1, "type": "pitterpatter/truth/mark", "entity": "phone", "floor": "F", "x": 500.0, "y": 500.0, "window_secs": 300}))
    assert not conn.errors, conn.errors
    result = conn.results[-1][1]
    assert result["mark"]["id"] == 1 and result["mark"]["samples"] == 4
    assert result["rows"][0]["estimator"] == "geometric" and result["rows"][0]["mean_m"] < 0.2 and result["rows"][0]["room_ok"] == 1.0
    run(ws.ws_truth_mark(hass, conn, {"id": 2, "type": "pitterpatter/truth/mark", "entity": "ghost", "floor": "F", "x": 1, "y": 1, "window_secs": 300}))
    assert conn.errors and "cycle" in conn.errors[-1][2]
    run(ws.ws_truth_list(hass, conn, {"id": 3, "type": "pitterpatter/truth/list", "entity": "phone"}))
    assert [m["id"] for m in conn.results[-1][1]["marks"]] == [1] and "samples" in conn.results[-1][1]["marks"][0]
    # The same pin submitted again from the same cycles is that pin; a copy would take every match slot.
    run(ws.ws_truth_mark(hass, conn, {"id": 40, "type": "pitterpatter/truth/mark", "entity": "phone", "floor": "F", "x": 500.0, "y": 500.0, "window_secs": 300}))
    assert conn.results[-1][1]["mark"]["id"] == 1 and [m["id"] for m in pitterpatter._truth_marks] == [1]
    # Pin health: one pin, nothing to flag; three hours resting 2.1 m from it is a place without a pin.
    import time as _time
    hist, now = pitterpatter.get_position_history(hass), _time.time()
    for dt in range(-3 * 3600, 1, 60):
        hist.record("phone", now + dt, 3.5, 3.5, "F", 100.0, "Room", None)
    run(ws.ws_truth_health(hass, conn, {"id": 41, "type": "pitterpatter/truth/health"}))
    health = conn.results[-1][1]
    assert health["pins"] == [] and health["checked"] == 1 and 2.9 < health["history_hours"] < 3.1
    assert [(g["entity"], g["room"], g["hours"], g["nearest_pin_m"]) for g in health["gaps"]] == [("phone", "Room", 3.0, 2.1)]
    run(ws.ws_truth_evaluate(hass, conn, {"id": 4, "type": "pitterpatter/truth/evaluate"}))
    summary = conn.results[-1][1]
    assert summary["things"]["phone"]["marks"] == 1 and summary["things"]["phone"]["mean_m"] < 0.2
    run(ws.ws_truth_apply(hass, conn, {"id": 5, "type": "pitterpatter/truth/apply", "entity": "phone", "weight": 0.25, "gain": 1.4}))
    applied = conn.results[-1][1]
    assert applied["fp_weight"] == 0.25 and applied["estimator"] == "fused" and abs(applied["thing_gain"] - 1.4) < 1e-6
    saved = st.get_layout(hass)
    assert saved["thing_fp_weights"]["phone"] == 0.25 and saved["thing_fp_gains"]["phone"] == 1.4
    run(ws.ws_thing_tune(hass, conn, {"id": 6, "type": "pitterpatter/thing/tune", "entity": "phone", "fp_weight": None}))
    assert "phone" not in st.get_layout(hass)["thing_fp_weights"]
    run(ws.ws_thing_tune(hass, conn, {"id": 7, "type": "pitterpatter/thing/tune", "entity": "phone", "fp_weight": 1.5}))
    assert conn.errors[-1][2].startswith("fp_weight")
    run(ws.ws_truth_evaluate(hass, conn, {"id": 8, "type": "pitterpatter/truth/evaluate", "mark_id": 1}))
    assert conn.results[-1][1]["mark"]["id"] == 1 and len(conn.results[-1][1]["rows"]) >= 1
    run(ws.ws_truth_delete(hass, conn, {"id": 9, "type": "pitterpatter/truth/delete", "mark_id": 1}))
    assert conn.results[-1][1]["removed"] == 1 and pitterpatter._truth_marks == []


def test_a_pin_reload_walks_the_samples_off_the_event_loop(tmp_path, monkeypatch):
    """Reading the pins back and rebuilding their references took most of a second on the loop."""
    import threading
    from pitterpatter import storage, truth
    layout = {"floor": [{"name": "F", "scale": 100.0, "receivers": [{"entity_id": "r0", "address": "aa", "cords": {"x": 0, "y": 0}}]}]}
    hass = _hass_with_layout(tmp_path, layout)
    sample = {"t": 1.0, "gain": 1.0, "thing_vec": {"aa": 2.0, "bb": 3.0}, "floors": {}}
    mark = {"id": 1, "entity": "phone", "floor": "F", "x": 1.0, "y": 1.0, "samples": [sample, sample]}
    run(storage.save_truth(hass, {"marks": [mark], "next_id": 2}))
    hass.async_add_executor_job = asyncio.to_thread
    on_loop = []
    for mod, name in ((truth, "rebase"), (storage, "rename_thing_keys")):
        real = getattr(mod, name)

        def spy(*a, _real=real, _name=name):
            if threading.current_thread() is threading.main_thread():
                on_loop.append(_name)
            return _real(*a)

        monkeypatch.setattr(mod, name, spy)
    conn = _Conn()
    try:
        run(ws.ws_truth_keep(hass, conn, {"id": 1, "type": "pitterpatter/truth/keep", "mark_id": 1, "keep": True}))
        assert not conn.errors, conn.errors
        refs = pitterpatter._all_mark_refs(pitterpatter.get_layout(hass))   # the next cycle
        assert [r["slug"] for r in refs] == ["mark:1"] and refs[0]["vector"] == {"aa": 2.0, "bb": 3.0}
    finally:
        pitterpatter._set_truth_marks([])
    assert on_loop == []


@pytest.mark.parametrize("error", [ValueError("a bad pin"), asyncio.CancelledError()], ids=["fails", "cancelled"])
def test_pins_that_were_saved_are_the_ones_used_when_their_rebuild_stops(tmp_path, monkeypatch, error):
    """The file has the new pins by then: the matcher must not go on with the old ones."""
    hass = _hass_with_layout(tmp_path, {"floor": [{"name": "F", "scale": 100.0, "receivers": []}]})

    def stop(*_a):
        raise error

    monkeypatch.setattr(pitterpatter, "_build_mark_refs", stop)
    try:
        pitterpatter._set_truth_marks([{"id": 1}, {"id": 2}])
        with pytest.raises(type(error)):
            run(pitterpatter._replace_truth_marks(hass, [{"id": 2}]))
        assert pitterpatter._truth_marks == [{"id": 2}] and pitterpatter._mark_ref_cache["key"] is None
    finally:
        pitterpatter._set_truth_marks([])


def test_two_reads_of_the_pins_at_once_do_not_share_them(tmp_path, monkeypatch):
    """Home Assistant's Store hands overlapping loads one object, and the rename and the callers change it."""
    from pitterpatter import storage
    hass = _hass_with_layout(tmp_path, {"floor": []})
    run(storage.save_truth(hass, {"marks": [{"id": 1}], "next_id": 2}))
    store = storage._truth_store(hass)
    real, loading = store.async_load, []

    async def shared():
        if not loading:
            loading.append(asyncio.ensure_future(real()))
        data = await loading[0]
        await asyncio.sleep(0)
        loading.clear()
        return data

    monkeypatch.setattr(store, "async_load", shared)

    async def both():
        return await asyncio.gather(storage.load_truth(hass), storage.load_truth(hass))

    a, b = run(both())
    assert a == b and a is not b


def test_a_start_waits_for_a_pin_change_in_progress(tmp_path, monkeypatch):
    """Read without the lock, the older pins could replace the ones just saved."""
    hass = _hass_with_layout(tmp_path, {"floor": []})
    held = []

    async def load(_hass):
        held.append(pitterpatter.TRUTH_LOCK.locked())
        raise ValueError("enough")

    monkeypatch.setattr(pitterpatter, "load_truth", load)
    run(pitterpatter._start_engine(hass))
    assert held == [True]


def test_every_websocket_handler_is_registered():
    handlers = {name for name in dir(ws) if name.startswith("ws_")}
    registered = {fn.__name__ for fn in ws.COMMANDS}
    assert handlers <= registered, sorted(handlers - registered)


def test_thing_colour_is_validated_and_stored(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "fry", "color": "#6D4C41"}))
    assert st.get_layout(hass)["thing_colors"]["fry"] == "#6d4c41" and conn.results[-1][1]["color"] == "#6d4c41"
    run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "fry", "color": "brown"}))
    assert conn.errors[-1][2].startswith("color")
    run(ws.ws_thing_tune(hass, conn, {"id": 3, "type": "pitterpatter/thing/tune", "entity": "fry", "color": None}))
    assert "fry" not in st.get_layout(hass)["thing_colors"]


def test_layout_save_keeps_what_the_server_owns(tmp_path):
    """A Save from the Edit page merges its floors into the current layout: tuning,
    thing settings, calibration stamps and per-proxy corrections survive."""
    current = {
        "floor": [{"name": "F", "scale": 100.0, "zones": [], "subzones": [],
                   "calibration": {"applied_at": "t0", "auto": True},
                   "receivers": [{"entity_id": "r0", "cords": {"x": 0, "y": 0}, "correction": 0.9},
                                 {"entity_id": "gone", "cords": {"x": 9, "y": 9}, "correction": 1.2}]}],
        "tuning": {"zone_switch_secs": 45}, "thing_colors": {"willow": "#6d4c41"}, "auto_calibration": True,
    }
    hass = _hass_with_layout(tmp_path, current)
    editor_copy = {  # cloned before the colour and the corrections existed, receiver moved, one added, one deleted
        "floor": [{"name": "F", "scale": 100.0, "zones": [{"zone_id": "z", "entity_id": "Hall", "poly": True, "cords": [{"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1}]}], "subzones": [],
                   "receivers": [{"entity_id": "r0", "cords": {"x": 50, "y": 60}, "height": 1.5, "correction": 0.5},
                                 {"entity_id": "new", "cords": {"x": 1, "y": 2}}]}],
        "tuning": {}, "thing_colors": {},
    }
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 9, "type": "pitterpatter/layout/save", "layout": editor_copy}))
    assert conn.results and not conn.errors
    saved = st.get_layout(hass)
    assert saved["tuning"] == {"zone_switch_secs": 45} and saved["thing_colors"] == {"willow": "#6d4c41"} and saved["auto_calibration"] is True
    floor = saved["floor"][0]
    assert floor["calibration"] == {"applied_at": "t0", "auto": True}
    assert [z["entity_id"] for z in floor["zones"]] == ["Hall"]
    recs = {r["entity_id"]: r for r in floor["receivers"]}
    assert set(recs) == {"r0", "new"}                       # the editor decides which proxies exist and where
    assert recs["r0"]["cords"] == {"x": 50, "y": 60} and recs["r0"]["height"] == 1.5
    assert recs["r0"]["correction"] == 0.9                  # the server's correction, not the editor's stale copy
    assert "correction" not in recs["new"]


def test_a_proxy_out_of_calibration_owns_its_correction_through_a_save(tmp_path):
    """The server owns corrections so a stale editor cannot undo calibration -
    but a proxy switched out of calibration is the exception, or its number
    could be looked at and never changed. The laundry tablet, 2026-09-22."""
    current = {"floor": [{"name": "F", "scale": 100.0, "zones": [], "subzones": [],
                          "receivers": [{"entity_id": "tablet", "cords": {"x": 0, "y": 0}, "correction": 5.0},
                                        {"entity_id": "r0", "cords": {"x": 1, "y": 1}, "correction": 0.9}]}]}
    hass = _hass_with_layout(tmp_path, current)
    editor = {"floor": [{"name": "F", "scale": 100.0, "zones": [], "subzones": [],
                         "receivers": [{"entity_id": "tablet", "cords": {"x": 0, "y": 0}, "correction": 1.0, "calibrate": False},
                                       {"entity_id": "r0", "cords": {"x": 1, "y": 1}, "correction": 0.5}]}]}
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 9, "type": "pitterpatter/layout/save", "layout": editor}))
    recs = {r["entity_id"]: r for r in st.get_layout(hass)["floor"][0]["receivers"]}
    assert recs["tablet"]["correction"] == 1.0 and recs["tablet"]["calibrate"] is False
    assert recs["r0"]["correction"] == 0.9      # everything else still the server's


def test_layout_save_on_a_fresh_install_takes_the_editor_layout_whole(tmp_path):
    hass = _hass_with_layout(tmp_path)
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 10, "type": "pitterpatter/layout/save", "layout": _layout()}))
    assert st.get_layout(hass)["floor"][0]["receivers"][0]["entity_id"] == "r0"


def test_every_write_and_bermuda_command_requires_admin():
    """Any signed-in user can open a websocket; only administrators may change
    the layout, tuning, things, history or Bermuda, list every address Bermuda
    hears, or read where people have been. The live feed and the layout stay
    open so the Live page and the dashboard map card work for everyone."""
    admin = {f.__name__ for f in ws.COMMANDS if getattr(f, "_ws_admin", False)}
    open_ = {f.__name__ for f in ws.COMMANDS if not getattr(f, "_ws_admin", False)}
    assert {"ws_layout_save", "ws_tuning_set", "ws_thing_tune", "ws_truth_mark", "ws_truth_delete",
            "ws_truth_apply", "ws_history_clear", "ws_calibration_action", "ws_adjust_zones",
            "ws_kpi_baseline_save", "ws_kpi_baseline_delete"} <= admin
    assert not any(name.startswith("ws_bermuda_") for name in open_)
    assert {"ws_history_get", "ws_history_index", "ws_truth_list"} <= admin
    assert "ws_history_timeline" in open_   # one thing's rooms, a day for a non-admin: "Where has X been?"
    assert {"ws_layout_get", "ws_thing_readings", "ws_property", "ws_proxy_info", "ws_beacon_links"} <= open_
    # Heavy jobs and network details: administrators only (the Live page does not call them).
    assert {"ws_selftest", "ws_advice", "ws_floor_bias_map", "ws_calibration_status", "ws_scanner_linking",
            "ws_receivers", "ws_robot_list", "ws_radar_devices", "ws_radar_targets"} <= admin
    # Room-transition history from the recorder: admins only, like history.
    assert {"ws_kpi", "ws_kpi_baselines"} <= admin


def test_a_scanner_is_unplaced_unless_its_address_or_slug_is_on_a_floor_or_it_is_long_gone(tmp_path, monkeypatch):
    from pitterpatter import bermuda_source
    hass = _hass_with_layout(tmp_path, {"floor": [{"name": "F", "receivers": [{"entity_id": "x", "address": "AA:01"}, {"entity_id": "b"}]}]})
    monkeypatch.setattr(bermuda_source, "async_get_scanner_directory", lambda _h: {
        "aa:01": {"slug": "a", "last_seen_age": 3.0}, "aa:02": {"slug": "b", "last_seen_age": 3.0},
        "aa:03": {"slug": "gone", "last_seen_age": 86400.0}, "aa:04": {"slug": "new", "last_seen_age": 3.0}})
    assert ws._unplaced_scanners(hass, st.get_layout(hass)) == [{"slug": "new", "name": "new", "address": "aa:04"}]


def test_ignored_scanners_leave_the_unplaced_lists_and_survive_an_editor_save(tmp_path, monkeypatch):
    from pitterpatter import bermuda_source
    layout = {"floor": [{"name": "F", "scale": 100.0, "subzones": [], "zones": [],
                         "receivers": [{"entity_id": "a", "address": "aa:aa:aa:aa:aa:01", "cords": {"x": 20, "y": 20}}]}]}
    hass = _hass_with_layout(tmp_path, layout)
    monkeypatch.setattr(bermuda_source, "async_get_scanner_directory", lambda _h: {
        "aa:aa:aa:aa:aa:01": {"slug": "a", "name": "A", "last_seen_age": 3.0},
        "cc:cc:cc:cc:cc:03": {"slug": "kiosk", "name": "Kiosk", "last_seen_age": 4.0},
        "dd:dd:dd:dd:dd:04": {"slug": "shed", "name": "Shed", "last_seen_age": 5.0},
    })
    monkeypatch.setattr(bermuda_source, "async_get_scanner_ages", lambda _h: {})
    assert [u["slug"] for u in ws._unplaced_scanners(hass, st.get_layout(hass))] == ["kiosk", "shed"]

    conn = _Conn()
    run(ws.ws_scanner_ignore(hass, conn, {"id": 1, "type": "pitterpatter/scanner/ignore", "address": "CC:CC:CC:CC:CC:03", "ignored": True}))
    assert conn.results[-1][1] == {"ignored": [{"address": "cc:cc:cc:cc:cc:03", "slug": "kiosk", "name": "Kiosk"}]}
    assert st.get_layout(hass)["ignored_scanners"] == ["cc:cc:cc:cc:cc:03"]
    assert [u["slug"] for u in ws._unplaced_scanners(hass, st.get_layout(hass))] == ["shed"]

    run(ws.ws_receivers(hass, conn, {"id": 2, "type": "pitterpatter/receivers"}))
    rx = conn.results[-1][1]
    assert [u["slug"] for u in rx["unplaced"]] == ["shed"] and [u["slug"] for u in rx["ignored"]] == ["kiosk"]

    # The editor owns floor geometry only: a save from it keeps the list.
    run(ws.ws_layout_save(hass, conn, {"id": 3, "type": "pitterpatter/layout/save", "layout": {"floor": st.get_layout(hass)["floor"]}}))
    assert st.get_layout(hass)["ignored_scanners"] == ["cc:cc:cc:cc:cc:03"]

    run(ws.ws_scanner_ignore(hass, conn, {"id": 4, "type": "pitterpatter/scanner/ignore", "address": "cc:cc:cc:cc:cc:03", "ignored": False}))
    assert conn.results[-1][1] == {"ignored": []}
    assert [u["slug"] for u in ws._unplaced_scanners(hass, st.get_layout(hass))] == ["kiosk", "shed"]
    run(ws.ws_scanner_ignore(hass, conn, {"id": 5, "type": "pitterpatter/scanner/ignore", "address": "  ", "ignored": True}))
    assert conn.errors
    assert ws.ignored_scanners({"ignored_scanners": "nope"}) == set() and ws.ignored_scanners(None) == set()
    assert getattr(ws.ws_scanner_ignore, "_ws_admin", False)


def test_a_warning_is_ignored_and_brought_back(tmp_path):
    hass = _hass_with_layout(tmp_path, {"floor": [{"name": "F", "scale": 100.0, "subzones": [], "zones": [], "receivers": []}]})
    conn = _Conn()
    say = lambda i, key, on: run(ws.ws_warning_ignore(hass, conn, {"id": i, "type": "pitterpatter/warning/ignore", "key": key, "ignored": on}))
    say(1, "proxy:kiosk", True)
    assert conn.results[-1][1] == {"ignored": ["proxy:kiosk"]}
    # A save from the editor owns floor geometry only: it keeps the list.
    run(ws.ws_layout_save(hass, conn, {"id": 2, "type": "pitterpatter/layout/save", "layout": {"floor": st.get_layout(hass)["floor"]}}))
    assert st.get_layout(hass)["ignored_warnings"] == ["proxy:kiosk"]
    say(3, "proxy:kiosk", False)
    assert conn.results[-1][1] == {"ignored": []}
    for i, key in ((4, "proxy:"), (5, "restart"), (6, "other:thing")):
        say(i, key, True)
    assert len(conn.errors) == 3 and st.get_layout(hass)["ignored_warnings"] == []
    assert getattr(ws.ws_warning_ignore, "_ws_admin", False)


def _flow_hass(tmp_path, result, *, init_raises=None):
    """A hass whose config-entry flow answers with `result`, recording the calls."""
    hass = _hass_with_layout(tmp_path, _layout())
    calls = []

    async def async_init(domain, context=None):
        calls.append(("init", domain, context))
        if init_raises:
            raise init_raises
        return {"flow_id": "flow1"}

    async def async_configure(flow_id, data):
        calls.append(("configure", flow_id, data))
        return result

    async def async_abort(flow_id):
        calls.append(("abort", flow_id))

    hass.config_entries = types.SimpleNamespace(
        flow=types.SimpleNamespace(async_init=async_init, async_configure=async_configure, async_abort=async_abort))
    hass._flow_calls = calls
    return hass


def test_adding_a_phone_by_irk_drives_the_home_assistant_flow(tmp_path):
    hass = _flow_hass(tmp_path, {"type": "create_entry", "title": "Pixel 9"})
    conn = _Conn()
    run(ws.ws_irk_add(hass, conn, {"id": 1, "type": "pitterpatter/irk/add", "irk": "  irk:aabb  "}))
    assert conn.results[-1][1] == {"title": "Pixel 9", "irk": "irk:aabb"}
    assert hass._flow_calls[0] == ("init", "private_ble_device", {"source": "user"})
    assert hass._flow_calls[1] == ("configure", "flow1", {"irk": "irk:aabb"})
    assert not conn.errors


def test_irk_failures_are_explained_and_the_flow_is_not_left_open(tmp_path):
    for reason, expect in (("irk_not_valid", "32 hex characters"),
                           ("irk_not_found", "near a proxy"),
                           ("bluetooth_not_available", "no Bluetooth scanner"),
                           ("something_else", "something_else")):
        hass = _flow_hass(tmp_path, {"type": "form", "errors": {"irk": reason}})
        conn = _Conn()
        run(ws.ws_irk_add(hass, conn, {"id": 1, "type": "pitterpatter/irk/add", "irk": "aabb"}))
        assert conn.errors, reason
        assert expect in str(conn.errors[-1]), (reason, conn.errors[-1])
        assert ("abort", "flow1") in hass._flow_calls, reason  # no half-open flow left behind

    # An abort (rather than a form) carries its reason in another key.
    hass = _flow_hass(tmp_path, {"type": "abort", "reason": "bluetooth_not_available"})
    conn = _Conn()
    run(ws.ws_irk_add(hass, conn, {"id": 1, "type": "pitterpatter/irk/add", "irk": "aabb"}))
    assert "no Bluetooth scanner" in str(conn.errors[-1])


def test_irk_add_rejects_an_empty_key_and_survives_a_broken_flow(tmp_path):
    hass = _flow_hass(tmp_path, {})
    conn = _Conn()
    run(ws.ws_irk_add(hass, conn, {"id": 1, "type": "pitterpatter/irk/add", "irk": "   "}))
    assert "Paste the key" in str(conn.errors[-1]) and not hass._flow_calls

    hass = _flow_hass(tmp_path, {}, init_raises=RuntimeError("no such integration"))
    conn = _Conn()
    run(ws.ws_irk_add(hass, conn, {"id": 2, "type": "pitterpatter/irk/add", "irk": "aabb"}))
    assert "could not take the key" in str(conn.errors[-1])
    assert getattr(ws.ws_irk_add, "_ws_admin", False)


def test_a_stale_editor_save_cannot_erase_a_bias_field_and_pins_go_through(tmp_path):
    """The bias field is written by its service while the Edit page sits open
    on an older copy. Its Save must not take the field out with it."""
    from pitterpatter import floor_field
    layout = _layout()
    hass = _hass_with_layout(tmp_path, layout)
    stale = st.get_layout_for_edit(hass)                       # what the editor loaded
    fresh = st.get_layout_for_edit(hass)
    fresh["floor"][0]["bias_field"] = floor_field.flat((0, 0, 300, 200), 100.0, value=1.5)
    run(st.save_layout(hass, fresh))                           # ... the service paints meanwhile
    stale["floor"][0]["pins"] = [{"pin_id": "p1", "name": "NW", "cords": {"x": 10, "y": 20}}]
    stale["floor"][0]["elevation"] = 3.66
    conn = _Conn()
    run(ws.ws_layout_save(hass, conn, {"id": 9, "type": "pitterpatter/layout/save", "layout": stale}))
    saved = st.get_layout(hass)["floor"][0]
    assert floor_field.describe(saved)["max"] == 1.5           # the field survived
    assert saved["pins"][0]["name"] == "NW" and saved["elevation"] == 3.66
    # And the editor cannot smuggle a field in either: it does not own the key.
    stale["floor"][0]["bias_field"] = {"cell_m": 1.0, "x0": 0, "y0": 0, "values": [[9.0]]}
    run(ws.ws_layout_save(hass, conn, {"id": 10, "type": "pitterpatter/layout/save", "layout": stale}))
    assert floor_field.describe(st.get_layout(hass)["floor"][0])["max"] == 1.5


def test_registration_grades_a_draft_or_the_stored_layout(tmp_path):
    def floor(name, level, scale, dx):
        pts = {"NW": (0, 0), "NE": (10, 0), "SE": (10, 8)}
        return {"name": name, "level": level, "scale": scale, "receivers": [], "zones": [], "subzones": [],
                "pins": [{"pin_id": f"{name}{k}", "name": k, "cords": {"x": x * scale + dx, "y": y * scale}} for k, (x, y) in pts.items()]}
    hass = _hass_with_layout(tmp_path, {"floor": [floor("G", 0, 100.0, 0), floor("U", 1, 125.0, 40)]})
    conn = _Conn()
    run(ws.ws_registration(hass, conn, {"id": 1, "type": "pitterpatter/registration"}))
    stored = conn.results[-1][1]
    assert stored["reference"] == "G" and stored["floors"]["U"]["ok"] and stored["floors"]["U"]["rms_m"] == 0.0
    assert stored["floors"]["U"]["elevation"] == 3.0
    draft = {"floor": [floor("G", 0, 100.0, 0), floor("U", 1, 125.0, 40)]}
    draft["floor"][1]["pins"][1]["cords"]["x"] += 100          # drag one pin 0.8 m in the unsaved draft
    run(ws.ws_registration(hass, conn, {"id": 2, "type": "pitterpatter/registration", "layout": draft}))
    graded = conn.results[-1][1]["floors"]["U"]
    assert graded["worst"] == "NE" and graded["rms_m"] > 0.2


def test_history_timeline_is_served_for_the_last_hours(tmp_path):
    import time as _time
    hass = _hass_with_layout(tmp_path, _layout())
    h = pitterpatter.get_position_history(hass)
    now = _time.time()
    for dt in range(-7200, -59, 60):                  # heard every minute for two hours
        h.record("cat", now + dt, 1.0, 1.0, "F", 100.0, "Office", "Desk" if dt >= -3600 else None)
    conn = _Conn()
    run(ws.ws_history_timeline(hass, conn, {"id": 1, "type": "pitterpatter/history/timeline", "entity": "cat", "hours": 1.5}))
    result = conn.results[-1][1]
    # 1.5 h back reaches into the "no spot" stretch but not to where the record starts.
    assert [(s["room"], s["spot"]) for s in result["stays"]] == [("Office", None), ("Office", "Desk")]
    assert result["stays"][0]["partial"] is False
    assert result["stays"][1]["start"] == round(now - 3600, 1)
    assert result["last_heard"] == round(now - 60, 1)


def test_a_non_admin_gets_one_things_timeline_for_a_day_at_most(tmp_path, monkeypatch):
    import time as _time
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_device_prefixes", lambda _h: {"cat"})
    hass = _hass_with_layout(tmp_path, _layout())
    h = pitterpatter.get_position_history(hass)
    now = _time.time()
    for dt in range(-30 * 3600, -59, 600):
        h.record("cat", now + dt, 1.0, 1.0, "F", 100.0, "Office", None)
    for hours in (None, 24 * 31, float("nan")):
        conn = _Conn()
        conn.user.is_admin = False
        msg = {"id": 1, "type": "pitterpatter/history/timeline", "entity": "cat", **({} if hours is None else {"hours": hours})}
        run(ws.ws_history_timeline(hass, conn, msg))
        result = conn.results[-1][1]
        assert set(result) == {"ent", "from", "to", "stays", "last_heard", "now"}   # nothing about the whole record
        assert now - 24 * 3600 - 5 <= result["from"] and all(s["start"] >= result["from"] for s in result["stays"]), hours
        assert all(set(s) <= {"start", "end", "floor", "room", "spot", "partial", "unheard"} for s in result["stays"])   # no coordinates


def test_a_non_admin_is_told_nothing_of_a_thing_not_tracked_or_of_older_days(tmp_path, monkeypatch):
    import time as _time
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_device_prefixes", lambda _h: {"cat"})
    hass = _hass_with_layout(tmp_path, _layout())
    h = pitterpatter.get_position_history(hass)
    now = _time.time()
    for ent in ("cat", "former"):
        h.record(ent, now - 3 * 86400, 1.0, 1.0, "F", 100.0, "Office", None)
    monkeypatch.setattr(h, "evict_all", lambda *a: pytest.fail("the public path ages no tracks"))

    def ask(ent, admin):
        conn = _Conn()
        conn.user.is_admin = admin
        run(ws.ws_history_timeline(hass, conn, {"id": 1, "type": "pitterpatter/history/timeline", "entity": ent}))
        return conn

    got = ask("cat", False).results[-1][1]   # last heard three days ago: nothing about when
    assert got["stays"] == [] and got["last_heard"] is None and "retained" not in got
    for ent in ("former", "nobody"):
        conn = ask(ent, False)
        assert conn.errors and not conn.results, ent
    assert ask("former", True).results[-1][1]["retained"]["points"] == 1   # an administrator still may


def test_a_non_admin_keeps_the_timeline_of_a_findmy_thing_not_heard_since_a_restart(tmp_path, monkeypatch):
    hass = _hass_with_layout(tmp_path, {**_layout(), "thing_classes": {"bag": "tag"}})
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_device_prefixes", lambda _h: {"cat"})
    short = [True]
    monkeypatch.setattr(pitterpatter, "_findmy_not_all_tracked", lambda _h: short[0])
    sensors = {"bag"}
    monkeypatch.setattr(ws, "_has_sensors", lambda _h, ent: ent in sensors)

    def ask(ent):
        conn = _Conn()
        conn.user.is_admin = False
        run(ws.ws_history_timeline(hass, conn, {"id": 1, "entity": ent}))
        return conn

    assert ask("bag").results and ask("nobody").errors
    sensors.clear()   # stopped: its sensors are gone, its class not yet
    assert ask("bag").errors
    sensors.add("bag")
    short[0] = False   # all heard: a thing not tracked is gone
    assert ask("bag").errors


def test_timelines_are_built_a_few_at_a_time(tmp_path, monkeypatch):
    import asyncio
    hass = _hass_with_layout(tmp_path, _layout())
    running, most = [0], [0]

    async def job(fn, *args):
        running[0] += 1
        most[0] = max(most[0], running[0])
        await asyncio.sleep(0.01)
        running[0] -= 1
        return fn(*args)

    monkeypatch.setattr(hass, "async_add_executor_job", job)

    async def many():
        await asyncio.gather(*(ws.ws_history_timeline(hass, _Conn(), {"id": i, "entity": "cat"}) for i in range(6)))

    run(many())
    assert most[0] == ws.TIMELINE_JOBS


def test_thing_tune_sets_and_clears_an_owner_and_pronouns(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "watch",
                                        "owner": "person.alex", "pronouns": "it"}))
    layout = st.get_layout(hass)
    assert layout["thing_owners"] == {"watch": "person.alex"} and layout["thing_pronouns"] == {"watch": "it"}
    run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "watch", "owner": ""}))
    assert st.get_layout(hass)["thing_owners"] == {}


def test_thing_tune_sets_and_clears_an_on_charger_sensor(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "watch",
                                        "charging_entity": "sensor.alex_apple_watch_battery_status"}))
    assert st.get_layout(hass)["thing_charging_entity"] == {"watch": "sensor.alex_apple_watch_battery_status"}
    # Not a sensor: refused, nothing stored.
    run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "watch",
                                        "charging_entity": "light.kitchen"}))
    assert conn.errors and st.get_layout(hass)["thing_charging_entity"] == {"watch": "sensor.alex_apple_watch_battery_status"}
    run(ws.ws_thing_tune(hass, conn, {"id": 3, "type": "pitterpatter/thing/tune", "entity": "watch", "charging_entity": None}))
    assert st.get_layout(hass)["thing_charging_entity"] == {}


def test_thing_tune_sets_and_clears_a_battery_sensor(tmp_path):
    """Socks's tag sat at 1% and nothing on the Live page said so: he just
    went quiet, which reads exactly like a cat that has left the house."""
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "socks",
                                        "battery_entity": "sensor.great_room_holy_iot_sensors_socks_battery"}))
    assert st.get_layout(hass)["thing_battery_entity"] == {"socks": "sensor.great_room_holy_iot_sensors_socks_battery"}
    # A battery LEVEL is a sensor; anything else is refused and nothing changes.
    run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "socks",
                                        "battery_entity": "binary_sensor.socks_low"}))
    assert conn.errors and st.get_layout(hass)["thing_battery_entity"] == {"socks": "sensor.great_room_holy_iot_sensors_socks_battery"}
    run(ws.ws_thing_tune(hass, conn, {"id": 3, "type": "pitterpatter/thing/tune", "entity": "socks", "battery_entity": None}))
    assert st.get_layout(hass)["thing_battery_entity"] == {}


def test_thing_tune_sets_and_clears_a_pressure_sensor(tmp_path):
    hass, conn = _hass_with_layout(tmp_path, _layout()), _Conn()
    tune = lambda value: run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "phone", "pressure_entity": value}))
    tune("sensor.phone_pressure")
    assert st.get_layout(hass)["thing_pressure_entity"] == {"phone": "sensor.phone_pressure"} and not conn.errors
    tune("light.kitchen")
    assert conn.errors and st.get_layout(hass)["thing_pressure_entity"] == {"phone": "sensor.phone_pressure"}
    tune(None)
    assert st.get_layout(hass)["thing_pressure_entity"] == {}


def test_thing_tune_sets_and_clears_the_fit_model(tmp_path):
    hass, conn = _hass_with_layout(tmp_path, _layout()), _Conn()
    tune = lambda value: run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "phone", "fit_model": value}))
    tune("3d")
    assert st.get_layout(hass)["thing_fit_models"] == {"phone": "3d"} and not conn.errors
    for standard in ("standard", None):
        tune("3d")
        tune(standard)
        assert st.get_layout(hass)["thing_fit_models"] == {}


def test_history_and_kpi_are_admin_only():
    """Where things have been - the scrubber, timeline, index and the
    stability KPI (room transitions from the recorder) - is for admins."""
    for cmd in (ws.ws_history_index, ws.ws_history_get,
                ws.ws_kpi, ws.ws_kpi_baselines, ws.ws_kpi_baseline_save, ws.ws_kpi_baseline_delete):
        assert getattr(cmd, "_ws_admin", False), cmd.__name__


def test_a_layout_with_the_single_thing_height_saves(tmp_path):
    """thing_height is one number, not a map: layout/save must take it."""
    layout = _layout()
    layout["thing_height"] = 0.7
    hass = _hass_with_layout(tmp_path, layout)
    conn = _Conn()
    # The editor sends back its whole copy, the setting included.
    run(ws.ws_layout_save(hass, conn, {"id": 1, "type": "pitterpatter/layout/save", "layout": dict(layout)}))
    assert conn.results and not conn.errors, conn.errors
    assert st.get_layout(hass)["thing_height"] == 0.7


def test_thing_tune_sets_and_clears_always_home_and_locates_owner(tmp_path):
    hass = _hass_with_layout(tmp_path, _layout())
    conn = _Conn()
    for key in ("always_home", "locates_owner"):
        run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "tile", key: True}))
        assert st.get_layout(hass)[f"thing_{key}"] == {"tile": True}
        run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "tile", key: None}))
        assert st.get_layout(hass)[f"thing_{key}"] == {}, "None is back to the class"


def test_thing_tune_sets_the_class_always_home_and_a_home_tracker(tmp_path):
    layout = _layout()
    layout["thing_classes"] = {"model_s": "car"}
    hass = _hass_with_layout(tmp_path, layout)
    conn = _Conn()
    run(ws.ws_thing_tune(hass, conn, {"id": 1, "type": "pitterpatter/thing/tune", "entity": "model_s", "class_always_home": True,
                                        "home_entity": "device_tracker.model_s_location"}))
    assert st.get_layout(hass)["class_always_home"] == {"car": True}
    assert st.get_layout(hass)["thing_home_entity"] == {"model_s": "device_tracker.model_s_location"}
    run(ws.ws_thing_tune(hass, conn, {"id": 2, "type": "pitterpatter/thing/tune", "entity": "model_s", "home_entity": "sensor.model_s_range"}))
    assert conn.errors and st.get_layout(hass)["thing_home_entity"] == {"model_s": "device_tracker.model_s_location"}
    run(ws.ws_thing_tune(hass, conn, {"id": 3, "type": "pitterpatter/thing/tune", "entity": "model_s", "home_entity": None}))
    run(ws.ws_thing_tune(hass, conn, {"id": 4, "type": "pitterpatter/thing/tune", "entity": "model_s", "home_entity": "person.alex"}))
    assert len(conn.errors) == 2, "a person is kept home by their other things"
    run(ws.ws_thing_tune(hass, conn, {"id": 5, "type": "pitterpatter/thing/tune", "entity": "model_s", "thing_class": "luggage",
                                        "class_always_home": False}))
    assert st.get_layout(hass)["class_always_home"] == {"car": True, "luggage": False}, "the class it was just given"
    assert st.get_layout(hass)["thing_home_entity"] == {}


def test_a_proxy_left_on_older_firmware_is_flagged_behind():
    rows = [{"firmware": f} for f in (
        "2026.11.12.0+ble2026.11.07.10 (ESPHome 2026.11.0)",
        "2026.11.07.1+ble2026.11.07.10 (ESPHome 2026.11.0)",
        "2026.10.25.1+ble2026.11.07.10 (ESPHome 2026.10.2)",  # missed the ESPHome update
        "2026.11.07.0+ble2026.11.07.9 (ESPHome 2026.11.0)",  # missed the ble-proxy update
        None,
        "2026.11.12.0+ble2026.11.07.10 (ESPHome 2026.11.1)",  # newer than most: not behind
        "2026.11.23-djc-2026.11.18.4 (ESPHome 2026.8.0)",  # a wall tablet: not a ble-proxy build
    )]
    behind = [r["firmware_behind"] for r in ws.firmware_behind(rows)]
    assert behind == [None, None, "ESPHome 2026.10.2, most run 2026.11.0",
                      "ble-proxy 2026.11.07.9, most run 2026.11.07.10", None, None, None]
    # A tie goes to the newer version; one version everywhere flags nothing.
    assert [r["firmware_behind"] for r in ws.firmware_behind([{"firmware": "1+ble1 (ESPHome 2026.10.2)"}, {"firmware": "1+ble1 (ESPHome 2026.11.0)"}])] == ["ESPHome 2026.10.2, most run 2026.11.0", None]
    assert ws.firmware_behind([{"firmware": "1+ble1 (ESPHome 2026.11.0)"}])[0]["firmware_behind"] is None


def test_firmware_comes_from_the_node_the_scanner_hangs_off(tmp_path):
    from homeassistant.helpers import device_registry as dr
    hass = _hass_with_layout(tmp_path)
    reg = dr.async_get(hass)
    node = reg.add({("esphome", "n")}, device_id="node")
    node.sw_version, node.connections, node.via_device_id = "1+ble2026.11.07.10 (ESPHome 2026.11.0)", {("mac", "x")}, None
    scanner = reg.add({("bluetooth", "s")}, device_id="scan")
    scanner.sw_version, scanner.connections, scanner.via_device_id = None, {("bluetooth", "AA:BB:CC:DD:EE:01")}, "node"
    assert ws._firmware_by_address(hass) == {"aa:bb:cc:dd:ee:01": "1+ble2026.11.07.10 (ESPHome 2026.11.0)"}
    # A malformed version is ignored rather than breaking the whole list.
    rows = ws.firmware_behind([{"firmware": "1+ble2026..11 (ESPHome 2026.11.0)"}, {"firmware": "1+ble2026.11 (ESPHome 2026.11.0)"}])
    assert [r["firmware_behind"] for r in rows] == [None, None]


def test_thing_readings_show_the_stale_rule_giving_way_below_three_receivers(tmp_path, monkeypatch):
    layout = {"floor": [{"name": "F", "scale": 100.0, "zones": [], "subzones": [], "receivers": [
        {"entity_id": f"r{i}", "cords": {"x": i, "y": 0}} for i in range(4)]}], "tuning": {}}
    hass = _hass_with_layout(tmp_path, layout)
    history = [[-60, 100.0 - i] for i in range(8)]   # heard every second, so stale after 10 s
    ages = {"r0": 20.0, "r1": 1.0, "r2": 1.0, "r3": 1.0}
    monkeypatch.setattr(ws.bermuda_source, "async_get_readings_by_address", lambda h, include_history=False: {})
    monkeypatch.setattr(ws.bermuda_source, "async_get_readings", lambda h, include_history=False: {
        ("e", r): {"distance": 3.0, "age": a, "history": history} for r, a in ages.items()})

    def stale():
        conn = _Conn()
        run(ws.ws_thing_readings(hass, conn, {"id": 1, "type": "pitterpatter/thing/readings", "entity": "e"}))
        return [r["stale"] for r in conn.results[0][1]["receivers"]]

    assert stale() == [True, False, False, False]
    ages["r3"] = 60.0                                # two fresh receivers left: the solver keeps the 20 s one,
    assert stale() == [False, False, False, True]    # but nothing past reading_max_age


def test_a_pin_refused_for_a_recent_move_saves_nothing(tmp_path, monkeypatch):
    import math
    import time as _time
    from pitterpatter import truth
    layout = {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}]}
    hass = _hass_with_layout(tmp_path, layout)
    buf = truth.Buffer()
    monkeypatch.setattr(pitterpatter, "_truth_buffer", buf)
    weighted = [(0.0, 0.0, 5.0, 1.0, 5.0)]
    now = _time.time()
    for i in range(6):          # six cycles at one spot, then two at another
        vec = {"a": 2.0, "b": 4.0, "c": 2.0} if i < 6 else {}
        buf.remember("phone", [{"floor": "F", "weighted": weighted, "bounds": None, "min_wr": 50.0, "scale": 100.0}], vec, 1.0, "fused", now=now - 80 + i * 10)
    for i in range(2):
        buf.remember("phone", [{"floor": "F", "weighted": weighted, "bounds": None, "min_wr": 50.0, "scale": 100.0}], {"a": 4.0, "b": 2.0, "c": 4.0}, 1.0, "fused", now=now - 10 + i * 5)
    conn = _Conn()
    run(ws.ws_truth_mark(hass, conn, {"id": 1, "type": "pitterpatter/truth/mark", "entity": "phone", "floor": "F", "x": 500.0, "y": 500.0, "window_secs": 300}))
    assert conn.errors and "hold still" in conn.errors[0][2] and not conn.results
    assert not (run(ws.load_truth(hass)).get("marks"))


def test_mark_public_span_follows_the_current_samples():
    assert ws._mark_public({"id": 1, "samples": [{"t": 10.0}, {"t": 40.0}]})["span_secs"] == 30
    assert ws._mark_public({"id": 1, "samples": [{"t": 10.0}, {"t": 295.0}]})["span_secs"] == 285


def test_restoring_a_snapshot_puts_its_kept_plan_back(tmp_path):
    import hashlib
    import pitterpatter.snapshots as sn
    hass = _hass_with_layout(tmp_path, None)
    maps = tmp_path / "pitterpatter_maps"
    maps.mkdir(parents=True)
    old = hashlib.sha256(b"old plan").hexdigest()[:16]
    (maps / "F.png").write_bytes(b"old plan")
    run(st.save_layout(hass, _layout()))              # the save names the plan it sits on
    assert st.get_layout(hass)["floor"][0]["map_sha"] == old
    # The editor replaces the plan: the old file is kept, not deleted.
    pitterpatter._keep_removed_plan(maps / "F.png")
    (maps / "F.png").write_bytes(b"a newer and longer plan")   # size differs: the hash cache keys on mtime and size
    run(st.save_layout(hass, {**_layout(), "tuning": {"zone_switch_secs": 31}}))
    assert st.get_layout(hass)["floor"][0]["map_sha"] != old
    snap = run(sn.listing(hass))[0]["id"]
    conn = _Conn()
    run(ws.ws_snapshots_restore(hass, conn, {"type": "pitterpatter/snapshots/restore", "id": snap}))
    assert not conn.errors
    assert (maps / "F.png").read_bytes() == b"old plan"
    assert st.get_layout(hass)["floor"][0]["map_sha"] == old


def test_a_floor_deleted_by_a_save_is_still_named_in_its_snapshot(tmp_path):
    import hashlib
    import pitterpatter.snapshots as sn
    hass = _hass_with_layout(tmp_path, None)
    maps = tmp_path / "pitterpatter_maps"
    maps.mkdir(parents=True)
    (maps / "F.png").write_bytes(b"kitchen plan")
    run(st.save_layout(hass, _layout()))
    first = st.get_layout(hass)
    del first["floor"][0]["map_sha"]                         # a layout saved before plans were named
    run(st.save_layout(hass, {"floor": [{"name": "G", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}]}))
    snap = run(sn.read(hass, run(sn.listing(hass))[0]["id"]))
    assert snap["floor"][0]["map_sha"] == hashlib.sha256(b"kitchen plan").hexdigest()[:16]

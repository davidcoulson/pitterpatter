"""Wi-Fi association (wifi.py): candidates, footprints, matching, the floor hint."""
import sys
import types

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from shapely.geometry import box

from house import Api
from pitterpatter_wifi import engine, link, wifi


@pytest.fixture(autouse=True)
def api():
    found = Api()
    found.values["wifi_floor_weight"] = 0.5
    found.room_polygons = lambda floor: [("Kitchen", box(0, 0, 100, 100), False)]
    link.bind(types.SimpleNamespace(data={"pitterpatter": {"api": found}}))
    return found


def _states():
    return [
        ("device_tracker.iphone", "home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "ap_mac": "aa:bb:cc:00:01:01", "friendly_name": "iPhone"}),
        ("device_tracker.alex_s_phone", "home", {"source_type": "router", "mac": "AA:BB:CC:00:04:91", "ap_mac": None, "friendly_name": "Alex's Phone"}),
        ("device_tracker.watch", "not_home", {"source_type": "router", "mac": "aa:bb:cc:00:05:b4", "ap_mac": None, "friendly_name": "Watch"}),
        ("device_tracker.kitchen_e7", "home", {"source_type": "router", "mac": "aa:bb:cc:00:01:01", "ap_mac": None, "friendly_name": "Kitchen E7"}),
        ("device_tracker.alex_phone", "home", {"source_type": "gps", "latitude": 51.5, "longitude": -0.1}),
        ("device_tracker.alex_smith_pitterpatter", "home", {"source_type": "bluetooth_le"}),
        ("sensor.not_a_tracker", "home", {"source_type": "router", "ap_mac": "x"}),
    ]


def test_candidates_are_router_trackers_with_an_access_point_minus_the_access_points_themselves():
    c = wifi.candidates(_states(), ap_macs=["AA:BB:CC:00:01:01"])
    assert set(c) == {"device_tracker.iphone", "device_tracker.watch"}
    # The stale duplicate's better name is kept with the live tracker.
    assert c["device_tracker.iphone"] == {"name": "Alex's Phone", "home": True, "ap": "aa:bb:cc:00:01:01", "mac": "aa:bb:cc:00:04:91", "ssid": None}
    assert wifi.better_name("iPhone iPhone", "iPhone") == "iPhone" and wifi.tidy({"name": "Watch Watch"})["name"] == "Watch"
    assert c["device_tracker.watch"]["home"] is False and c["device_tracker.watch"]["ap"] is None


def test_a_client_once_seen_on_an_access_point_stays_a_candidate_when_away():
    """UniFi drops ap_mac from a client that is away; the store remembers the client."""
    known = {}
    home = [("device_tracker.iphone", "home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "ap_mac": "8c:ed", "friendly_name": "iPhone"})]
    assert set(wifi.candidates(home, known=known)) == {"device_tracker.iphone"} and known == {"device_tracker.iphone": {"mac": "aa:bb:cc:00:04:91"}}
    away = [("device_tracker.iphone", "not_home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "friendly_name": "iPhone"}),
            ("device_tracker.never", "not_home", {"source_type": "router", "mac": "aa:bb", "friendly_name": "Something"})]
    c = wifi.candidates(away, known=known)
    assert set(c) == {"device_tracker.iphone"} and c["device_tracker.iphone"]["home"] is False and c["device_tracker.iphone"]["ap"] is None
    assert wifi.candidates(away) == {}                       # without the memory, nothing


def test_nobody_eligible_means_no_owner():
    store = wifi.new_store()
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.x", "person.meg", 1.0)
    assert wifi.suggest(store, "device_tracker.x", {}) == (None, 0.0, "nobody")


def test_the_footprint_learns_and_is_trusted_only_with_enough_cycles():
    store = wifi.new_store()
    ap = "aa:bb:cc:00:07:5b"
    assert wifi.floor_odds(store, ap, "Ground Floor") == {"Ground Floor": 1.0}      # the access point's own floor stands in
    assert wifi.best_place(store, ap, ("Ground Floor", "Sewing Room")) == ("Ground Floor", "Sewing Room")
    for _ in range(30):
        wifi.footprint_update(store, ap, "Ground Floor", "Sewing Room")
    for _ in range(20):
        wifi.footprint_update(store, ap, "Second Floor", "Robin Room")
    odds = wifi.floor_odds(store, ap, "Ground Floor")
    assert odds == {"Ground Floor": 0.6, "Second Floor": 0.4}
    assert wifi.best_place(store, ap) == ("Ground Floor", "Sewing Room")
    # The hint: the floor it most means keeps its score, the other loses in proportion.
    assert wifi.floor_factor(odds, "Ground Floor", 0.25) == 1.0
    assert abs(wifi.floor_factor(odds, "Second Floor", 0.25) - (1 - 0.25 * (1 - 0.4 / 0.6))) < 1e-9
    assert wifi.floor_factor(odds, "Basement", 0.25) == 0.75
    assert wifi.floor_factor(None, "Basement", 0.25) == 1.0 and wifi.floor_factor(odds, "Basement", 0.0) == 1.0


def test_footprint_counts_are_capped_not_unbounded():
    store = wifi.new_store()
    for _ in range(int(wifi.FOOTPRINT_CAP) + 10):
        wifi.footprint_update(store, "ap", "F", "R")
    assert sum(store["aps"]["ap"]["floors"].values()) < wifi.FOOTPRINT_CAP


def test_a_tracker_is_matched_by_name_or_by_who_it_agrees_with():
    store = wifi.new_store()
    store["names"] = {"device_tracker.alex_s_phone": "Alex's Phone", "device_tracker.iphone_2": "iPhone"}
    names = {"person.alex_smith": "Alex Smith", "person.robin_smith": "Robin Smith"}
    assert wifi.suggest(store, "device_tracker.alex_s_phone", names) == ("person.alex_smith", 1.0, "name")
    # Whole words only, and one person only.
    store["names"].update({"device_tracker.brian": "Brian's iPad", "device_tracker.two": "Alex Phone"})
    assert wifi.suggest(store, "device_tracker.brian", {"person.ian": "Ian Smith"})[2] == "learning"
    assert wifi.suggest(store, "device_tracker.two", {"person.a": "Alex A", "person.b": "Alex B"})[2] == "learning"
    assert wifi.suggest(store, "device_tracker.iphone_2", names) == (None, 0.0, "learning")
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.robin_smith", 1.0)
        wifi.match_update(store, "device_tracker.iphone_2", "person.alex_smith", 0.0)
    person, conf, why = wifi.suggest(store, "device_tracker.iphone_2", names)
    assert person == "person.robin_smith" and why == "co-location" and conf == 1.0
    # A score kept for someone who is not a candidate owner (a pet) is not in the ranking.
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.meg", 0.9)
    assert wifi.suggest(store, "device_tracker.iphone_2", names)[0] == "person.robin_smith"
    # Two people it agrees with about equally stay ambiguous.
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.alex_smith", 1.0)
        wifi.match_update(store, "device_tracker.iphone_2", "person.robin_smith", 0.0)
    assert wifi.suggest(store, "device_tracker.iphone_2", names)[2] == "ambiguous"


def test_agreement_tells_people_apart_by_who_is_home():
    assert wifi.agreement(True, True, True) == 1.0          # both home, same floor
    assert wifi.agreement(True, True, False) == 0.5         # both home, the access point's floor is not theirs (a wall unit under a bedroom)
    assert wifi.agreement(True, True, None) == 1.0          # no floor known for the access point yet
    assert wifi.agreement(False, False, None) == 1.0        # both away
    assert wifi.agreement(True, False, None) == 0.0 and wifi.agreement(False, True, True) == 0.0


def test_stale_match_pairs_are_forgotten_and_the_table_is_bounded():
    store = wifi.new_store()
    wifi.match_update(store, "device_tracker.old", "person.gone", 1.0, now=0.0)
    wifi.match_update(store, "device_tracker.new", "person.here", 1.0, now=40 * 86400.0)
    assert wifi.prune_matches(store, 40 * 86400.0) == 1
    assert set(store["matches"]) == {"device_tracker.new"}
    for i in range(wifi.MATCH_MAX_PAIRS + 5):
        wifi.match_update(store, f"device_tracker.t{i}", "person.p", 1.0, now=1000.0 + i)
    wifi.prune_matches(store, 2000.0)
    assert sum(len(v) for v in store["matches"].values()) == wifi.MATCH_MAX_PAIRS
    assert "device_tracker.t0" not in store["matches"] and f"device_tracker.t{wifi.MATCH_MAX_PAIRS + 4}" in store["matches"]


# --- access points on the plan -------------------------------------------------

def test_norm_mac_accepts_dashes_and_case_and_rejects_the_rest():
    assert wifi.norm_mac("AA-BB-CC-00-07-5B") == "aa:bb:cc:00:07:5b"
    assert wifi.norm_mac(" aa:bb:cc:00:08:c6 ") == "aa:bb:cc:00:08:c6"
    assert wifi.norm_mac("8c:ed") is None and wifi.norm_mac(None) is None and wifi.norm_mac(42) is None


def test_access_points_are_the_hubs_uap_devices_named_as_home_assistant_names_them():
    raws = [
        {"type": "uap", "mac": "AA:BB:CC:00:01:01", "name": "Kitchen E7 ctrl", "model": "UAPA697", "num_sta": 12, "state": 1},
        {"type": "usw", "mac": "aa:bb:cc:00:09:72", "name": "Desk USW Flex Mini", "num_sta": 3, "state": 1},
        {"type": "uap", "mac": "aa:bb:cc:00:01:02", "name": "Garage U7-Pro", "num_sta": True, "state": 0},
        {"type": "uap", "mac": "aa:bb:cc:00:01:01", "name": "duplicate"},
        {"type": "uap", "mac": "not a mac", "name": "broken"},
        None, "junk",
    ]
    registry = {"aa:bb:cc:00:01:01": {"name": "Kitchen E7", "area_id": "kitchen"}, "aa:bb:cc:00:01:02": "junk"}
    aps = wifi.access_points(raws, registry)
    assert [a["mac"] for a in aps] == ["aa:bb:cc:00:01:02", "aa:bb:cc:00:01:01"]   # by name; switches left out
    garage, kitchen = aps
    assert kitchen == {"mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "model": "UAPA697", "clients": 12, "online": True, "area_id": "kitchen"}
    # A bool is not a client count, and a disconnected device is offline.
    assert garage["clients"] is None and garage["online"] is False and garage["area_id"] is None and garage["name"] == "Garage U7-Pro"
    assert wifi.access_points(None) == [] and wifi.access_points([{"type": "uap", "mac": "aa:bb:cc:dd:ee:ff"}], None)[0]["name"] == "aa:bb:cc:dd:ee:ff"


def test_placed_access_points_first_placement_wins_and_bad_entries_are_skipped():
    layout = {"floor": [
        {"name": "Ground", "access_points": [
            {"mac": "AA:BB:CC:00:01:01", "cords": {"x": 100, "y": 200.5}},
            {"mac": "aa:bb:cc:00:01:02", "cords": {"x": float("nan"), "y": 1}},
            {"mac": "aa:bb:cc:00:07:5b", "cords": {"x": True, "y": 1}},
            {"mac": None, "cords": {"x": 1, "y": 1}},
            "junk",
        ]},
        {"name": "Upstairs", "access_points": [{"mac": "aa:bb:cc:00:01:01", "cords": {"x": 5, "y": 5}}, {"mac": "aa:bb:cc:00:06:c6", "cords": {"x": 7, "y": 8}}]},
        {"access_points": [{"mac": "aa:bb:cc:00:08:c6", "cords": {"x": 1, "y": 1}}]},   # a floor without a name
    ]}
    assert wifi.placed_access_points(layout) == {
        "aa:bb:cc:00:01:01": {"floor": "Ground", "x": 100.0, "y": 200.5},
        "aa:bb:cc:00:06:c6": {"floor": "Upstairs", "x": 7.0, "y": 8.0},
    }
    assert wifi.placed_access_points(None) == {} and wifi.placed_access_points({"floor": None}) == {}


def _ap_layout():
    room = [{"x": 0, "y": 0}, {"x": 100, "y": 0}, {"x": 100, "y": 100}, {"x": 0, "y": 100}]
    return {"floor": [{"name": "Ground", "zones": [{"entity_id": "Kitchen", "cords": room, "poly": True}],
                       "access_points": [{"mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "cords": {"x": 50, "y": 50}},
                                         {"mac": "aa:bb:cc:00:01:02", "name": "Garage U7-Pro", "cords": {"x": 500, "y": 50}}]}]}


def test_a_placed_access_point_is_on_the_floor_and_in_the_room_it_was_placed_in():
    class Hass:   # no registries: the plan alone places them
        pass
    aps = engine._wifi_access_points(Hass(), _ap_layout(), ["AA:BB:CC:00:01:01", "aa:bb:cc:00:01:02", "aa:bb:cc:00:07:5b"])
    assert aps["aa:bb:cc:00:01:01"] == {"name": "Kitchen E7", "floor": "Ground", "room": "Kitchen", "area_id": None, "floor_id": None, "placed": True}
    # Outside every room: the floor still counts.
    assert aps["aa:bb:cc:00:01:02"]["floor"] == "Ground" and aps["aa:bb:cc:00:01:02"]["room"] is None
    assert "aa:bb:cc:00:07:5b" not in aps   # not placed, and no registry to place it by
    assert engine._wifi_access_points(Hass(), _ap_layout(), []) == {}


def test_unifi_access_points_reads_every_hub_and_survives_one_not_set_up():
    dev = lambda raw: types.SimpleNamespace(raw=raw)   # noqa: E731
    hub = types.SimpleNamespace(api=types.SimpleNamespace(devices={"a": dev({"type": "uap", "mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "num_sta": 4, "state": 1}),
                                                                   "b": dev({"type": "usw", "mac": "aa:bb:cc:00:09:72", "name": "Switch"})}))
    entries = [types.SimpleNamespace(runtime_data=hub), types.SimpleNamespace(runtime_data=None), types.SimpleNamespace()]

    class Hass:
        config_entries = types.SimpleNamespace(async_entries=lambda domain: entries if domain == "unifi" else [])
    aps = engine._unifi_access_points(Hass())
    assert [(a["mac"], a["name"], a["clients"]) for a in aps] == [("aa:bb:cc:00:01:01", "Kitchen E7", 4)]

    # No hub set up (no integration, or still starting): not known, rather
    # than a controller with no access points.
    entries[:] = [types.SimpleNamespace(runtime_data=None)]
    assert engine._unifi_access_points(Hass()) is None
    entries[:] = [types.SimpleNamespace(runtime_data=types.SimpleNamespace(api=types.SimpleNamespace(devices={})))]
    assert engine._unifi_access_points(Hass()) == []


def test_a_hyphenated_ap_mac_matches_the_access_point_placed_on_the_plan():
    states = [("device_tracker.iphone", "home", {"source_type": "router", "mac": "AA-BB-CC-00-04-91", "ap_mac": "AA-BB-CC-00-01-01", "friendly_name": "iPhone"})]
    c = wifi.candidates(states, ap_macs=["aa:bb:cc:00:01:01"])
    assert c["device_tracker.iphone"]["ap"] == "aa:bb:cc:00:01:01" and c["device_tracker.iphone"]["mac"] == "aa:bb:cc:00:04:91"

    class Hass:
        pass
    aps = engine._wifi_access_points(Hass(), _ap_layout(), [c["device_tracker.iphone"]["ap"], "AA-BB-CC-00-01-02"])
    assert aps["aa:bb:cc:00:01:01"]["room"] == "Kitchen" and aps["aa:bb:cc:00:01:02"]["placed"] is True


def test_wifi_cycle_candidates_match_a_second_pass_with_the_access_points_ruled_out(api):
    states = _states() + [("device_tracker.e7_switch", "home", {"source_type": "router", "mac": "aa:bb:cc:00:01:01", "ap_mac": "aa:bb:cc:00:01:02", "friendly_name": "E7"})]
    api.trackers, hass = states, types.SimpleNamespace()
    store = engine._wifi_store
    store["clients"] = {}
    view = engine._wifi_cycle(hass, _ap_layout(), {})
    infra = {c["ap"] for c in wifi.candidates(states, known={}).values() if c.get("ap")}
    assert view["candidates"] == wifi.candidates(states, infra, {})
    assert "device_tracker.e7_switch" not in view["candidates"] and "device_tracker.iphone" in view["candidates"]

    api.state = lambda entity: types.SimpleNamespace(attributes={"friendly_name": "Alex Smith"})
    # Issue 429: a tracker matched by its name, then removed on the People card, is nobody's.
    states[0][2]["friendly_name"] = "Alex's iPhone"
    assert engine._wifi_cycle(hass, _ap_layout(), {"person.alex": []})["assigned"]["person.alex"][0]["how"] == "name"
    assert engine._wifi_cycle(hass, {**_ap_layout(), "wifi_ignored": ["device_tracker.iphone"]}, {"person.alex": []})["assigned"] == {}


def test_wifi_access_points_are_remembered_until_the_layout_version_moves(api, monkeypatch):
    class Hass:
        pass
    calls = []
    real = engine._wifi_access_points_uncached
    monkeypatch.setattr(engine, "_wifi_access_points_uncached", lambda *a: calls.append(1) or real(*a))
    version = [1]
    api.layout_version = lambda: version[0]
    engine._wifi_ap_cache.update(key=None, at=0.0, out=None)
    macs = ["aa:bb:cc:00:01:01"]
    first = engine._wifi_access_points(Hass(), _ap_layout(), macs)
    first["aa:bb:cc:00:01:01"]["name"] = "mutated"
    again = engine._wifi_access_points(Hass(), _ap_layout(), macs)
    assert len(calls) == 1 and again["aa:bb:cc:00:01:01"]["name"] == "Kitchen E7"
    engine._wifi_access_points(Hass(), _ap_layout(), macs + ["aa:bb:cc:00:01:02"])
    version[0] = 2
    engine._wifi_access_points(Hass(), _ap_layout(), macs)
    assert len(calls) == 3


def test_a_watch_gives_no_floor_hint_only_a_phone_does(monkeypatch):
    layout = {"thing_owners": {"w": "person.m"}, "thing_classes": {"w": "watch"}}
    odds = {"Ground": 1.0}
    for entity, name, want in (("device_tracker.watch_2", "Watch", 1.0), ("device_tracker.iphone_3", "iPhone", 0.5)):
        monkeypatch.setattr(engine, "_wifi_now", {"by_person": {"person.m": {"entity": entity, "odds": odds}},
                                             "candidates": {entity: {"name": name}}})
        assert engine._wifi_floor_factors("w", layout, ["Upstairs"]).get("Upstairs", 1.0) == want
    assert wifi.is_watch("device_tracker.x", "Michelle's Apple Watch") and not wifi.is_watch("device_tracker.iphone")


def test_a_watch_listed_first_falls_through_to_the_phone(monkeypatch):
    layout = {"thing_owners": {"w": "person.m"}, "thing_classes": {"w": "watch"}}
    view = {"assigned": {"person.m": [{"entity": "device_tracker.watch_2"}, {"entity": "device_tracker.iphone_3"}]},
            "candidates": {"device_tracker.watch_2": {"name": "Watch", "home": True, "ap": "garage"},
                           "device_tracker.iphone_3": {"name": "iPhone", "home": True, "ap": "hall"}},
            "aps": {"garage": {"floor": "Ground"}, "hall": {"floor": "Upstairs"}},
            "by_person": {"person.m": {"entity": "device_tracker.watch_2", "odds": {"Ground": 1.0}}}}
    monkeypatch.setattr(engine, "_wifi_now", view)
    assert engine._wifi_floor_factors("w", layout, ["Upstairs", "Ground"]) == {"Upstairs": 1.0, "Ground": 0.5}   # the phone's hall access point
    assert engine._wifi_floor_factors("w", {**layout, "thing_classes": {"w": "cat"}}, ["Ground"]) == {}


def test_an_unavailable_tracker_makes_its_person_unread_unless_the_same_client_works():
    phone, twin = "device_tracker.alexs_phone", "device_tracker.alexs_phone_2"
    names, store, since = {"person.alex": "Alex Smith", "person.sam": "Sam Jones"}, wifi.new_store(), {}
    store["clients"] = {phone: {"mac": "02:00:00:00:00:01"}, twin: {"mac": "02:00:00:00:00:01"}}
    gone = [(phone, "unavailable", {"friendly_name": "Alex's Phone"}), ("device_tracker.sam_gps", "unavailable", {"friendly_name": "Sam GPS"})]
    picked = {"person.alex": [{"entity": phone}], "person.sam": [{"entity": "device_tracker.sam_gps"}]}
    both = {phone, "device_tracker.sam_gps"}
    working = {twin: {"mac": "02:00:00:00:00:01", "home": False}}
    assert wifi.unread(store, since, gone, {}, {}, set(), names, 1000.0) == {"person.alex"}   # Sam's is no Wi-Fi client
    assert wifi.unread(store, since, gone, {}, picked, both, names, 1000.0) == {"person.alex"}
    assert wifi.unread(store, since, gone, {}, {}, {phone}, names, 1000.0) == set()           # removed on the People card
    assert wifi.unread(store, since, gone, working, {}, set(), names, 1000.0) == set()
    assert wifi.unread(store, since, gone, working, picked, both, names, 1000.0) == set() and since == {}


def test_the_wait_for_an_unavailable_tracker_is_each_persons_own_and_starts_beside_a_working_one():
    shared, phone = "device_tracker.tablet", "device_tracker.alexs_phone"
    names, store, since = {"person.alex": "Alex Smith", "person.sam": "Sam Jones"}, wifi.new_store(), {}
    store["clients"] = {shared: {"mac": "02:00:00:00:00:01"}, phone: {"mac": "02:00:00:00:00:02"}}
    gone = [(shared, "unavailable", {"friendly_name": "Tablet"})]
    picked = {"person.alex": [{"entity": phone}, {"entity": shared}], "person.sam": [{"entity": shared}]}
    works = {phone: {"mac": "02:00:00:00:00:02", "home": False}}

    def ask(cands, now):
        return wifi.unread(store, since, gone, cands, picked, {shared, phone}, names, now)

    everybody, end = {"person.alex", "person.sam"}, 5000.0 + wifi.UNAVAILABLE_S
    assert ask({}, 1000.0) == ask(works, 5000.0) == ask(works, end) == everybody
    assert ask(works, end + 1) == {"person.sam"}, "nothing of Sam's works"


# --- what it reads of Home Assistant, each through PitterPatter's recorder ------------------ #

@pytest.fixture
def taps(api):
    """Every read, as (name, arguments without hass, answer)."""
    seen = []

    def tap(kind, name, fn, default=None):
        def read(*args):
            answer = fn(*args)
            seen.append((name, args[1:], answer))
            return answer
        return read

    api.tap = tap
    return seen


def _registries(monkeypatch, entities=None, devices=None):
    monkeypatch.setattr(er, "async_get", lambda h: types.SimpleNamespace(async_get=(entities or {}).get), raising=False)
    monkeypatch.setattr(dr, "async_get", lambda h: types.SimpleNamespace(async_get=(devices or {}).get), raising=False)


def _entry(platform, device_id):
    return types.SimpleNamespace(platform=platform, device_id=device_id)


def test_unifi_trackers_say_which_are_the_networks_own(monkeypatch):
    _registries(monkeypatch, {
        "device_tracker.phone": _entry("unifi", "d1"),
        "device_tracker.ap": _entry("unifi", "d2"),
        "device_tracker.other": _entry("ping", "d1"),
    }, {"d1": types.SimpleNamespace(manufacturer="Apple"), "d2": types.SimpleNamespace(manufacturer="Ubiquiti Networks")})
    states = [(e, "home", {"source_type": "router"}) for e in ("device_tracker.phone", "device_tracker.ap", "device_tracker.other", "device_tracker.unknown")]
    states.append(("device_tracker.phone", "home", {"source_type": "gps"}))
    assert engine._unifi_trackers((None, states)) == {"device_tracker.phone": False, "device_tracker.ap": True}


def test_a_trackers_unreadable_mac_does_not_stop_the_wifi_view(api, monkeypatch):
    class Unreadable:
        def __str__(self):
            raise RuntimeError("no text")
    _registries(monkeypatch, {"device_tracker.odd": _entry("unifi", "d1")}, {"d1": types.SimpleNamespace(manufacturer="Apple")})
    monkeypatch.setitem(engine._wifi_store, "clients", {})
    api.trackers = [("device_tracker.odd", "home", {"source_type": "router", "mac": Unreadable()})]
    assert engine._wifi_cycle(None, {}, {})["candidates"] == {}


def _unifi_hass(*raws):
    clients = {i: types.SimpleNamespace(raw=raw) for i, raw in enumerate(raws)}
    entry = types.SimpleNamespace(runtime_data=types.SimpleNamespace(api=types.SimpleNamespace(clients=clients)))
    return types.SimpleNamespace(config_entries=types.SimpleNamespace(async_entries=lambda domain: [entry]))


def test_the_unifi_answer_holds_only_the_asked_clients_and_the_fields_the_engine_reads(monkeypatch, taps):
    phone = {"ap_mac": "aa:bb:cc:00:01:01", "signal": -61, "last_seen": 1000.0, "radio": "na", "channel": 36, "idletime": 3, "uptime": 60}
    hass = _unifi_hass({"mac": "AA-BB-CC-00-04-91", "hostname": "made-up-phone", "ip": "192.0.2.1", "tx_bytes": 5, **phone},
                       {"mac": "aa:bb:cc:00:05:b4", "hostname": "made-up-visitor", **phone},
                       {"mac": "aa:bb:cc:00:06:c1", "is_wired": True, **phone},
                       {"mac": "aa:bb:cc:00:02:78", "signal": -48})
    monkeypatch.setattr(engine, "_wifi_now", {
        "assigned": {"person.a": [{"entity": "device_tracker.phone"}]},
        "candidates": {"device_tracker.phone": {"mac": "aa:bb:cc:00:04:91"}, "device_tracker.visitor": {"mac": "aa:bb:cc:00:05:b4"}}})
    assert engine._unifi_clients(hass) == {"aa:bb:cc:00:04:91": phone}   # the ones matched to people
    asked = {"aa:bb:cc:00:04:91", "aa:bb:cc:00:02:78", "aa:bb:cc:00:06:c1"}
    assert engine._unifi_clients(hass, asked) == {"aa:bb:cc:00:04:91": phone, "aa:bb:cc:00:02:78": {"signal": -48}}
    assert [(name, args) for name, args, _ in taps] == [("entries.unifi", (("aa:bb:cc:00:04:91",),)), ("entries.unifi", (tuple(sorted(asked)),))]
    assert "made-up" not in repr(taps)
    assert engine._unifi_clients(types.SimpleNamespace(config_entries=types.SimpleNamespace(async_entries=lambda domain: []))) is None


def test_a_change_in_the_number_of_devices_looks_the_access_points_up_again(api, monkeypatch, taps):
    monkeypatch.setattr(engine.time, "monotonic", lambda: 1000.0)   # the cache is kept for a minute, however long this takes
    calls = []
    monkeypatch.setattr(engine, "_wifi_access_points_uncached", lambda *a: calls.append(1) or {})
    monkeypatch.setattr(engine, "_wifi_ap_cache", {"key": None, "at": 0.0, "out": None})
    monkeypatch.setattr(dr, "async_get", lambda hass: types.SimpleNamespace(devices=dict.fromkeys("abc")), raising=False)

    def asked():
        """Whether the access points were looked up again."""
        before = len(calls)
        engine._wifi_access_points(None, {}, ["02:00:00:00:00:01"])
        return len(calls) > before
    assert (asked(), asked()) == (True, False)
    monkeypatch.setattr(dr, "async_get", lambda hass: 1 / 0)
    assert asked() is True
    assert taps == [("registry.device_count", (), 3)] * 2 + [("registry.device_count", (), None)]


def test_unifi_and_wifi_access_points_read_a_new_style_registry(monkeypatch):
    """The call sites, not just the helper: both read names and areas through
    a registry whose deprecated mapping use raises. _unifi_access_points
    swallows exceptions, so the registry-derived name is what proves it."""
    kitchen = types.SimpleNamespace(id="d1", name="U7 ctrl name", name_by_user="Kitchen E7", manufacturer="Ubiquiti Inc.",
                                    area_id="kitchen", connections={("mac", "aa:bb:cc:00:01:01")})

    class Devices:
        def __iter__(self):
            return iter([kitchen])

        def values(self):
            raise AssertionError("deprecated .devices.values() used")

        def __getitem__(self, key):
            raise AssertionError("deprecated .devices[...] used")

    monkeypatch.setattr(dr, "async_get", lambda hass: types.SimpleNamespace(devices=Devices(), async_get=lambda device_id: None), raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.area_registry", types.SimpleNamespace(async_get=lambda hass: types.SimpleNamespace(
        async_get_area=lambda area_id: types.SimpleNamespace(floor_id="ground") if area_id == "kitchen" else None)))
    hub = types.SimpleNamespace(api=types.SimpleNamespace(devices={"a": types.SimpleNamespace(
        raw={"type": "uap", "mac": "aa:bb:cc:00:01:01", "name": "U7 ctrl name", "num_sta": 3, "state": 1})}))

    class Hass:
        config_entries = types.SimpleNamespace(async_entries=lambda domain: [types.SimpleNamespace(runtime_data=hub)] if domain == "unifi" else [])

    aps = engine._unifi_access_points(Hass())
    assert [(a["name"], a["area_id"]) for a in aps] == [("Kitchen E7", "kitchen")]   # from the registry

    layout = {"floor": [{"name": "Ground", "floor_id": "ground", "zones": [
        {"entity_id": "Kitchen", "area_id": "kitchen", "cords": [{"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1}]}]}]}
    placed = engine._wifi_access_points(Hass(), layout, ["aa:bb:cc:00:01:01"])
    assert placed["aa:bb:cc:00:01:01"]["room"] == "Kitchen" and placed["aa:bb:cc:00:01:01"]["name"] == "Kitchen E7"


def test_a_view_that_cannot_be_built_is_an_empty_one_and_the_failure_is_the_callers(monkeypatch):
    monkeypatch.setattr(engine, "_wifi_now", {"by_person": {"person.robin": {"ap": "x"}}})
    monkeypatch.setattr(engine, "_wifi_cycle", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        engine.begin(None, {}, {})
    assert engine._wifi_now == {"by_person": {}}, "nobody reads the last cycle's"

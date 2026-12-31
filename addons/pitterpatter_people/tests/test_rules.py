"""The rules of people.py: what a GPS tracker is worth, when a phone is asked, who came or went, and the night's room.
The coordinates are judged by the core's persons.py, as they are in the house."""
import types
from datetime import datetime, timedelta, timezone

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
from pitterpatter import persons
from pitterpatter_people import people

NOW_DT = datetime(2026, 9, 24, 21, 0, tzinfo=timezone.utc)
NOW = NOW_DT.timestamp()
HOME = (51.50, -0.10)


def state(value, attrs=None, ago=60.0, changed_ago=None, reported_ago=None):
    """An HA State stand-in: state, attributes, last_updated/last_reported, last_changed."""
    when = NOW_DT - timedelta(seconds=ago)
    return types.SimpleNamespace(state=value, attributes=attrs or {}, last_updated=when,
                                 last_reported=when if reported_ago is None else NOW_DT - timedelta(seconds=reported_ago),
                                 last_changed=NOW_DT - timedelta(seconds=ago if changed_ago is None else changed_ago))


GPS = {"latitude": 51.50, "longitude": -0.10, "gps_accuracy": 15, "source_type": "gps"}
LAYOUT = {"person_trackers": {"person.robin": ["device_tracker.robins_iphone", "device_tracker.robin_smith"]}}


# --- one source -------------------------------------------------------------

def test_a_fresh_gps_tracker_is_usable_with_its_zone_and_coordinates():
    ok, reason, info = people.judge_source("device_tracker.t", state("Hill Academy", GPS), NOW)
    assert ok and reason is None
    assert info["zone"] == "Hill Academy" and info["latitude"] == 51.50 and info["accuracy"] == 15


def test_a_missing_or_unavailable_tracker_is_broken():
    assert people.judge_source("device_tracker.t", None, NOW)[:2] == (False, "not found")
    assert people.judge_source("device_tracker.t", state("unavailable", GPS), NOW)[:2] == (False, "unavailable")
    assert people.judge_source("device_tracker.t", state("unknown"), NOW)[:2] == (False, "unknown")


def test_a_tracker_that_stopped_reporting_is_stale():
    """Robin's Companion app: frozen on home for six days after losing its
    location permission. Six days without a report is not a location."""
    ok, reason, _ = people.judge_source("device_tracker.t", state("home", GPS, ago=6 * 86400), NOW, stale_secs=7200)
    assert not ok and reason.startswith("no report for 144.0 h")


def test_a_polled_tracker_is_dated_by_its_own_last_seen():
    """Life360 writes the tracker on a poll, so Home Assistant's times are
    fresh while the phone last sent a fix three hours ago. That fix is stale,
    and it is no word that someone left after BLE last heard them."""
    seen = (NOW_DT - timedelta(hours=3)).isoformat()
    ok, reason, _ = people.judge_source("device_tracker.t", state("not_home", {**GPS, "last_seen": seen}), NOW, stale_secs=7200)
    assert not ok and reason.startswith("no report for 3.0 h")
    info = people.judge_source("device_tracker.t", state("not_home", {**GPS, "last_seen": seen}), NOW, stale_secs=86400)[2]
    assert info["reported"] == NOW - 3 * 3600 and not persons.gps_left(info, NOW - 600, HOME)
    # A datetime attribute counts the same.
    info = people.judge_source("device_tracker.t", state("not_home", {**GPS, "last_seen": NOW_DT - timedelta(hours=1)}), NOW)[2]
    assert info["reported"] == NOW - 3600


def test_a_last_seen_that_cannot_be_trusted_is_ignored():
    """Ahead of Home Assistant's time (a fast clock), unparseable, or with no
    time zone: Home Assistant's own time stands."""
    for bad in ((NOW_DT + timedelta(hours=1)).isoformat(), "yesterday", "2026-09-24T18:00:00", 12345, None):
        info = people.judge_source("device_tracker.t", state("not_home", {**GPS, "last_seen": bad}), NOW)[2]
        assert info["reported"] == NOW - 60


def test_a_zone_only_tracker_still_gives_its_zone():
    ok, _, info = people.judge_source("device_tracker.t", state("Hill College Dorm"), NOW)
    assert ok and info["zone"] == "Hill College Dorm" and info["latitude"] is None


def test_coordinates_off_the_globe_are_no_coordinates():
    """An infinite latitude would raise in the distance sum and stop everyone's update."""
    for bad in ({"latitude": float("inf")}, {"longitude": 181.0}, {"latitude": float("nan")}):
        ok, _, info = people.judge_source("device_tracker.t", state("not_home", {**GPS, **bad}), NOW)
        assert ok and info["zone"] == "not_home" and info["latitude"] is None and info["longitude"] is None
        assert not persons.gps_left(info, NOW - 300, HOME)
    # Nor is an accuracy no float holds or no int can be made of (the tracker entity rounds it): dropped, the fix still counts.
    for bad in (10 ** 309, float("nan"), float("inf")):
        info = people.judge_source("device_tracker.t", state("not_home", {**GPS, "latitude": 51.54, "gps_accuracy": bad}), NOW)[2]
        assert info["accuracy"] is None and persons.gps_left(info, NOW - 300, HOME)


def test_an_icloud3_stationary_zone_is_not_home_with_the_coordinates_kept():
    """Alex parked 2 km from home for ten minutes: iCloud3 drew StatZon1
    round the phone and the Companion app, person and PitterPatter all said so.
    A polling device is not a place."""
    attrs = {**GPS, "in_zones": ["zone.ic3_stationary_1"]}
    ok, _, info = people.judge_source("device_tracker.t", state("StatZon1", attrs), NOW)
    assert ok and info["zone"] == "not_home" and info["stationary"] is True
    assert info["latitude"] == 51.50 and info["accuracy"] == 15
    # Renamed in iCloud3 ("Parked#"): the zone's entity id still tells.
    renamed = people.judge_source("device_tracker.t", state("Parked2", attrs), NOW)[2]
    assert renamed["zone"] == "not_home" and renamed["stationary"]
    # No in_zones (an older build): the default name is enough.
    assert people.judge_source("device_tracker.t", state("StatZon3", GPS), NOW)[2]["zone"] == "not_home"
    # A real zone is untouched, whatever else is in the list.
    real = people.judge_source("device_tracker.t", state("Hill College", {**GPS, "in_zones": ["zone.hill_college"]}), NOW)[2]
    assert real["zone"] == "Hill College" and real["stationary"] is False
    assert not people.stationary_zone("Station", {})


# --- choosing among sources ---------------------------------------------------

def test_the_usable_sources_keep_their_order_and_the_passed_over_are_named():
    states = {"device_tracker.robins_iphone": state("home", GPS, ago=6 * 86400),
              "device_tracker.robin_smith": state("Hill Academy", GPS)}
    usable, ignored = people.usable_gps(states.get, LAYOUT, "person.robin", NOW)
    assert [g["entity"] for g in usable] == ["device_tracker.robin_smith"]
    assert ignored == [{"entity": "device_tracker.robins_iphone", "reason": "no report for 144.0 h"}]


def test_preference_order_is_honoured_when_both_are_usable():
    states = {"device_tracker.robins_iphone": state("home", GPS), "device_tracker.robin_smith": state("not_home", GPS)}
    usable, ignored = people.usable_gps(states.get, LAYOUT, "person.robin", NOW)
    assert [g["entity"] for g in usable] == ["device_tracker.robins_iphone", "device_tracker.robin_smith"] and ignored == []
    # Heard a moment ago: the first one speaks, whatever another says.
    assert persons.choose_gps(usable, "here", NOW - 5, HOME) is usable[0]


def test_no_sources_configured_means_nothing_chosen():
    assert people.usable_gps(lambda e: None, {}, "person.robin", NOW) == ([], [])
    assert persons.choose_gps([], "away", None) is None


def test_pitterpatter_times_each_fix_itself():
    """Home Assistant's own times move on a restart, on a battery level and on
    a tracker coming back from unavailable; none of those is a new fix."""
    phone, fixes = "device_tracker.robins_iphone", {}
    states = {phone: state("home", GPS, ago=60)}

    def fix_at():
        usable, _ = people.usable_gps(states.get, LAYOUT, "person.robin", NOW, fixes=fixes)
        return usable[0]["fix_at"] if usable else "unusable"

    assert fix_at() is None                                        # the one it started with: no telling how old
    states[phone] = state("home", {**GPS, "battery_level": 40}, ago=5)
    assert fix_at() is None                                        # the same place, said again
    states[phone] = state("home", {}, ago=4)
    assert fix_at() is None                                        # the coordinates left out of one write
    states[phone] = state("home", GPS, ago=3)
    assert fix_at() is None                                        # and back: the same place still
    states[phone] = state("unavailable")
    assert fix_at() is None                                        # out: its last fix is kept
    states[phone] = state("home", GPS, ago=1)
    assert fix_at() is None                                        # back, with the fix it had
    states[phone] = state("not_home", {**GPS, "latitude": 51.54}, ago=20, reported_ago=3)
    assert fix_at() == NOW - 20                                    # a new place: timed from its write
    states[phone] = state("not_home", {**GPS, "latitude": 51.54}, ago=2)
    assert fix_at() == NOW - 20
    assert "fix_at" not in people.usable_gps(states.get, LAYOUT, "person.robin", NOW)[0][0]   # no clock kept, none told
    # Life360 calls the same old fix home now (a zone redrawn): its last_seen dates it, not the write.
    states[phone] = state("home", {**GPS, "last_seen": (NOW_DT - timedelta(seconds=600)).isoformat()}, ago=1)
    assert fix_at() == NOW - 600


def test_coordinates_left_out_of_one_write_are_the_ones_the_fix_had():
    """A road fix written once with the zone alone is the same fix, as old as
    it was: it still shows them gone, so no arrival and second departure are
    made of it, and it is no newer word than it was either."""
    other, fixes = "device_tracker.robin_smith", {}
    states = {other: state("not_home", {**GPS, "latitude": 51.54}, ago=30)}

    def read():
        return people.usable_gps(states.get, LAYOUT, "person.robin", NOW, fixes=fixes)[0][0]

    road = read()
    for write in (state("not_home", {}, ago=4), state("not_home", {}, ago=3), state("unavailable")):
        states[other] = write
        got = read()
        assert (got["latitude"], got["longitude"], got["accuracy"]) == (51.54, -0.10, 15) and got["fix_at"] is road["fix_at"]
        assert got["reported"] == NOW - 30
        assert persons.gps_left(got, NOW - 300, HOME)
        assert not persons.gps_left(got, NOW - 10, HOME)       # heard at home since those coordinates were sent
    states[other] = state("not_home", {**GPS, "latitude": 51.54}, ago=1)
    assert read()["reported"] == NOW - 1 and read()["fix_at"] is road["fix_at"]      # said again in full: a new report
    # Coordinates no fresher than a stale tracker's are not kept: the zone alone is left.
    states[other] = state("not_home", {}, ago=0.2)
    assert people.usable_gps(states.get, LAYOUT, "person.robin", NOW, 0.5, dict(fixes))[0][0]["latitude"] is None
    # Another zone is another place, and an iCloud3 stationary zone is a new one each time: nothing is carried into them.
    for before, zone in (("not_home", "StatZon1"), ("StatZon1", "not_home"), ("not_home", "work"), ("StatZon1", "StatZon2")):
        states[other] = state(before, {**GPS, "latitude": 51.54}, ago=2)
        assert read()["latitude"] == 51.54
        states[other] = state(zone, {}, ago=1)
        assert read()["latitude"] is None
    # A tracker that never had coordinates has none to keep: its report time moves as ever.
    states[other], fixes = state("home", {}, ago=30), {}
    read()
    states[other] = state("home", {}, ago=5)
    assert read()["reported"] == NOW - 5 and read()["fix_at"] is None


def test_a_tracker_that_drops_out_keeps_its_last_fix_until_that_fix_is_stale():
    """Unavailable is no word about where they are: the fix down the road still
    stands, and the "home" the first source sat on is not the only word left.
    It is marked ``out``, and still named as passed over."""
    phone, other, fixes = "device_tracker.robins_iphone", "device_tracker.robin_smith", {}
    states = {phone: state("home", GPS, ago=10), other: state("not_home", {**GPS, "latitude": 51.54}, ago=30)}

    def read(stale=people.GPS_STALE_SECS, fixes=fixes):
        return people.usable_gps(states.get, LAYOUT, "person.robin", NOW, stale, fixes)

    live = read()[0][1]
    for out, why in ((state("unavailable", ago=1), "unavailable"), (state("unknown", ago=1), "unknown"), (None, "not found")):
        states[other] = out
        usable, ignored = read()
        assert usable[1] == {**live, "out": why} and usable[0]["entity"] == phone and "out" not in usable[0]
        assert ignored == [{"entity": other, "reason": why + "; last fix kept"}]
    # No older than any other fix may be: then it is passed over, with the reason it is out.
    usable, ignored = read(stale=20.0)
    assert [g["entity"] for g in usable] == [phone] and ignored == [{"entity": other, "reason": "not found"}]
    # Nothing is kept without the clock, nor for a tracker never seen working.
    assert [g["entity"] for g in read(fixes=None)[0]] == [phone] and [g["entity"] for g in read(fixes={})[0]] == [phone]


# --- Events ----------------------------------------------------------------------

D, M, J, CAT = "person.alex", "person.sam", "person.jamie", "person.meg"
IN = {"arrived": NOW - 3600, "departed": None, "via": "ble"}
OUT = {"arrived": None, "departed": NOW - 3600}


def _types(events):
    return [e for e, _ in events]


def test_a_departure_fires_left_and_the_last_one_everyone_left():
    """Jamie at the dorm all term never holds up "everyone left"."""
    gone = {"arrived": None, "departed": NOW - 60}
    one = people.visit_events({D: IN, M: IN, J: OUT}, {D: gone, M: IN, J: OUT})
    assert one == [("pitterpatter_person_left", {"person": D, "source": "ble", "time": people.visit_attrs(gone)["departed_at"], "people_home": [M]})]
    both = people.visit_events({D: gone, M: IN, J: OUT, CAT: IN}, {D: gone, M: gone, J: OUT, CAT: IN}, {CAT})
    assert _types(both) == ["pitterpatter_person_left", "pitterpatter_everyone_left"]
    assert both[1][1]["person"] == M


def test_an_arrival_fires_arrived_and_first_arrived_into_an_empty_house():
    back = {"arrived": NOW, "departed": None, "via": "gps"}
    events = people.visit_events({D: OUT, M: OUT}, {D: back, M: OUT})
    assert _types(events) == ["pitterpatter_person_arrived", "pitterpatter_first_arrived"]
    assert events[0][1]["source"] == "gps" and events[0][1]["people_home"] == [D]
    assert _types(people.visit_events({D: IN, M: OUT}, {D: IN, M: back})) == ["pitterpatter_person_arrived"]


def test_no_event_for_a_state_merely_found_a_change_of_source_or_a_pet():
    assert people.visit_events({}, {D: IN, M: OUT}) == []                    # first start
    assert people.visit_events({D: IN}, {D: {**IN, "via": "wifi"}}) == []    # same visit, other source
    assert people.visit_events({CAT: IN, D: OUT}, {CAT: OUT, D: OUT}, {CAT}) == []


def test_a_person_no_longer_tracked_does_not_count_as_having_been_home():
    back = {"arrived": NOW, "departed": None, "via": "ble"}
    assert _types(people.visit_events({J: IN, D: OUT}, {D: back})) == ["pitterpatter_person_arrived", "pitterpatter_first_arrived"]


def test_a_restart_blip_between_two_tellings_makes_no_event():
    """Events compare the visits before the settle time with those after it:
    away and back in between is the same side, whatever the arrival time."""
    assert people.visit_events({D: IN}, {D: {"arrived": NOW, "departed": None, "via": "gps"}}) == []


def test_while_settling_only_ble_and_gps_arrivals_go_early():
    """A reload mid-drive must not hold the garage: BLE and GPS arrivals fire at once; a
    Wi-Fi arrival (a router's stale home) and every departure wait for the settle to end."""
    gone = {"arrived": None, "departed": NOW - 60}
    back = {"arrived": NOW, "departed": None, "via": "gps"}
    wifi = {"arrived": NOW, "departed": None, "via": "wifi"}
    before = {D: OUT, M: OUT, J: IN, CAT: OUT}
    early = people.early_arrivals(before, {D: back, M: wifi, J: gone, CAT: {**back, "via": "ble"}, "person.new": back}, NOW - 10)
    assert early == {D: back, M: OUT, J: IN, CAT: {**back, "via": "ble"}}
    # A BLE visit dated by a sighting from before the start (restored, quiet) waits.
    assert people.early_arrivals({D: OUT}, {D: {"arrived": NOW - 120, "departed": None, "via": "ble"}}, NOW - 10) == {D: OUT}
    assert _types(people.visit_events(before, early, {CAT})) == ["pitterpatter_person_arrived"]
    # Once fired it is the baseline, so the end of the settle does not fire it again; the rest fire then.
    assert _types(people.visit_events(early, {D: back, M: wifi, J: gone, CAT: OUT}, {CAT})) == ["pitterpatter_person_arrived", "pitterpatter_person_left"]


# --- asking, moving, sleeping ---------------------------------------------------

def test_should_ask_gps_once_per_quiet_spell():
    ask = people.should_ask_gps
    assert ask("quiet", False, NOW - 130, None)
    assert not ask("quiet", False, NOW - 130, NOW - 130)  # already asked this spell
    assert ask("quiet", False, NOW - 130, NOW - 500)  # heard again since, quiet again
    assert not ask("here", False, NOW - 30, None)
    assert not ask("away", False, NOW - 1000, None)
    assert not ask("quiet", True, NOW - 130, None)
    assert not ask("quiet", False, None, None)


def test_room_changes_need_two_cycles_and_compare_floor():
    K, O, H1, H2 = ("Kitchen", "G"), ("Office", "G"), ("Hall", "G"), ("Hall", "U")
    base, pend = {"a": K, "b": K, "c": H1, "gone": K}, {}
    now = {"a": O, "b": K, "c": H2, "d": K, "pet": O}
    base, pend, ev = people.room_changes(base, pend, now, pets=("pet",))
    assert ev == [] and pend == {"a": O, "c": H2} and base["a"] == K and "gone" not in base and "pet" not in base
    base, pend, ev = people.room_changes(base, pend, now, pets=("pet",))
    assert [e[1]["person"] for e in ev] == ["a", "c"] and ev[1][1]["from_floor"] == "G" and ev[1][1]["floor"] == "U"
    assert base["a"] == O and pend == {}
    # a stray fix then back: nothing
    base, pend, ev = people.room_changes(base, {}, {**now, "a": K}, pets=("pet",))
    base, pend, ev = people.room_changes(base, pend, now, pets=("pet",))
    assert ev == [] and base["a"] == O
    # leaving and arriving make no room change
    base, pend, ev = people.room_changes(base, {}, {**now, "a": None}, pets=("pet",))
    base, pend, ev = people.room_changes(base, pend, {**now, "a": None}, pets=("pet",))
    assert ev == [] and base["a"] is None


def test_slept_in_is_the_room_with_most_of_the_night_and_survives_a_restart():
    import json
    from pitterpatter import runtime
    tz = timezone.utc
    at = lambda h, m=0, d=20: datetime(2026, 11, d, h, m, tzinfo=tz).timestamp()  # noqa: E731
    bed, sofa = ("Bedroom", "Second Floor"), ("Great Room", "Ground Floor")
    t = people.sleep_tally(None, sofa, at(21, 50), tz, 22, 6)
    assert t is None, "before the night: nothing counted"
    for m in range(0, 60, 5):                       # 22:00-23:00 on the sofa
        t = people.sleep_tally(t, sofa, at(22, m), tz, 22, 6)
    t = people.sleep_tally(t, bed, at(23, 0), tz, 22, 6)
    saved = json.loads(json.dumps(runtime.snapshot(at(23, 30), sleep={"person.alex": t})))
    t = runtime.restore(saved, at(2, 0, 21))["sleep"]["person.alex"]   # down until 2 am: the gap counts 5 min at most
    for m in range(0, 240, 5):                      # 02:00-05:55 in bed
        t = people.sleep_tally(t, bed, at(2 + m // 60, m % 60, 21), tz, 22, 6)
    state, attrs = people.sleep_state(t)
    assert state == "Bedroom" and attrs["night"] == "2026-11-20" and attrs["floor"] == "Second Floor" and attrs["tonight"]
    assert attrs["minutes"] == {"Bedroom (Second Floor)": 240, "Great Room (Ground Floor)": 60}
    t = people.sleep_tally(t, sofa, at(9, 0, 21), tz, 22, 6)         # morning: last night stands
    assert people.sleep_state(t)[0] == "Bedroom" and not people.sleep_state(t)[1]["tonight"]
    t = people.sleep_tally(t, sofa, at(22, 0, 21), tz, 22, 6)        # the next night starts afresh
    assert people.sleep_state(t) == ("unknown", {"night": "2026-11-21", "floor": None, "tonight": True, "minutes": {}})
    # Same name on two floors: two rooms. Equal hours: off.
    t = people.sleep_tally(None, bed, at(23, 0), tz, 22, 6)
    t = people.sleep_tally(t, ("Bedroom", "Ground Floor"), at(23, 5), tz, 22, 6)
    t = people.sleep_tally(t, None, at(23, 6), tz, 22, 6)
    assert people.sleep_state(t)[1]["minutes"] == {"Bedroom (Second Floor)": 5, "Bedroom (Ground Floor)": 1}
    assert people.sleep_tally(None, bed, at(23, 0), tz, 22, 22) is None
    # A damaged save drops that person, not the restore.
    bad = {"saved_at": at(23, 0), "things": {}, "sleep": {"a": {"night": "x", "rooms": {"R (F)": 10 ** 400}, "places": {}}, "b": "junk"}}
    assert runtime.restore(bad, at(23, 1))["sleep"] == {}

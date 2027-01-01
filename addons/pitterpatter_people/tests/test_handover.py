"""The real add-on on the real core, which does none of it itself: added, away for a while, and removed.
One person whom only GPS places, and a pet."""
import asyncio
import time
import types

import pytest

import pitterpatter
import pitterpatter_people
from conftest import make_hass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from house import APP, PERSON, PET, PET_SLEEP, SLEEP, Entry, Platform, fix, with_platform
from pitterpatter import api, tuning_page
from pitterpatter_people import engine, sleep
from pitterpatter_people.const import DOMAIN

LEFT, ARRIVED = ["pitterpatter_person_left", "pitterpatter_everyone_left"], ["pitterpatter_person_arrived", "pitterpatter_first_arrived"]
LAYOUT = {"floor": [], "person_trackers": {PERSON: [APP]}, "thing_owners": {"meg": PET}, "thing_classes": {"meg": "cat"},
          "tuning": {"person_log_hours": 0.0, "sleep_start_hour": 0.0, "sleep_end_hour": 24.0}}


class House:
    def __init__(self, tmp_path, monkeypatch):
        self.clock, self.patch = [1_800_000_000.0], monkeypatch
        monkeypatch.setattr(time, "time", lambda: self.clock[0])
        monkeypatch.setattr(pitterpatter_people, "MIN_PITTERPATTER", "2000.1.1")
        monkeypatch.setattr(api, "_failing", set())
        self.hass = hass = make_hass(tmp_path)
        core = types.SimpleNamespace(entry_id="core", domain="pitterpatter", state=ConfigEntryState.LOADED, disabled_by=None)
        self.entries, self.fixes = {"pitterpatter": [core]}, {APP: fix(at=self.clock[0])}
        self.core, self.addon = Platform(hass, "pitterpatter", "core"), Platform(hass, DOMAIN, "people")
        with_platform(hass, self.addon, self.entries)
        hass.states = types.SimpleNamespace(get=self.fixes.get, async_all=lambda domain=None: [])
        hass.config.latitude, hass.config.longitude = 51.50, -0.10
        hass.data.update(pitterpatter={"layout": LAYOUT, "api": api.PitterPatterApi(hass)}, pitterpatter_sensors={}, pitterpatter_add_entities=self.core.add)
        self.start({PERSON: {"arrived": self.clock[0] - 9000, "departed": None, "via": "gps"}})
        pitterpatter._sync_addons(hass)

    def start(self, visits):
        """A start of the engine, with these visits restored."""
        for name, value in {"_person_visits": visits, "_settle_visits": None, "_events_from": 0.0, "_served_at": 0.0, "_gps_held": {}, "_gps_unknown": set(),
                            "_wifi_since": {}, "_wifi_held": {}, "_wifi_lost": {}, "_wifi_settle": {}, "_person_places": {},
                            "_person_last": {}, "_last_seen": {}}.items():
            self.patch.setattr(pitterpatter, name, value)

    def cycle(self, later=10):
        """The events of the cycle, and how the person's place is known."""
        self.clock[0] += later
        self.fixes[APP] = fix(self.fixes[APP].state, self.fixes[APP].attributes["latitude"], self.clock[0])
        self.hass.events.clear()
        pitterpatter._update_person_sensors(pitterpatter._engine, self.hass)
        return [name for name, _ in self.hass.events]

    def settled(self):
        assert self.cycle() == [] and self.cycle(pitterpatter.EVENTS_SETTLE_S + 1) == [] and self.cycle() == []

    def go(self, home):
        self.fixes[APP] = fix("home", 51.50) if home else fix("not_home", 51.54)

    def install(self):
        self.entries[DOMAIN] = [types.SimpleNamespace(entry_id="people")]
        pitterpatter._sync_addons(self.hass)

    def up(self):
        self.entry = Entry()
        assert asyncio.run(pitterpatter_people.async_setup_entry(self.hass, self.entry)) is True

    def serve(self):
        """The add-on is there and up, as it was before the test began."""
        if DOMAIN not in self.entries:
            self.install(), self.up(), self.cycle()

    def down(self):
        assert asyncio.run(pitterpatter_people.async_unload_entry(self.hass, self.entry)) is True
        self.entry.unload()

    def remove(self):
        """In Home Assistant's order: unload, the entry deleted, then async_remove_entry, then the news of it."""
        self.down()
        del self.entries[DOMAIN]
        asyncio.run(pitterpatter_people.async_remove_entry(self.hass, self.entry))
        pitterpatter._sync_addons(self.hass)

    def sleepers(self):
        return {e.entity_id: e.platform for e in er.async_get(self.hass).entities.values() if e.unique_id.startswith("pitterpatter_person_sleep_")}

    def loaded(self, platform):
        # Home Assistant takes an entity off when its registry entry goes.
        return {e.entity_id for e in platform.live if "sleep" in e.unique_id} & set(er.async_get(self.hass).entities)


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = pitterpatter._engine.hooks, dict(pitterpatter.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    engine.reset()
    yield House(tmp_path, monkeypatch)
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)
    engine.nights = None
    engine.reset()


BOTH = {SLEEP, PET_SLEEP}
OURS = {SLEEP: DOMAIN, PET_SLEEP: "pitterpatter"}   # a pet's waits for PitterPatter: Pets


def test_the_sensors_an_older_core_made_go_over_and_wait_with_their_entries(house):
    house.settled()
    registry = er.async_get(house.hass)
    for entity_id, slug in ((SLEEP, "robin"), (PET_SLEEP, "meg")):
        registry.add(entity_id, "pitterpatter", "pitterpatter_person_sleep_" + slug, dr.async_get(house.hass).async_get_device({("pitterpatter", "person_" + slug)}).id)
    entries = {e: registry.entities[e] for e in BOTH}
    house.cycle()
    assert house.sleepers() == dict.fromkeys(BOTH, "pitterpatter") and house.loaded(house.core) == set(), "kept, and nobody's"
    house.install()
    house.cycle()   # a cycle before the add-on is up neither deletes nor makes them
    house.up()
    house.cycle()
    assert house.sleepers() == OURS
    assert (house.loaded(house.core), house.loaded(house.addon)) == (set(), {SLEEP})
    house.down()   # a reload, or disabled
    house.cycle()
    assert house.sleepers() == OURS and house.loaded(house.core) == set()
    house.up()
    house.cycle()
    house.remove()
    house.cycle()
    assert house.sleepers() == dict.fromkeys(BOTH, "pitterpatter")
    assert (house.loaded(house.core), house.loaded(house.addon)) == (set(), set())
    house.serve()   # added again
    assert house.sleepers() == OURS and house.loaded(house.addon) == {SLEEP}
    assert {e: registry.entities[e] for e in BOTH} == entries, "moved, not made again"


def test_the_nights_go_over_and_come_back(house):
    house.settled()
    tally = sleep.sleep_tally(sleep.sleep_tally(None, ("Den", "Up"), house.clock[0] - 20, None, 0.0, 24.0), ("Den", "Up"), house.clock[0] - 10, None, 0.0, 24.0)
    house.hass.data[pitterpatter._PEOPLE_SECTION] = {"sleep": {PERSON: tally}, "asked": {PERSON: 7.0}}   # as an older core saved them
    house.cycle()
    house.install()
    house.cycle()
    kept = pitterpatter._people_state(house.hass, pitterpatter._engine)
    assert kept["sleep"][PERSON]["rooms"] and kept["asked"] == {PERSON: 7.0}, "a restart now saves it"
    house.up()
    house.cycle()
    assert engine._person_sleep[PERSON]["rooms"]["Den (Up)"] >= 10 and engine._gps_asked == {PERSON: 7.0}
    assert er.async_get(house.hass).states[SLEEP]["value"] == "Den"
    house.remove()
    house.cycle()
    kept = pitterpatter._people_state(house.hass, pitterpatter._engine)
    assert kept["sleep"][PERSON]["rooms"]["Den (Up)"] >= 10 and kept["asked"] == {PERSON: 7.0}
    house.serve()
    assert engine._person_sleep[PERSON]["rooms"]["Den (Up)"] >= 10 and engine._gps_asked == {PERSON: 7.0}
    assert er.async_get(house.hass).states[SLEEP]["value"] == "Den"


@pytest.mark.parametrize("again", [False, True])
def test_a_change_of_hands_tells_nothing_twice_and_misses_nothing(house, again):
    """Added for the first time, or removed and added again: the same."""
    house.settled()
    if again:
        house.serve(), house.remove()
        assert house.cycle() == [], "nobody serves"
    house.install()
    assert house.cycle() == [], "nor yet"
    house.up()
    assert house.cycle() == [] and house.cycle() == [], "someone home by GPS alone did not come home"
    house.go(home=False)
    assert house.cycle() == LEFT and house.cycle() == []
    house.go(home=True)
    assert house.cycle() == ARRIVED and house.cycle() == []


def test_what_happens_while_it_reloads_is_told_once_by_the_next(house):
    house.settled()
    house.serve(), house.down()
    house.cycle()
    house.go(home=False)
    assert house.cycle() == []
    house.up()
    assert house.cycle() == LEFT and house.cycle() == []


@pytest.mark.parametrize("before", [0, 1])
def test_a_change_while_the_start_settles(house, before):
    """What was told in the first cycles is not told again, and who left while Home Assistant was down is told when it ends."""
    if before:
        house.serve()
    house.start({PERSON: {"arrived": None, "departed": 5.0, "via": None}})
    house.go(home=True)
    assert [e for _ in range(before) for e in house.cycle()] == (ARRIVED if before else [])
    if before:
        house.remove()
    house.install()
    house.up()
    assert house.cycle() == ([] if before else ARRIVED) and house.cycle() == []
    assert house.cycle(pitterpatter.EVENTS_SETTLE_S + 1) == []


def test_a_restart_where_the_add_on_is_slow_keeps_the_nights_and_the_sensors(house):
    house.settled()
    house.serve()
    engine._gps_asked[PERSON] = 7.0
    saved = pitterpatter._people_state(house.hass, pitterpatter._engine)
    house.down()
    house.hass.data[pitterpatter._PEOPLE_SECTION] = saved   # as read back from disk
    house.start({PERSON: {"arrived": 5.0, "departed": None, "via": "gps"}})
    assert house.cycle() == [] and house.sleepers() == {SLEEP: DOMAIN}
    assert pitterpatter._people_state(house.hass, pitterpatter._engine)["asked"] == {PERSON: 7.0}
    house.up()
    assert house.cycle() == [] and engine._gps_asked == {PERSON: 7.0}
    house.go(home=False)
    assert house.cycle(pitterpatter.EVENTS_SETTLE_S + 1) == LEFT


def test_someone_who_owns_nothing_any_more_loses_the_sensor(house, monkeypatch):
    house.settled()
    house.serve()
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {**LAYOUT, "person_trackers": {}})
    house.cycle()
    assert house.sleepers() == {} and house.loaded(house.addon) == set()
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", LAYOUT)
    house.cycle()
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", None)   # one that could not be read says nothing
    house.cycle()
    assert house.sleepers() == {SLEEP: DOMAIN}


# --- someone only Wi-Fi hears ------------------------------------------------------ #

@pytest.fixture
def wifi(house, monkeypatch):
    """The person has a phone and no GPS tracker. wifi.home: what the router says; wifi.serve(False): nobody reads the router."""
    said = types.SimpleNamespace(home=True)
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {
        "floor": [], "thing_owners": {"phone": PERSON}, "thing_classes": {"phone": "phone"},
        "tuning": {"person_log_hours": 0.0, "wifi_confirm_secs": 0.0}})
    router = {"entity": "device_tracker.router", "home": True, "ap": "ap1", "ap_name": None, "floor": None, "room": None,
              "area_id": None, "floor_id": None, "odds": {}}

    async def save(hass):
        pass

    source = types.SimpleNamespace(
        begin=lambda *args: {"by_person": {}, "assigned": {PERSON: [{"entity": "device_tracker.router"}]}, "aps": {},
                             "candidates": {"device_tracker.router": {"home": said.home, "ap": "ap1", "mac": "aa"}}},
        clients=lambda hass: {}, word=lambda person, view, skip=(): dict(router) if said.home and router["entity"] not in skip else None,
        learn=lambda *args: None, sample=lambda *args: None, state=lambda: None, restore=lambda saved: None, save=save)
    house.entries["pitterpatter_wifi"] = [types.SimpleNamespace(entry_id="wifi")]
    served = []

    def serve(on):
        while served:
            served.pop()()
        if on:
            served.append(api.get(house.hass).register_hook("pitterpatter_wifi", "presence", source))

    serve(True)
    said.serve = serve
    house.start({PERSON: {"arrived": house.clock[0] - 9000, "departed": None, "via": "wifi"}})
    house.settled()
    return said


def _hand_over(house, again):
    """The add-on is added for the first time, or removed and added again: a function that does it."""
    if not again:
        return lambda: (house.install(), house.up())
    house.serve()
    return lambda: (house.remove(), house.install(), house.up())


@pytest.mark.parametrize("home", [True, False])
@pytest.mark.parametrize("again", [False, True])
def test_someone_lost_with_wifi_stays_so_across_a_change_of_hands(house, wifi, again, home):
    change = _hand_over(house, again)
    wifi.serve(False)
    assert house.cycle(30) == [] and house.cycle(60) == [] and PERSON in pitterpatter._wifi_lost
    change()
    assert house.cycle() == [] and house.cycle() == [] and PERSON in pitterpatter._wifi_lost
    wifi.home = home
    wifi.serve(True)
    told = [event for later in (10, 10, pitterpatter.EVENTS_SETTLE_S + 1, 10) for event in house.cycle(later)]
    assert told == (LEFT if again and not home else [])   # on a first install nobody has read GPS: silence was no word


def test_nobody_is_told_as_left_when_gps_and_wifi_both_go_unread_at_once(house, wifi):
    house.install()
    wifi.serve(False)
    assert [event for later in (10, 30, 60, 400) for event in house.cycle(later)] == []
    house.up()
    wifi.serve(True)
    assert [event for later in (10, 10, 400) for event in house.cycle(later)] == []
    wifi.home = False
    assert [event for _ in range(3) for event in house.cycle()] == LEFT


@pytest.mark.parametrize("home", [True, False])
@pytest.mark.parametrize("again", [False, True])
def test_after_the_hour_someone_lost_with_wifi_is_forgotten_silently(house, wifi, again, home):
    change = _hand_over(house, again)
    wifi.serve(False)
    house.cycle(30), house.cycle(60)
    change()
    assert house.cycle() == [] and house.cycle(pitterpatter.WIFI_LOST_S) == [] and house.cycle() == []
    wifi.home = home
    wifi.serve(True)
    assert [event for later in (10, 10, pitterpatter.EVENTS_SETTLE_S + 1, 10) for event in house.cycle(later)] == []


@pytest.mark.parametrize("by", ["gps", "wifi"])
@pytest.mark.parametrize("home", [True, False])
@pytest.mark.parametrize("again", [False, True])
def test_who_comes_or_goes_in_the_cycle_of_the_change_is_told_once(house, request, again, home, by):
    router = request.getfixturevalue("wifi") if by == "wifi" else None

    def go(there):
        house.go(there)
        if router:
            router.home = there

    house.settled()
    change = _hand_over(house, again)
    if home:
        go(False)
        assert [e for _ in range(3) for e in house.cycle()] == (LEFT if again else [])
    go(home)
    change()
    # Else nobody has read their GPS before: whom the add-on finds at home is taken as found, though Wi-Fi had them out.
    known = again or (by == "wifi" and not home)
    assert house.cycle() == ((ARRIVED if home else LEFT) if known else [])
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


def test_the_add_on_is_told_once_that_it_serves(house, monkeypatch):
    told, ours = [], engine.restore
    monkeypatch.setattr(pitterpatter_people.SOURCE, "restore", lambda saved: (told.append("add-on"), ours(saved)))

    def syncs():
        for _ in range(2):
            pitterpatter._sync_addons(house.hass)
            house.cycle()
        seen, told[:] = list(told), []
        return seen

    assert syncs() == []
    house.install()
    assert syncs() == []
    house.up()
    assert syncs() == ["add-on"]
    house.down()
    house.up()
    assert syncs() == ["add-on"]
    house.remove()
    assert syncs() == []


# --- what happens while nobody serves ----------------------------------------------- #

@pytest.fixture
def proxies(house, wifi):
    """The person's phone is heard by the proxies and not on Wi-Fi."""
    wifi.home, said = False, types.SimpleNamespace(home=True)
    cycle = house.cycle

    def heard(later=10):
        if said.home:
            pitterpatter._last_seen["phone"] = {"updated": house.clock[0] + later}
        return cycle(later)

    house.cycle = heard
    house.start({PERSON: {"arrived": house.clock[0] - 9000, "departed": None, "via": "ble"}})
    house.settled()
    return said


def _gap(house, reload):
    """Nobody serves from here: the add-on is new, or goes. The function brings it (back)."""
    house.install()
    if reload:
        house.up(), house.cycle(), house.down()
    return house.up


def _away(house, there):
    """They leave before the add-on is there to tell it."""
    there.home = False
    assert [e for later in (10, 1000, 10) for e in house.cycle(later)] == []
    assert pitterpatter._person_visits[PERSON]["arrived"] is None


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("comes", [True, False])
@pytest.mark.parametrize("long", [False, True])
def test_who_comes_or_goes_in_a_short_gap_is_told_once_after_it(house, request, reload, comes, long):
    there = request.getfixturevalue("wifi" if comes else "proxies")
    if comes:
        _away(house, there)
    else:   # quiet for nearly away_after_secs, which end in the gap
        there.home = False
        assert house.cycle(880) == []
    back = _gap(house, reload)
    there.home = comes
    assert [e for later in (10, 10, 10, pitterpatter.EVENTS_SETTLE_S if long else 10) for e in house.cycle(later)] == []
    # Added for the first time, nobody had read their GPS: they are taken as it finds them.
    assert (pitterpatter._person_visits[PERSON]["arrived"] is not None) == (comes or not reload)
    back()
    assert house.cycle() == ([] if long or not reload else ARRIVED if comes else LEFT)
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []
    assert (pitterpatter._person_visits[PERSON]["arrived"] is not None) == comes


@pytest.mark.parametrize("reload", [False, True])
def test_who_comes_and_goes_again_within_the_gap_is_not_told(house, wifi, reload):
    _away(house, wifi)
    back = _gap(house, reload)
    for wifi.home in (True, False):
        house.cycle(), house.cycle()
        assert (pitterpatter._person_visits[PERSON]["arrived"] is not None) == (wifi.home or not reload)
    back()
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


@pytest.mark.parametrize("reload", [False, True])
def test_someone_lost_with_wifi_through_the_gap_is_not_told_when_it_returns(house, wifi, reload):
    wifi.serve(False), house.cycle(), house.cycle(pitterpatter.WIFI_GRACE_S + 1)
    back = _gap(house, reload)
    house.cycle(), house.cycle()
    assert PERSON in pitterpatter._wifi_lost
    back()
    assert house.cycle() == []
    wifi.serve(True)
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


def test_someone_who_came_in_a_long_gap_and_was_then_lost_with_wifi_is_not_told_either(house, wifi):
    _away(house, wifi)
    back = _gap(house, True)
    wifi.home = True
    house.cycle(pitterpatter.EVENTS_SETTLE_S + 1), house.cycle()
    wifi.serve(False), house.cycle(), house.cycle(pitterpatter.WIFI_GRACE_S + 1)
    assert PERSON in pitterpatter._wifi_lost
    back()
    assert house.cycle() == []
    wifi.serve(True)
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


def test_someone_who_appears_in_the_gap_is_taken_as_found(house, wifi):
    back = _gap(house, True)
    pitterpatter._person_visits.pop(PERSON), pitterpatter._settle_visits.pop(PERSON)
    house.cycle()
    assert pitterpatter._person_visits[PERSON]["arrived"]
    back()
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


def _unread(house, fails, monkeypatch):
    """Nobody reads GPS from here, as the add-on is away or as it keeps failing. The function ends that."""
    house.serve()
    if not fails:
        house.down()
        return house.up
    usable = engine.people.usable_gps
    monkeypatch.setattr(engine.people, "usable_gps", lambda *args: 1 / 0)
    return lambda: monkeypatch.setattr(engine.people, "usable_gps", usable)


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("home", [True, False])
def test_who_comes_or_goes_by_gps_alone_in_a_long_gap_is_not_told(house, monkeypatch, home, fails):
    house.settled()
    house.go(not home), house.cycle()
    back = _unread(house, fails, monkeypatch)
    house.go(home)
    assert [e for later in (10, 400, 10) for e in house.cycle(later)] == []
    back()
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []
    house.go(not home)   # what follows is told once
    assert house.cycle() == (LEFT if home else ARRIVED) and house.cycle() == []


@pytest.mark.parametrize("home", [True, False])
@pytest.mark.parametrize("after", [10, 400])
def test_someone_the_proxies_lose_in_a_long_gap_is_taken_as_gps_finds_them(house, proxies, monkeypatch, home, after):
    """GPS alone can say that they never left. Whether BLE's silence or the end of the held GPS comes first is no matter."""
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {
        **house.hass.data["pitterpatter"]["layout"], "person_trackers": {PERSON: [APP]}})
    house.cycle()
    back = _gap(house, True)
    assert house.cycle(after) == []
    proxies.home = False
    house.go(home)
    assert [e for later in (10, 1000, 10) for e in house.cycle(later)] == []
    back()
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []
    house.go(not home)
    assert house.cycle() == (LEFT if home else ARRIVED) and house.cycle() == []


@pytest.mark.parametrize("gps", [True, False])
def test_a_phone_that_is_only_quiet_says_nothing_of_who_left_in_a_long_gap(house, proxies, monkeypatch, gps):
    """GPS would have told it minutes ago. Without a tracker the quiet decides, and ends after the gap as at any time."""
    if gps:
        monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {
            **house.hass.data["pitterpatter"]["layout"], "person_trackers": {PERSON: [APP]}})
    house.cycle()
    back = _gap(house, True)
    assert house.cycle(400) == []
    proxies.home = False
    house.go(home=False)
    assert [e for later in (10, 400) for e in house.cycle(later)] == []
    back()
    assert house.cycle() == [] and house.cycle() == []
    assert house.cycle(600) == ([] if gps else LEFT)


@pytest.mark.parametrize("home", [True, False])
def test_what_the_tracker_says_of_a_visit_nobody_can_judge_stays(house, monkeypatch, home):
    """arrived_at and departed_at run automations when they leave None."""
    seen = []
    monkeypatch.setitem(house.hass.data, "pitterpatter_trackers", {
        PERSON.split(".")[1]: types.SimpleNamespace(set_fix=lambda fix: seen.append((fix["arrived_at"], fix["departed_at"])))})
    house.settled()
    house.go(home), house.cycle(), seen.clear()
    back = _gap(house, True)
    house.cycle(), house.cycle(400), house.cycle()
    back()
    house.cycle(), house.cycle()
    assert len(seen) >= 5 and len(set(seen)) == 1


@pytest.mark.parametrize("home", [True, False])
def test_a_restart_while_nobody_can_say_tells_nothing_old(house, home):
    house.settled()
    house.go(not home), house.cycle()
    _gap(house, True)
    house.go(home), house.cycle(), house.cycle(400)
    saved = pitterpatter._told_visits(pitterpatter._people(pitterpatter._engine))
    assert PERSON not in saved, "neither home nor gone"
    house.start(saved)
    house.up()
    assert [e for later in (10, 10, 400, 10) for e in house.cycle(later)] == []
    house.go(not home)
    assert house.cycle() == (LEFT if home else ARRIVED) and house.cycle() == []


def _restart(house):
    """Home Assistant stops and starts: the visits come back from the runtime file alone."""
    asyncio.run(pitterpatter._save_runtime(house.hass, final=True))
    engine.reset()
    house.start({})
    asyncio.run(pitterpatter._restore_runtime(house.hass))


@pytest.mark.parametrize("cycles", [(), (10,), (10, 400, 10)])
@pytest.mark.parametrize("late", [False, True])
def test_restarts_without_the_add_on_keep_when_someone_home_by_gps_alone_arrived(house, late, cycles):
    since = pitterpatter._person_visits[PERSON]["arrived"]
    if late:   # it has an entry and does not serve
        house.install()
    assert [e for later in (10, 400, 10) for e in house.cycle(later)] == [] and PERSON in pitterpatter._gps_unknown
    for _ in range(2):   # the doubt is kept through a restart in the settling of the one before
        _restart(house)
        assert [e for later in cycles for e in house.cycle(later)] == []
        assert PERSON in pitterpatter._gps_unknown
    house.install(), house.up()
    assert [e for later in (10, 10, 400, 10) for e in house.cycle(later)] == []
    assert pitterpatter._person_visits[PERSON]["arrived"] == since and PERSON not in pitterpatter._gps_unknown
    house.go(home=False)
    assert house.cycle() == LEFT and house.cycle() == []


@pytest.mark.parametrize("home", [True, False])
@pytest.mark.parametrize("cycles", [(), (10,), (10, 400, 10)])
def test_whom_a_restart_without_the_add_on_reads_away_is_told_as_arrived_only_after_gps_said_so(house, home, cycles):
    """Bluetooth or Wi-Fi alone had them out: GPS finds them at home, or really away."""
    house.start({PERSON: {"arrived": None, "departed": 5.0}})
    house.go(home)
    assert [e for later in (10, 400, 10) for e in house.cycle(later)] == [] and PERSON in pitterpatter._gps_unknown
    _restart(house)
    assert pitterpatter._person_visits[PERSON]["departed"] == 5.0
    assert [e for later in cycles for e in house.cycle(later)] == []
    house.install(), house.up()
    assert [e for later in (10, 10, 400, 10) for e in house.cycle(later)] == []
    assert (pitterpatter._person_visits[PERSON]["arrived"] is not None) == home
    house.go(not home)
    assert house.cycle() == (LEFT if home else ARRIVED) and house.cycle() == []


def test_a_restart_with_the_add_on_later_than_the_settling_tells_nothing_old(house):
    house.settled()
    house.install()
    house.start({PERSON: {"arrived": 5.0, "departed": None, "via": "gps"}})
    house.go(home=False)
    assert [e for later in (10, 400, 10) for e in house.cycle(later)] == []
    house.up()
    assert house.cycle() == [] and house.cycle() == []


def test_a_gps_that_failed_before_the_gap_counts_from_its_last_reading(house, monkeypatch):
    house.settled()
    back = _unread(house, True, monkeypatch)
    house.cycle(), house.cycle(200)
    house.down()
    house.go(home=False), house.cycle(110)
    back(), house.up()
    assert house.cycle() == [] and house.cycle() == []


@pytest.mark.parametrize("home", [True, False])
def test_someone_lost_with_wifi_too_in_a_long_gap_is_taken_up_silently(house, wifi, home):
    wifi.serve(False)
    back = _gap(house, True)
    house.cycle(), house.cycle(90), house.cycle(400)
    back()
    assert house.cycle() == [] and house.cycle() == [], "GPS is read again and knows nothing of them"
    wifi.home = home
    wifi.serve(True)
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []
    wifi.home = not home
    assert [e for _ in range(3) for e in house.cycle()] == (LEFT if home else ARRIVED)


# --- an add-on that fails, and a PitterPatter that is away ----------------------------------- #

@pytest.mark.parametrize("fails", [1, 50])
def test_gps_that_cannot_be_read_says_nobody_has_left(house, fails):
    house.settled()
    house.serve()

    def broken(*args):
        raise RuntimeError("broken")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine.people, "usable_gps", broken)
        assert [e for _ in range(fails) for e in house.cycle()] == []
    assert house.cycle() == [] and house.cycle() == []
    house.go(home=False)
    assert house.cycle() == LEFT and house.cycle() == []


@pytest.fixture
def two(house, monkeypatch):
    """Robin is home by GPS alone; Sam has a phone and no tracker. two.sam: whether the proxies hear it; two.broken: GPS fails."""
    said, sam = types.SimpleNamespace(sam=True, broken=None), "person.sam"
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {
        "floor": [], "person_trackers": {PERSON: [APP]}, "thing_owners": {"tag": PERSON, "phone": sam},
        "thing_classes": {"phone": "phone"}, "tuning": {"person_log_hours": 0.0}})
    cycle, usable = house.cycle, engine.people.usable_gps

    def heard(later=10):
        if said.sam:
            pitterpatter._last_seen["phone"] = {"updated": house.clock[0] + later}
        return cycle(later)

    def read(state, layout, person, *rest):
        return 1 / 0 if said.broken in ("both", person) else usable(state, layout, person, *rest)

    monkeypatch.setattr(engine.people, "usable_gps", read)
    house.cycle = heard
    since = {"arrived": house.clock[0] - 9000, "departed": None}
    house.start({PERSON: {**since, "via": "gps"}, sam: {**since, "via": "ble"}})
    house.settled()
    house.serve()
    return said


@pytest.mark.parametrize("broken", ["both", PERSON])
@pytest.mark.parametrize("comes", [True, False])
@pytest.mark.parametrize("long", [False, True])
def test_who_comes_or_goes_while_gps_fails_does_not_empty_or_fill_the_house(house, two, comes, long, broken):
    """Robin is home all the time, and nobody can say so while GPS fails."""
    two.sam = False
    if comes:
        assert [e for later in (10, 1000, 10) for e in house.cycle(later)] == LEFT[:1]
    else:
        assert house.cycle(700 if long else 880) == []
    two.broken = broken
    house.cycle()
    if long:
        assert house.cycle(310) == []
    two.sam = comes
    assert [e for _ in range(3) for e in house.cycle()] == [], "nobody can say whether that was the last"
    two.broken = None
    assert house.cycle() == ([] if long else ARRIVED[:1] if comes else LEFT[:1])
    assert [e for later in (10, 10) for e in house.cycle(later)] == []
    two.sam = not comes   # what follows is told once, and Robin still counts
    assert [e for later in (10, 1000, 10) for e in house.cycle(later)] == (LEFT[:1] if comes else ARRIVED[:1])


def test_what_changed_while_gps_failed_is_told_by_whoever_takes_over_within_minutes(house, two):
    two.sam = False
    assert house.cycle(880) == []
    two.broken = PERSON
    assert [e for _ in range(3) for e in house.cycle()] == []
    house.down()
    assert house.cycle() == []
    two.broken = None
    house.up()
    assert [e for _ in range(3) for e in house.cycle()] == LEFT[:1]


def test_a_start_with_nobody_serving_goes_by_ble_alone(house, two):
    house.down()
    house.start({})
    assert house.cycle() == [] and pitterpatter._person_visits["person.sam"]["via"] == "ble"


def test_gps_that_fails_while_a_start_settles_loses_nobody_who_left_before_it(house, two):
    since = {"arrived": house.clock[0] - 9000, "departed": None}
    house.start({PERSON: {**since, "via": "gps"}, "person.sam": {**since, "via": "ble"}})
    house.go(home=False)
    two.broken = PERSON
    assert house.cycle() == [] and house.cycle() == []
    two.broken = None
    assert house.cycle() == [] and house.cycle(pitterpatter.EVENTS_SETTLE_S + 1) == LEFT[:1]


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("other", [None, "phone", "phone without a position", "watch"])
def test_a_watch_left_at_home_brings_nobody_back_while_nobody_reads_gps(house, monkeypatch, fails, other):
    """GPS had them down the road and the watch ruled out. Only their phone, or the watch on the wrist, says they are back."""
    monkeypatch.setitem(house.hass.data["pitterpatter"], "layout", {
        "floor": [], "person_trackers": {PERSON: [APP]}, "thing_owners": {"watch": PERSON, "phone": PERSON},
        "thing_classes": {"watch": "watch", "phone": "phone"}, "tuning": {"person_log_hours": 0.0}})
    rest, heard, cycle = {"watch": house.clock[0] - 9000, "phone": house.clock[0]}, {"watch"}, house.cycle
    monkeypatch.setattr(pitterpatter, "_arrived_at", lambda state, hass, layout, ent, row, now: rest[ent])

    def hear(later=10):
        now = house.clock[0] + later
        pitterpatter._last_seen.update({thing: {"updated": now} for thing in heard})
        house.hass.data["pitterpatter"]["apitricords"] = [
            {"ent": thing, "updated": now, "zone": "Den", "sub_zone": "unknown", "floor": "Up"} for thing in heard
            if thing != "phone" or other == "phone"]
        return cycle(later)

    house.cycle = hear
    house.settled()
    house.serve()
    house.go(home=False)
    assert house.cycle() == LEFT and house.cycle() == []
    back = _unread(house, fails, monkeypatch)
    assert [e for later in (10, 400, 10) for e in house.cycle(later)] == []
    if other:
        thing = other.split()[0]
        heard.add(thing)
        rest[thing] = house.clock[0]
        house.go(home=True)
        house.cycle(), house.cycle()
    assert (PERSON in pitterpatter._gps_unknown) == (other is None)
    back()
    assert [e for later in (10, 10, 400) for e in house.cycle(later)] == []


@pytest.mark.parametrize("again", [False, True])
def test_someone_who_owns_nothing_any_more_loses_the_sensor_after_a_change_of_hands_too(house, again):
    house.settled()
    house.serve()
    house.down()
    house.hass.data["pitterpatter"]["layout"] = {**LAYOUT, "person_trackers": {}}   # the core has seen it, and has no such sensor now
    house.cycle()
    assert SLEEP in house.sleepers()
    if again:
        house.entry = Entry()
        del house.entries[DOMAIN]
        asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
        pitterpatter._sync_addons(house.hass)
        house.cycle()
        house.install()
    house.up()
    house.cycle()
    assert house.sleepers() == {}


@pytest.mark.parametrize("removed", [True, False])
def test_the_nights_outlive_a_pitterpatter_that_was_disabled(house, removed):
    house.settled()
    house.install(), house.up(), house.cycle(), house.cycle()
    engine._gps_asked[PERSON] = 7.0
    nights = engine.state()
    pitterpatter._stop_serving(house.hass)   # its unload, in this order
    asyncio.run(pitterpatter._save_runtime(house.hass, final=True))
    house.down()                        # the add-on's reload, whose setup waits
    if removed:
        del house.entries[DOMAIN]
        asyncio.run(pitterpatter_people.async_remove_entry(house.hass, house.entry))
    pitterpatter._sync_addons(house.hass)
    asyncio.run(pitterpatter._restore_runtime(house.hass))
    pitterpatter._serve_addons(house.hass)
    if not removed:
        house.up()
    assert nights["sleep"] and (pitterpatter._people_state(house.hass, pitterpatter._engine) if removed else engine.state()) == nights

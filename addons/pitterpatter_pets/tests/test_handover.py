"""The real add-on on the real engine: its rules, settings and points as it comes, reloads and goes."""
import asyncio
import sys
import types
from collections import deque
from pathlib import Path

import pytest
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady

import conftest  # noqa: F401 - the stubs, before the core is imported
import pitterpatter
import pitterpatter_pets
from house import House
from pitterpatter import api, storage, tuning_page
from pitterpatter_pets import engine
from pitterpatter_pets.const import DOMAIN

ADDONS = Path(__file__).resolve().parents[2]
sys.path += [str(ADDONS.parent / "tests"), str(ADDONS / "pitterpatter_pets_toybox/custom_components")]   # last: this folder's go first
import cycle_house  # noqa: E402 - the core's own house for real engine passes
import test_setup as core_setup  # noqa: E402 - its stand-ins for a whole setup
from test_cycle_recorder import _state  # noqa: E402
from pitterpatter_pets_toybox import sensor as toybox  # noqa: E402

IN, OUT = (0.5, 0.5), (5.0, 5.0)   # by a proxy, and seven metres from every one of four


class RealHouse(House):
    """A cat and a dog. ``beyond`` holds the things whose smoothed fix is three metres past the wall, ``moving``
    ({thing: (Shake, Fall)}) what their collars said for the ten seconds up to each cycle."""

    def __init__(self, tmp_path, monkeypatch, pets=True, outside_secs=0.0):
        self.loop, self.beyond, self.moving, self.where = asyncio.new_event_loop(), set(), {}, {}
        kalman = pitterpatter._kalman_position_update
        monkeypatch.setattr(pitterpatter, "_kalman_position_update",
                            lambda state, thing, *rest: (-300.0, 500.0) if thing in self.beyond else kalman(state, thing, *rest))
        monkeypatch.setattr(pitterpatter, "_slot_share", self._shook)
        hass, self.bermuda, _asked = self.loop.run_until_complete(cycle_house.open_house(tmp_path, monkeypatch))
        super().__init__(hass)
        layout = cycle_house._layout()
        if pets:
            layout["thing_classes"].update(meg="cat", rex="dog")
            layout["thing_owners"].update(meg="person.meg")
            self.where = {"meg": IN, "rex": IN}
        layout["tuning"].update(outside_secs=outside_secs)
        layout["floor"][0]["zones"][1]["door"] = cycle_house.DOOR   # the Dining room's
        self.door("on")
        hass._store_backing[storage.STORAGE_KEY_LAYOUT] = layout
        self.loop.run_until_complete(cycle_house.start(hass))
        pitterpatter._serve_addons(hass)
        monkeypatch.setattr(pitterpatter_pets, "MIN_PITTERPATTER", "2000.1.1")

    def _shook(self, state, thing, beacon, now):
        if thing not in self.moving:
            return None
        state.slot_runs[thing] = deque([(now - 10.0, *self.moving[thing]), (now, *self.moving[thing])])
        return {"n": 0}

    def cycle(self, **where):
        """{thing: the room it reads} after one engine pass."""
        self.where.update(where)
        self.bermuda(True, more={(thing, f"02:00:00:00:03:1{n}"): at for n, (thing, at) in enumerate(self.where.items())})
        self.loop.run_until_complete(pitterpatter._cycle_once(self.hass))
        return {row["ent"]: "Outside" if row["outside"] else row["zone"] for row in pitterpatter.apitricords}

    def install(self):
        """Its entry is there, and it is not set up yet: Home Assistant starting, or the add-on slow to."""
        self.entries[DOMAIN] = [types.SimpleNamespace(entry_id="pets", disabled_by=None, state=ConfigEntryState.LOADED)]
        pitterpatter._sync_addons(self.hass)

    def remove(self):
        """In Home Assistant's order: unload, the entry deleted, then async_remove_entry, then the news of it."""
        self.down()
        del self.entries[DOMAIN]
        asyncio.run(pitterpatter_pets.async_remove_entry(self.hass, self.entry))
        pitterpatter._sync_addons(self.hass)

    def door(self, says):
        new, get = _state(cycle_house.DOOR, says), self.hass.states.get
        self.hass.states.get = lambda eid: new if eid == cycle_house.DOOR else get(eid)

    def _core_is(self, state):
        self.core.state = state
        pitterpatter.async_dispatcher_send(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, self.core)

    def whole(self, monkeypatch):
        """What the core's own unload and setup need besides. Its two loops are not started: cycle() is their pass."""
        hass, entries = self.hass, self.hass.config_entries

        async def nothing(*args, **more):
            return True

        def create_task(coro):
            if coro.__name__ == "update_tracked_entities":
                return core_setup._Task(coro)
            return self.loop.create_task(coro)

        full = core_setup._full_hass(Path(hass.config.path("")), None)
        hass.http, hass.services, hass.is_running, hass.state, hass.async_create_task = full.http, full.services, True, full.state, create_task
        hass.bus.async_listen_once = lambda event, target: lambda: None
        forward = entries.async_forward_entry_setups

        async def set_up(entry, platforms):
            if entry is not self.core:
                await forward(entry, platforms)

        entries.async_forward_entry_setups, entries.async_unload_platforms = set_up, nothing
        monkeypatch.setattr(pitterpatter.panel_custom, "async_register_panel", nothing)
        core, was = core_setup._Entry(), self.core
        core.entry_id, core.domain, core.state, core.disabled_by = was.entry_id, was.domain, was.state, None
        self.core = self.entries["pitterpatter"][0] = core

    def stop_core(self, new_code=False):
        """``new_code``: nothing is left in memory, as after reload_code or a restart; else the entry is reloaded only."""
        self._core_is(ConfigEntryState.UNLOAD_IN_PROGRESS)
        assert self.loop.run_until_complete(pitterpatter.async_unload_entry(self.hass, self.core))
        while self.core.on_unload:
            self.core.on_unload.pop()()
        self._core_is(ConfigEntryState.NOT_LOADED)
        if new_code:
            self.loop.run_until_complete(pitterpatter._reset_runtime_state(self.hass))
            cycle_house._reset_thing_state()
            pitterpatter._cat_activity.clear()
            pitterpatter._engine.hooks = AT_IMPORT

    def start_core(self):
        self._core_is(ConfigEntryState.SETUP_IN_PROGRESS)
        assert self.loop.run_until_complete(pitterpatter.async_setup_entry(self.hass, self.core))
        self.loop.run_until_complete(pitterpatter._start_layout(self.hass))   # its loops' first step
        self._core_is(ConfigEntryState.LOADED)

    def points(self, thing="meg"):
        return sum(self.hass.data["pitterpatter"]["api"].pet_activity()["things"][thing]["buckets"].values())


@pytest.fixture
def make(tmp_path, monkeypatch):
    was = pitterpatter._engine.hooks, dict(pitterpatter.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    monkeypatch.setattr(api, "_failing", set())
    monkeypatch.setattr(pitterpatter, "_cat_activity", {})
    made = []

    def make(**how):
        made.append(RealHouse(tmp_path, monkeypatch, **how))
        return made[-1]

    yield make
    for house in made:
        pitterpatter._stop_loops(house.hass)
        house.loop.run_until_complete(pitterpatter.cycle_recorder.async_close(house.hass))
        house.loop.close()
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


@pytest.fixture
def house(make):
    return make()


AT_IMPORT = pitterpatter._engine.hooks   # the groups that are the core's own
STEPS = {"install": ("install", "up"), "reload": ("down", "up"), "remove": ("remove",)}


# --- outside --------------------------------------------------------------------- #

def test_stopped_for_a_while_a_cat_stays_in_and_a_dog_stays_in_the_garden(house, caplog):
    house.install(), house.up()
    house.beyond.add("meg")
    assert house.cycle(rex=OUT)["rex"] == "Outside"
    house.down()
    for place in (OUT, IN, OUT):   # a dog that nobody can judge stays where it was
        rooms = house.cycle(rex=place)
        assert rooms["rex"] == "Outside" and rooms["meg"] != "Outside"
    house.up()
    rooms = house.cycle(rex=OUT)
    assert rooms["rex"] == "Outside" and rooms["meg"] != "Outside"
    assert house.cycle(rex=IN)["rex"] != "Outside"
    assert not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]


def test_with_its_entry_disabled_a_dog_goes_by_the_distance_rule_after_five_minutes(house):
    house.install(), house.up()
    assert house.cycle(rex=OUT)["rex"] == "Outside"
    house.down()
    house.entries[DOMAIN][0].disabled_by = "user"
    pitterpatter._sync_addons(house.hass)
    assert house.cycle(rex=IN)["rex"] == "Outside"
    state = pitterpatter._engine.outside_state["rex"]
    state["unread_since"] -= 299
    assert house.cycle(rex=IN)["rex"] == "Outside"
    state["unread_since"] -= 1
    assert house.cycle(rex=OUT)["rex"] != "Outside", "few and far proxies say nothing now"
    house.beyond.add("rex")
    assert house.cycle(rex=OUT)["rex"] == "Outside"


def test_after_a_restart_with_the_add_on_late_both_start_inside_until_it_is_there(house):
    """The core keeps no outside state over a restart, whoever has the pets."""
    house.beyond.add("meg")
    house.install()
    rooms = house.cycle(rex=OUT)
    assert "Outside" not in (rooms["rex"], rooms["meg"])
    house.up()
    rooms = house.cycle(rex=OUT)
    assert rooms["rex"] == "Outside" and rooms["meg"] != "Outside"


def test_the_rules_come_with_the_add_on_at_once_and_go_with_it_at_once(house):
    house.beyond.add("meg")
    for change in (None, "install", "reload", "remove"):
        for step in STEPS.get(change, ()):
            getattr(house, step)()
        served = change in ("install", "reload")
        assert list(pitterpatter._engine.hooks["pets"]) == [DOMAIN] * served
        for place in (OUT, IN):
            rooms = house.cycle(rex=place)
            assert (rooms["rex"] == "Outside") is (served and place == OUT), change
            assert (rooms["meg"] == "Outside") is not served, "without it a cat is placed like any other thing"


def test_the_add_on_goes_by_the_stored_settings(house):
    house.install(), house.up()
    storage.get_layout(house.hass)["tuning"]["outside_faint_prox"] = 0.0
    assert house.cycle(rex=OUT)["rex"] != "Outside", "0 is off"
    storage.get_layout(house.hass)["tuning"].update(outside_faint_prox=4.0, outside_faint_m=9.0)
    assert house.cycle(rex=OUT)["rex"] != "Outside", "the nearest proxy is seven metres away"
    storage.get_layout(house.hass)["tuning"].update(outside_faint_m=7.0)
    assert house.cycle(rex=OUT)["rex"] == "Outside"


# --- settings ---------------------------------------------------------------------- #

def test_the_settings_are_there_while_the_add_on_runs_each_in_its_place_and_what_is_stored_stays(house):
    def now():
        return dict(pitterpatter.TUNING_SPEC), {group: list(rows) for group, rows in tuning_page.PAGE.items()}

    stored = storage.get_layout(house.hass)["tuning"]
    stored.update(outside_faint_prox=4.0, door_pet_out_secs=900.0)
    was, before = dict(stored), now()
    for step in ("install", "up", "down", "up", "remove"):
        getattr(house, step)()
        spec, page = now()
        assert storage.get_layout(house.hass)["tuning"] == was, step
        if step != "up":
            assert (spec, page) == before, step
            continue
        for group, after, settings in engine.TUNING:
            at = page[group].index(after) + 1
            assert page[group][at:at + len(settings)] == list(settings) and settings.keys() <= spec.keys()
        assert spec.keys() - before[0].keys() == {name for _, _, settings in engine.TUNING for name in settings}


# --- the points ----------------------------------------------------------------------- #

REGULAR, FAST = 10 / 60, 4 * 10 / 60   # what ten seconds earn


def test_the_points_are_kept_through_every_change_and_earned_while_the_add_on_is_there(house):
    house.moving.update(meg=(True, False), rex=(False, True))
    house.cycle()
    meg = rex = 0
    for change in ("install", "reload", "remove"):
        for step in STEPS[change]:
            getattr(house, step)()
            assert (house.points("meg"), house.points("rex")) == pytest.approx((meg, rex)), (change, step)
        house.cycle()
        if change != "remove":   # once each
            meg, rex = meg + REGULAR, rex + FAST
        assert (house.points("meg"), house.points("rex")) == pytest.approx((meg, rex)), change


def test_nothing_is_earned_while_the_add_on_is_not_there(house):
    house.moving["meg"] = True, False
    house.install(), house.up(), house.cycle()
    house.down()
    house.cycle()
    assert house.points() == pytest.approx(REGULAR)
    house.up(), house.cycle()
    assert house.points() == pytest.approx(2 * REGULAR)


def test_the_toybox_s_board_is_the_same_with_and_without_the_add_on(house):
    """The Toybox as published: its own sensor on the core's interface."""
    board = toybox.ToyboxCatActivitySensor()
    board.hass, board.async_write_ha_state = house.hass, lambda: None
    house.loop.run_until_complete(board.async_added_to_hass())
    house.moving["meg"] = False, True

    def shown():
        board._on_cycle()
        assert board._attr_native_value == "meg"
        attrs = board._attr_extra_state_attributes
        assert attrs["fast_weight"] == 4 and attrs["day"] == attrs["week"]
        (row,) = attrs["day"]
        return row

    house.install(), house.up(), house.cycle()
    was = {"entity": "meg", "name": "meg", "points": 0.7, "person": "person.meg"}
    assert shown() == was
    for step in ("down", "up", "remove"):
        getattr(house, step)()
        assert shown() == was, step
    house.cycle()
    assert shown() == was, "nothing more is earned without it, and nothing is lost"
    house.install(), house.up(), house.cycle()
    assert shown() == {"entity": "meg", "name": "meg", "points": 1.3, "person": "person.meg"}
    board._stop()


# --- the let-out -------------------------------------------------------------------- #

def _shut_in(house, monkeypatch, changes=None):
    """The rooms of a cat shut in the Hall whose collar shakes and whose fix is mostly in the Office. ``changes``:
    {cycle: the steps taken before it}."""
    from test_positioning import Point, _three_rooms  # noqa: PLC0415
    for name in ("zone_state", "shut_in", "away_since", "let_out", "door_out"):
        monkeypatch.setattr(pitterpatter._engine, name, {})
    monkeypatch.setitem(pitterpatter._engine.tag_activity, "socks", "shake")
    layout = {"thing_classes": {"socks": "cat"}, "tuning": {"zone_lock_warmup_secs": 0.0, "zone_prob_smoothing": 0.0, "stationary_secs": 99999.0}}
    rooms = []
    for i in range(100):
        for step in (changes or {}).get(i, ()):
            getattr(house, step)()
        here = "Hall" if i < 2 or i % 25 == 0 else "Office"
        monkeypatch.setattr(pitterpatter, "_zone_membership", lambda polys, samples, z=here: {z: 1.0})
        rooms.append(pitterpatter._elect_zone(pitterpatter._engine, "socks", "F", here, Point(250, 50), None, _three_rooms(), 100.0, layout,
                                         now=10.0 * i, closed={"Hall"} if i else set())[0])
    return rooms


def test_a_pet_shut_in_is_let_out_while_the_add_on_runs(house, monkeypatch):
    """The step is the core's and its setting the add-on's: off without it, and its ten minutes start with it."""
    held = ["Hall"] * 100
    assert _shut_in(house, monkeypatch) == held
    undisturbed = _shut_in(house, monkeypatch, {0: STEPS["install"]})
    assert undisturbed[:60] == ["Hall"] * 60 and undisturbed[-1] == "Office"
    assert _shut_in(house, monkeypatch, {30: STEPS["reload"]}) == undisturbed, "a reload between two cycles"
    slower = _shut_in(house, monkeypatch, {20: ["down"], 30: ["up"]})
    assert slower[:90] == held[:90] and slower[-1] == "Office", "a longer one starts the ten minutes again"
    assert _shut_in(house, monkeypatch, {30: ["remove"]}) == held


# --- the core itself starting and reloading -------------------------------------------- #

def _served_by_it():
    (serves, source), = pitterpatter._engine.hooks["pets"].items()
    return serves == DOMAIN and source is not pitterpatter._PETS_LATE


def _long_outside(house):
    """The dog, in the garden for as long as it takes."""
    house.cycle(rex=OUT)
    pitterpatter._engine.outside_state["rex"]["out_since"] -= 45
    return house.cycle(rex=OUT)["rex"] == "Outside"


def test_set_up_before_pitterpatter_it_waits_and_serves_once_pitterpatter_is_there(make, monkeypatch):
    house = make()
    house.whole(monkeypatch)
    house.stop_core(new_code=True)
    house.entries[DOMAIN] = [types.SimpleNamespace(entry_id="pets", disabled_by=None, state=ConfigEntryState.SETUP_RETRY)]
    with pytest.raises(ConfigEntryNotReady):
        house.up()
    assert not house.hass.data.get(DOMAIN)
    house.start_core()
    house.beyond.add("meg")
    house.moving["meg"] = True, False
    assert "Outside" not in house.cycle(rex=OUT).values() and house.points() == 0
    assert pitterpatter._engine.hooks["pets"] == {DOMAIN: pitterpatter._PETS_LATE}
    house.up()
    assert _served_by_it()
    rooms = house.cycle(rex=OUT)
    assert rooms["rex"] == "Outside" and rooms["meg"] != "Outside" and house.points() == pytest.approx(REGULAR)


@pytest.mark.parametrize("new_code", [False, True])
def test_pitterpatter_reloaded_with_the_add_on_there(make, monkeypatch, new_code):
    """Left out: the platforms' own setup, the two loops, and importing the code anew (what it held is cleared instead)."""
    house = make(outside_secs=45.0)
    house.whole(monkeypatch)
    house.install(), house.up()
    house.moving["meg"] = True, False
    house.cycle(meg=(8.0, 6.0))
    house.door("off")
    assert _long_outside(house)
    shut, points = pitterpatter._engine.shut_in["meg"], house.points()
    assert shut[:2] == ("F", "Dining") and points == pytest.approx(3 * REGULAR)

    house.stop_core(new_code)
    assert new_code is not bool(pitterpatter._cat_activity)
    house.start_core()
    assert _served_by_it() and house.reloads == []
    assert tuple(pitterpatter._engine.shut_in["meg"]) == tuple(shut)
    assert house.points() == pytest.approx(points)
    rooms = house.cycle(rex=OUT)
    assert (rooms["rex"] == "Outside") is not new_code, "Outside is not kept over new code"
    assert rooms["meg"] == "Dining" and tuple(pitterpatter._engine.shut_in["meg"]) == tuple(shut)
    assert house.points() == pytest.approx(points + REGULAR), "the next stretch, once"
    assert _long_outside(house)


# --- a house without pets, and what the add-on is shown ------------------------------- #

def _asked(monkeypatch):
    asked = []
    for name in vars(engine.SOURCE):
        def told(*args, name=name, was=getattr(engine.SOURCE, name)):
            asked.append((name, args))
            return was(*args)
        monkeypatch.setattr(engine.SOURCE, name, told)
    return asked


def test_a_house_with_no_pets_asks_about_none_and_logs_nothing(make, monkeypatch, caplog):
    house, asked = make(pets=False), _asked(monkeypatch)
    for step in ("install", "up", "down", "up", "remove"):
        getattr(house, step)()
        assert house.cycle()
    assert {name for name, _args in asked} == {"nights"}, "which drops the sensors of pets that are gone"
    assert not any(args[2] or args[3] for _name, args in asked) and not caplog.records


def test_it_is_never_shown_a_device_s_id(house, monkeypatch):
    asked = _asked(monkeypatch)
    house.moving["meg"] = True, False
    house.install(), house.up()
    house.cycle(rex=OUT)
    assert {name for name, _args in asked} == set(vars(engine.SOURCE))
    layouts = [args[1] for name, args in asked if name == "outside"]
    assert len(layouts) == 2 and not any("thing_ids" in layout for layout in layouts)
    assert cycle_house.PHONE_ID in str(storage.get_layout(house.hass)) and cycle_house.PHONE_ID not in str(layouts)

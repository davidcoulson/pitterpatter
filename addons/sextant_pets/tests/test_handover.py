"""The real add-on on the real engine: its rules, settings and points as it comes, reloads and goes."""
import asyncio
import sys
import types
from collections import deque
from pathlib import Path

import pytest

import conftest  # noqa: F401 - the stubs, before the core is imported
import sextant
import sextant_pets
from house import House
from sextant import api, storage, tuning_page
from sextant_pets import engine
from sextant_pets.const import DOMAIN

ADDONS = Path(__file__).resolve().parents[2]
sys.path += [str(ADDONS.parent / "tests"), str(ADDONS / "sextant_pets_toybox/custom_components")]   # last: this folder's go first
import cycle_house  # noqa: E402 - the core's own house for real engine passes
from sextant_pets_toybox import sensor as toybox  # noqa: E402

IN, OUT = (0.5, 0.5), (5.0, 5.0)   # by a proxy, and seven metres from every one of four


class RealHouse(House):
    """A cat and a dog. ``beyond`` holds the things whose smoothed fix is three metres past the wall, ``moving``
    ({thing: (Shake, Fall)}) what their collars said for the ten seconds up to each cycle."""

    def __init__(self, tmp_path, monkeypatch, pets=True):
        self.loop, self.beyond, self.moving, self.where = asyncio.new_event_loop(), set(), {}, {}
        kalman = sextant._kalman_position_update
        monkeypatch.setattr(sextant, "_kalman_position_update",
                            lambda state, thing, *rest: (-300.0, 500.0) if thing in self.beyond else kalman(state, thing, *rest))
        monkeypatch.setattr(sextant, "_slot_share", self._shook)
        hass, self.bermuda, _asked = self.loop.run_until_complete(cycle_house.open_house(tmp_path, monkeypatch))
        super().__init__(hass)
        layout = cycle_house._layout()
        if pets:
            layout["thing_classes"].update(meg="cat", rex="dog")
            layout["thing_owners"].update(meg="person.meg")
            self.where = {"meg": IN, "rex": IN}
        layout["tuning"].update(outside_secs=0.0)
        hass._store_backing[storage.STORAGE_KEY_LAYOUT] = layout
        self.loop.run_until_complete(cycle_house.start(hass))
        sextant._serve_addons(hass)
        self.api = hass.data["sextant"]["api"]
        self.api.release = sextant_pets.MIN_SEXTANT

    def _shook(self, state, thing, beacon, now):
        if thing not in self.moving:
            return None
        state.slot_runs[thing] = deque([(now - 10.0, *self.moving[thing]), (now, *self.moving[thing])])
        return {"n": 0}

    def cycle(self, **where):
        """{thing: the room it reads} after one engine pass."""
        self.where.update(where)
        self.bermuda(True, more={(thing, f"02:00:00:00:03:1{n}"): at for n, (thing, at) in enumerate(self.where.items())})
        self.loop.run_until_complete(sextant._cycle_once(self.hass))
        return {row["ent"]: "Outside" if row["outside"] else row["zone"] for row in sextant.apitricords}

    def install(self):
        """Its entry is there, and it is not set up yet: Home Assistant starting, or the add-on slow to."""
        self.entries[DOMAIN] = [types.SimpleNamespace(entry_id="pets", disabled_by=None)]
        sextant._sync_addons(self.hass)

    def remove(self):
        """In Home Assistant's order: unload, the entry deleted, then async_remove_entry, then the news of it."""
        self.down()
        del self.entries[DOMAIN]
        asyncio.run(sextant_pets.async_remove_entry(self.hass, self.entry))
        sextant._sync_addons(self.hass)

    def points(self, thing="meg"):
        return sum(self.api.pet_activity()["things"][thing]["buckets"].values())


@pytest.fixture
def make(tmp_path, monkeypatch):
    was = sextant._engine.hooks, dict(sextant.TUNING_SPEC), {g: dict(rows) for g, rows in tuning_page.PAGE.items()}
    monkeypatch.setattr(api, "_failing", set())
    monkeypatch.setattr(sextant, "_cat_activity", {})
    made = []

    def make(**how):
        made.append(RealHouse(tmp_path, monkeypatch, **how))
        return made[-1]

    yield make
    for house in made:
        house.loop.run_until_complete(sextant.cycle_recorder.async_close(house.hass))
        house.loop.close()
    sextant._engine.hooks = was[0]
    for table, before in ((sextant.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)


@pytest.fixture
def house(make):
    return make()


STEPS = {"install": ("install", "up"), "reload": ("down", "up"), "remove": ("remove",)}


# --- outside --------------------------------------------------------------------- #

def test_set_up_late_a_cat_stays_in_and_a_dog_stays_in_the_garden(house, caplog):
    house.beyond.add("meg")
    assert house.cycle(rex=OUT)["rex"] == "Outside"
    house.install()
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
    sextant._sync_addons(house.hass)
    assert house.cycle(rex=IN)["rex"] == "Outside"
    state = sextant._engine.outside_state["rex"]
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


def test_the_rules_go_over_at_once_and_come_back_at_once(house):
    house.beyond.add("meg")
    for change, serves in (("install", DOMAIN), ("reload", DOMAIN), ("remove", "pets")):
        for step in STEPS[change]:
            getattr(house, step)()
        assert list(sextant._engine.hooks["pets"]) == [serves]
        for place, outside in ((OUT, True), (IN, False)):
            rooms = house.cycle(rex=place)
            assert (rooms["rex"] == "Outside") is outside and rooms["meg"] != "Outside"


def test_the_add_on_goes_by_the_stored_settings(house):
    house.install(), house.up()
    storage.get_layout(house.hass)["tuning"]["outside_faint_prox"] = 0.0
    assert house.cycle(rex=OUT)["rex"] != "Outside", "0 is off"
    storage.get_layout(house.hass)["tuning"].update(outside_faint_prox=4.0, outside_faint_m=9.0)
    assert house.cycle(rex=OUT)["rex"] != "Outside", "the nearest proxy is seven metres away"
    storage.get_layout(house.hass)["tuning"].update(outside_faint_m=7.0)
    assert house.cycle(rex=OUT)["rex"] == "Outside"


# --- settings ---------------------------------------------------------------------- #

def test_the_settings_and_their_places_are_the_same_throughout(house):
    def now():
        return dict(sextant.TUNING_SPEC), {group: list(rows.items()) for group, rows in tuning_page.PAGE.items()}

    before = now()
    for step in ("install", "up", "down", "up", "remove"):
        getattr(house, step)()
        assert now() == before, step


# --- the points ----------------------------------------------------------------------- #

REGULAR, FAST = 10 / 60, 4 * 10 / 60   # what ten seconds earn


def test_the_points_are_the_same_number_before_during_and_after_every_change(house):
    house.moving.update(meg=(True, False), rex=(False, True))
    house.cycle()
    meg, rex = REGULAR, FAST
    for change in ("install", "reload", "remove"):
        for step in STEPS[change]:
            getattr(house, step)()
            assert (house.points("meg"), house.points("rex")) == pytest.approx((meg, rex)), (change, step)
        house.cycle()   # whoever serves now, once each
        meg, rex = meg + REGULAR, rex + FAST
        assert (house.points("meg"), house.points("rex")) == pytest.approx((meg, rex)), change


def test_nothing_is_earned_while_the_add_on_is_not_there(house):
    house.moving["meg"] = True, False
    house.cycle()
    house.install()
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

    house.cycle()
    assert shown() == {"entity": "meg", "name": "meg", "points": 0.7, "person": "person.meg"}
    for step in ("install", "up", "down", "up", "remove"):
        before = shown()
        getattr(house, step)()
        assert shown() == before, step
    house.install(), house.up(), house.cycle()
    assert shown() == {"entity": "meg", "name": "meg", "points": 1.3, "person": "person.meg"}
    board._stop()


# --- the let-out -------------------------------------------------------------------- #

def _shut_in(house, monkeypatch, changes=None):
    """The rooms of a cat shut in the Hall whose collar shakes and whose fix is mostly in the Office. ``changes``:
    {cycle: the steps taken before it}."""
    from test_positioning import Point, _three_rooms  # noqa: PLC0415
    for name in ("zone_state", "shut_in", "away_since", "let_out", "door_out"):
        monkeypatch.setattr(sextant._engine, name, {})
    monkeypatch.setitem(sextant._engine.tag_activity, "socks", "shake")
    layout = {"thing_classes": {"socks": "cat"}, "tuning": {"zone_lock_warmup_secs": 0.0, "zone_prob_smoothing": 0.0, "stationary_secs": 99999.0}}
    rooms = []
    for i in range(100):
        for step in (changes or {}).get(i, ()):
            getattr(house, step)()
        here = "Hall" if i < 2 or i % 25 == 0 else "Office"
        monkeypatch.setattr(sextant, "_zone_membership", lambda polys, samples, z=here: {z: 1.0})
        rooms.append(sextant._elect_zone(sextant._engine, "socks", "F", here, Point(250, 50), None, _three_rooms(), 100.0, layout,
                                         now=10.0 * i, closed={"Hall"} if i else set())[0])
    return rooms


def test_a_pet_shut_in_is_let_out_at_the_same_moment_whoever_comes_or_goes(house, monkeypatch):
    undisturbed = _shut_in(house, monkeypatch)
    assert undisturbed[:60] == ["Hall"] * 60 and undisturbed[-1] == "Office"
    assert _shut_in(house, monkeypatch, {20: ["install"], 40: ["up"]}) == undisturbed, "into the add-on"
    assert _shut_in(house, monkeypatch, {20: ["down"], 40: ["up"]}) == undisturbed, "a reload of it"
    assert _shut_in(house, monkeypatch, {30: ["remove"]}) == undisturbed, "back to the core"


# --- a house without pets, and what the add-on is shown ------------------------------- #

def _asked(monkeypatch):
    asked = []
    for name in vars(engine.SOURCE):
        def told(*args, name=name, was=getattr(engine.SOURCE, name)):
            asked.append((name, args))
            return was(*args)
        monkeypatch.setattr(engine.SOURCE, name, told)
    return asked


def test_a_house_with_no_pets_asks_nothing_and_logs_nothing(make, monkeypatch, caplog):
    house, asked = make(pets=False), _asked(monkeypatch)
    for step in ("install", "up", "down", "up", "remove"):
        getattr(house, step)()
        assert house.cycle()
    assert asked == [] and not caplog.records


def test_it_is_never_shown_a_device_s_id(house, monkeypatch):
    asked = _asked(monkeypatch)
    house.moving["meg"] = True, False
    house.install(), house.up()
    house.cycle(rex=OUT)
    assert {name for name, _args in asked} == set(vars(engine.SOURCE))
    layouts = [args[1] for name, args in asked if name == "outside"]
    assert len(layouts) == 2 and not any("thing_ids" in layout for layout in layouts)
    assert cycle_house.PHONE_ID in str(storage.get_layout(house.hass)) and cycle_house.PHONE_ID not in str(layouts)

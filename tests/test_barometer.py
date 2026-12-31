"""The floor a thing's own pressure sensor says it is on (barometer.py)."""
from datetime import datetime, timezone
import types

import pytest

import pitterpatter
from pitterpatter import barometer

PHONE, HOUSE = "sensor.phone_pressure", "sensor.robot_pressure"
LEVELS = {"Basement": -2.708, "F": 0.0, "Up": 3.042}   # as metres; +32, 0 and -36 Pa
LAYOUT = {"floor": [{"name": name, "elevation": up, "receivers": []} for name, up in LEVELS.items()],
          "thing_pressure_entity": {"phone": PHONE}, "tuning": {"pressure_reference": HOUSE}}
OFFSET = -46.0


class _House:
    """Two pressure sensors, a clock and the barometer that reads them."""

    def __init__(self):
        self.t, self.states, self.barometer = 1_000_000.0, {}, barometer.Barometer()
        self.hass = types.SimpleNamespace(states=types.SimpleNamespace(get=self.states.get), data={})
        self.layout = LAYOUT

    def says(self, entity_id, value, unit="Pa", ago=0.0):
        at = datetime.fromtimestamp(self.t - ago, timezone.utc)
        self.states[entity_id] = types.SimpleNamespace(entity_id=entity_id, state=str(value), attributes={"unit_of_measurement": unit},
                                                       last_updated=at, last_changed=at)

    def at(self, floor, off=0.0):
        self.says(HOUSE, 100000.0)
        self.says(PHONE, 100000.0 + OFFSET + off - 11.8 * LEVELS[floor])

    def read(self, engine=None):
        return self.barometer.read(self.hass, self.layout, "phone", engine, self.t)

    def spend(self, minutes, floor, engine=None, off=0.0):
        for _ in range(int(minutes * 6)):
            self.t += 10
            self.at(floor, off)
            said = self.read(engine or floor)
        return said


@pytest.fixture
def house():
    return _House()


@pytest.fixture
def known(house):
    house.spend(60, "F")
    house.spend(30, "Up")
    assert house.barometer.things["phone"].offset == pytest.approx(OFFSET, abs=0.5)
    return house


def test_nothing_without_both_entities(house):
    house.at("F")
    for layout in ({**LAYOUT, "tuning": {}}, {**LAYOUT, "thing_pressure_entity": {}}):
        house.layout = layout
        assert house.read("F") is None and not barometer.entities(layout, "phone")
    assert barometer.entities(LAYOUT, "phone") == (PHONE, HOUSE)
    assert barometer.entities({**LAYOUT, "thing_pressure_entity": {"phone": [PHONE]}}, "phone") is None


def test_the_offset_is_learned_from_two_floors_the_engine_is_mostly_right_about(house):
    assert house.spend(120, "F")["floor"] is None, "one level could be any floor"
    house.spend(12, "Up", engine="F")   # a tenth of the time wrong
    house.spend(30, "Up")
    said = house.read("Up")
    assert said == {"floor": "Up", "pa": pytest.approx(-35.9, abs=0.6), "offset": pytest.approx(OFFSET, abs=0.5)}


def test_an_engine_that_is_wrong_half_the_time_names_nothing(house):
    house.spend(60, "Up", engine="F")
    assert house.spend(60, "F")["floor"] is None


def test_a_floor_needs_thirty_seconds_on_it(known):
    known.spend(5, "F")
    known.t += 10
    known.at("Up")
    assert known.read("F")["floor"] is None
    known.t += 29
    assert known.read("F")["floor"] is None
    known.t += 1
    assert known.read("F")["floor"] == "Up", "the engine has no part in it"


def test_an_hour_of_an_engine_a_whole_floor_out_does_not_move_a_known_offset(known):
    fresh = barometer.Barometer()   # after a restart: only the offset is kept
    fresh.load(known.barometer.stored())
    known.barometer = fresh
    known.spend(50, "F", engine="Up")
    said = known.spend(12, "Basement", engine="F")
    assert said["floor"] == "Basement" and said["offset"] == pytest.approx(OFFSET, abs=1)


@pytest.mark.parametrize("up", [0.0, 1.5])
def test_two_names_for_one_level_are_not_two_floors(house, up):
    """A phone that lies still, published on two floors too close to be told apart, one of them wrong or both."""
    low = "F" if up else "Up"
    house.layout = {**LAYOUT, "floor": [*LAYOUT["floor"], {"name": "Annex", "elevation": LEVELS[low] + up, "receivers": []}]}
    for _ in range(12):
        house.spend(5, "F", engine=low)
        house.spend(5, "F", engine="Annex")
    assert house.read(low)["offset"] is None


@pytest.mark.parametrize("silent", ["unavailable", "unset", "not read"])
def test_after_a_silence_it_settles_anew(known, silent):
    assert known.spend(5, "F")["floor"] == "F"
    known.t += 3600
    if silent == "unavailable":
        known.t -= 3590
        known.says(PHONE, "unavailable")
        known.read("F")
    elif silent == "unset":
        known.layout = {**LAYOUT, "tuning": {}}
        assert known.read("F") is None
        known.layout = LAYOUT
    known.t += 10
    known.at("F")
    assert known.read("F")["floor"] is None
    known.t += 30
    assert known.read("F")["floor"] == "F"


def test_between_two_floors_it_is_on_neither(known):
    assert known.spend(2, "F", off=18)["floor"] is None
    assert known.spend(2, "F", off=9)["floor"] == "F"


@pytest.mark.parametrize("silent", [PHONE, HOUSE])
def test_an_old_reading_says_nothing(known, silent):
    known.spend(5, "F")
    known.t += 170
    known.says({PHONE: HOUSE, HOUSE: PHONE}[silent], known.states[{PHONE: HOUSE, HOUSE: PHONE}[silent]].state)
    assert known.read("F")["floor"] == "F"
    known.t += 11
    known.says({PHONE: HOUSE, HOUSE: PHONE}[silent], known.states[{PHONE: HOUSE, HOUSE: PHONE}[silent]].state)
    assert known.read("F") == {"floor": None, "pa": None, "offset": pytest.approx(OFFSET, abs=0.5)}


@pytest.mark.parametrize(("state", "unit"), [("unavailable", "Pa"), ("nan", "Pa"), ("1000", "furlong"), ("1000", None)])
def test_what_is_no_pressure_says_nothing(known, state, unit):
    known.says(PHONE, state, unit)
    assert known.read("F")["floor"] is None


def test_the_units_are_the_sensors_own(known):
    known.spend(5, "F")
    known.says(PHONE, (100000.0 + OFFSET) / 100, "hPa")
    known.says(HOUSE, 100000.0 / 3386.389, "inHg")
    assert known.read("F")["floor"] == "F" and known.read("F")["pa"] == pytest.approx(0, abs=0.6)


def test_a_known_offset_follows_a_slow_drift_whatever_the_engine_says(known):
    for k in range(30):
        known.spend(60, "F", engine="Up", off=k / 3)
    assert known.barometer.things["phone"].offset == pytest.approx(OFFSET + 5, abs=3)
    assert known.spend(2, "F", engine="Up", off=10)["floor"] == "F"


def test_a_sensor_that_jumped_is_learned_again(known):
    for _ in range(13):
        known.spend(60, "F", off=60)
        known.spend(60, "Up", off=60)
    assert known.barometer.things["phone"].offset == pytest.approx(OFFSET + 60, abs=1)


def test_two_floors_of_one_height_cannot_be_told_apart(known):
    known.layout = {**LAYOUT, "floor": [*LAYOUT["floor"], {"name": "Annex", "elevation": 0.1, "receivers": []}]}
    assert known.spend(5, "F")["floor"] is None and known.spend(5, "Up")["floor"] == "Up"


def test_the_offset_outlives_a_restart_and_belongs_to_its_two_sensors(known):
    kept = known.barometer.stored()
    fresh = barometer.Barometer()
    fresh.load(kept)
    known.barometer = fresh
    assert known.spend(1, "F", engine="Up")["floor"] == "F"
    known.layout = {**LAYOUT, "thing_pressure_entity": {"phone": "sensor.other_pressure"}}
    known.says("sensor.other_pressure", 100000.0)
    assert known.read("F")["floor"] is known.read("F")["offset"] is None


def test_what_is_not_as_it_was_stored_is_left_out():
    fresh = barometer.Barometer()
    for stored in (None, [], {"phone": None}, {"phone": {"offset": "x", "of": [PHONE, HOUSE]}}, {"phone": {"offset": float("nan"), "of": [PHONE, HOUSE]}},
                   {"phone": {"offset": 1.0, "of": "x"}}):
        fresh.load(stored)
    assert fresh.stored() == {}


def test_it_says_when_there_is_something_to_store(known):
    assert known.barometer.changed is True
    known.barometer.changed = False
    known.spend(60, "F")
    assert known.barometer.changed is False, "a tenth of a pascal is not worth a write"


def test_the_reference_is_a_sensors_name_or_nothing():
    assert pitterpatter._coerce_tuning("pressure_reference", HOUSE, None) == HOUSE and pitterpatter._coerce_tuning("pressure_reference", "", None) == ""
    for bad in ("light.kitchen", "sensor.", 3, None, ["sensor.a"]):
        assert pitterpatter._coerce_tuning("pressure_reference", bad, None) is None

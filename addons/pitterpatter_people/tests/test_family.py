"""What PitterPatter: People shares with the core: files and constants, copied, and no import."""
import inspect
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
import pitterpatter
import pitterpatter_people
from pitterpatter import api, persons
from pitterpatter_people import const, engine, people

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/pitterpatter_people/custom_components/pitterpatter_people"


def test_what_it_copies_of_the_core_is_identical():
    assert (PACKAGE / "requires.py").read_bytes() == (REPO / "custom_components/pitterpatter/requires.py").read_bytes()
    for name in ("valid_time", "visit_attrs"):
        assert inspect.getsource(getattr(people, name)) == inspect.getsource(getattr(persons, name)), name
    assert engine.EVENTS_SETTLE_S == pitterpatter.EVENTS_SETTLE_S
    for is_pet in (False, True):
        assert const.sleep_entity_id("meg", is_pet) == persons.sensor_entity_id("meg", const.SLEEP, is_pet)


def test_it_answers_every_call_of_a_people_source():
    assert set(vars(pitterpatter_people.SOURCE)) == set(api.PEOPLE_CALLS)


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+pitterpatter\b(?!_people)", source.read_text(), re.M), source.name
    for source in (PACKAGE / "frontend").glob("*.js"):
        assert not re.search(r"(from|import)\s*\(?\s*[\"']/pitterpatter/", source.read_text()), source.name

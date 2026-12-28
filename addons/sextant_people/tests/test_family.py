"""What Sextant: People shares with the core: files and constants, copied, and no import."""
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
import sextant
import sextant_people
from sextant import api, group_people, persons, ws
from sextant_people import const, engine

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/sextant_people/custom_components/sextant_people"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "people.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/sextant" / name).read_bytes(), name


def test_its_section_of_the_people_card_is_the_core_s():
    mine, core = ((folder / "frontend/sextant-person-gps.js").read_text() for folder in (PACKAGE, REPO / "custom_components/sextant"))
    assert mine == core.replace('import { builtin } from "./sextant-addons.js"', 'import { register } from "./register.js"').replace("\nbuiltin(", "\nregister(")


def test_its_copied_constants_and_settings_are_the_core_s():
    assert engine.TUNING == group_people.TUNING and engine.EVENTS_SETTLE_S == sextant.EVENTS_SETTLE_S
    assert const.MAX_PERSON_TRACKERS == ws.MAX_PERSON_TRACKERS
    assert (const.SLEEP, "Slept In") in persons.PERSON_SENSOR_KINDS
    for is_pet in (False, True):
        assert const.sleep_entity_id("meg", is_pet) == persons.sensor_entity_id("meg", const.SLEEP, is_pet)


def test_it_answers_every_call_of_a_people_source():
    assert set(vars(sextant_people.SOURCE)) == set(api.PEOPLE_CALLS)


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+sextant\b(?!_people)", source.read_text(), re.M), source.name
    for source in (PACKAGE / "frontend").glob("*.js"):
        assert not re.search(r"(from|import)\s*\(?\s*[\"']/sextant/", source.read_text()), source.name

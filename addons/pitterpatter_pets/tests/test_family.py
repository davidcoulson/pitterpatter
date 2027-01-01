"""What PitterPatter: Pets shares with the core: files, copied, and no import."""
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
from pitterpatter import api, const as core
from pitterpatter_pets import const, engine

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/pitterpatter_pets/custom_components/pitterpatter_pets"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "activity.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/pitterpatter" / name).read_bytes(), name


def test_its_name_is_the_core_s():
    assert const.DOMAIN == core.ADDON_PETS and core.ADDON_NAMES[core.ADDON_PETS] == "PitterPatter: Pets"


def test_it_answers_every_call_of_a_pets_source():
    assert set(vars(engine.SOURCE)) == {*api.PET_CALLS, "nights"}


def test_the_sensors_and_the_night_are_the_same_files_as_people_s():
    people = REPO / "addons/pitterpatter_people/custom_components/pitterpatter_people"
    for name in ("sensor.py", "sleep.py"):
        assert (PACKAGE / name).read_bytes() == (people / name).read_bytes(), name


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+(custom_components|pitterpatter)\b", source.read_text(), re.M), source.name
        assert "thing_ids" not in source.read_text(), source.name

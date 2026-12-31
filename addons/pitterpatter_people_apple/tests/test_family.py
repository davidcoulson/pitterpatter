"""What PitterPatter: Apple Devices shares with the core: files, copied, and no import."""
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
import pitterpatter_people_apple
from pitterpatter import api, const as core
from pitterpatter_people_apple import const

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/pitterpatter_people_apple/custom_components/pitterpatter_people_apple"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "person_log.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/pitterpatter" / name).read_bytes(), name


def test_its_names_are_the_core_s():
    assert (const.DOMAIN, const.PEOPLE, const.PEOPLE_NAME) == (core.ADDON_PEOPLE_APPLE, core.ADDON_PEOPLE, core.ADDON_NAMES[core.ADDON_PEOPLE])


def test_it_answers_every_call_of_an_adverts_source():
    assert set(vars(pitterpatter_people_apple.SOURCE)) == set(api.ADVERT_CALLS)


def test_nothing_is_imported_from_the_core_or_from_people():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+pitterpatter(_people)?\b", source.read_text(), re.M), source.name

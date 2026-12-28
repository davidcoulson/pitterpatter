"""What Sextant: Wi-Fi shares with the core: files and constants, copied, and no import."""
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
from sextant import group_wifi, rooms
from sextant_wifi import const, engine

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/sextant_wifi/custom_components/sextant_wifi"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "wifi.py", "heat.py", "field.py", "registration.py", "frontend/sextant-find.js"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/sextant" / name).read_bytes(), name


def test_its_copied_constants_and_settings_are_the_core_s():
    assert const.PET_CLASSES == rooms.PET_CLASSES
    assert engine.TUNING == group_wifi.TUNING
    core = (REPO / "custom_components/sextant/storage.py").read_text()
    assert f'STORAGE_KEY_WIFI_HEAT = "{const.HEAT_KEY}"' in core and f"STORAGE_VERSION = {const.HEAT_VERSION}" in core


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+sextant\b(?!_wifi)", source.read_text(), re.M), source.name
    for source in (PACKAGE / "frontend").glob("*.js"):
        assert not re.search(r"(from|import)\s*\(?\s*[\"']/sextant/", source.read_text()), source.name

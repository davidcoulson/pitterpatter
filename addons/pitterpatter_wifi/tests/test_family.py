"""What PitterPatter: Wi-Fi shares with the core: files and constants, copied, and no import."""
import inspect
import re
from pathlib import Path

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
from pitterpatter import rooms, wifi as core_wifi
from pitterpatter_wifi import const, wifi

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/pitterpatter_wifi/custom_components/pitterpatter_wifi"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "registration.py", "frontend/pitterpatter-find.js"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/pitterpatter" / name).read_bytes(), name


def test_its_copied_constants_and_rules_are_the_core_s():
    assert const.PET_CLASSES == rooms.PET_CLASSES
    assert (wifi.ROUTER, wifi.UNREAD, wifi.GONE_IDLE_SECS) == (core_wifi.ROUTER, core_wifi.UNREAD, core_wifi.GONE_IDLE_SECS)
    for rule in ("heard_at", "seen_for_gps"):
        assert inspect.getsource(getattr(wifi, rule)) == inspect.getsource(getattr(core_wifi, rule)), rule
    core = (REPO / "custom_components/pitterpatter/storage.py").read_text()
    assert f'STORAGE_KEY_WIFI_HEAT = "{const.HEAT_KEY}"' in core and f"STORAGE_VERSION = {const.HEAT_VERSION}" in core


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+pitterpatter\b(?!_wifi)", source.read_text(), re.M), source.name
    for source in (PACKAGE / "frontend").glob("*.js"):
        assert not re.search(r"(from|import)\s*\(?\s*[\"']/pitterpatter/", source.read_text()), source.name

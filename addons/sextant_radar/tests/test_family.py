"""What Sextant Radar shares with the core: two files, copied, and no import."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/sextant_radar/custom_components/sextant_radar"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "radars.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/sextant" / name).read_bytes(), name


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+sextant\b", source.read_text(), re.M), source.name


def test_only_link_reaches_the_core():
    for source in PACKAGE.glob("*.py"):
        if source.name != "link.py":
            assert not re.search(r"\.data(\.get\(PARENT\)|\[PARENT\])", source.read_text()), source.name

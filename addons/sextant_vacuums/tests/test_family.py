"""What Sextant: Vacuums shares with the core: three files, copied, and no import."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/sextant_vacuums/custom_components/sextant_vacuums"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "robots.py", "ecovacs.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/sextant" / name).read_bytes(), name


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s.*\bsextant\b", source.read_text(), re.M), source.name

"""What PitterPatter: Lab shares with the core: files copied, and no import."""
import re
from pathlib import Path

from pitterpatter.const import NEIGHBOUR_REACH_M
from pitterpatter_lab import kpi

REPO = Path(__file__).resolve().parents[3]
CORE = REPO / "custom_components/pitterpatter"
PACKAGE = REPO / "addons/pitterpatter_lab/custom_components/pitterpatter_lab"


def test_its_copies_of_the_core_s_files_are_identical():
    assert (PACKAGE / "requires.py").read_bytes() == (CORE / "requires.py").read_bytes()
    assert kpi.NEIGHBOUR_REACH_M == NEIGHBOUR_REACH_M, "a far move is one for both"
    replay, bounces = (CORE / "replay.py").read_text(), (PACKAGE / "bounces.py").read_text()
    constant, _, functions = bounces.partition('"""\n')[2].partition("\n\n\n")
    assert constant in replay and functions.startswith("def switches") and functions in replay


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s.*\bpitterpatter\b", source.read_text(), re.M), source.name

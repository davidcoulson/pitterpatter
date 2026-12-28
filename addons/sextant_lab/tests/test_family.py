"""What Sextant: Lab shares with the core: files copied, and no import."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CORE = REPO / "custom_components/sextant"
PACKAGE = REPO / "addons/sextant_lab/custom_components/sextant_lab"


def test_its_copies_of_the_core_s_files_are_identical():
    """Until the core drops them its own tests cover them; then this goes, and those tests move here."""
    for name in ("requires.py", "kpi.py", "receiver_report.py", "error_map.py"):
        assert (PACKAGE / name).read_bytes() == (CORE / name).read_bytes(), name
    assert (PACKAGE / "advice.py").read_text().replace("from .bounces import", "from .replay import") == (CORE / "advice.py").read_text()
    replay, bounces = (CORE / "replay.py").read_text(), (PACKAGE / "bounces.py").read_text()
    constant, _, functions = bounces.partition('"""\n')[2].partition("\n\n\n")
    assert constant in replay and functions.startswith("def switches") and functions in replay


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s.*\bsextant\b", source.read_text(), re.M), source.name

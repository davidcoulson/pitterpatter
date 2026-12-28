"""What Sextant: Pets shares with the core: files, copied, settings, and no import."""
import re
from pathlib import Path

import pytest

from conftest import make_hass  # noqa: F401 - the stubs, before the core is imported
import sextant
from sextant import api, const as core, group_pets
from sextant_pets import const, engine

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/sextant_pets/custom_components/sextant_pets"


def test_its_copies_of_the_core_s_files_are_identical():
    for name in ("requires.py", "pets.py", "activity.py"):
        assert (PACKAGE / name).read_bytes() == (REPO / "custom_components/sextant" / name).read_bytes(), name


def test_its_settings_are_the_core_s():
    assert engine.TUNING == group_pets.TUNING


@pytest.mark.parametrize("cls", ["cat", "dog", "paw", "phone", None])
def test_its_outside_rule_is_the_core_s(monkeypatch, cls):
    settings = [{}, *({name: value} for name in ("outside_faint_prox", "outside_faint_m", "outside_near_m") for value in (0, 2.0, 5.0))]
    answers = set()
    for tuning in settings:
        layout = {"tuning": tuning}
        monkeypatch.setattr(engine, "tuning", lambda name: sextant._tuning(layout, name))
        for n_prox in (0, 1, 2, 5, 6, 7, 20):
            for nearest in (None, 0.0, 1.5, 1.6, 2.0, 3.0, 4.9, 5.0, 30.0):
                heard = None, layout, "x", cls, n_prox, nearest
                assert engine.outside(*heard) == group_pets.outside(*heard), (tuning, n_prox, nearest)
                answers.add(engine.outside(*heard))
    assert answers == {"cat": {"exempt"}, "dog": {"out", "in", "between", None}}.get(cls, {None})


def test_its_name_is_the_core_s():
    assert const.DOMAIN == core.ADDON_PETS and core.ADDON_NAMES[core.ADDON_PETS] == "Sextant: Pets"


def test_it_answers_every_call_of_a_pets_source():
    assert set(vars(engine.SOURCE)) == set(api.PET_CALLS)


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+(custom_components|sextant)\b", source.read_text(), re.M), source.name
        assert "thing_ids" not in source.read_text(), source.name

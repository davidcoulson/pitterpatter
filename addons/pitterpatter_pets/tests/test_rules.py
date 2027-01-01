"""The rules of the pets: who may read outside, and what a stretch of motion earns."""
import pytest

import conftest  # noqa: F401 - the stubs, before the core is imported
import pitterpatter
from pitterpatter import activity as core_activity
from pitterpatter_pets import activity, engine, pets

DEFAULTS = {name: spec[0] for _group, _after, settings in engine.TUNING for name, (spec, *_) in settings.items()}


@pytest.fixture
def ask(monkeypatch):
    """What the source says of a thing heard so, with these settings changed."""
    def ask(cls, n_prox, nearest_m, **changed):
        monkeypatch.setattr(engine, "tuning", lambda name: {**DEFAULTS, **changed}[name])
        return engine.SOURCE.outside(None, {}, "x", cls, n_prox, nearest_m)
    return ask


# --- outside ------------------------------------------------------------------------- #

def test_a_cat_never_goes_out_and_only_a_dog_has_a_second_way(ask):
    assert ask("cat", 4, 4.2) == ask("cat", 11, 0.8, outside_faint_prox=0.0) == "exempt"
    assert [ask("dog", *heard) for heard in ((4, 4.2), (11, 0.8), (8, 4.2), (4, 2.0))] == ["out", "in", "between", "between"]
    assert ask("dog", 4, 4.2, outside_faint_prox=0.0) is None, "0 is off"
    assert ask("paw", 4, 4.2) is None and ask("phone", 4, 4.2) is None and ask(None, 4, 4.2) is None


def test_each_setting_moves_its_own_limit(ask):
    assert (ask("dog", 6, 3.0), ask("dog", 7, 3.0), ask("dog", 7, 3.0, outside_faint_prox=7.0)) == ("out", "between", "out")
    assert (ask("dog", 6, 2.9), ask("dog", 6, 2.9, outside_faint_m=2.9)) == ("between", "out")
    assert (ask("dog", 6, 1.4), ask("dog", 6, 1.5), ask("dog", 6, 1.5, outside_near_m=1.6)) == ("in", "between", "in")


def test_a_dog_heard_faintly_by_few_is_in_the_garden():
    """Primrose, 2026-10-21: inside 8-19 proxies hear her, the nearest within
    1.5 m; in the garden 1-6 do, the nearest 2.3-10 m away, while her fix
    still lands in the Garage polygon."""
    assert pets.faint_signal(11, 0.8, 6, 3.0, 1.5) == "in"
    assert pets.faint_signal(4, 4.2, 6, 3.0, 1.5) == "out"
    assert pets.faint_signal(8, 4.2, 6, 3.0, 1.5) == "between"     # far, but too many hear her
    assert pets.faint_signal(3, 2.0, 6, 3.0, 1.5) == "between"     # few, but not far enough
    assert pets.faint_signal(0, None, 6, 3.0, 1.5) == "between"


# --- the points ------------------------------------------------------------------------ #

def _add(store, thing, before, now, shake, fall):
    activity.add(store, thing, now, engine.SOURCE.moved(thing, before, now, shake, fall))


def test_points_are_moving_minutes_with_fast_counting_four():
    store = {}
    _add(store, "willow", None, 0.0, True, False)        # first framed cycle: nothing to credit yet
    _add(store, "willow", 0.0, 30.0, True, False)        # 30 s moving
    _add(store, "willow", 30.0, 60.0, False, True)       # 30 s fast: 4x
    _add(store, "willow", 60.0, 90.0, False, False)      # still earns nothing
    _add(store, "willow", 90.0, 990.0, True, False)      # out of earshot 15 min: 30 s at most
    assert store == {"willow": {"0": 0.5 + 2.0 + 0.5}}   # the board over these is PitterPatter: Pets Toybox's (its test_board.py)
    assert not {"points", "board", "DAY_S", "WEEK_S"} & set(vars(activity))


def test_a_stretch_of_no_length_or_no_motion_earns_nothing():
    assert pets.earned(3590.0, 3610.0, False, False) is None and pets.earned(5.0, 5.0, True, False) is None


def test_fast_motion_all_the_way_is_never_too_much_for_the_core():
    for n in range(1, 40000):
        now = 1.8e9 + n * 0.7013
        step = n % 997 / 31   # up to past MAX_STEP_S
        assert core_activity.can_be_earned(pets.earned(now - step, now, True, True), now - step, now)
        assert core_activity.can_be_earned(sum([min(now - (now - step), 30.0) * 4 / 60 / 3] * 3), now - step, now), "rounded another way"


# --- the settings ------------------------------------------------------------------------ #

def test_the_core_has_none_of_its_settings_and_reads_one_of_them_for_its_own_step():
    assert not DEFAULTS.keys() & pitterpatter._CORE_TUNING[0].keys()
    assert DEFAULTS == {"outside_faint_prox": 6.0, "outside_faint_m": 3.0, "outside_near_m": 1.5, "door_pet_out_secs": 600.0,
                        "pet_sleep_start_hour": 22.0, "pet_sleep_end_hour": 6.0}

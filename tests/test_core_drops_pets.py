"""The rules of cats and dogs are PitterPatter: Pets': without it a pet is placed like any other thing and earns no points,
nothing stored is lost, and with it the core asks as before."""
import copy
import time
import types
from pathlib import Path

import pytest

import pitterpatter
from pitterpatter import api, storage as st
from pitterpatter.const import ADDON_PETS

from pets_addon import SETTINGS, pitterpatter_pets
from test_addon_notice import _to, _with_addon
from test_api_groups import _core_as_it_was  # noqa: F401 - the fixture
from test_requires import house, issues  # noqa: F401 - house is a fixture
from test_setup import run
from test_ws import tuning_page, tuning_page_sends

MOVED = ("pitterpatter", "moved_" + ADDON_PETS)
STORED = {"thing_classes": {"meg": "cat", "rex": "dog"}, "thing_owners": {"meg": "person.meg"},
          "tuning": {"person_log_hours": 0.0, "door_pet_out_secs": 900.0, "outside_faint_m": 7.0}}
LAYOUT = {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}], **STORED}
PACKAGE = Path(pitterpatter.__file__).parent


@pytest.fixture
def home(house, monkeypatch):  # noqa: F811
    """A house that used it when the core still had it: a cat with points and a dog, and two of its settings changed."""
    hass = house.hass
    house.points = {"meg": {str(int(time.time() // 3600 * 3600)): 2.5}}
    monkeypatch.setattr(pitterpatter, "_cat_activity", {})
    monkeypatch.setattr(pitterpatter_pets, "MIN_PITTERPATTER", "2000.1.1")
    run(st.save_layout(hass, copy.deepcopy(LAYOUT)))
    hass._store_backing[st.STORAGE_KEY_RUNTIME] = {"t": time.time(), "activity": copy.deepcopy(house.points)}
    _with_addon(house, monkeypatch, ADDON_PETS)
    house.added, others = house.addons.pop(), hass.config_entries.async_entries
    hass.config_entries.async_entries = lambda domain, **_: others(domain)
    return house


def _start(home):
    assert run(pitterpatter.async_setup_entry(home.hass, home.entry)) is True


def _stop(home):
    run(pitterpatter.async_unload_entry(home.hass, home.entry))
    while home.entry.on_unload:
        home.entry.on_unload.pop()()


def _outside(home, cls, n_prox=4, nearest_m=8.0):
    """What is said of a pet that few proxies hear, none of them near."""
    return pitterpatter._pets(pitterpatter._engine).outside(home.hass, st.get_layout(home.hass), "x", cls, n_prox, nearest_m)


def _earned():
    return pitterpatter._pets(pitterpatter._engine).moved("meg", 0.0, 10.0, True, False)


def _nothing_is_lost(home):
    """The settings and the points as they were, and the points still told to who asks (PitterPatter: Pets Toybox)."""
    run(st.save_layout(home.hass, {**st.get_layout(home.hass), "habits": {}}))
    run(pitterpatter._save_runtime(home.hass))
    layout, told = st.get_layout(home.hass), home.hass.data["pitterpatter"]["api"].pet_activity()
    assert {name: layout[name] for name in STORED} == STORED
    assert home.hass._store_backing[st.STORAGE_KEY_RUNTIME]["activity"] == home.points
    assert told["fast_weight"] == 4 and told["things"]["meg"] == {"class": "cat", "owner": "person.meg", "buckets": home.points["meg"]}


# --- without the add-on ------------------------------------------------------------- #

def test_the_core_has_none_of_it():
    assert not SETTINGS.keys() & pitterpatter._CORE_TUNING[0].keys()
    for gone in ("group_pets.py", "pets.py"):
        assert not (PACKAGE / gone).exists(), gone


def test_a_house_without_the_add_on_goes_on_and_loses_nothing_stored(home):
    _start(home)
    assert MOVED in issues(home.hass)
    for _ in range(2):   # and once more after a restart
        assert _outside(home, "cat") is _outside(home, "dog") is _earned() is None
        assert pitterpatter._tuning_or_off(st.get_layout(home.hass), "door_pet_out_secs") == 0.0, "stored, and off"
        _nothing_is_lost(home)
        _stop(home)
        pitterpatter._cat_activity.clear()
        _start(home)


def test_the_panel_saves_its_settings_page_without_losing_the_add_on_s(home):
    _start(home)
    drawn = tuning_page(home.hass)
    run(tuning_page_sends(home.hass, drawn, {}))
    _nothing_is_lost(home)
    _install(home)   # the page is still open
    run(tuning_page_sends(home.hass, drawn, {}))
    _nothing_is_lost(home)


# --- with it -------------------------------------------------------------------------- #

def _install(home):
    """The add-on's entry is added and set up."""
    home.addons.append(home.added)
    _to(home, "NOT_LOADED", change="ADDED", entry=home.added)
    home.entry.disabled_by, home.entry.state = None, pitterpatter.ConfigEntryState.LOADED
    entry = types.SimpleNamespace(entry_id="pets", on_unload=[])
    entry.async_on_unload = entry.on_unload.append

    async def forward(who, platforms):   # its sensors are its own tests' (test_slept_in.py)
        who.runtime_data = "ready"

    async def unload(who, platforms):
        return True

    home.hass.config_entries.async_forward_entry_setups, home.hass.config_entries.async_unload_platforms = forward, unload
    assert run(pitterpatter_pets.async_setup_entry(home.hass, entry)) is True
    return entry


def test_the_add_on_is_given_all_of_it(home):
    _start(home)
    entry = _install(home)
    assert MOVED not in issues(home.hass) and SETTINGS.keys() <= pitterpatter.TUNING_SPEC.keys()
    a = home.hass.data["pitterpatter"]["api"]
    assert [a.tuning(name) for name in SETTINGS] == [6.0, 7.0, 1.5, 900.0, 22.0, 6.0], "as stored, else the default"
    assert (_outside(home, "cat"), _outside(home, "dog"), _outside(home, "dog", nearest_m=1.0)) == ("exempt", "out", "in")
    assert _earned() == pytest.approx(10 / 60)
    _nothing_is_lost(home)

    # Removed again: nobody's at once, the notice is back, and what is stored stays.
    run(pitterpatter_pets.async_unload_entry(home.hass, entry))
    while entry.on_unload:
        entry.on_unload.pop()()
    home.addons.clear()
    run(pitterpatter_pets.async_remove_entry(home.hass, entry))
    _to(home, "NOT_LOADED", change="REMOVED", entry=home.added)
    assert MOVED in issues(home.hass) and not SETTINGS.keys() & pitterpatter.TUNING_SPEC.keys()
    assert _outside(home, "cat") is _outside(home, "dog") is _earned() is None
    _nothing_is_lost(home)


def test_its_settings_are_on_the_tuning_page_where_they_were(home):
    _start(home)
    _install(home)
    rooms, occupancy = (list(pitterpatter.tuning_page.PAGE[group]) for group in ("Rooms", "Occupancy"))
    assert rooms[rooms.index("outside_secs") + 1:][:3] == ["outside_faint_prox", "outside_faint_m", "outside_near_m"]
    assert occupancy[occupancy.index("door_leave_secs") + 1] == "door_pet_out_secs"


# --- it is there and does not run --------------------------------------------------------- #

def test_an_add_on_that_does_not_run_is_waited_for(home):
    home.addons.append(home.added)
    _start(home)
    assert MOVED not in issues(home.hass)
    assert pitterpatter._pets(pitterpatter._engine) is pitterpatter._PETS_LATE
    assert _outside(home, "cat") == _outside(home, "dog") == api.UNREAD and _earned() is None
    _nothing_is_lost(home)

"""The core's own tests of its vacuum group (tests/test_robots.py, tests/test_ecovacs.py), run on the add-on's copy.

While both have one they must do the same. When the core drops its group, move those two files here."""
import importlib.util
import sys

import pytest

import conftest
import sextant
from sextant import api, ws
from sextant_vacuums import commands, vacuums
from sextant_vacuums.const import DOMAIN
from house import own_entry

REPO = conftest.REPO


_was = {}   # what a test has patched, as it was


class _AsTheGroup:
    """The add-on's vacuums.py under the names of the core's group_vacuums.py, for what those tests patch or call."""
    _elsewhere = {"async_dispatcher_send": sextant, "get_layout_version": api}

    def __getattr__(self, name):
        return getattr(self._elsewhere.get(name, vacuums), name)

    def __setattr__(self, name, value):
        _was.setdefault(name, getattr(self, name))
        setattr(self._elsewhere.get(name, vacuums), name, value)

    def __delattr__(self, name):   # how monkeypatch undoes what it does not find on the object itself
        setattr(self._elsewhere.get(name, vacuums), name, _was.pop(name))

    @staticmethod
    def start(hass, entry):
        stop = vacuums.start(hass)
        hass.data["sextant_robot_tick_stop"] = lambda: hass.data.pop("sextant_robot_tick_stop", None) and stop()
        entry.async_on_unload(lambda: hass.data.get("sextant_robot_tick_stop", lambda: None)())


def _make_hass(tmp_path):
    hass = conftest.make_hass(tmp_path)
    own_entry(hass)
    hass.data[DOMAIN] = []   # it is running
    interface = hass.data.setdefault("sextant", {})["api"] = api.SextantApi(hass)
    interface.register_hook(DOMAIN, "things", vacuums._vacuum_things)
    for name, handler in commands.COMMANDS.items():
        interface.register_command(name, handler)
    return hass


def _tests_of(name):
    """That file's tests, with the add-on's copy where it imports the group and its two helpers."""
    spec = importlib.util.spec_from_file_location(f"{name}_of_the_add_on", REPO / f"tests/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.group_vacuums, module.make_hass = _AsTheGroup(), _make_hass
    return {f"{test}__{name}": function for test, function in vars(module).items() if test.startswith("test_")}


# These two are of the core alone: how long it keeps a row, and what it writes of one.
_CORES = {"test_place_thing_writes_the_row_a_robot_had__test_robots",
          "test_a_robot_row_outlives_a_position_timeout_shorter_than_the_robot_timer__test_ecovacs",
          "test_a_robot_row_outlives_a_slow_poll__test_ecovacs"}
globals().update({k: v for name in ("test_robots", "test_ecovacs") for k, v in _tests_of(name).items() if k not in _CORES})


@pytest.fixture(autouse=True)
def _one_house_each(monkeypatch):
    """Those tests change the layout in place, which no save does: read it afresh each time."""
    monkeypatch.setattr(vacuums, "_layout", lambda hass: api.get(hass).sections("robots", "floor"))
    monkeypatch.setattr(ws, "_robot_public", commands._robot_public)
    was = sextant._engine.hooks
    yield
    sextant._engine.hooks = was
    vacuums._robot_state.clear()

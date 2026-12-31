"""What test_robots.py and test_ecovacs.py patch and call by the names of the group the core had, on the add-on."""
import pytest

import conftest
import pitterpatter
from pitterpatter import api, tuning_page
from pitterpatter_vacuums import commands, vacuums
from pitterpatter_vacuums.const import DOMAIN
from house import own_entry

_was = {}   # what a test has patched, as it was


class _AsTheGroup:
    """The add-on's vacuums.py, with the two names it asks the core for."""
    _elsewhere = {"async_dispatcher_send": pitterpatter, "get_layout_version": api}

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
        hass.data["pitterpatter_robot_tick_stop"] = lambda: hass.data.pop("pitterpatter_robot_tick_stop", None) and stop()
        entry.async_on_unload(lambda: hass.data.get("pitterpatter_robot_tick_stop", lambda: None)())


group_vacuums = _AsTheGroup()


def make_hass(tmp_path):
    hass = conftest.make_hass(tmp_path)
    own_entry(hass)
    hass.data[DOMAIN] = []   # it is running
    interface = hass.data.setdefault("pitterpatter", {})["api"] = api.PitterPatterApi(hass)
    interface.register_hook(DOMAIN, "things", vacuums._vacuum_things)
    interface.register_tuning(DOMAIN, vacuums.TUNING)
    for name, handler in commands.COMMANDS.items():
        interface.register_command(name, handler)
    return hass


@pytest.fixture(autouse=True)
def one_house_each(monkeypatch):
    """Those tests change the layout in place, which no save does: read it afresh each time."""
    monkeypatch.setattr(vacuums, "_layout", lambda hass: api.get(hass).sections("robots", "floor"))
    was = pitterpatter._engine.hooks, pitterpatter.TUNING_SPEC.copy(), tuning_page.PAGE.copy()
    yield
    pitterpatter._engine.hooks = was[0]
    for table, before in ((pitterpatter.TUNING_SPEC, was[1]), (tuning_page.PAGE, was[2])):
        table.clear()
        table.update(before)
    vacuums._robot_state.clear()

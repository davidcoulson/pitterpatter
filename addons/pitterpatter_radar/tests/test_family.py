"""What PitterPatter: Radar shares with the core: one file, copied, and no import."""
import inspect
import re
import types
from pathlib import Path

from house import FakeCore, house, office
from pitterpatter import api as core_api
from pitterpatter_radar import engine, link

REPO = Path(__file__).resolve().parents[3]
PACKAGE = REPO / "addons/pitterpatter_radar/custom_components/pitterpatter_radar"


def test_its_copy_of_the_core_s_file_is_identical():
    assert (PACKAGE / "requires.py").read_bytes() == (REPO / "custom_components/pitterpatter/requires.py").read_bytes()


def test_nothing_is_imported_from_the_core():
    for source in PACKAGE.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+pitterpatter\b", source.read_text(), re.M), source.name


def test_only_link_reaches_the_core():
    for source in PACKAGE.glob("*.py"):
        if source.name != "link.py":
            assert not re.search(r"\.data(\.get\(PARENT\)|\[PARENT\])", source.read_text()), source.name


def test_the_stand_in_takes_what_api_py_takes():
    real = core_api.PitterPatterApi
    assert not [name for name in link.NEEDS if not hasattr(real, name)]
    for name in link.NEEDS:
        theirs, ours = (inspect.signature(getattr(cls, name)).parameters for cls in (real, FakeCore))
        assert [(p.name, p.kind) for p in ours.values()][:len(theirs)] == [(p.name, p.kind) for p in theirs.values()] \
            or name in ("tap", "state", "tuning", "release_entities", "register_command"), name
        assert inspect.iscoroutinefunction(getattr(real, name)) == inspect.iscoroutinefunction(getattr(FakeCore, name)), name


def test_the_floors_and_hooks_of_the_real_core(tmp_path):
    hass = house(tmp_path)[0]
    layout = office()
    layout["floor"][0]["zones"][0]["hold_s"] = 5
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain=None: ["entry"])
    hass.data["pitterpatter"] = {"layout": layout}
    hass.data["pitterpatter"]["api"] = real = core_api.PitterPatterApi(hass)
    [floor] = link.floors(hass)
    assert floor["scale"] == 100.0 and floor["radars"][0]["device_id"] == "dev1"
    assert floor["rooms"] == [{"name": "Office", "no_go": False, "hold_s": 5, "presence_entity": None}]
    assert link.floors(hass)[0] is floor, "made once for one layout"

    removers = []
    hooks = {name: getattr(real, name) for name in ("register_hook", "register_command")}
    link.register(types.SimpleNamespace(**hooks), removers.append,
                  adjust_fix=lambda entity, floor: None, forget=engine.forget, floor_moved=engine.floor_moved, floor_renamed=engine.floor_renamed,
                  radar_targets=list, commands={"pitterpatter/radar/devices": None, "pitterpatter/radar/targets": None})
    registered = {(addon, kind) for addon, kind, _ in core_api.addon_hooks(hass)}
    assert registered == {("pitterpatter_radar", kind) for kind in ("adjust_fix", "forget", "floor_moved", "floor_renamed", "payload")}
    for remove in removers:
        remove()
    assert core_api.addon_hooks(hass) == []

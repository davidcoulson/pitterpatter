"""What Sextant Radar shares with the core: two files, copied, and no import."""
import inspect
import re
import types
from pathlib import Path

from house import FakeCore, house, office
from sextant import api as core_api
from sextant_radar import engine, link

# Asked for and not in api.py yet. Empty once the interface has them: then this set goes.
PENDING = {"room_polygons", "room_at", "in_no_go", "floor_frame", "live_source", "push_live"}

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


def test_the_stand_in_takes_what_api_py_takes():
    real = core_api.SextantApi
    assert {name for name in link.NEEDS if not hasattr(real, name)} == PENDING
    for name in set(link.NEEDS) - PENDING:
        theirs, ours = (inspect.signature(getattr(cls, name)).parameters for cls in (real, FakeCore))
        assert [(p.name, p.kind) for p in ours.values()][:len(theirs)] == [(p.name, p.kind) for p in theirs.values()] \
            or name in ("tap", "state", "tuning", "release_entities", "register_command"), name
        assert inspect.iscoroutinefunction(getattr(real, name)) == inspect.iscoroutinefunction(getattr(FakeCore, name)), name


def test_the_floors_and_hooks_of_the_real_core(tmp_path):
    hass = house(tmp_path)[0]
    layout = office()
    layout["floor"][0]["zones"][0]["hold_s"] = 5
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain=None: [])
    hass.data["sextant"] = {"layout": layout}
    hass.data["sextant"]["api"] = real = core_api.SextantApi(hass)
    [floor] = link.floors(hass)
    assert floor["scale"] == 100.0 and floor["radars"][0]["device_id"] == "dev1"
    assert floor["rooms"] == [{"name": "Office", "no_go": False, "hold_s": 5, "presence_entity": None}]
    assert link.floors(hass)[0] is floor, "made once for one layout"

    removers = []
    hooks = {name: getattr(real, name) for name in ("register_hook", "register_command")}
    link.register(types.SimpleNamespace(**hooks, live_source=lambda *_: lambda: None), removers.append,
                  adjust_fix=lambda entity, floor: None, forget=engine.forget, floor_moved=engine.floor_moved,
                  radar_targets=list, commands={"sextant/radar/devices": None, "sextant/radar/targets": None})
    registered = {(addon, kind) for addon, kind, _ in core_api.addon_hooks(hass)}
    assert registered == {("sextant_radar", kind) for kind in ("adjust_fix", "forget", "floor_moved")}
    for remove in removers:
        remove()
    assert core_api.addon_hooks(hass) == []

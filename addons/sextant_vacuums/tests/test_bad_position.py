"""A robot whose position or placing is bad costs only itself."""
import asyncio
import importlib.util
import logging
import math
import types

import pytest

from sextant_vacuums import vacuums
from test_as_the_core import REPO, _AsTheGroup, _make_hass

_spec = importlib.util.spec_from_file_location("test_robots_for_bad_positions", REPO / "tests/test_robots.py")
robots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(robots)
robots.group_vacuums, robots.make_hass = _AsTheGroup(), _make_hass


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_a_position_that_is_not_finite_is_not_kept(tmp_path, bad):
    hass, _calls, tasks = robots._hass_with_robot(tmp_path, "cleaning", position=(bad, 2000.0))
    asyncio.run(vacuums._robot_cycle(hass, robots.st.get_layout(hass)))
    asyncio.run(tasks.pop())
    rs = vacuums._robot_state["vacuum.rocky"]
    assert rs["map"] is None and rs["reads_failed"] == 1 and robots._row() is None


def test_one_robot_that_cannot_be_placed_stops_no_other_and_is_logged_once(tmp_path, monkeypatch, caplog):
    hass, _calls, _tasks = robots._hass_with_robot(tmp_path, "docked")
    layout = robots.st.get_layout(hass)
    layout = {**layout, "robots": {"vacuum.bad": layout["robots"]["vacuum.rocky"], **layout["robots"]}}
    hass.states.get = lambda _entity: types.SimpleNamespace(state="docked", attributes={})   # the fixture knows rocky only
    publish, broken, placed = vacuums._publish_robot, [RuntimeError("no")], []

    async def publish_or_fail(hass, vac, *args):
        if vac == "vacuum.bad" and broken:
            raise broken[0]
        placed.append(vac)
        if vac != "vacuum.bad":
            await publish(hass, vac, *args)

    monkeypatch.setattr(vacuums, "_publish_robot", publish_or_fail)
    warnings = lambda: [r for r in caplog.records if r.levelno == logging.WARNING and "vacuum.bad" in r.getMessage()]  # noqa: E731
    for _ in range(3):
        asyncio.run(vacuums._robot_cycle(hass, layout))
    assert placed == ["vacuum.rocky"] * 3 and len(warnings()) == 1
    error = broken.pop()
    asyncio.run(vacuums._robot_cycle(hass, layout))
    broken.append(error)
    asyncio.run(vacuums._robot_cycle(hass, layout))
    assert len(warnings()) == 2, "it worked in between"
    broken[0] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(vacuums._robot_cycle(hass, layout))


def test_a_bad_point_of_the_trail_is_a_break_and_the_trail_goes_on(tmp_path):
    hass, _calls, _tasks = robots._hass_with_robot(tmp_path, "cleaning")
    path = [(1000.0, 1000.0), (1100.0, 1000.0)]
    vacuums._record_robot_path(hass, "vacuum.rocky", path, 1000.0)
    path += [(math.nan, 1000.0), (1300.0, 1000.0)]
    vacuums._record_robot_path(hass, "vacuum.rocky", path, 1010.0)
    assert vacuums._robot_state["vacuum.rocky"]["path_n"] == 4
    assert robots._trail_of(hass) == "M 1.00 1.00 L 1.10 1.00 M 1.30 1.00"


def test_a_bad_point_near_the_start_of_the_trail_is_not_a_new_task(tmp_path):
    hass, _calls, _tasks = robots._hass_with_robot(tmp_path, "cleaning")
    a, b, c, d, e = [(x, 1000.0) for x in (1000.0, 1100.0, 1200.0, 1300.0, 1400.0)]
    history = robots.sextant.get_position_history(hass)
    thing = vacuums.robot_thing("vacuum.rocky")
    vacuums._record_robot_path(hass, "vacuum.rocky", [a], 990.0)      # the baseline
    vacuums._record_robot_path(hass, "vacuum.rocky", [a, b, c, d], 1000.0)
    drawn = len(history.tracks[thing].t)
    vacuums._record_robot_path(hass, "vacuum.rocky", [a, (math.nan, 1000.0), c, d, e], 1010.0)
    assert len(history.tracks[thing].t) == drawn + 1, "only the new point"
    vacuums._record_robot_path(hass, "vacuum.rocky", [b, (math.nan, 1000.0), d, e, a], 1020.0)
    assert len(history.tracks[thing].t) == drawn + 5, "a new task is still seen: all its points"


def test_a_robot_added_again_has_its_first_failure_logged(tmp_path, monkeypatch, caplog):
    hass, _calls, _tasks = robots._hass_with_robot(tmp_path, "docked")
    layout = robots.st.get_layout(hass)

    async def fail(*_args):
        raise RuntimeError("no")

    monkeypatch.setattr(vacuums, "_publish_robot", fail)
    for seen in (layout, {**layout, "robots": {}}, layout):
        asyncio.run(vacuums._robot_cycle(hass, seen))
    assert len([r for r in caplog.records if r.levelno == logging.WARNING and "vacuum.rocky" in r.getMessage()]) == 2

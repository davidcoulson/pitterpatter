"""Real engine passes with a recording open, read back from the files."""
import asyncio
import copy
import json
from collections import Counter

import pytest

import pitterpatter
import cycle_house as house
from pitterpatter import cycle_log, cycle_recorder, world
from test_cycle_recorder import _absent, _always_off, _folders, _lines  # noqa: F401 - the fixture is used by being here


def test_what_real_engine_passes_leave_on_disk(tmp_path, monkeypatch, caplog):
    async def scenario():
        hass, bermuda, asked = await house.open_house(tmp_path, monkeypatch)
        await house.start(hass)
        for x in (2.0, 2.2):
            bermuda(True, x)
            assert not await pitterpatter._cycle_once(hass)
        bermuda(False)   # an older Bermuda, or none: the engine reads the distance sensors
        monkeypatch.setattr(pitterpatter.asyncio, "sleep", _at_once)
        await pitterpatter._cycle_once(hass)
        assert world.mode == "record"
        bermuda(True, 2.2)   # else the last pass is not written
        await cycle_recorder.async_close(hass)
        return asked.reads

    asked = asyncio.run(scenario())
    assert not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]
    lines = _lines(tmp_path)
    assert {line["n"] for line in lines if line["k"] == "tick"} == {"start.layout", "platform.sensor", "cycle"}
    reads = [line for line in lines if line["k"] == "read"]
    assert {"store.layout", "bermuda.async_get_readings", "state", "entity_ids"} <= {line["n"] for line in reads}

    # Each answer once a tick.
    assert [key for key, n in Counter((line["i"], line["n"], json.dumps(line["a"])) for line in reads).items() if n > 1] == []

    # Nothing of the house that the engine did not ask for by domain and name.
    for line in reads:
        if line["n"] in ("states", "entity_ids"):
            domain, contains = [*line["a"]["__t"], ""][:2]
            assert domain and line["v"] != [], line["a"]
            for found in line["v"] if isinstance(line["v"], list) else ():
                entity_id = found["e"] if isinstance(found, dict) else found
                assert entity_id.startswith(f"{domain}.") and contains in entity_id

    assert _absent(tmp_path, house.PHONE_ID, house.UNRELATED_KEY, house.CAMERA_KEY)

    # And the reader answers all that the engine asked.
    reader = cycle_log.Reader(str(_folders(tmp_path)[0]))
    left = {i: [read for read in asked if read[0] == i] for i, *_ in asked}
    for tick in reader.ticks():
        for i, name, args in left.pop(tick["i"], ()):
            reader.answer(i, name, args, None)
    assert reader.misses == {} and set(left) <= {None}


@pytest.mark.parametrize("recording", [False, True])
@pytest.mark.parametrize("tracked", [set(), {"phone"}], ids=["no devices", "too few readings"])
def test_a_quiet_pass_says_it_has_waited(tmp_path, monkeypatch, tracked, recording):
    """Else the loop waits a cycle more on top."""
    async def scenario():
        hass, _bermuda, _asked = await house.open_house(tmp_path, monkeypatch)
        await house.start(hass)
        if not recording:
            world.off()
        monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_tracked_device_prefixes", lambda hass: tracked)
        monkeypatch.setattr(pitterpatter.bermuda_source, "async_get_readings", lambda hass, **_kw: {})
        waits, sent = [], []

        async def sleep(secs, result=None):
            waits.append(secs)

        monkeypatch.setattr(pitterpatter, "async_dispatcher_send", lambda _hass, signal, *_a: sent.append(signal))
        with monkeypatch.context() as quiet:
            quiet.setattr(pitterpatter.asyncio, "sleep", sleep)
            assert await pitterpatter._cycle_once(hass) is True
        assert waits == [10]
        assert pitterpatter.SIGNAL_BPS_UPDATE in sent, "the panel hears which proxies are quiet"

    asyncio.run(scenario())


async def _at_once(_secs, result=None):
    return result


def test_a_fresh_install_without_a_floor_plan_runs_its_cycles(tmp_path, monkeypatch, caplog):
    async def live():
        hass, _bermuda, _asked = await house.open_house(tmp_path, monkeypatch)
        hass._store_backing.pop(house.storage.STORAGE_KEY_LAYOUT)
        await house.start(hass)
        assert not house.storage.get_layout(hass), "nothing drawn yet"
        assert not await pitterpatter._cycle_once(hass)
    asyncio.run(live())
    assert [r.getMessage() for r in caplog.records if r.levelname in ("WARNING", "ERROR")] == []


def test_a_floor_plan_that_cannot_be_read_costs_nobody_their_sensors(tmp_path, monkeypatch):
    """It reads as no plan at all, so as nobody owning anything."""
    pruned = []

    async def live():
        hass, _bermuda, _asked = await house.open_house(tmp_path, monkeypatch)
        hass._store_backing.pop(house.storage.STORAGE_KEY_LAYOUT)
        await house.start(hass)
        monkeypatch.setattr(house.sensor, "prune_person_sensors", lambda hass, people: pruned.append(people))
        await pitterpatter._cycle_once(hass)
    asyncio.run(live())
    assert pruned == []


def test_a_layout_s_floor_frames_and_room_pairs_are_made_once_and_never_of_an_older_layout(tmp_path, monkeypatch):
    """The cycle's things have a copy each of the layout it began with, and a save does not wait for them."""
    solve, publish = pitterpatter.registration.solve, pitterpatter._publish_presence
    solved, pairs, save_at = [], [], []

    def up_scale(layout):
        return next(floor["scale"] for floor in layout["floor"] if floor["name"] == "Up")

    def solving(layout):
        solved.append(up_scale(layout))
        answer = solve(layout)
        if save_at:
            save(save_at.pop())
        return answer

    def publishing(state, hass, layout):
        pairs.append(pitterpatter._room_pairs(hass, layout, "F"))
        return publish(state, hass, layout)

    def save(scale):
        edited = copy.deepcopy(house.storage.get_layout(hass))
        next(floor for floor in edited["floor"] if floor["name"] == "Up")["scale"] = scale
        house.storage._bucket(hass)["layout"] = edited   # what storage.save_layout leaves in memory
        house.storage._bump_layout_version(hass)

    async def cycle():
        solved.clear()
        pairs.clear()
        house.set_bermuda(hass, monkeypatch, True, more=house._evening_places(0), layout=house._evening_layout())
        assert not await pitterpatter._cycle_once(hass)
        placed = {row["ent"] for row in pitterpatter.apitricords if row.get("floor_cands")}
        assert {"phone", "tag", "cat", "keys"} <= placed, "each of them asks for the frames"
        return list(solved), pairs[-1]

    async def live():
        nonlocal hass
        hass, _bermuda, _asked = await house.open_house(tmp_path, monkeypatch)
        hass._store_backing[house.storage.STORAGE_KEY_LAYOUT] = house._evening_layout()
        await house.start(hass)
        monkeypatch.setattr(pitterpatter.registration, "solve", solving)
        monkeypatch.setattr(pitterpatter, "_publish_presence", publishing)

        frames, rooms = await cycle()
        assert frames == [100.0]
        again, same = await cycle()
        assert again == [] and same is rooms

        save(80.0)
        frames, after = await cycle()
        assert frames == [80.0] and after is not rooms

        save(60.0)
        save_at.append(50.0)   # during the cycle, as the frames of 60 are made
        assert (await cycle())[0] == [60.0]
        now = house.storage.get_layout(hass)
        assert up_scale(now) == 50.0
        pitterpatter._floor_frames(hass, now)
        assert solved == [60.0, 50.0], "made anew, not those the cycle made of the older one"
        assert (await cycle())[0] == [], "kept, for the cycles after it"

    hass = None
    asyncio.run(live())

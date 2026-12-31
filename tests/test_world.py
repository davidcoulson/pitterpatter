"""The one door for what the engine reads (pitterpatter/world.py)."""
import ast
import asyncio
import importlib
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

import pitterpatter
from pitterpatter import api, binary_sensor, sensor, switch, world, ws  # noqa: F401 - a platform names its tick on import
from people_addon import engine, link


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# As the engine's own imports filled them.
ENGINE_READERS, ENGINE_TICKS, ENGINE_PUSHES = world.READERS, world.TICKS, world.PUSHES

EXPECTED_READERS = {
    "state", "states", "entity_ids", "zones", "device_trackers", "last_state",
    "bermuda.hold", "bermuda.async_api_available", "bermuda.async_get_snapshot_distance_pairs",
    "bermuda.async_get_tracked_device_prefixes", "bermuda.async_get_scanner_ages", "bermuda.async_get_readings",
    "bermuda.async_get_scanner_ranging", "bermuda.async_get_tracked_devices", "bermuda.async_get_findmy_accessories",
    "bermuda.async_get_scanner_directory", "bermuda.async_get_readings_by_address", "bermuda.dump",
    "tags.levels_now", "tags.beacons_now",
    "registry.device_name", "registry.has", "registry.battery",
    "entries.options", "entries.addon", "config.has_recorder",
    "history.last_charge",
    "store.layout", "store.truth", "store.fp_gains", "store.fp_refs", "store.habits", "store.runtime",
}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    # The registries are module-wide: give each test its own, empty, so its made-up names cannot meet the engine's.
    for name in ("READERS", "TICKS", "PUSHES"):
        monkeypatch.setattr(world, name, {})
    yield
    world.off()


class Sink:
    def __init__(self):
        self.calls = []

    def tick(self, *a):
        self.calls.append(("tick", *a))

    def push(self, *a):
        self.calls.append(("push", *a))

    def read(self, *a):
        self.calls.append(("read", *a))


class Source:
    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def answer(self, i, name, args, default):
        self.asked.append((i, name, args))
        return self.answers.get(name, default)


def _state(entity_id, value="on"):
    when = datetime(2025, 12, 24, tzinfo=timezone.utc)
    return types.SimpleNamespace(entity_id=entity_id, state=value, attributes={"friendly_name": "Door"}, last_changed=when, last_updated=when)


def _hass(*states):
    by_id = {s.entity_id: s for s in states}
    return types.SimpleNamespace(states=types.SimpleNamespace(
        get=by_id.get, async_all=lambda domain=None: [s for s in states if domain in (None, s.entity_id.split(".")[0])]))


def _no_hass():
    """A hass that must not be asked."""
    return types.SimpleNamespace()


def test_off_a_reader_is_the_function_itself_in_effect():
    @world.reads("x")
    def f(hass, a):
        return a + 1

    assert world.mode == "off"
    assert f(None, 2) == 3
    assert world.READERS["x"] is f.__wrapped__


def test_recording_hands_each_answer_to_the_sink_with_the_tick_it_happened_in():
    @world.reads("a")
    def a(hass):
        return 1

    @world.reads("b")
    def b(hass, x, y=0):
        return x + y

    @world.tick("cycle")
    async def cycle(hass):
        a(hass)
        b(hass, 2, y=3)

    sink = Sink()
    world.record(sink)
    run(cycle(None))
    a(None)
    i = sink.calls[0][1]
    assert sink.calls[0][:3] == ("tick", i, "cycle") and len(sink.calls[0]) == 5
    assert sink.calls[1:] == [("read", i, "a", (), 1), ("read", i, "b", (2, (("y", 3),)), 5), ("read", None, "a", (), 1)]
    assert world.current.get() is None


def test_a_push_inside_a_tick_gets_its_own_number_and_gives_the_ticks_back():
    @world.reads("a")
    def a(hass):
        return 1

    @world.pushes("seen")
    def seen(hass, thing):
        a(hass)

    @world.pushes("heard")
    async def heard(hass, thing):
        await asyncio.sleep(0)
        a(hass)

    @world.tick("cycle")
    async def cycle(hass):
        seen(hass, "t1")
        await heard(hass, "t2")
        a(hass)

    sink = Sink()
    world.record(sink)
    run(cycle(None))
    i = sink.calls[0][1]
    push1, read1, push2, read2, after = sink.calls[1:]
    assert push1[:4] == ("push", read1[1], "seen", ("t1",)) and push2[:4] == ("push", read2[1], "heard", ("t2",))
    assert len({i, read1[1], read2[1]}) == 3 and after[1] == i


def test_a_task_started_inside_a_tick_reads_under_that_tick():
    @world.reads("a")
    def a(hass):
        return 1

    @world.tick("cycle")
    async def cycle(hass):
        async def later():
            a(hass)
        await asyncio.create_task(later())

    sink = Sink()
    world.record(sink)
    run(cycle(None))
    assert sink.calls[1][:2] == ("read", sink.calls[0][1])


def test_off_ticks_and_pushes_only_call_the_function():
    @world.tick("cycle")
    async def cycle(hass):
        return world.current.get()

    @world.pushes("seen")
    def seen(hass):
        return world.current.get()

    assert run(cycle(None)) is None and seen(None) is None


def test_replay_never_calls_the_real_function():
    @world.reads("x")
    def f(hass, a):
        raise AssertionError("the real function ran")

    @world.tick("cycle")
    async def cycle(hass):
        return f(hass, 2)

    source = Source({"x": 7})
    world.replay(source)
    world.current.set(41)  # the runner sets it from the recording
    try:
        assert f(None, 2) == 7
        assert run(cycle(None)) == 7
    finally:
        world.current.set(None)
    assert source.asked == [(41, "x", (2,)), (41, "x", (2,))]


@pytest.mark.parametrize("method", ["read", "tick", "push"])
def test_a_sink_that_raises_stops_the_recording_and_the_reader_still_answers(caplog, method):
    @world.reads("x")
    def f(hass, a):
        return a * 10

    @world.pushes("seen")
    def seen(hass):
        return f(hass, 2)

    @world.tick("cycle")
    async def cycle(hass):
        return seen(hass)

    def boom(*a):
        raise OSError("disk full")

    sink = Sink()
    setattr(sink, method, boom)
    world.record(sink)
    assert run(cycle(None)) == 20
    assert world.mode == "off"
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1


def test_a_state_the_recorder_cannot_copy_stops_the_recording_and_is_still_returned():
    odd = types.SimpleNamespace(entity_id="binary_sensor.odd", state="on")  # no attributes, no times
    world.record(Sink())
    assert world.state(_hass(odd), "binary_sensor.odd") is odd
    assert world.mode == "off"


def test_async_readers_work_the_same():
    calls = []

    @world.reads("x", default=0)
    async def f(hass, a):
        calls.append(a)
        return a + 1

    assert run(f(None, 1)) == 2
    sink = Sink()
    world.record(sink)
    assert run(f(None, 2)) == 3
    assert sink.calls == [("read", None, "x", (2,), 3)]
    world.replay(Source({}))
    assert run(f(None, 5)) == 0 and calls == [1, 2]


def test_states_are_recorded_as_plain_data_and_replayed():
    door = _state("binary_sensor.door")
    hass = _hass(door, _state("sensor.other"))

    class Entity:
        entity_id = "sensor.restored"

        async def async_get_last_state(self):
            return _state(self.entity_id, "5")

    assert world.state(hass, "binary_sensor.door") is door
    assert world.states(hass, "binary_sensor") == [door]
    sink = Sink()
    world.record(sink)
    assert world.state(hass, "binary_sensor.door") is door
    assert world.state(hass, "binary_sensor.gone") is None
    assert world.states(hass, "binary_sensor") == [door]
    assert run(world.last_state(Entity())).state == "5"

    at = door.last_changed.timestamp()
    plain = {"s": "on", "a": {"friendly_name": "Door"}, "lc": at, "lu": at}
    reads = [c[2:] for c in sink.calls]
    assert reads[0] == ("state", ("binary_sensor.door",), plain)
    assert reads[1] == ("state", ("binary_sensor.gone",), None)
    assert reads[2] == ("states", ("binary_sensor",), [{"e": "binary_sensor.door", **plain}])
    assert reads[3] == ("last_state", ("sensor.restored",), {**plain, "s": "5"})

    answers = {"state": plain, "states": reads[2][2], "last_state": {**plain, "s": "5"}}
    world.replay(Source(answers))
    st = world.state(_no_hass(), "binary_sensor.door")
    assert (st.entity_id, st.state, st.last_updated) == ("binary_sensor.door", "on", door.last_updated)
    assert [s.entity_id for s in world.states(_no_hass(), "binary_sensor")] == ["binary_sensor.door"]
    assert run(world.last_state(types.SimpleNamespace(entity_id="sensor.restored"))).state == "5"
    world.replay(Source({}))
    assert world.state(_no_hass(), "binary_sensor.door") is None
    assert world.states(_no_hass()) == []
    assert run(world.last_state(Entity())) is None


def _reads(sink):
    return [(c[1], c[4] and c[4]["s"]) for c in sink.calls if c[0] == "read"]


def test_a_state_that_is_the_same_object_reaches_the_sink_once():
    by_id = {"sensor.x": _state("sensor.x", "1")}
    hass = types.SimpleNamespace(states=types.SimpleNamespace(get=by_id.get))
    cycle = world._numbered(lambda hass: (world.state(hass, "sensor.x"), world.state(hass, "sensor.gone")),
                            lambda sink, i, args, t, m: sink.tick(i, "cycle", t, m))
    cycle(hass)
    assert not world._recorded   # off, nothing is remembered
    sink = Sink()
    world.record(sink)
    assert cycle(hass)[0] is cycle(hass)[0] is by_id["sensor.x"]
    first = sink.calls[0][1]
    assert _reads(sink) == [(first, "1"), (first, None)]
    by_id["sensor.x"] = _state("sensor.x", "1")   # equal, but another object
    cycle(hass)
    assert _reads(sink)[2:] == [(first + 2, "1")]
    world.off()
    assert not world._recorded
    world.record(sink)
    cycle(hass)
    assert len(_reads(sink)) == 5   # a new recording knows nothing of the last one


def test_the_same_goes_for_a_restored_state():
    kept = _state("sensor.restored", "5")

    class Entity:
        entity_id = "sensor.restored"

        async def async_get_last_state(self):
            return kept

    sink = Sink()
    world.record(sink)
    assert run(world.last_state(Entity())) is run(world.last_state(Entity())) is kept
    assert _reads(sink) == [(None, "5")]


def test_a_state_first_recorded_by_a_later_push_is_recorded_again_for_the_tick_it_interrupted():
    """In a replay that tick looks before its own line, and the push's answer is after it."""
    by_id = {"sensor.x": _state("sensor.x", "old")}
    hass = types.SimpleNamespace(states=types.SimpleNamespace(get=by_id.get))

    @world.pushes("seen")
    def seen(hass):
        world.state(hass, "sensor.x")

    @world.tick("cycle")
    def cycle(hass, new=None):
        if new:
            by_id["sensor.x"] = new
            seen(hass)
        world.state(hass, "sensor.x")
        world.state(hass, "sensor.x")

    sink = Sink()
    world.record(sink)
    cycle(hass)
    cycle(hass, _state("sensor.x", "new"))
    cycle(hass)
    i = sink.calls[0][1]
    assert _reads(sink) == [(i, "old"), (i + 2, "new"), (i + 1, "new")]


def test_a_state_that_changes_in_a_tick_that_already_had_it_waits_for_the_next():
    """The reader takes the tick's own line first: the new state there would replace the one the tick began with."""
    by_id = {"sensor.x": _state("sensor.x", "1")}
    hass = types.SimpleNamespace(states=types.SimpleNamespace(get=by_id.get))

    @world.tick("cycle")
    def cycle(hass, new=None):
        world.state(hass, "sensor.x")
        if new:
            by_id["sensor.x"] = new
            world.state(hass, "sensor.x")

    sink = Sink()
    world.record(sink)
    cycle(hass)
    cycle(hass, _state("sensor.x", "2"))
    cycle(hass)
    i = sink.calls[0][1]
    assert _reads(sink) == [(i, "1"), (i + 2, "2")]


def test_a_state_the_tick_did_not_record_is_not_taken_for_recorded():
    """The sink takes the first answer of a tick only: the second must reach it in the next."""
    by_id = {"sensor.x": _state("sensor.x", "1")}
    hass = types.SimpleNamespace(states=types.SimpleNamespace(get=by_id.get))

    class Once(Sink):
        def skip(self, i, name, args):
            return any(c[:4] == ("read", i, name, args) for c in self.calls)

    @world.tick("cycle")
    def cycle(hass, new=None):
        world.state(hass, "sensor.x")
        if new:
            by_id["sensor.x"] = new
            world.state(hass, "sensor.x")

    sink = Once()
    world.record(sink)
    cycle(hass, _state("sensor.x", "2"))
    cycle(hass)
    i = sink.calls[0][1]
    assert _reads(sink) == [(i, "1"), (i + 1, "2")]


def test_a_recorded_state_reads_like_a_state():
    st = world.RecordedState("binary_sensor.door", {"s": "on", "a": {"friendly_name": "Door"}, "lc": 1766600000.0, "lu": 1766600005.0})
    assert st.state == "on" and st.attributes["friendly_name"] == "Door" and st.name == "Door"
    assert st.last_changed.timestamp() == 1766600000.0 and st.last_changed.tzinfo is not None
    assert world.RecordedState("sensor.hall_temp", {"s": "1", "a": {}, "lc": 0, "lu": 0}).name == "hall_temp"


def test_a_name_belongs_to_one_function():
    def one(hass):
        return 1

    def two(hass):
        return 2

    for deco, name in ((world.reads, "x"), (world.tick, "x"), (world.pushes, "x")):
        deco(name)(one)
        deco(name)(one)
        with pytest.raises(ValueError, match="'x'"):
            deco(name)(two)


def test_the_engine_names_its_ticks(monkeypatch):
    monkeypatch.setattr(world, "TICKS", dict(ENGINE_TICKS))
    # Home Assistant's device_tracker is not in conftest: stubbed for this import alone, as test_device_tracker does.
    monkeypatch.setitem(sys.modules, "homeassistant.components.device_tracker",
                        types.SimpleNamespace(SourceType=None, TrackerEntity=object))
    monkeypatch.setattr(sys.modules["homeassistant.helpers.device_registry"], "DeviceInfo", dict, raising=False)
    monkeypatch.delitem(sys.modules, "pitterpatter.device_tracker", raising=False)
    importlib.import_module("pitterpatter.device_tracker")
    sys.modules.pop("pitterpatter.device_tracker")
    assert {"start", "start.layout", "cycle", "platform.sensor", "platform.binary_sensor",
            "platform.device_tracker", "platform.switch"} <= set(world.TICKS)
    # On the right function too: one inserted under a decorator takes the tick for itself.
    on = {name: (f.__module__, f.__qualname__) for name, f in world.TICKS.items()}
    assert on == {
        "start": ("pitterpatter", "_start_engine"), "start.layout": ("pitterpatter", "_start_layout"),
        "cycle": ("pitterpatter", "_cycle_once"),
        **{f"platform.{p}": (f"pitterpatter.{p}", "async_setup_entry") for p in ("sensor", "binary_sensor", "device_tracker", "switch")}}


@pytest.mark.parametrize("already_waited, waits", [(True, 0), (None, 1)])
def test_the_loop_waits_only_after_a_pass_that_did_not(monkeypatch, already_waited, waits):
    passes, waited = [already_waited], []

    async def once(hass):
        if not passes:
            raise asyncio.CancelledError
        return passes.pop()

    async def wait():
        waited.append(1)

    monkeypatch.setattr(pitterpatter, "_cycle_once", once)
    monkeypatch.setattr(pitterpatter, "_wait_for_next_cycle", wait)
    with pytest.raises(asyncio.CancelledError):
        run(pitterpatter.update_tracked_entities(None))
    assert len(waited) == waits


ENGINE = ["__init__.py", "api.py", "sensor.py", "binary_sensor.py", "device_tracker.py", "switch.py",
          "persons.py", "robots.py", "rooms.py", "wifi.py"]


def test_every_outside_read_and_listener_is_registered():
    assert EXPECTED_READERS - set(ENGINE_READERS) == set()
    assert {"exit_door", "bermuda_updated"} - set(ENGINE_PUSHES) == set()


def test_no_engine_module_reads_states_behind_the_door_s_back():
    package = Path(world.__file__).parent
    for name in ENGINE:
        text = (package / name).read_text()
        for read in ("hass.states.get", "hass.states.async_all"):
            assert read not in text, f"{name}: {read}"
    # The one read through a local name for hass.states.
    assert "states.get(entity_id)" not in (package / "sensor.py").read_text()


def test_every_engine_read_of_many_states_names_a_domain():
    package = Path(world.__file__).parent
    calls = 0
    for name in ENGINE:
        for node in ast.walk(ast.parse((package / name).read_text())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("states", "entity_ids")
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "world"):
                calls += 1
                domain = node.args[1] if len(node.args) > 1 else None
                assert isinstance(domain, ast.Constant) and isinstance(domain.value, str), f"{name}:{node.lineno}"
    assert calls


def test_a_read_of_many_states_is_filtered_before_it_is_recorded():
    phone, desk, door = _state("sensor.phone_distance_to_desk"), _state("sensor.desk"), _state("binary_sensor.door_distance_to_x")
    hass = _hass(phone, desk, door)
    sink = Sink()
    for mode in ("off", "record"):
        if mode == "record":
            world.record(sink)
        assert world.states(hass, "sensor", "_distance_to_") == [phone]
        assert world.entity_ids(hass, "sensor", "_distance_to_") == [phone.entity_id]
        assert world.entity_ids(hass, "sensor") == [phone.entity_id, desk.entity_id]
    assert [(c[2], c[3]) for c in sink.calls] == [
        ("states", ("sensor", "_distance_to_")), ("entity_ids", ("sensor", "_distance_to_")), ("entity_ids", ("sensor",))]
    assert "sensor.desk" not in repr(sink.calls[0]) and sink.calls[1][4] == [phone.entity_id]


def test_a_read_of_every_state_is_not_recorded_and_says_so_once(caplog):
    hass = _hass(_state("sensor.a"), _state("lock.b"))
    assert len(world.states(hass)) == 2 and caplog.records == []
    sink = Sink()
    world.record(sink)
    assert len(world.states(hass)) == len(world.states(hass)) == 2
    assert sink.calls == [] and world.mode == "record" and len(caplog.records) == 1


def test_a_recorded_state_holds_no_access_token():
    camera = _state("camera.front")
    camera.attributes = {"access_token": "made-up-key", "entity_picture": "/api/camera_proxy/camera.front?token=made-up-key", "fps": 5}
    sink = Sink()
    world.record(sink)
    assert world.state(_hass(camera), "camera.front") is camera and "access_token" in camera.attributes
    assert sink.calls[0][4]["a"] == {"entity_picture": "/api/camera_proxy/camera.front", "fps": 5}


def test_zones_and_trackers_are_recorded_with_what_the_engine_reads_of_them():
    zone, router, gps = _state("zone.home", "2"), _state("device_tracker.wifi", "home"), _state("device_tracker.gps", "home")
    gone = _state("device_tracker.gone", "unavailable")   # a router's or not: it no longer says
    gone.attributes = {"friendly_name": "Gone"}
    zone.name, zone.attributes = "Home", {"latitude": 1.5, "persons": ["person.a"]}
    router.attributes = {"source_type": "router", "mac": "02:00:00:00:00:01", "hostname": "made-up"}
    gps.attributes = {"source_type": "gps", "latitude": 1.5}
    hass = _hass(zone, router, gps, gone)
    sink = Sink()
    world.record(sink)
    assert world.zones(hass) == [zone]
    assert world.device_trackers(hass) == [(st.entity_id, st.state, st.attributes) for st in (router, gps, gone)]
    assert [c[4] for c in sink.calls] == [
        [("zone.home", "Home")], [("device_tracker.wifi", "home", {"source_type": "router", "mac": "02:00:00:00:00:01"}),
                                      ("device_tracker.gone", "unavailable", {"friendly_name": "Gone"})]]
    world.replay(Source({"zones": sink.calls[0][4]}))
    assert [(z.entity_id, z.name) for z in world.zones(_no_hass())] == [("zone.home", "Home")]


def test_a_sink_that_holds_the_answer_is_not_given_it_again():
    plained = []

    @world.reads("x", plain=lambda value: plained.append(value) or value)
    def f(hass, a):
        return a

    class Skips(Sink):
        def skip(self, i, name, args):
            return args == (1,)

    sink = Skips()
    world.record(sink)
    assert [f(None, 1), f(None, 2)] == [1, 2]
    assert plained == [2] and sink.calls == [("read", None, "x", (2,), 2)]


@pytest.mark.parametrize("deaf", [False, True])
def test_a_sink_is_told_when_its_recording_is_turned_off(deaf, caplog):
    @world.reads("secretive", plain=lambda value: {}[value])
    def f(hass):
        return "made-up-key"

    told = []

    class Tells(Sink):
        def failed(self):
            told.append(world.mode)
            if deaf:
                raise RuntimeError("no")

    world.record(Tells())
    assert f(None) == "made-up-key"
    assert told == ["off"] and world.mode == "off"
    # The log names the reader, never what it answered.
    assert "secretive" in caplog.text and "made-up-key" not in caplog.text


class _Ends(Sink):
    def done(self, *a):
        self.calls.append(("done", *a))


def _numbered(kind, coroutine, body):
    if coroutine:
        async def work(hass):
            await asyncio.sleep(0)
            return body()
    else:
        def work(hass):
            return body()
    made = getattr(world, kind)("made up")(work)
    return (lambda: run(made(None))) if coroutine else (lambda: made(None))


@pytest.mark.parametrize("coroutine", [False, True])
@pytest.mark.parametrize("kind", ["tick", "pushes"])
def test_the_sink_is_told_once_when_a_tick_or_a_push_has_ended(kind, coroutine):
    sink = _Ends()

    def body():
        sink.calls.append(("body",))
        if fails:
            raise fails
        return "answer"

    call, fails = _numbered(kind, coroutine, body), None
    assert call() == "answer" and sink.calls == [("body",)]   # off: nobody is told
    sink.calls.clear()
    world.record(sink)
    assert call() == "answer"
    assert [c[0] for c in sink.calls] == [kind.removesuffix("es"), "body", "done"] and sink.calls[2] == ("done", sink.calls[0][1])
    sink.calls.clear()
    fails = ValueError("its own")
    with pytest.raises(ValueError) as caught:
        call()
    assert caught.value is fails and [c[0] for c in sink.calls][1:] == ["body", "done"]
    assert world.mode == "record" and world.current.get() is None


@pytest.mark.parametrize("coroutine", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_a_sink_that_fails_at_the_end_changes_nothing_for_the_engine(coroutine, fails, caplog):
    class Broken(Sink):
        def done(self, i):
            raise OSError("disk full")

    def body():
        if fails:
            raise ValueError("its own")
        return "answer"

    call = _numbered("tick", coroutine, body)
    world.record(Broken())
    if fails:
        with pytest.raises(ValueError, match="its own"):
            call()
    else:
        assert call() == "answer"
    assert world.mode == "off" and world.current.get() is None
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1


@pytest.mark.parametrize("coroutine", [False, True])
def test_a_sink_that_does_not_ask_for_the_end_is_left_alone(coroutine, caplog):
    call = _numbered("tick", coroutine, lambda: "answer")
    world.record(Sink())
    assert call() == "answer" and world.mode == "record" and not caplog.records


@pytest.mark.parametrize("coroutine", [False, True])
def test_off_a_reader_looks_at_the_mode_once(monkeypatch, coroutine):
    looks = []

    class Mode(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            looks.append(other)
            return str(self) is other or str.__eq__(self, other)

    if coroutine:
        @world.reads("x")
        async def f(hass):
            return 1
    else:
        @world.reads("x")
        def f(hass):
            return 1
    monkeypatch.setattr(world, "mode", Mode("off"))
    assert (run(f(None)) if coroutine else f(None)) == 1
    assert looks == ["off"]


def test_states_calls_home_assistant_as_the_engine_did():
    bare = types.SimpleNamespace(states=types.SimpleNamespace(async_all=lambda: []))
    assert world.states(bare) == []
    asked = []
    hass = types.SimpleNamespace(states=types.SimpleNamespace(async_all=lambda domain: asked.append(domain) or []))
    assert world.states(hass, "sensor") == [] and asked == ["sensor"]


# The reads split out of a larger function that no other test runs, or whose key must hold no id or time.

def _registries(monkeypatch, entities, devices=None):
    """er and dr answering from {entity_id: entry} and {device_id: device}."""
    monkeypatch.setattr(pitterpatter.er, "async_get", lambda h: types.SimpleNamespace(async_get=entities.get))
    monkeypatch.setattr(pitterpatter.er, "async_entries_for_device", lambda reg, d: [e for e in entities.values() if e.device_id == d], raising=False)
    monkeypatch.setattr(pitterpatter.dr, "async_get", lambda h: types.SimpleNamespace(async_get=(devices or {}).get))


def _entry(entity_id, platform="mobile_app", device_id="d1", **more):
    return types.SimpleNamespace(entity_id=entity_id, domain=entity_id.split(".")[0], platform=platform, device_id=device_id, **more)


def _service(answer):
    async def async_call(*_a, **_k):
        if isinstance(answer, Exception):
            raise answer
        return answer
    return types.SimpleNamespace(services=types.SimpleNamespace(async_call=async_call))


def test_the_dump_is_recorded_without_its_device_ids():
    dump = {"made-up-id-1": {"name": "Attic Proxy", "last_seen": 90.0, "_is_scanner": True, "address": "made-up-id-1"},
            "made-up-id-2": {"name": "made-up-id-2", "last_seen": 100.0}, "odd": "not a device"}
    sink, dom = Sink(), {}
    world.record(sink)
    pitterpatter._refresh_dump_ages(None, dom, run(pitterpatter._dump_devices(_service(dump))))
    assert [round(age) for age in dom["rl_ages"].values()] == [10]
    assert len(sink.calls) == 1 and "made-up-id" not in repr(sink.calls)
    assert run(pitterpatter._dump_devices(_service(RuntimeError("no such action")))) is None


def test_the_last_charge_is_asked_of_the_recorder_once_and_again_after_a_failure(monkeypatch):
    found = {"sensor.w": []}

    async def executor(f):
        return f()
    history = types.SimpleNamespace(state_changes_during_period=lambda *a, **k: found)
    recorder = types.SimpleNamespace(get_instance=lambda h: types.SimpleNamespace(async_add_executor_job=executor), history=history)
    monkeypatch.setitem(sys.modules, "homeassistant.components.recorder", recorder)
    monkeypatch.setattr(pitterpatter.persons_mod, "last_charge_began", lambda states: 50.0)
    monkeypatch.setattr(pitterpatter, "_charging_asked", set())
    monkeypatch.setattr(pitterpatter, "_last_charging", {})
    monkeypatch.setattr(pitterpatter, "get_layout", lambda h: {"thing_charging_entity": {"watch": "sensor.w"}})
    hass = types.SimpleNamespace(config=types.SimpleNamespace(components={"recorder"}), async_create_task=run)
    sink = Sink()
    world.record(sink)
    pitterpatter._ask_last_charge(hass, "watch", "sensor.w", 1e9)
    assert pitterpatter._last_charging == {"watch": 50.0} and pitterpatter._charging_asked == {("watch", "sensor.w")}
    assert sink.calls == [("read", None, "history.last_charge", ("sensor.w",), (50.0, None))]

    pitterpatter._charging_asked.clear()
    recorder.get_instance = lambda h: 1 / 0
    pitterpatter._ask_last_charge(hass, "watch", "sensor.w", 1e9)
    assert pitterpatter._charging_asked == set()


def _asks(monkeypatch, hass):
    """PitterPatter: People asks this hass, through the interface."""
    monkeypatch.setattr(link, "_hass", types.SimpleNamespace(data={"pitterpatter": {"api": api.PitterPatterApi(hass)}}))


def test_a_companion_phone_s_notifier_and_network_sensors(monkeypatch):
    phone = _entry("device_tracker.phone", config_entry_id="e1")
    _registries(monkeypatch, {e.entity_id: e for e in (
        phone, _entry("sensor.phone_ssid"), _entry("sensor.phone_battery"), _entry("device_tracker.gps", "life360", "d2"))})
    monkeypatch.setattr(engine, "slugify", lambda text: text.lower().replace(" ", "_"))
    sent = []
    up = {"mobile_app_my_phone"}

    async def async_call(domain, name, data, blocking):
        sent.append((domain, name, data["message"]))
    hass = _hass(_state("sensor.phone_ssid", "home-net"))
    hass.config_entries = types.SimpleNamespace(async_get_entry=lambda i: types.SimpleNamespace(data={"device_name": "My Phone"}))
    hass.services = types.SimpleNamespace(has_service=lambda domain, name: name in up, async_call=async_call)
    hass.async_create_task = run
    _asks(monkeypatch, hass)
    monkeypatch.setattr(engine.people, "gps_sources", lambda layout, person: ["device_tracker.phone", "device_tracker.gps", "device_tracker.gone"])
    assert [ssid for ssid, _at in engine._phone_ssids(hass, {}, "person.a")] == ["home-net"]
    assert engine._ask_phones_for_location(hass, {}, "person.a") is True
    assert sent == [("notify", "mobile_app_my_phone", "request_location_update")]
    up.clear()
    assert engine._ask_phones_for_location(hass, {}, "person.a") is False


def _two_phones(monkeypatch, asked):
    """Two companion phones; the registry fails on the second."""
    phones = {e: _entry(e, device_id=e, config_entry_id=e) for e in ("device_tracker.one", "device_tracker.two")}
    _registries(monkeypatch, {**phones, "sensor.one_ssid": _entry("sensor.one_ssid", device_id="device_tracker.one")})
    whole = engine.er.async_get(None).async_get

    def get(eid):
        asked.append(eid)
        if eid == "device_tracker.two":
            raise RuntimeError("registry trouble")
        return whole(eid)
    monkeypatch.setattr(engine.er, "async_get", lambda h: asked.append("registry") or types.SimpleNamespace(async_get=get))
    monkeypatch.setattr(engine, "slugify", lambda text: text)
    monkeypatch.setattr(engine.people, "gps_sources", lambda layout, person: list(phones))
    hass = _hass(_state("sensor.one_ssid", "home-net"))
    hass.config_entries = types.SimpleNamespace(async_get_entry=lambda i: types.SimpleNamespace(data={"device_name": "one"}))
    hass.services = types.SimpleNamespace(has_service=lambda *a: True, async_call=lambda *a, **k: asked.append("push"))
    hass.async_create_task = lambda sent: None
    _asks(monkeypatch, hass)
    return hass


@pytest.mark.parametrize("recording", [False, True])
def test_a_phone_is_asked_before_the_next_is_looked_up(monkeypatch, recording):
    asked = []
    hass = _two_phones(monkeypatch, asked)
    if recording:
        world.record(Sink())
    assert engine._ask_phones_for_location(hass, {}, "person.a") is True
    assert asked == ["registry", "device_tracker.one", "push", "device_tracker.two"]
    assert not recording or world.mode == "record"

    def no_registry(_hass):
        raise RuntimeError("not up")
    monkeypatch.setattr(engine.er, "async_get", no_registry)
    with pytest.raises(RuntimeError, match="not up"):   # no phone's own trouble: the caller's
        engine._ask_phones_for_location(hass, {}, "person.a")
    assert engine._phone_ssids(hass, {}, "person.a") == []


@pytest.mark.parametrize("recording", [False, True])
def test_the_networks_read_before_an_error_count(monkeypatch, recording):
    asked = []
    hass = _two_phones(monkeypatch, asked)
    if recording:
        world.record(Sink())
    assert [ssid for ssid, _at in engine._phone_ssids(hass, {}, "person.a")] == ["home-net"]
    assert asked == ["registry", "device_tracker.one", "device_tracker.two"]


def test_the_recorder_is_looked_for_only_after_a_failed_history_read(monkeypatch):
    looked = []

    class Components(set):
        def __contains__(self, name):
            looked.append(name)
            return False

    async def executor(f):
        return f()
    recorder = types.SimpleNamespace(
        get_instance=lambda h: types.SimpleNamespace(async_add_executor_job=executor),
        history=types.SimpleNamespace(state_changes_during_period=lambda *a, **k: {}))
    monkeypatch.setitem(sys.modules, "homeassistant.components.recorder", recorder)
    monkeypatch.setattr(pitterpatter.persons_mod, "last_charge_began", lambda states: 50.0)
    monkeypatch.setattr(pitterpatter, "_charging_asked", set())
    monkeypatch.setattr(pitterpatter, "_last_charging", {})
    monkeypatch.setattr(pitterpatter, "get_layout", lambda h: {"thing_charging_entity": {"watch": "sensor.w"}})
    hass = types.SimpleNamespace(config=types.SimpleNamespace(components=Components()), async_create_task=run)
    pitterpatter._ask_last_charge(hass, "watch", "sensor.w", 1e9)
    assert pitterpatter._last_charging == {"watch": 50.0} and looked == []
    recorder.get_instance = lambda h: 1 / 0
    pitterpatter._charging_asked.clear()
    pitterpatter._ask_last_charge(hass, "watch", "sensor.w", 1e9)
    assert looked == ["recorder"] and pitterpatter._charging_asked == {("watch", "sensor.w")}   # no recorder: not asked again


def test_only_an_outside_door_s_own_change_is_a_push(monkeypatch):
    monkeypatch.setattr(pitterpatter, "_exit_doors", frozenset({"binary_sensor.front"}))
    monkeypatch.setattr(pitterpatter, "_exit_door_opened", {})
    sink = Sink()
    world.record(sink)
    pitterpatter.note_exit_door("sensor.temperature", _state("sensor.temperature", "21"))
    assert sink.calls == []
    pitterpatter.note_exit_door("binary_sensor.front", _state("binary_sensor.front", "on"))
    [push] = sink.calls
    assert push[0] == "push" and push[2:4] == ("exit_door", ("binary_sensor.front", "on"))
    assert "binary_sensor.front" in pitterpatter._exit_door_opened


# With the recorder off, an error reaches the handler it always reached.

def test_no_entity_registry_still_raises_out_of_the_location_request(monkeypatch):
    def gone(_hass):
        raise KeyError("entity_registry")
    monkeypatch.setattr(engine.er, "async_get", gone)
    monkeypatch.setattr(engine.people, "gps_sources", lambda layout, person: ["device_tracker.phone"])
    _asks(monkeypatch, _no_hass())
    with pytest.raises(KeyError, match="entity_registry"):
        engine._ask_phones_for_location(_no_hass(), {}, "person.a")


def test_a_layout_error_after_the_charge_history_is_still_a_history_failure(monkeypatch, caplog):
    async def executor(f):
        return f()
    recorder = types.SimpleNamespace(
        get_instance=lambda h: types.SimpleNamespace(async_add_executor_job=executor),
        history=types.SimpleNamespace(state_changes_during_period=lambda *a, **k: {}))
    monkeypatch.setitem(sys.modules, "homeassistant.components.recorder", recorder)
    monkeypatch.setattr(pitterpatter.persons_mod, "last_charge_began", lambda states: 50.0)
    monkeypatch.setattr(pitterpatter, "_charging_asked", set())
    monkeypatch.setattr(pitterpatter, "_last_charging", {})

    def broken(_hass):
        raise RuntimeError("no layout")
    monkeypatch.setattr(pitterpatter, "get_layout", broken)
    hass = types.SimpleNamespace(config=types.SimpleNamespace(components={"recorder"}), async_create_task=run)
    with caplog.at_level("DEBUG"):
        pitterpatter._ask_last_charge(hass, "watch", "sensor.w", 1e9)
    assert "Charge history for sensor.w not read: no layout" in caplog.text
    assert pitterpatter._charging_asked == set() and pitterpatter._last_charging == {}


def test_a_bermuda_update_is_a_push_and_no_tick(monkeypatch):
    monkeypatch.setattr(sensor.bermuda_source, "async_get_tracked_device_prefixes", lambda hass: {"phone"})
    sink = Sink()
    world.record(sink)
    sensor._bermuda_updated(types.SimpleNamespace(data={"pitterpatter_sensors": {}, "pitterpatter_known_things": {"phone"}}))
    assert [(c[0], c[2]) for c in sink.calls] == [("push", "bermuda_updated")]


def test_the_name_a_person_gave_a_device_is_read_through_the_door(monkeypatch):
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_devices", lambda hass: {
        slug: {"slug": slug, "name": f"Old {slug}"} for slug in ("fry", "meg", "socks", "late")})
    _registries(monkeypatch, {
        "sensor.fry_pitterpatter_room": _entry("sensor.fry_pitterpatter_room", "pitterpatter", None),
        "sensor.fry_area": _entry("sensor.fry_area", "bermuda", "d1"),
        "device_tracker.meg": _entry("device_tracker.meg", "bermuda", "d2"),
        "sensor.socks_area": _entry("sensor.socks_area", "bermuda", "gone"),
    }, {"d1": types.SimpleNamespace(id="d1", name_by_user="Private BLE Device Fry"), "d2": types.SimpleNamespace(id="d2", name_by_user=None)})
    things = ["fry", "meg", "socks"]
    names = {"fry": "Fry", "meg": "Old meg", "socks": "Old socks", "late": "Old late"}
    assert ws._thing_names(None, things) == names
    sink = Sink()
    world.record(sink)
    assert ws._thing_names(None, things) == names
    assert [call[2:] for call in sink.calls] == [("registry.device_name", ("fry",), "Private BLE Device Fry"),
                                                 ("registry.device_name", ("meg",), None), ("registry.device_name", ("socks",), None)]
    world.replay(Source({"registry.device_name": "Private BLE Roe"}))
    assert ws._thing_names(_no_hass(), ["fry"])["fry"] == "Roe"
    world.replay(Source({}))
    assert ws._thing_names(_no_hass(), things) == {**names, "fry": "Old fry"}


@pytest.mark.parametrize("recording", [False, True])
def test_the_names_read_before_the_registry_fails_count_and_no_later_ones(monkeypatch, recording):
    monkeypatch.setattr(ws.bermuda_source, "async_get_tracked_devices", lambda hass: {})
    entities = {f"sensor.{slug}_area": _entry(f"sensor.{slug}_area", device_id=slug) for slug in ("a", "c")}

    def get(entity_id):
        if entity_id == "sensor.b_area":
            raise RuntimeError("registry trouble")
        return entities.get(entity_id)
    monkeypatch.setattr(pitterpatter.er, "async_get", lambda h: types.SimpleNamespace(async_get=get))
    monkeypatch.setattr(pitterpatter.dr, "async_get", lambda h: types.SimpleNamespace(async_get=lambda d: types.SimpleNamespace(name_by_user=d.upper())))
    if recording:
        world.record(Sink())
    assert ws._thing_names(None, ["a", "b", "c"]) == {"a": "A"}


def test_whether_an_id_is_taken_is_read_through_the_door(monkeypatch):
    def follows(entities):
        room = types.SimpleNamespace(entity_id="binary_sensor.hall", wanted_id="binary_sensor.hall", _attr_unique_id="u_hall", _attr_name="Hall")
        _registries(monkeypatch, {e: _entry(e, "pitterpatter") for e in entities})
        registry = pitterpatter.er.async_get(None)
        registry.async_get_entity_id = lambda domain, platform, unique_id: {"u_hall": "binary_sensor.hall"}.get(unique_id)
        registry.async_update_entity = lambda entity_id, **changes: None
        binary_sensor._follow_ids(registry, room, {"entity_id": "binary_sensor.hall_ground", "unique_id": "u_hall", "name": "Hall (Ground)"})
        return room.entity_id
    taken, free = ["binary_sensor.hall_ground"], []
    assert (follows(taken), follows(free)) == ("binary_sensor.hall", "binary_sensor.hall_ground")
    sink = Sink()
    world.record(sink)
    assert (follows(taken), follows(free)) == ("binary_sensor.hall", "binary_sensor.hall_ground")
    mine = ("registry.entity_id", ("binary_sensor", "u_hall"), "binary_sensor.hall")
    asked = ("registry.has", ("binary_sensor.hall_ground",))
    assert [call[2:] for call in sink.calls] == [mine, (*asked, True), mine, (*asked, False)]
    world.replay(Source({"registry.has": True, "registry.entity_id": "binary_sensor.hall"}))
    assert follows(free) == "binary_sensor.hall"
    world.replay(Source({"registry.entity_id": "binary_sensor.hall"}))
    assert follows(taken) == "binary_sensor.hall_ground"

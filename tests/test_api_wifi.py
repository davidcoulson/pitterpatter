"""Handing Wi-Fi over: the presence source and its runtime section, to the add-on and back into keeping."""
import asyncio
import types

import pytest

import pitterpatter
from pitterpatter import api, hooks, world
from pitterpatter.const import ADDON_WIFI
from test_api_groups import LAYOUT, SECRET, _core_as_it_was, _own, hass  # noqa: F401 - the fixtures


class Source:
    """A Wi-Fi add-on's presence source that notes what it is asked and given."""

    def __init__(self):
        self.store, self.asked = {}, []

    def begin(self, hass, layout, by_person):
        self.asked.append(("begin", layout))
        return {"by_person": {}, "mine": True}

    def sample(self, hass, layout, *rest):
        self.asked.append(("sample", layout))

    def clients(self, hass):
        return {"m": {}}

    def word(self, person, view, skip=()):
        return "home"

    def learn(self, *args):
        self.asked.append(("learn", args))

    def state(self):
        return self.store

    def restore(self, saved):
        self.heat = saved.get("heat", getattr(self, "heat", None))
        self.store.update({k: v for k, v in saved.items() if k != "heat"})

    async def save(self, hass):
        self.asked.append(("save", None))


def test_nobody_serves_until_the_add_on_s_source_is_there_and_after_it_went(hass):
    mine = Source()

    def nobody():
        source = pitterpatter._presence(pitterpatter._engine)
        asyncio.run(source.save(hass))
        return source.begin(hass, LAYOUT, {}) == {"by_person": {}} and source.word("person.a", {"by_person": {}}) is None

    pitterpatter._sync_addons(hass)
    assert nobody()
    _own(hass, ADDON_WIFI)   # installed, not yet running
    assert nobody() and mine.asked == []
    remove = api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    asyncio.run(pitterpatter._presence(pitterpatter._engine).save(hass))
    assert [a for a, _ in mine.asked] == ["save"]
    remove()   # unloaded, or a setup that failed and took back what it registered
    assert nobody()
    hass.config_entries.by_domain.clear()   # removed
    pitterpatter._sync_addons(hass)
    assert nobody() and [a for a, _ in mine.asked] == ["save"]


def test_a_source_registered_before_the_core_has_looked_is_the_only_one(hass):
    hass.config_entries.by_domain[ADDON_WIFI] = [types.SimpleNamespace(entry_id="w")]
    api.get(hass).register_hook(ADDON_WIFI, "presence", Source())
    assert list(pitterpatter._engine.hooks["presence"]) == [ADDON_WIFI]


def test_what_wi_fi_has_learned_goes_over_and_is_kept(hass):
    hass.data[pitterpatter._WIFI_SECTION] = {"aps": {"m": {}}, "matches": {}}   # as read back from disk
    pitterpatter._sync_addons(hass)
    mine = Source()
    _own(hass, ADDON_WIFI)
    assert pitterpatter._wifi_state(hass, pitterpatter._engine) == {"aps": {"m": {}}, "matches": {}}, "kept while nobody serves it"
    remove = api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert mine.store == {"aps": {"m": {}}, "matches": {}}
    mine.store["aps"] = {"n": {}}
    remove()
    assert pitterpatter._wifi_state(hass, pitterpatter._engine)["aps"] == {"n": {}}
    hass.config_entries.by_domain.clear()
    pitterpatter._sync_addons(hass)
    assert pitterpatter._wifi_state(hass, pitterpatter._engine)["aps"] == {"n": {}}


def test_a_source_sees_no_id_and_one_that_fails_stops_nothing(hass):
    _own(hass, ADDON_WIFI)
    mine = Source()
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    source = pitterpatter._presence(pitterpatter._engine)
    source.begin(hass, LAYOUT, {})
    source.sample(hass, LAYOUT, {}, {}, [], {}, 0.0)
    assert [a for a, _ in mine.asked] == ["begin", "sample"]
    assert all(SECRET not in str(seen) and "thing_ids" not in seen for _, seen in mine.asked)

    def broken(*args, **kwargs):
        raise RuntimeError("broken")

    for name in ("begin", "clients", "word", "learn", "sample", "state", "restore", "save"):
        setattr(mine, name, broken)
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    source = pitterpatter._presence(pitterpatter._engine)
    assert source.begin(hass, LAYOUT, {}) == {"by_person": {}}
    assert source.clients(hass) == {} and source.word("person.a", {}) == api.UNREAD and source.state() is None
    source.learn("person.a", {}, "here", None, 0.0)
    source.sample(hass, LAYOUT, {}, {}, [], {}, 0.0)
    source.restore({})
    asyncio.run(source.save(hass))


def test_a_source_that_lacks_a_call_is_refused(hass):
    with pytest.raises(ValueError, match="save"):
        api.get(hass).register_hook(ADDON_WIFI, "presence", types.SimpleNamespace(**{n: print for n in
                                    ("begin", "clients", "word", "learn", "sample", "state", "restore")}))


def test_an_add_on_s_floor_factors_see_no_id_and_its_floor_cells_are_counted(hass):
    _own(hass, ADDON_WIFI)
    assert pitterpatter._engine.hooks["floor_cells"] == {} == pitterpatter._engine.hooks["floor_factors"]
    seen = []
    api.get(hass).register_hook(ADDON_WIFI, "floor_factors", lambda entity, layout, floors: seen.append(layout) or {})
    api.get(hass).register_hook(ADDON_WIFI, "floor_cells", lambda floor: 7)
    hooks.floor_factors(pitterpatter._engine.hooks, "socks", LAYOUT, ["F"])
    assert seen and SECRET not in str(seen) and "thing_ids" not in seen[0]
    assert pitterpatter._engine.hooks["floor_cells"][ADDON_WIFI]("F") == 7


def test_an_add_on_reads_the_device_trackers_through_the_recorder(hass, monkeypatch):
    monkeypatch.setattr(world, "device_trackers", lambda h: [("device_tracker.a", "home", {})])
    assert api.get(hass).device_trackers() == [("device_tracker.a", "home", {})]


def test_an_empty_store_takes_nothing_from_an_add_on(hass):
    """A core after reload_code has nothing in its keeping yet, and the add-on still has all it had."""
    mine = Source()
    mine.store = {"aps": {"n": {}}, "matches": {}}
    pitterpatter._sync_addons(hass)
    hass.config_entries.by_domain[ADDON_WIFI] = [types.SimpleNamespace(entry_id="w")]
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert mine.store == {"aps": {"n": {}}, "matches": {}}


def test_a_floor_moved_with_nobody_there_is_kept(hass):
    pitterpatter._sync_addons(hass)
    _own(hass, ADDON_WIFI)
    pitterpatter._frame_moved(hass, pitterpatter._engine, "F")
    hass.config_entries.by_domain.clear()
    pitterpatter._sync_addons(hass)
    assert pitterpatter._wifi_state(hass, pitterpatter._engine)["moved"] == ["F"]


def test_a_source_that_is_cancelled_stops_nothing(hass):
    _own(hass, ADDON_WIFI)
    mine = Source()

    def cancelled(*args):
        raise asyncio.CancelledError

    mine.word = cancelled
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert pitterpatter._presence(pitterpatter._engine).word("person.a", {}) == api.UNREAD


@pytest.mark.parametrize("answer", [RuntimeError("broken"), "7", -3, True, None, 2.5])
def test_an_add_on_s_floor_cells_that_fail_count_nothing(hass, answer):
    def cells(floor):
        if isinstance(answer, Exception):
            raise answer
        return answer

    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "floor_cells", cells)
    assert pitterpatter._engine.hooks["floor_cells"][ADDON_WIFI]("F") == 0


def test_a_sync_that_keeps_the_source_hands_it_nothing_again(hass):
    """Restoring clears how long a tracker has been unavailable."""
    mine, restored = Source(), []
    mine.restore = restored.append
    hass.data[pitterpatter._WIFI_SECTION] = {"aps": {"m": {}}, "matches": {}}
    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    pitterpatter._sync_addons(hass)
    assert restored == [{"aps": {"m": {}}, "matches": {}}]


def test_the_carried_state_is_there_after_a_code_reload(hass):
    """The reload drops hass.data and the modules: what is restored comes from the runtime file, to the source there already is."""
    learned = {"m": {"floors": {"F": 1.0}, "rooms": {}}}   # an empty footprint is dropped at the restore
    mine = Source()
    mine.store = {"aps": learned, "matches": {}}
    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    asyncio.run(pitterpatter._save_runtime(hass))
    asyncio.run(pitterpatter._reset_runtime_state(hass))
    assert pitterpatter._WIFI_SECTION not in hass.data
    mine.store = {}   # as a new module has it
    hass.data["pitterpatter"] = {"layout": LAYOUT, "api": api.PitterPatterApi(hass)}
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    asyncio.run(pitterpatter._restore_runtime(hass))
    assert mine.store["aps"] == learned


def test_a_registration_the_core_cannot_take_up_leaves_nothing(hass, monkeypatch):
    _own(hass, ADDON_WIFI)
    real = pitterpatter._sync_addons

    def once(h):
        monkeypatch.setattr(pitterpatter, "_sync_addons", real)
        raise RuntimeError("no")

    monkeypatch.setattr(pitterpatter, "_sync_addons", once)
    with pytest.raises(RuntimeError):
        api.get(hass).register_hook(ADDON_WIFI, "presence", Source())
    assert not api._registered(hass, "hooks") and pitterpatter._engine.hooks["presence"] == {}

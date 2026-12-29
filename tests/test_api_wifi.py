"""Handing Wi-Fi over: the presence source, its signal map and its runtime section, to the add-on and back."""
import asyncio
import types

import pytest

import sextant
from sextant import api, group_wifi, hooks, world
from sextant.const import ADDON_WIFI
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


@pytest.fixture(autouse=True)
def _map_as_it_was(monkeypatch):
    monkeypatch.setattr(group_wifi, "_map_is_current", True)
    monkeypatch.setattr(group_wifi, "_wifi_store", {"aps": {"m": {}}, "matches": {}})
    monkeypatch.setattr(group_wifi, "_wifi_heat", {"cells": {"F|0|0": {}, "F|0|1": {}, "G|0|0": {}}})


def _core_touches(monkeypatch):
    """What the core does with the stored signal map, as it would do it."""
    done = []

    async def load(hass):
        done.append("load")

    async def save(hass, data):
        done.append("save")

    monkeypatch.setattr(group_wifi, "load_wifi_heat", load)
    monkeypatch.setattr(group_wifi, "save_wifi_heat", save)
    return done


def _round(hass):
    source = sextant._presence(sextant._engine)
    asyncio.run(source.load(hass))
    asyncio.run(source.save(hass))


def test_the_signal_map_is_the_core_s_or_the_add_on_s_and_never_both(hass, monkeypatch):
    done, mine = _core_touches(monkeypatch), Source()
    sextant._sync_addons(hass)
    _round(hass)
    assert done == ["load", "save"] and mine.asked == []

    done.clear()
    _own(hass, ADDON_WIFI)   # installed, not yet running: nobody
    _round(hass)
    assert done == [] and sextant._presence(sextant._engine).begin(hass, LAYOUT, {}) == {"by_person": {}}
    assert sextant._presence(sextant._engine).word("person.a", {"by_person": {}}) is None

    remove = api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    _round(hass)
    assert done == [] and [a for a, _ in mine.asked] == ["save"]

    remove()   # unloaded, or a setup that failed and took back what it registered
    _round(hass)
    assert done == [] and [a for a, _ in mine.asked] == ["save"]

    hass.config_entries.by_domain.clear()   # removed
    sextant._sync_addons(hass)
    _round(hass)
    assert done == ["load", "save"] and sextant._presence(sextant._engine) is group_wifi.SOURCE


def test_a_source_registered_before_the_core_has_looked_is_the_only_one(hass):
    hass.config_entries.by_domain[ADDON_WIFI] = [types.SimpleNamespace(entry_id="w")]
    api.get(hass).register_hook(ADDON_WIFI, "presence", Source())
    assert list(sextant._engine.hooks["presence"]) == [ADDON_WIFI]


def test_what_wi_fi_has_learned_goes_over_and_comes_back(hass):
    sextant._sync_addons(hass)
    mine = Source()
    _own(hass, ADDON_WIFI)
    assert sextant._wifi_state(hass, sextant._engine) == {"aps": {"m": {}}, "matches": {}}, "kept while nobody serves it"
    remove = api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert mine.store == {"aps": {"m": {}}, "matches": {}}
    mine.store["aps"] = {"n": {}}
    remove()
    assert sextant._wifi_state(hass, sextant._engine)["aps"] == {"n": {}}
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert group_wifi._wifi_store["aps"] == {"n": {}}


def test_a_source_sees_no_id_and_one_that_fails_stops_nothing(hass):
    _own(hass, ADDON_WIFI)
    mine = Source()
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    source = sextant._presence(sextant._engine)
    source.begin(hass, LAYOUT, {})
    source.sample(hass, LAYOUT, {}, {}, [], {}, 0.0)
    assert [a for a, _ in mine.asked] == ["begin", "sample"]
    assert all(SECRET not in str(seen) and "thing_ids" not in seen for _, seen in mine.asked)

    def broken(*args, **kwargs):
        raise RuntimeError("broken")

    for name in ("begin", "clients", "word", "learn", "sample", "state", "restore", "save"):
        setattr(mine, name, broken)
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    source = sextant._presence(sextant._engine)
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
    sextant._sync_addons(hass)
    assert sum(cells("F") for cells in sextant._engine.hooks["floor_cells"].values()) == 2
    _own(hass, ADDON_WIFI)
    assert sextant._engine.hooks["floor_cells"] == {} == sextant._engine.hooks["floor_factors"]
    seen = []
    api.get(hass).register_hook(ADDON_WIFI, "floor_factors", lambda entity, layout, floors: seen.append(layout) or {})
    api.get(hass).register_hook(ADDON_WIFI, "floor_cells", lambda floor: 7)
    hooks.floor_factors(sextant._engine.hooks, "socks", LAYOUT, ["F"])
    assert seen and SECRET not in str(seen) and "thing_ids" not in seen[0]
    assert sextant._engine.hooks["floor_cells"][ADDON_WIFI]("F") == 7


def test_an_add_on_reads_the_device_trackers_through_the_recorder(hass, monkeypatch):
    monkeypatch.setattr(world, "device_trackers", lambda h: [("device_tracker.a", "home", {})])
    assert api.get(hass).device_trackers() == [("device_tracker.a", "home", {})]


def test_a_map_the_core_has_not_read_since_the_add_on_had_it_is_not_saved(hass, monkeypatch):
    done = _core_touches(monkeypatch)
    _own(hass, ADDON_WIFI)
    hass.config_entries.by_domain.clear()   # removed: the core has its source again, and reloads next
    sextant._sync_addons(hass)
    source = sextant._presence(sextant._engine)
    asyncio.run(source.save(hass))   # the unload of that reload
    assert done == [], "the core's copy is from before the add-on's"
    asyncio.run(source.load(hass))
    asyncio.run(source.save(hass))
    assert done == ["load", "save"]


def test_an_empty_store_takes_nothing_from_an_add_on(hass, monkeypatch):
    """A core after reload_code has learned nothing yet, and the add-on still has all it had."""
    monkeypatch.setattr(group_wifi, "_wifi_store", {"aps": {}, "matches": {}})
    mine = Source()
    mine.store = {"aps": {"n": {}}, "matches": {}}
    sextant._sync_addons(hass)
    hass.config_entries.by_domain[ADDON_WIFI] = [types.SimpleNamespace(entry_id="w")]
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert mine.store == {"aps": {"n": {}}, "matches": {}}


def test_a_floor_moved_is_kept_until_the_core_has_read_its_map(hass):
    """A snapshot between the hand-back and the read must not lose it."""
    sextant._sync_addons(hass)
    _own(hass, ADDON_WIFI)
    sextant._frame_moved(hass, sextant._engine, "F")
    hass.config_entries.by_domain.clear()
    sextant._sync_addons(hass)
    assert sextant._wifi_state(hass, sextant._engine)["moved"] == ["F"]


def test_a_source_that_is_cancelled_stops_nothing(hass):
    _own(hass, ADDON_WIFI)
    mine = Source()

    def cancelled(*args):
        raise asyncio.CancelledError

    mine.word = cancelled
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    assert sextant._presence(sextant._engine).word("person.a", {}) == api.UNREAD


@pytest.mark.parametrize("answer", [RuntimeError("broken"), "7", -3, True, None, 2.5])
def test_an_add_on_s_floor_cells_that_fail_count_nothing(hass, answer):
    def cells(floor):
        if isinstance(answer, Exception):
            raise answer
        return answer

    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "floor_cells", cells)
    assert sextant._engine.hooks["floor_cells"][ADDON_WIFI]("F") == 0


def test_a_sync_that_keeps_the_source_hands_it_nothing_again(hass, monkeypatch):
    """Restoring clears how long a tracker has been unavailable."""
    monkeypatch.setattr(group_wifi, "_unavailable_since", {})
    mine, restored = Source(), []
    mine.restore = restored.append
    hass.data[sextant._WIFI_SECTION] = {"aps": {"m": {}}, "matches": {}}
    _own(hass, ADDON_WIFI)
    api.get(hass).register_hook(ADDON_WIFI, "presence", mine)
    sextant._sync_addons(hass)
    assert [given for given in restored if "heat" not in given] == [{"aps": {"m": {}}, "matches": {}}]   # it came: given once
    mine.store = {"aps": {"new": {}}, "matches": {}}
    hass.config_entries.by_domain.clear()
    group_wifi._unavailable_since["t"] = 1.0
    sextant._sync_addons(hass)   # it went: the core's source takes what it had
    assert group_wifi._unavailable_since == {} and "new" in group_wifi._wifi_store["aps"]
    group_wifi._unavailable_since["t"] = 1.0
    sextant._sync_addons(hass)
    assert group_wifi._unavailable_since == {"t": 1.0}


def test_the_carried_state_is_there_after_a_code_reload(hass):
    """The reload drops hass.data and the modules: what is restored comes from the runtime file, to the source there already is."""
    sextant._sync_addons(hass)
    learned = {"m": {"floors": {"F": 1.0}, "rooms": {}}}   # an empty footprint is dropped at the restore
    group_wifi._wifi_store.update(aps=dict(learned))
    asyncio.run(sextant._save_runtime(hass))
    asyncio.run(sextant._reset_runtime_state(hass))
    assert sextant._WIFI_SECTION not in hass.data
    group_wifi._wifi_store.update(aps={}, matches={})   # as a new module has it
    hass.data["sextant"] = {"layout": LAYOUT}
    sextant._sync_addons(hass)
    asyncio.run(sextant._restore_runtime(hass))
    assert group_wifi._wifi_store["aps"] == learned


def test_a_registration_the_core_cannot_take_up_leaves_nothing(hass, monkeypatch):
    _own(hass, ADDON_WIFI)
    real = sextant._sync_addons

    def once(h):
        monkeypatch.setattr(sextant, "_sync_addons", real)
        raise RuntimeError("no")

    monkeypatch.setattr(sextant, "_sync_addons", once)
    with pytest.raises(RuntimeError):
        api.get(hass).register_hook(ADDON_WIFI, "presence", Source())
    assert not api._registered(hass, "hooks") and sextant._engine.hooks["presence"] == {}

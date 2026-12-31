"""The real add-on on the real core, which does none of it itself: added, away for a while, and removed."""
import asyncio
import json
import time
import types

import pytest

import pitterpatter
import pitterpatter_people_apple
from house import IN_USE, IPAD, IPAD_AT, LOCKED, WATCH, WATCH_AT, WORN, Entry, House
from homeassistant.helpers import entity_registry as er
from pitterpatter import api, world
from pitterpatter_people_apple import engine, watch_adverts
from pitterpatter_people_apple.const import DOMAIN, PARENT

SECRET = "0123456789abcdef-made-up-irk"

class Both(House):
    def install(self):
        self.entries[DOMAIN] = [Entry(DOMAIN)]
        pitterpatter._sync_addons(self.hass)

    def remove(self):
        self.down()
        self.entries[DOMAIN] = []
        asyncio.run(pitterpatter_people_apple.async_remove_entry(self.hass, self.entry))
        pitterpatter._sync_addons(self.hass)

    def adverts(self):
        return pitterpatter._adverts(pitterpatter._engine)


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = pitterpatter._engine.hooks
    monkeypatch.setattr(pitterpatter_people_apple, "MIN_PITTERPATTER", "2000.1.1")
    monkeypatch.setattr(api, "_failing", set())
    house = Both(tmp_path, monkeypatch, pitterpatter_people_apple)
    house.hass.data["pitterpatter"] = {"layout": {"floor": [], "thing_ids": {"robins_ipad": SECRET}, "tuning": {}}}
    house.hass.data["pitterpatter"]["api"] = api.PitterPatterApi(house.hass)
    pitterpatter._sync_addons(house.hass)
    yield house
    pitterpatter._engine.hooks = was
    watch_adverts._heard.clear()
    engine.reset()


def test_the_bits_are_the_add_on_s_and_nobody_s_without_it(house):
    house.bluetooth.hear(WATCH_AT, WORN)
    assert house.adverts() is pitterpatter._NO_ADVERTS and house.adverts().worn(house.hass, WATCH, 60) == api.UNREAD
    house.install()
    assert house.adverts().worn(house.hass, WATCH, 60) == api.UNREAD, "nobody serves yet"
    house.up()
    house.bluetooth.hear(WATCH_AT, LOCKED)
    house.bluetooth.hear(IPAD_AT, IN_USE)
    assert house.adverts().worn(house.hass, WATCH, 60) is False and house.adverts().in_use(house.hass, IPAD, 60) is True
    assert house.adverts().worn(house.hass, "watch_unheard", 60) is None
    house.remove()
    assert house.adverts() is pitterpatter._NO_ADVERTS and house.adverts().worn(house.hass, WATCH, 60) == api.UNREAD
    assert api._failing == set()


def test_every_advert_is_logged_once_while_it_runs(house):
    said = [WORN[:-1] + bytes([n]) for n in range(5)]
    house.bluetooth.hear(WATCH_AT, said[0])
    house.install()
    house.bluetooth.hear(WATCH_AT, said[1])   # nobody has it yet
    assert house.logged() == []
    house.up()
    house.bluetooth.hear(WATCH_AT, said[2])
    house.down()   # a reload
    house.up()
    house.bluetooth.hear(WATCH_AT, said[3])
    house.remove()
    house.bluetooth.hear(WATCH_AT, said[4])
    rows = [json.loads(line) for line in house.logged()]
    assert [row["apple"] for row in rows] == [said[n].hex() for n in (2, 3)]
    assert {tuple(row) for row in rows} == {("t", "e", "addr", "src", "rssi", "apple", "types", "ni", "chg")}
    assert house.bluetooth.listeners == house.bluetooth.followers == house.timers == []


def test_since_when_goes_on_from_what_the_sensor_says(house):
    now, worn = time.time(), {WATCH: True}
    shown = {"watches": worn, "watches_since": {WATCH: [now - 900, False]}}
    house.install()
    house.up()
    shown = house.adverts().attributes(worn, {IPAD: True}, {IPAD: True}, now - 400, shown)
    assert shown["watches_since"] == {WATCH: [now - 900, False]} and shown["phones_since"] == {IPAD: [now - 400, True]}
    assert shown["watches"] == worn and shown["screens"] == {IPAD: True}
    shown = house.adverts().attributes({WATCH: False}, {IPAD: True}, {}, now - 300, shown)
    assert shown["watches_since"] == {WATCH: [now - 300, False]}
    house.remove()
    assert house.adverts().attributes({WATCH: False}, {}, {}, now, shown) == {}


def test_after_a_time_without_it_the_add_on_does_not_say_an_old_since(house):
    house.install()
    house.up()
    house.adverts().attributes({WATCH: True}, {}, {}, 100.0, None)
    house.down()
    house.up()
    assert house.adverts().attributes({WATCH: True}, {}, {}, 900.0, {})["watches_since"] == {WATCH: [900.0, True]}


def test_the_recorder_knows_its_reads_by_the_group_s_names(house, monkeypatch):
    asked = []
    house.install()
    house.up()
    monkeypatch.setattr(world, "reads", lambda name, **how: lambda fn: lambda *args: asked.append((name, args[1:])) or fn(*args))
    house.adverts().worn(house.hass, WATCH, 60)
    house.adverts().in_use(house.hass, IPAD, 60)
    assert asked == [("adverts.worn_now", (WATCH, 60)), ("adverts.in_use_now", (IPAD, 60))]


def test_no_id_of_a_thing_reaches_the_add_on_or_what_it_writes(house, monkeypatch, caplog):
    """robins_ipad is known by its Bermuda name: only its id leads to its tracker, and the core looks that up."""
    caplog.set_level("DEBUG")
    seen = []
    tracker = f"device_tracker.{IPAD}"
    before = house.hass.config_entries.async_entries
    private = types.SimpleNamespace(entry_id="ipad", data={"irk": SECRET})
    house.hass.config_entries.async_entries = lambda domain, **how: [private] if domain == "private_ble_device" else before(domain, **how)
    monkeypatch.setattr(er, "async_get", lambda hass: types.SimpleNamespace(async_get=lambda entity: None))
    monkeypatch.setattr(er, "async_entries_for_config_entry", lambda registry, entry: [types.SimpleNamespace(entity_id=tracker, unique_id="ipad")], raising=False)
    for name, call in list(vars(pitterpatter_people_apple.SOURCE).items()):
        monkeypatch.setattr(pitterpatter_people_apple.SOURCE, name, lambda *args, call=call: seen.append(args) or call(*args))
    house.install()
    house.up()
    house.bluetooth.hear(IPAD_AT, IN_USE)
    asked = house.adverts()
    assert asked.in_use(house.hass, "robins_ipad", 60, SECRET) is True
    asked.worn(house.hass, WATCH, 60)
    asked.attributes({}, {}, {"robins_ipad": True}, 5.0, None)
    assert seen == [(house.hass, "robins_ipad", 60, tracker), (house.hass, WATCH, 60), ({}, {}, {"robins_ipad": True}, 5.0, None)]
    house.entries["pitterpatter_people"][0].disabled_by = "user"
    house.tell("pitterpatter_people", "NOT_LOADED")
    house.down()
    written = [*house.logged(), caplog.text, repr(house.hass.data["issues"]), repr(vars(engine)), repr(watch_adverts._heard)]
    assert house.logged() and house.issues() and not [text for text in written if SECRET in text]


def test_pitterpatter_s_own_reload_leaves_the_add_on_serving(house):
    house.install()
    house.up()
    house.bluetooth.hear(WATCH_AT, WORN)
    house.hass.data["pitterpatter"]["api"] = api.PitterPatterApi(house.hass)   # a new one, and what was registered outlives it
    pitterpatter._sync_addons(house.hass)
    house.tell(PARENT, "LOADED")
    assert house.adverts().worn(house.hass, WATCH, 60) is True and len(house.bluetooth.listeners) == 1 and house.reloads == []


@pytest.mark.parametrize("removed", [True, False])
def test_a_pitterpatter_that_was_disabled_meanwhile_leaves_one_reader_and_one_log_or_none(house, removed):
    house.install()
    house.up()
    house.bluetooth.hear(WATCH_AT, WORN)
    pitterpatter._stop_serving(house.hass)   # its unload; the add-on's own reload is refused
    house.entries[PARENT][0].disabled_by = "user"
    house.tell(PARENT, "NOT_LOADED")
    assert house.reloads == [DOMAIN] and house.issues() == {"needs_pitterpatter": "needs_missing"}
    house.down()
    assert house.bluetooth.listeners == house.bluetooth.followers == [] and len(house.logged()) == 1
    if removed:
        house.entries[DOMAIN] = []
        asyncio.run(pitterpatter_people_apple.async_remove_entry(house.hass, house.entry))
    house.entries[PARENT][0].disabled_by = None
    house.entries[PARENT][0].state = type(house.entries[PARENT][0].state).LOADED
    pitterpatter._serve_addons(house.hass)
    assert house.bluetooth.listeners == []
    if removed:
        assert house.adverts() is pitterpatter._NO_ADVERTS
        return
    house.up()
    house.bluetooth.hear(WATCH_AT, LOCKED)
    assert house.adverts().worn(house.hass, WATCH, 60) is False
    assert len(house.bluetooth.listeners) == 1
    told = house.adverts().attributes({WATCH: False}, {}, {}, 900.0, None)
    assert told["watches_since"] == {WATCH: [900.0, True]}, "nothing from before"

"""The real add-on on the real core: the bits, the watch log and the attributes go over and come back."""
import asyncio
import json
import time
import types

import pytest

import sextant
import sextant_people_apple
from house import IN_USE, IPAD, IPAD_AT, LOCKED, WATCH, WATCH_AT, WORN, Entry, House
from homeassistant.helpers import entity_registry as er
from sextant import api, group_apple, watch_adverts as core_adverts, world
from sextant_people_apple import engine, watch_adverts
from sextant_people_apple.const import DOMAIN, PARENT

SECRET = "0123456789abcdef-made-up-irk"
LOG_KEY = "sextant_watch_log_stop"


class Both(House):
    """With the core's own part of the log, as its setup and its listener (test_api_people.py) run it."""

    def core_up(self):
        if not api.yields(self.hass, DOMAIN) and (stop := group_apple.setup(self.hass)):
            self.hass.data[LOG_KEY] = stop

    def install(self):
        self.entries[DOMAIN] = [Entry(DOMAIN)]
        sextant._sync_addons(self.hass)
        sextant._stop_yielded(self.hass)

    def remove(self):
        self.down()
        self.entries[DOMAIN] = []
        asyncio.run(sextant_people_apple.async_remove_entry(self.hass, self.entry))
        sextant._sync_addons(self.hass)
        self.core_up()   # the core reloads itself

    def adverts(self):
        return sextant._adverts(sextant._engine)


@pytest.fixture
def house(tmp_path, monkeypatch):
    was = sextant._engine.hooks
    monkeypatch.setattr(sextant_people_apple, "MIN_SEXTANT", "2000.1.1")
    monkeypatch.setattr(api, "_failing", set())
    house = Both(tmp_path, monkeypatch, sextant_people_apple)
    house.hass.data["sextant"] = {"layout": {"floor": [], "thing_ids": {"robins_ipad": SECRET}, "tuning": {}}}
    house.hass.data["sextant"]["api"] = api.SextantApi(house.hass)
    sextant._sync_addons(house.hass)
    house.core_up()
    yield house
    sextant._engine.hooks = was
    for table in (core_adverts._heard, watch_adverts._heard):
        table.clear()
    engine.reset()
    group_apple.disown()


def test_the_bits_are_the_add_on_s_and_then_the_core_s_again(house):
    house.bluetooth.hear(WATCH_AT, WORN)
    assert house.adverts() is group_apple.SOURCE and house.adverts().worn(house.hass, WATCH, 60) is True
    house.install()
    assert house.adverts().worn(house.hass, WATCH, 60) == api.UNREAD, "nobody serves yet"
    house.up()
    house.bluetooth.hear(WATCH_AT, LOCKED)
    house.bluetooth.hear(IPAD_AT, IN_USE)
    assert house.adverts().worn(house.hass, WATCH, 60) is False and house.adverts().in_use(house.hass, IPAD, 60) is True
    assert house.adverts().worn(house.hass, "watch_unheard", 60) is None
    house.remove()
    assert house.adverts() is group_apple.SOURCE and house.adverts().worn(house.hass, WATCH, 60) is False
    assert api._failing == set()


def test_every_advert_is_logged_once_whoever_has_the_log(house):
    said = [WORN[:-1] + bytes([n]) for n in range(6)]
    house.bluetooth.hear(WATCH_AT, said[0])
    house.install()
    assert len(house.logged()) == 1, "the core's part is written before the add-on starts"
    house.bluetooth.hear(WATCH_AT, said[1])   # nobody has it
    house.up()
    house.bluetooth.hear(WATCH_AT, said[2])
    house.down()   # a reload
    house.up()
    house.bluetooth.hear(WATCH_AT, said[3])
    house.remove()
    house.bluetooth.hear(WATCH_AT, said[4])
    house.hass.data.pop(LOG_KEY)()
    house.bluetooth.hear(WATCH_AT, said[5])
    rows = [json.loads(line) for line in house.logged()]
    assert [row["apple"] for row in rows] == [said[n].hex() for n in (0, 2, 3, 4)]
    assert {tuple(row) for row in rows} == {("t", "e", "addr", "src", "rssi", "apple", "types", "ni", "chg")}
    assert house.bluetooth.listeners == house.bluetooth.followers == house.timers == []


def test_since_when_goes_on_over_a_change_of_hands(house):
    now, worn = time.time(), {WATCH: True}
    shown = house.adverts().attributes(worn, {}, {}, now - 500, {"watches": worn, "watches_since": {WATCH: [now - 900, False]}})
    house.install()
    house.up()
    shown = house.adverts().attributes(worn, {IPAD: True}, {IPAD: True}, now - 400, shown)
    assert shown["watches_since"] == {WATCH: [now - 900, False]} and shown["phones_since"] == {IPAD: [now - 400, True]}
    assert shown["watches"] == worn and shown["screens"] == {IPAD: True}
    shown = house.adverts().attributes({WATCH: False}, {IPAD: True}, {}, now - 300, shown)
    assert shown["watches_since"] == {WATCH: [now - 300, False]}
    house.remove()
    assert house.adverts().attributes({WATCH: False}, {}, {}, now, shown)["watches_since"] == {WATCH: [now - 300, False]}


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
    monkeypatch.setattr(er, "async_entries_for_config_entry", lambda registry, entry: [types.SimpleNamespace(entity_id=tracker)], raising=False)
    for name, call in list(vars(sextant_people_apple.SOURCE).items()):
        monkeypatch.setattr(sextant_people_apple.SOURCE, name, lambda *args, call=call: seen.append(args) or call(*args))
    house.install()
    house.up()
    house.bluetooth.hear(IPAD_AT, IN_USE)
    asked = house.adverts()
    assert asked.in_use(house.hass, "robins_ipad", 60, SECRET) is True
    asked.worn(house.hass, WATCH, 60)
    asked.attributes({}, {}, {"robins_ipad": True}, 5.0, None)
    assert seen == [(house.hass, "robins_ipad", 60, tracker), (house.hass, WATCH, 60), ({}, {}, {"robins_ipad": True}, 5.0, None)]
    house.entries["sextant_people"][0].disabled_by = "user"
    house.tell("sextant_people", "NOT_LOADED")
    house.down()
    written = [*house.logged(), caplog.text, repr(house.hass.data["issues"]), repr(vars(engine)), repr(watch_adverts._heard)]
    assert house.logged() and house.issues() and not [text for text in written if SECRET in text]


def test_sextant_s_own_reload_leaves_the_add_on_serving(house):
    house.install()
    house.up()
    house.bluetooth.hear(WATCH_AT, WORN)
    house.hass.data["sextant"]["api"] = api.SextantApi(house.hass)   # a new one, and what was registered outlives it
    sextant._sync_addons(house.hass)
    house.core_up()
    house.tell(PARENT, "LOADED")
    assert house.adverts().worn(house.hass, WATCH, 60) is True and len(house.bluetooth.listeners) == 1 and house.reloads == []


@pytest.mark.parametrize("removed", [True, False])
def test_a_sextant_that_was_disabled_meanwhile_leaves_one_reader_and_one_log(house, removed):
    house.install()
    house.up()
    house.bluetooth.hear(WATCH_AT, WORN)
    sextant._stop_serving(house.hass)   # its unload; the add-on's own reload is refused
    house.entries[PARENT][0].disabled_by = "user"
    house.tell(PARENT, "NOT_LOADED")
    assert house.reloads == [DOMAIN] and house.issues() == {"needs_sextant": "needs_missing"}
    house.down()
    assert house.bluetooth.listeners == house.bluetooth.followers == [] and len(house.logged()) == 1
    if removed:
        house.entries[DOMAIN] = []
        asyncio.run(sextant_people_apple.async_remove_entry(house.hass, house.entry))
    house.entries[PARENT][0].disabled_by = None
    house.entries[PARENT][0].state = type(house.entries[PARENT][0].state).LOADED
    sextant._serve_addons(house.hass)
    house.core_up()
    if not removed:
        assert house.bluetooth.listeners == []
        house.up()
    house.bluetooth.hear(WATCH_AT, LOCKED)
    assert (house.adverts() is group_apple.SOURCE) == removed and house.adverts().worn(house.hass, WATCH, 60) is False
    assert len(house.bluetooth.listeners) == 1
    told = house.adverts().attributes({WATCH: False}, {}, {}, 900.0, None)
    assert told["watches_since"] == {WATCH: [900.0, True]}, "nothing from before"

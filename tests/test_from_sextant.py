"""An install made under the old name, Sextant, is taken over whole: files, devices, entities and the entry."""
import asyncio
import json
import stat
import types
from pathlib import Path

import pytest

from pitterpatter import from_sextant
from conftest import FakeDeviceRegistry, FakeEntityRegistry, make_hass

State = from_sextant.ConfigEntryState


def test_an_id_the_old_name_made_reads_the_new_name():
    assert from_sextant.renamed("sextant_people_home") == "pitterpatter_people_home"
    assert from_sextant.renamed("pepper_sextant_room") == "pepper_pitterpatter_room"
    assert from_sextant.renamed("sextant_room_occupancy_sextant_room") == "pitterpatter_room_occupancy_sextant_room"   # the tail is the user's
    assert from_sextant.renamed("kitchen_occupancy") == "kitchen_occupancy"
    assert from_sextant.new_entity_id("binary_sensor.kitchen_sextant_occupancy") == "binary_sensor.kitchen_pitterpatter_occupancy"
    assert from_sextant.new_entity_id("sensor.my_own_name") == "sensor.my_own_name"


def _store(folder, key, data):
    path = folder / key
    path.write_text(json.dumps({"version": 1, "minor_version": 1, "key": key, "data": data}), encoding="utf-8")
    path.chmod(0o600)
    return path


def _old_files(tmp_path):
    storage = tmp_path / ".storage"
    storage.mkdir()
    layout = {"floor": [{"name": "Ground"}], "thing_battery_entity": {"pepper": "sensor.pepper_sextant_battery"},
              "icons": {"pepper": "/local/sextant_icons/pepper.png"}, "by_entity": {"sensor.pepper_sextant_room": 1}, "note": "sextant"}
    _store(storage, "sextant", layout)
    _store(storage, "sextant_runtime", {"doors": {}})
    _store(storage, "sextant_wifi_heat", {"cells": [1]})
    (storage / "sextant.bak-20261230-before").write_text(json.dumps({"version": 1, "key": "sextant", "data": {}}))   # somebody's backup
    (storage / "sextant_history").mkdir()
    (storage / "sextant_history" / "day.jsonl").write_text("{}\n")
    for folder in ("sextant_maps", "www/sextant_icons"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "file.png").write_bytes(b"png")
    return storage, layout


IDS = {"sensor.pepper_sextant_battery": "sensor.pepper_pitterpatter_battery", "sensor.pepper_sextant_room": "sensor.pepper_pitterpatter_room"}


def test_the_saved_files_are_copied_under_the_new_name_and_the_old_ones_stay(tmp_path):
    storage, layout = _old_files(tmp_path)
    from_sextant.copy_files(str(tmp_path), IDS)
    new = json.loads((storage / "pitterpatter").read_text())
    assert new["key"] == "pitterpatter" and new["version"] == 1
    assert new["data"] == {"floor": [{"name": "Ground"}], "thing_battery_entity": {"pepper": "sensor.pepper_pitterpatter_battery"},
                           "icons": {"pepper": "/local/pitterpatter_icons/pepper.png"}, "by_entity": {"sensor.pepper_pitterpatter_room": 1},
                           "note": "sextant"}      # the user's own text is theirs
    assert stat.S_IMODE((storage / "pitterpatter").stat().st_mode) == 0o600      # it holds keys
    assert json.loads((storage / "pitterpatter_runtime").read_text())["key"] == "pitterpatter_runtime"
    assert json.loads((storage / "pitterpatter_wifi_heat").read_text())["data"] == {"cells": [1]}      # an add-on's too
    assert (storage / "pitterpatter_history" / "day.jsonl").read_text() == "{}\n"
    assert (tmp_path / "pitterpatter_maps" / "file.png").read_bytes() == b"png"
    assert (tmp_path / "www" / "pitterpatter_icons" / "file.png").read_bytes() == b"png"
    assert not list(storage.glob("pitterpatter.bak*"))
    assert json.loads((storage / "sextant").read_text())["data"] == layout and (tmp_path / "sextant_maps" / "file.png").exists()


def test_a_second_run_writes_over_nothing(tmp_path):
    storage, _layout = _old_files(tmp_path)
    from_sextant.copy_files(str(tmp_path), IDS)
    _store(storage, "pitterpatter", {"mine": True})
    (tmp_path / "pitterpatter_maps" / "file.png").write_bytes(b"newer")
    from_sextant.copy_files(str(tmp_path), IDS)
    assert json.loads((storage / "pitterpatter").read_text())["data"] == {"mine": True}
    assert (tmp_path / "pitterpatter_maps" / "file.png").read_bytes() == b"newer"


class _Entries:
    """Home Assistant's config entries, as far as the take-over asks."""

    def __init__(self, *entries):
        self.entries, self.said = list(entries), []

    def async_entries(self, domain=None):
        return [e for e in self.entries if domain in (None, e.domain)]

    async def async_unload(self, entry_id):
        self.said.append(("unload", entry_id))
        next(e for e in self.entries if e.entry_id == entry_id).state = State.NOT_LOADED
        return True

    async def async_remove(self, entry_id):
        self.said.append(("remove", entry_id))
        self.entries = [e for e in self.entries if e.entry_id != entry_id]

    def async_update_entry(self, entry, **changes):
        vars(entry).update(changes)

    async def async_set_disabled_by(self, entry_id, by):
        next(e for e in self.entries if e.entry_id == entry_id).disabled_by = by


def _entry(domain, entry_id, state=State.LOADED, **more):
    return types.SimpleNamespace(**{"domain": domain, "entry_id": entry_id, "state": state, "options": {}, "disabled_by": None, **more})


@pytest.fixture
def house(tmp_path, monkeypatch):
    hass = make_hass(tmp_path)
    ent_reg, dev_reg = FakeEntityRegistry(), FakeDeviceRegistry()
    by_entry = lambda reg, entry_id: [e for e in (getattr(reg, "entities", None) or reg.devices).values()   # noqa: E731
                                      if entry_id in (getattr(e, "config_entry_id", None), *getattr(e, "config_entries", ()))]
    disabler = types.SimpleNamespace(CONFIG_ENTRY="config_entry", USER="user")
    monkeypatch.setattr(from_sextant, "er", types.SimpleNamespace(
        async_get=lambda _hass: ent_reg, async_entries_for_config_entry=by_entry, RegistryEntryDisabler=disabler))
    monkeypatch.setattr(from_sextant, "dr", types.SimpleNamespace(async_get=lambda _hass: dev_reg, async_entries_for_config_entry=by_entry))
    old, new = _entry("sextant", "old", options={"update_interval": 2}), _entry("pitterpatter", "new", State.SETUP_IN_PROGRESS)
    hass.config_entries = _Entries(old, new)

    def add(entity_id, unique_id, device=None, platform="sextant", entry_id="old"):
        made = ent_reg.add(entity_id, platform, unique_id, device and device.id)
        made.config_entry_id = entry_id
        return made

    def device(*identifiers, entries=("old",)):
        made = dev_reg.add(identifiers)
        made.config_entries = set(entries)
        return made

    return types.SimpleNamespace(hass=hass, ent_reg=ent_reg, dev_reg=dev_reg, old=old, new=new, add=add, device=device,
                                 run=lambda entry=new, *args, **kw: asyncio.run(from_sextant.take_over(hass, entry, *args, **kw)))


def test_devices_and_entities_move_to_the_new_entry_with_their_new_ids(house):
    _old_files(Path(house.hass.config.path()))
    room, system = house.device(("sextant", "room_kitchen")), house.device(("sextant", "sextant_system"))
    house.add("binary_sensor.kitchen_sextant_occupancy", "sextant_room_occupancy_kitchen", room)
    house.add("sensor.where_is_pepper", "pepper_sextant_room")                # the user's own entity id
    house.add("sensor.sextant_people_home", "sextant_people_home", system)
    disabled = house.add("sensor.pepper_sextant_floor", "pepper_sextant_floor")
    disabled.disabled_by = "config_entry"
    theirs = house.add("sensor.other", "x", platform="other", entry_id="else")
    assert house.run() is True
    ids = {e.entity_id: (e.platform, e.unique_id, e.config_entry_id) for e in house.ent_reg.entities.values()}
    assert ids == {"binary_sensor.kitchen_pitterpatter_occupancy": ("pitterpatter", "pitterpatter_room_occupancy_kitchen", "new"),
                   "sensor.where_is_pepper": ("pitterpatter", "pepper_pitterpatter_room", "new"),
                   "sensor.pitterpatter_people_home": ("pitterpatter", "pitterpatter_people_home", "new"),
                   "sensor.pepper_pitterpatter_floor": ("pitterpatter", "pepper_pitterpatter_floor", "new"),
                   "sensor.other": ("other", "x", "else")}
    assert disabled.disabled_by is None and theirs.disabled_by is None
    assert room.new_identifiers == {("pitterpatter", "room_kitchen")} and system.new_identifiers == {("pitterpatter", "pitterpatter_system")}
    assert (room.add_config_entry_id, room.remove_config_entry_id) == ("new", "old")
    assert house.hass.config_entries.said == [("unload", "old"), ("remove", "old")]      # unloaded first: a loaded entity cannot move
    assert house.new.options == {"update_interval": 2}
    assert json.loads((Path(house.hass.config.path()) / ".storage" / "pitterpatter").read_text())["key"] == "pitterpatter"


def test_an_entity_id_that_is_taken_keeps_its_old_one(house):
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    house.add("sensor.pepper_pitterpatter_room", "mine", platform="template", entry_id=None)
    house.run()
    assert house.ent_reg.entities["sensor.pepper_sextant_room"].unique_id == "pepper_pitterpatter_room"


def test_without_an_old_install_nothing_happens(house):
    house.hass.config_entries.entries.remove(house.old)
    assert house.run() is False and house.hass.config_entries.said == []


@pytest.mark.parametrize("state", [State.SETUP_IN_PROGRESS, State.UNLOAD_IN_PROGRESS])
def test_an_old_install_that_is_halfway_stops_the_setup_before_anything_moves(house, state):
    house.old.state = state
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    with pytest.raises(from_sextant.HomeAssistantError):
        house.run()
    assert "sensor.pepper_sextant_room" in house.ent_reg.entities and house.hass.config_entries.said == []
    assert not (Path(house.hass.config.path()) / ".storage").exists()


def test_an_add_on_takes_its_own_old_entry_over_and_copies_no_files(house):
    old = _entry("sextant_lab", "old lab", State.NOT_LOADED, disabled_by="user")
    new = _entry("pitterpatter_lab", "new lab", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries += [old, new]
    shared = house.device(("pitterpatter", "pepper"), entries=("new", "old lab"))
    advice = house.add("sensor.pepper_sextant_advice", "pepper_sextant_advice", shared, platform="sextant_lab", entry_id="old lab")
    advice.disabled_by = "config_entry"        # as the core set its entry aside
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    assert house.run(new, "pitterpatter_lab", files=False) is True
    assert (advice.entity_id, advice.platform, advice.unique_id, advice.config_entry_id, advice.disabled_by) == (
        "sensor.pepper_pitterpatter_advice", "pitterpatter_lab", "pepper_pitterpatter_advice", "new lab", None)
    assert not hasattr(shared, "new_identifiers") and (shared.add_config_entry_id, shared.remove_config_entry_id) == ("new lab", "old lab")
    assert house.ent_reg.entities["sensor.pepper_sextant_room"].platform == "sextant"       # the core's own are the core's to move
    assert house.hass.config_entries.said == [("remove", "old lab")]


def test_the_old_add_ons_are_set_aside_so_they_cannot_start_the_old_core(house):
    lab = _entry("sextant_lab", "old lab")
    house.hass.config_entries.entries.append(lab)
    asyncio.run(from_sextant.set_aside_addons(house.hass))
    assert lab.disabled_by is not None and house.old.disabled_by is None and house.new.disabled_by is None

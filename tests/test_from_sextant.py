"""An install made under the old name, Sextant, is taken over whole: files, devices, entities and the entry."""
import asyncio
import json
import types
from pathlib import Path

import pytest

import pitterpatter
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
    assert from_sextant.new_entity_id("binary_sensor.sextant_calibrating") == "binary_sensor.sextant_calibrating"     # ESPHome proxies read it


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
    (storage / "sextant.tar.gz").write_bytes(b"\x1f\x8b not json")                                                    # and another
    (storage / "sextant_history").mkdir()
    (storage / "sextant_history" / "day.jsonl").write_text("{}\n")
    for folder in ("sextant_maps", "www/sextant_icons"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "file.png").write_bytes(b"png")
    return storage, layout


IDS = {"sensor.pepper_sextant_battery": "sensor.pepper_pitterpatter_battery", "sensor.pepper_sextant_room": "sensor.pepper_pitterpatter_room"}


def test_the_saved_files_are_read_for_their_new_names_and_the_old_ones_stay(tmp_path):
    storage, layout = _old_files(tmp_path)
    stores = {doc["key"]: doc for doc in from_sextant.copy_files(str(tmp_path), IDS)}
    assert set(stores) == {"pitterpatter", "pitterpatter_runtime", "pitterpatter_wifi_heat"}        # an add-on's too; no backup
    assert stores["pitterpatter"]["version"] == 1 and stores["pitterpatter"]["minor_version"] == 1
    assert stores["pitterpatter"]["data"] == {
        "floor": [{"name": "Ground"}], "thing_battery_entity": {"pepper": "sensor.pepper_pitterpatter_battery"},
        "icons": {"pepper": "/local/pitterpatter_icons/pepper.png"}, "by_entity": {"sensor.pepper_pitterpatter_room": 1},
        "note": "sextant"}      # the user's own text is theirs
    assert (storage / "pitterpatter_history" / "day.jsonl").read_text() == "{}\n"
    assert (tmp_path / "pitterpatter_maps" / "file.png").read_bytes() == b"png"
    assert (tmp_path / "www" / "pitterpatter_icons" / "file.png").read_bytes() == b"png"
    assert json.loads((storage / "sextant").read_text())["data"] == layout and (tmp_path / "sextant_maps" / "file.png").exists()


def test_a_second_run_writes_over_nothing(tmp_path):
    storage, _layout = _old_files(tmp_path)
    from_sextant.copy_files(str(tmp_path), IDS)
    _store(storage, "pitterpatter", {"mine": True})
    (tmp_path / "pitterpatter_maps" / "file.png").write_bytes(b"newer")
    assert "pitterpatter" not in {doc["key"] for doc in from_sextant.copy_files(str(tmp_path), IDS)}
    assert (tmp_path / "pitterpatter_maps" / "file.png").read_bytes() == b"newer"


def test_an_old_store_that_cannot_be_read_stops_it(tmp_path):
    storage, _layout = _old_files(tmp_path)
    (storage / "sextant").write_text("{ not json")
    with pytest.raises(from_sextant.HomeAssistantError):
        from_sextant.copy_files(str(tmp_path), IDS)
    assert not (tmp_path / "pitterpatter_maps").exists()        # before anything is copied


def test_a_folder_copy_that_stopped_halfway_is_done_again(tmp_path, monkeypatch):
    _old_files(tmp_path)
    (tmp_path / "sextant_maps" / "second.png").write_bytes(b"png")
    real, calls = from_sextant.shutil.copytree, []

    def fails_once(src, dst, **kw):
        calls.append(dst)
        if len(calls) == 1:
            real(src, dst, **kw)
            (dst / "second.png").unlink()       # as far as it got
            raise OSError("disk full")
        return real(src, dst, **kw)

    monkeypatch.setattr(from_sextant.shutil, "copytree", fails_once)
    with pytest.raises(OSError):
        from_sextant.copy_files(str(tmp_path), IDS)
    assert not (tmp_path / "pitterpatter_maps").exists()
    (tmp_path / "www" / "pitterpatter_icons").mkdir(parents=True)       # an empty one is no copy either
    from_sextant.copy_files(str(tmp_path), IDS)
    assert sorted(p.name for p in (tmp_path / "pitterpatter_maps").iterdir()) == ["file.png", "second.png"]
    assert (tmp_path / "www" / "pitterpatter_icons" / "file.png").exists()


def test_a_setting_that_holds_the_old_name_itself_gets_the_new_one(tmp_path):
    """Not any text that reads so: a floor or a thing may be called that."""
    storage = tmp_path / ".storage"
    storage.mkdir()
    _store(storage, "sextant", {
        "floor": [{"name": "sextant", "calibration": {"target": "sextant", "auto": True}}, {"name": "Up", "calibration": {"target": "bermuda"}},
                  {"name": "Attic", "calibration": None}, "junk"],
        "tuning": {"calibration_target": "sextant"}, "thing_names": {"target": "sextant"}})
    _store(storage, "sextant_runtime", {"tuning": None, "floor": "sextant"})
    plan, runtime = (doc["data"] for doc in from_sextant.copy_files(str(tmp_path), {}))
    assert plan == {
        "floor": [{"name": "sextant", "calibration": {"target": "pitterpatter", "auto": True}}, {"name": "Up", "calibration": {"target": "bermuda"}},
                  {"name": "Attic", "calibration": None}, "junk"],
        "tuning": {"calibration_target": "pitterpatter"}, "thing_names": {"target": "sextant"}}
    assert runtime == {"tuning": None, "floor": "sextant"}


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
    return types.SimpleNamespace(**{"domain": domain, "entry_id": entry_id, "state": state, "options": {}, "data": {}, "disabled_by": None, **more})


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
    room, system = house.device(("sextant", "room_my_sextant_den")), house.device(("sextant", "sextant_system"))
    floor = house.device(("sextant", "sextant_floor_occupancy_ground"))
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
    assert room.new_identifiers == {("pitterpatter", "room_my_sextant_den")} and system.new_identifiers == {("pitterpatter", "pitterpatter_system")}
    assert floor.new_identifiers == {("pitterpatter", "pitterpatter_floor_occupancy_ground")}
    assert room.new_config_entry_id == "new"
    assert house.hass.config_entries.said == [("unload", "old"), ("remove", "old")]      # unloaded first: a loaded entity cannot move
    assert house.new.options == {"update_interval": 2}
    assert house.hass._store_backing["pitterpatter"]["floor"] == [{"name": "Ground"}] and "pitterpatter_runtime" in house.hass._store_backing


class _Persons:
    """Home Assistant's own storage collection of persons, as far as the take-over asks."""

    def __init__(self, **trackers):
        self.data = {name: {"id": name, "name": name.title(), "user_id": None, "device_trackers": ids} for name, ids in trackers.items()}
        self.updates = []

    def async_items(self):
        return list(self.data.values())

    async def async_update_item(self, item_id, updates):
        self.updates.append(item_id)
        self.data[item_id] = {**self.data[item_id], **updates}

    def trackers(self):
        return {name: person["device_trackers"] for name, person in self.data.items()}


def _with_persons(house, **trackers):
    persons = _Persons(**trackers)
    house.hass.data["person"] = types.SimpleNamespace(storage_collection=persons)
    return persons


def test_home_assistants_persons_follow_their_trackers(house):
    for name in ("sam", "robin"):
        house.add(f"device_tracker.{name}_sextant", f"sextant_person_tracker_{name}")
    house.add("device_tracker.alex_sextant", "sextant_person_tracker_alex")
    house.add("device_tracker.alex_pitterpatter", "mine", platform="template", entry_id=None)        # so Alex's keeps its entity id
    persons = _with_persons(house, sam=["device_tracker.sam_phone", "device_tracker.sam_sextant"], robin=["device_tracker.robin_sextant"],
                            alex=["device_tracker.alex_sextant"], guest=["device_tracker.old_sextant"])
    assert house.run() is True
    assert persons.trackers() == {"sam": ["device_tracker.sam_phone", "device_tracker.sam_pitterpatter"], "robin": ["device_tracker.robin_pitterpatter"],
                                  "alex": ["device_tracker.alex_sextant"], "guest": ["device_tracker.old_sextant"]}      # not ours, or no such entity
    assert persons.updates == ["sam", "robin"]


def test_a_person_none_of_whose_trackers_is_renamed_is_left_as_it_is(house):
    """Also one that lists a tracker twice: Home Assistant allows that, and it is the user's."""
    house.add("device_tracker.sam_sextant", "sextant_person_tracker_sam")
    persons = _with_persons(house, robin=["device_tracker.robin_phone", "device_tracker.robin_watch", "device_tracker.robin_phone"])
    assert house.run() is True
    assert persons.updates == [] and persons.trackers()["robin"] == ["device_tracker.robin_phone", "device_tracker.robin_watch", "device_tracker.robin_phone"]


def test_only_a_renamed_tracker_that_is_then_listed_twice_is_dropped(house):
    house.add("device_tracker.sam_sextant", "sextant_person_tracker_sam")
    persons = _with_persons(house, sam=["device_tracker.phone", "device_tracker.watch", "device_tracker.phone", "device_tracker.sam_sextant",
                                        "device_tracker.sam_sextant", "device_tracker.sam_pitterpatter"])
    assert house.run() is True
    assert persons.trackers()["sam"] == ["device_tracker.phone", "device_tracker.watch", "device_tracker.phone", "device_tracker.sam_pitterpatter"]


def test_a_person_that_cannot_be_changed_does_not_stop_the_take_over(house, caplog):
    for name in ("sam", "robin"):
        house.add(f"device_tracker.{name}_sextant", f"sextant_person_tracker_{name}")
    persons = _with_persons(house, sam=["device_tracker.sam_sextant"], robin=["device_tracker.robin_sextant"])
    real = persons.async_update_item

    async def refuses_sam(item_id, updates):
        if item_id == "sam":
            raise ValueError("no")
        await real(item_id, updates)

    persons.async_update_item = refuses_sam
    assert house.run() is True and ("remove", "old") in house.hass.config_entries.said
    assert persons.trackers() == {"sam": ["device_tracker.sam_sextant"], "robin": ["device_tracker.robin_pitterpatter"]}
    assert "Sam" in caplog.text and "device_tracker.sam_pitterpatter" in caplog.text


def test_persons_that_cannot_be_read_do_not_stop_the_take_over(house, caplog):
    house.add("device_tracker.sam_sextant", "sextant_person_tracker_sam")
    house.hass.data["person"] = ("another", "shape")
    assert house.run() is True and "person" in caplog.text


def test_the_second_try_of_a_take_over_still_changes_the_persons(house, monkeypatch):
    """The first renamed the trackers and stopped before the persons."""
    house.add("device_tracker.sam_sextant", "sextant_person_tracker_sam")
    persons = _with_persons(house, sam=["device_tracker.sam_sextant"])
    real = from_sextant.move_registry

    def stops_after(*args):
        real(*args)
        raise ValueError("registry")

    monkeypatch.setattr(from_sextant, "move_registry", stops_after)
    with pytest.raises(ValueError):
        house.run()
    monkeypatch.setattr(from_sextant, "move_registry", real)
    assert house.run() is True and persons.trackers() == {"sam": ["device_tracker.sam_pitterpatter"]}


def test_the_sensor_the_proxies_read_keeps_its_entity_id(house):
    """ESPHome proxies have it in their firmware. It moves like the others otherwise, and a saved entity id still fits."""
    storage = Path(house.hass.config.path()) / ".storage"
    storage.mkdir()
    _store(storage, "sextant", {"floor": [], "note_entity": "binary_sensor.sextant_calibrating"})
    new = _entry("pitterpatter_calibration", "new cal", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries += [_entry("sextant_calibration", "old cal", State.NOT_LOADED), new]
    sensor = house.add("binary_sensor.sextant_calibrating", "sextant_calibrating", platform="sextant_calibration", entry_id="old cal")
    assert house.run() is True and house.run(new, "pitterpatter_calibration", files=False) is True
    assert (sensor.entity_id, sensor.platform, sensor.unique_id, sensor.config_entry_id) == (
        "binary_sensor.sextant_calibrating", "pitterpatter_calibration", "pitterpatter_calibrating", "new cal")
    assert house.hass._store_backing["pitterpatter"]["note_entity"] == "binary_sensor.sextant_calibrating"


@pytest.mark.parametrize("taken_over, there, expected", [(True, None, True), (True, False, True), (False, False, False), (False, True, True), (False, None, False)])
def test_the_notice_is_made_confirmable_and_an_old_one_that_is_not_is_removed(house, monkeypatch, taken_over, there, expected):
    """Home Assistant deletes a fixable issue once its flow is confirmed. One an earlier version made could not be,
    and its take-over did less than the notice now says: that one is removed."""
    class Stop(Exception):
        pass

    async def take_over(*_args):
        return taken_over

    async def stop(*_args):
        raise Stop

    monkeypatch.setattr(from_sextant, "take_over", take_over)
    monkeypatch.setattr(from_sextant, "set_aside_addons", stop)
    if there is not None:   # the notice Home Assistant kept from the last run: ``there`` says whether it can be confirmed
        house.hass.data["issues"] = {("pitterpatter", "from_sextant"): types.SimpleNamespace(is_fixable=there)}
    with pytest.raises(Stop):
        asyncio.run(pitterpatter.async_setup(house.hass, {}))
    issue = house.hass.data.get("issues", {}).get(("pitterpatter", "from_sextant"))
    assert (issue is not None) is expected
    if there and not taken_over:
        assert issue.is_fixable is True            # one not confirmed yet is left as Home Assistant has it
    elif expected:
        assert issue["is_fixable"] is True and issue["is_persistent"] is True
        text = json.loads((Path(pitterpatter.__file__).parent / "translations/en.json").read_text(encoding="utf-8"))["issues"][issue["translation_key"]]
        assert set(text) == {"title", "fix_flow"}            # Home Assistant takes a description or a fix flow, not both
        step = text["fix_flow"]["step"]["confirm"]
        assert step["title"] and issue["translation_placeholders"]["url"] in step["description"].format(**issue["translation_placeholders"])


def test_an_entity_id_that_is_taken_keeps_its_old_one(house):
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    house.add("sensor.pepper_pitterpatter_room", "mine", platform="template", entry_id=None)
    house.run()
    assert house.ent_reg.entities["sensor.pepper_sextant_room"].unique_id == "pepper_pitterpatter_room"


def test_an_install_of_its_own_is_not_mixed_with_the_old_one(house):
    storage = Path(house.hass.config.path()) / ".storage"
    _old_files(Path(house.hass.config.path()))
    _store(storage, "pitterpatter", {"floor": [{"name": "My own plan"}]})
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    assert house.run() is False
    assert house.hass.config_entries.said == [] and house.hass._store_backing == {}
    assert house.ent_reg.entities["sensor.pepper_sextant_room"].platform == "sextant" and house.old in house.hass.config_entries.entries


def test_a_take_over_that_failed_halfway_goes_on_where_it_stopped(house, monkeypatch):
    storage = Path(house.hass.config.path()) / ".storage"
    _old_files(Path(house.hass.config.path()))
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    real = from_sextant.move_registry
    monkeypatch.setattr(from_sextant, "move_registry", lambda *a: (_ for _ in ()).throw(ValueError("registry")))
    with pytest.raises(ValueError):
        house.run()
    for key in ("pitterpatter", "pitterpatter_from_sextant"):       # as Home Assistant's Store wrote them
        _store(storage, key, house.hass._store_backing[key])
    monkeypatch.setattr(from_sextant, "move_registry", real)
    assert house.run() is True and house.old not in house.hass.config_entries.entries
    assert house.ent_reg.entities["sensor.pepper_pitterpatter_room"].platform == "pitterpatter"


def test_a_saved_entity_id_is_not_pointed_at_somebody_elses_entity(house):
    _old_files(Path(house.hass.config.path()))
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    house.add("sensor.pepper_sextant_battery", "pepper_sextant_battery")
    house.add("sensor.pepper_pitterpatter_room", "mine", platform="template", entry_id=None)
    house.run()
    plan = house.hass._store_backing["pitterpatter"]
    assert plan["by_entity"] == {"sensor.pepper_sextant_room": 1} and plan["thing_battery_entity"] == {"pepper": "sensor.pepper_pitterpatter_battery"}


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
    assert house.hass._store_backing == {}


def test_an_add_on_takes_its_own_old_entry_over_and_copies_no_files(house):
    old = _entry("sextant_lab", "old lab", State.NOT_LOADED, disabled_by="user")
    new = _entry("pitterpatter_lab", "new lab", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries = [house.new, old, new]       # the core's old entry is gone: it was taken over first
    shared = house.device(("pitterpatter", "pepper"), entries=("new",))        # the core's device
    advice = house.add("sensor.pepper_sextant_advice", "pepper_sextant_advice", shared, platform="sextant_lab", entry_id="old lab")
    advice.disabled_by = "config_entry"        # as the core set its entry aside
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    assert house.run(new, "pitterpatter_lab", files=False) is True
    assert (advice.entity_id, advice.platform, advice.unique_id, advice.config_entry_id, advice.disabled_by) == (
        "sensor.pepper_pitterpatter_advice", "pitterpatter_lab", "pepper_pitterpatter_advice", "new lab", None)
    assert not hasattr(shared, "new_identifiers") and not hasattr(shared, "new_config_entry_id") and advice.device_id == shared.id
    assert house.ent_reg.entities["sensor.pepper_sextant_room"].platform == "sextant"       # the core's own are the core's to move
    assert house.hass.config_entries.said == [("remove", "old lab")]


def test_an_entity_whose_unique_id_has_no_old_name_in_it_moves_too(house):
    """Apple Devices' are named after the thing's own id. Home Assistant refuses a "new" unique id the entity has already."""
    new = _entry("pitterpatter_people_apple", "new apple", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries = [house.new, _entry("sextant_people_apple", "old apple", State.NOT_LOADED), new]
    worn = house.add("binary_sensor.robin_watch_sextant_unlocked", "private_ble_robin_watch_unlocked",
                     platform="sextant_people_apple", entry_id="old apple")
    assert house.run(new, "pitterpatter_people_apple", files=False) is True
    assert (worn.entity_id, worn.platform, worn.unique_id, worn.config_entry_id) == (
        "binary_sensor.robin_watch_pitterpatter_unlocked", "pitterpatter_people_apple", "private_ble_robin_watch_unlocked", "new apple")


def test_an_entity_the_new_add_on_has_already_made_is_not_doubled(house):
    """Two entries of one unique id under one platform: Home Assistant would lose track of one."""
    new = _entry("pitterpatter_people_apple", "new apple", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries = [house.new, _entry("sextant_people_apple", "old apple", State.NOT_LOADED), new]
    old = house.add("binary_sensor.robin_watch_sextant_unlocked", "private_ble_robin_watch_unlocked", platform="sextant_people_apple", entry_id="old apple")
    house.add("binary_sensor.robin_watch_pitterpatter_unlocked", "private_ble_robin_watch_unlocked", platform="pitterpatter_people_apple", entry_id="new apple")
    house.run(new, "pitterpatter_people_apple", files=False)
    assert (old.entity_id, old.platform) == ("binary_sensor.robin_watch_sextant_unlocked", "sextant_people_apple")      # left as it was


def test_logs_from_before_they_were_kept_in_the_cache_move_too(tmp_path):
    """The last full Sextant release still wrote them into the configuration folder itself."""
    for name in ("sextant_election_log", "sextant_watch_log", "sextant_maps", "sextant_backup_log"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "file").write_text(name)
    from_sextant.copy_files(str(tmp_path), {})
    assert (tmp_path / "sextant_backup_log" / "file").exists()        # not one of Sextant's: the user's own
    assert (tmp_path / ".cache" / "pitterpatter" / "pitterpatter_election_log" / "file").read_text() == "sextant_election_log"
    assert (tmp_path / ".cache" / "pitterpatter" / "pitterpatter_watch_log" / "file").exists()
    assert not (tmp_path / "sextant_election_log").exists() and (tmp_path / "sextant_maps" / "file").exists()       # the plans are copied, not moved


def test_a_log_folder_that_cannot_be_moved_does_not_stop_the_take_over(tmp_path, monkeypatch):
    old = tmp_path / ".cache" / "sextant"
    for name in ("sextant_election_log", "sextant_person_log"):
        (old / name).mkdir(parents=True)
    real = from_sextant.Path.rename

    def other_disk(self, target):
        if self.name == "sextant_election_log":
            raise OSError(18, "Invalid cross-device link")
        return real(self, target)

    monkeypatch.setattr(from_sextant.Path, "rename", other_disk)
    from_sextant.copy_files(str(tmp_path), {})
    assert (old / "sextant_election_log").is_dir() and (tmp_path / ".cache" / "pitterpatter" / "pitterpatter_person_log").is_dir()
    monkeypatch.setattr(from_sextant.Path, "iterdir", lambda self: (_ for _ in ()).throw(PermissionError(13, "no")))
    from_sextant.copy_files(str(tmp_path), {})                        # a folder that cannot be listed: the same


def test_the_logs_move_to_their_new_folder(tmp_path):
    """Moved, not copied: they are large, and nothing of the old install needs them."""
    old = tmp_path / ".cache" / "sextant"
    for name in ("sextant_election_log", "sextant_person_log", "notes"):
        (old / name).mkdir(parents=True)
        (old / name / "hour.jsonl").write_text(name)
    kept = tmp_path / ".cache" / "pitterpatter" / "pitterpatter_person_log"       # a start of the new code made it already
    kept.mkdir(parents=True)
    from_sextant.copy_files(str(tmp_path), {})
    new = tmp_path / ".cache" / "pitterpatter"
    assert (new / "pitterpatter_election_log" / "hour.jsonl").read_text() == "sextant_election_log"
    assert (new / "notes" / "hour.jsonl").read_text() == "notes"
    assert list(kept.iterdir()) == [] and (old / "sextant_person_log" / "hour.jsonl").exists()      # never over one that is there
    assert sorted(p.name for p in old.iterdir()) == ["sextant_person_log"]
    from_sextant.copy_files(str(tmp_path), {})                                                      # a second run is no error
    (old / "sextant_person_log" / "hour.jsonl").unlink()
    (old / "sextant_person_log").rmdir()
    from_sextant.copy_files(str(tmp_path), {})
    assert not old.exists()                                                                         # emptied: gone


def test_the_old_add_ons_are_set_aside_so_they_cannot_start_the_old_core(house):
    lab, radar = _entry("sextant_lab", "old lab"), _entry("sextant_radar", "old radar", disabled_by="user")      # radar: the user's own choice
    house.hass.config_entries.entries += [lab, radar]
    asyncio.run(from_sextant.set_aside_addons(house.hass, house.new))
    assert lab.disabled_by is None                                  # not while the old core is there: that install is whole
    house.hass.config_entries.entries.remove(house.old)
    asyncio.run(from_sextant.set_aside_addons(house.hass, house.new))
    assert lab.disabled_by is not None and house.new.disabled_by is None and house.new.data["set_aside"] == ["pitterpatter_lab"]
    # One that could not be disabled does not make the others forgotten.
    wifi, real = _entry("sextant_wifi", "old wifi"), house.hass.config_entries.async_set_disabled_by
    people = _entry("sextant_people", "old people")
    house.hass.config_entries.entries += [wifi, people]

    async def refuses_people(entry_id, by):
        if entry_id == "old people":
            raise ValueError("no")
        await real(entry_id, by)

    house.hass.config_entries.async_set_disabled_by = refuses_people
    with pytest.raises(ValueError):
        asyncio.run(from_sextant.set_aside_addons(house.hass, house.new))
    assert house.new.data["set_aside"] == ["pitterpatter_lab", "pitterpatter_wifi"]
    house.hass.config_entries.entries = [e for e in house.hass.config_entries.entries if e not in (wifi, people)]
    # Adopted: the one set aside here. Not the one its user had disabled, nor one that has its new entry already.
    assert from_sextant.to_adopt(house.hass, house.new) == ["pitterpatter_lab"]
    house.hass.config_entries.entries.append(_entry("pitterpatter_lab", "new lab"))
    assert from_sextant.to_adopt(house.hass, house.new) == []


def test_an_add_on_stays_with_a_sextant_that_was_left_alone(house):
    """The core declined (a plan of its own): its old entry is still there, and the add-on's is not taken from it."""
    old, new = _entry("sextant_lab", "old lab"), _entry("pitterpatter_lab", "new lab", State.SETUP_IN_PROGRESS)
    house.hass.config_entries.entries += [old, new]
    advice = house.add("sensor.pepper_sextant_advice", "pepper_sextant_advice", platform="sextant_lab", entry_id="old lab")
    assert house.run(new, "pitterpatter_lab", files=False) is False
    assert advice.platform == "sextant_lab" and old in house.hass.config_entries.entries and house.hass.config_entries.said == []


def test_the_old_add_ons_stop_before_their_files_are_copied(house):
    """What a loaded add-on saves as it stops is in the copy; one that is not loaded is left to the setting aside."""
    _old_files(Path(house.hass.config.path()))
    house.hass.config_entries.entries += [_entry("sextant_wifi", "old wifi"), _entry("sextant_lab", "old lab", State.NOT_LOADED)]
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    unload = house.hass.config_entries.async_unload

    async def stopping(entry_id):
        if entry_id == "old wifi":
            _store(Path(house.hass.config.path()) / ".storage", "sextant_wifi_heat", {"cells": [1, 2]})
        return await unload(entry_id)

    house.hass.config_entries.async_unload = stopping
    assert house.run() is True
    assert house.hass.config_entries.said == [("unload", "old wifi"), ("unload", "old"), ("remove", "old")]
    assert house.hass._store_backing["pitterpatter_wifi_heat"] == {"cells": [1, 2]}


def test_a_store_that_did_not_reach_the_disk_stops_the_take_over_before_anything_moves(house, tmp_path):
    """Home Assistant logs a failed write (a full disk) and returns: the old entry must not be removed on its word."""
    class Lost:
        path = str(tmp_path / "never_written")

        async def async_save(self, data):
            pass

    _old_files(Path(house.hass.config.path()))
    house.add("sensor.pepper_sextant_room", "pepper_sextant_room")
    house_store = from_sextant.Store       # the mark is saved; the first of the plan's files is not
    from_sextant.Store = lambda hass, version, key, **kw: house_store(hass, version, key, **kw) if key == from_sextant.MARK else Lost()
    try:
        with pytest.raises(from_sextant.HomeAssistantError, match="before anything was moved"):
            house.run()
    finally:
        from_sextant.Store = house_store
    assert house.old in house.hass.config_entries.entries and house.ent_reg.entities["sensor.pepper_sextant_room"].platform == "sextant"
    assert list(house.hass._store_backing) == ["pitterpatter_from_sextant"]


def test_the_end_of_a_take_over_copies_the_restore_points_and_removes_the_mark(house):
    """Also for a take-over an earlier version made: the registry has the new ids by then. Never over a newer restore point."""
    root = Path(house.hass.config.path())
    (root / ".storage").mkdir()
    house.hass.config_entries.entries.remove(house.old)
    house.add("sensor.pepper_pitterpatter_battery", "pepper_pitterpatter_battery", platform="pitterpatter", entry_id="new")
    house.add("binary_sensor.robin_watch_sextant_unlocked", "private_ble_robin_watch_unlocked", platform="sextant_people_apple", entry_id="old apple")
    plan = {"floor": [{"name": "Ground", "inputs": ["binary_sensor.robin_watch_sextant_unlocked"]}], "thing_battery_entity": {"pepper": "sensor.pepper_sextant_battery"},
            "icons": {"pepper": "/local/sextant_icons/pepper.png"}, "tuning": {"calibration_target": "sextant"}}
    (root / "sextant_snapshots").mkdir()
    (root / "sextant_snapshots" / "1700000000-v3.json").write_text(json.dumps(plan))
    (root / "sextant_snapshots" / "1700000100-v4.json").write_text(json.dumps(plan))
    (root / "pitterpatter_snapshots").mkdir()
    (root / "pitterpatter_snapshots" / "1700000100-v4.json").write_text("{}")
    asyncio.run(from_sextant.finish(house.hass))       # no mark: not an install that was taken over
    assert not (root / "pitterpatter_snapshots" / "1700000000-v3.json").exists()
    _store(root / ".storage", "pitterpatter_from_sextant", {"from": "sextant"})
    house.hass._store_backing["pitterpatter_from_sextant"] = {"from": "sextant"}
    asyncio.run(from_sextant.finish(house.hass, True))       # the start that took it over: the old entry's removal is not saved yet
    assert (root / "pitterpatter_snapshots" / "1700000000-v3.json").exists() and "pitterpatter_from_sextant" in house.hass._store_backing
    asyncio.run(from_sextant.finish(house.hass))
    assert json.loads((root / "pitterpatter_snapshots" / "1700000000-v3.json").read_text()) == {
        "floor": [{"name": "Ground", "inputs": ["binary_sensor.robin_watch_pitterpatter_unlocked"]}], "thing_battery_entity": {"pepper": "sensor.pepper_pitterpatter_battery"},
        "icons": {"pepper": "/local/pitterpatter_icons/pepper.png"}, "tuning": {"calibration_target": "pitterpatter"}}
    assert (root / "pitterpatter_snapshots" / "1700000100-v4.json").read_text() == "{}"
    assert "pitterpatter_from_sextant" not in house.hass._store_backing and (root / "sextant_snapshots" / "1700000000-v3.json").exists()


def test_while_sextant_has_its_entry_nothing_is_ended(house):
    """Left alone, or not taken over yet: the mark and the restore points wait."""
    root = Path(house.hass.config.path())
    (root / ".storage").mkdir()
    _store(root / ".storage", "pitterpatter_from_sextant", {"from": "sextant"})
    house.hass._store_backing["pitterpatter_from_sextant"] = {"from": "sextant"}
    (root / "sextant_snapshots").mkdir()
    (root / "sextant_snapshots" / "1700000000-v3.json").write_text("{}")
    asyncio.run(from_sextant.finish(house.hass))
    assert "pitterpatter_from_sextant" in house.hass._store_backing and not (root / "pitterpatter_snapshots").exists()


def test_a_restore_point_that_could_not_be_written_keeps_the_mark_for_another_try(house, monkeypatch):
    root = Path(house.hass.config.path())
    (root / ".storage").mkdir()
    house.hass.config_entries.entries.remove(house.old)
    house.add("sensor.pepper_pitterpatter_room", "pepper_pitterpatter_room", platform="pitterpatter", entry_id="new")
    _store(root / ".storage", "pitterpatter_from_sextant", {"from": "sextant"})
    house.hass._store_backing["pitterpatter_from_sextant"] = {"from": "sextant"}
    (root / "sextant_snapshots").mkdir()
    (root / "sextant_snapshots" / "1700000000-v3.json").write_text("{}")
    (root / "sextant_snapshots" / "1700000100-v4.json").write_text("not a plan")       # unreadable: skipped, and no reason to wait
    real = Path.rename
    monkeypatch.setattr(Path, "rename", lambda self, to: (_ for _ in ()).throw(OSError("disk full")))
    asyncio.run(from_sextant.finish(house.hass))
    assert "pitterpatter_from_sextant" in house.hass._store_backing
    monkeypatch.setattr(Path, "rename", real)
    asyncio.run(from_sextant.finish(house.hass))
    assert (root / "pitterpatter_snapshots" / "1700000000-v3.json").exists() and "pitterpatter_from_sextant" not in house.hass._store_backing

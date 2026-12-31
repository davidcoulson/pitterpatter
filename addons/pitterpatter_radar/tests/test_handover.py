"""The untracked people sensor keeps its registry entry when it changes hands, and its values when it reports."""
import types

from house import house, run
from pitterpatter_radar import engine, handover, sensor
from pitterpatter_radar.const import DOMAIN, ENTITY_ID, PARENT, UNIQUE_ID


class Registry:
    def __init__(self, platform, entity_id=ENTITY_ID):
        self.entries = {entity_id: (platform, "s1")}
        self.moved = []

    def async_get_entity_id(self, domain, platform, unique_id):
        assert (domain, unique_id) == ("sensor", UNIQUE_ID)
        return next((e for e, (p, _) in self.entries.items() if p == platform), None)

    def async_update_entity_platform(self, entity_id, platform, *, new_config_entry_id):
        self.moved.append((entity_id, platform, new_config_entry_id))
        self.entries[entity_id] = (platform, new_config_entry_id)


def _with_sensor(tmp_path, monkeypatch, platform, **kw):
    hass, core, _ = house(tmp_path)
    registry = Registry(platform, **kw)
    monkeypatch.setattr(handover.er, "async_get", lambda h: registry)
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [types.SimpleNamespace(entry_id="s1")])
    return hass, core, registry


def test_taken_over_after_the_core_lets_go_of_it(tmp_path, monkeypatch):
    hass, core, registry = _with_sensor(tmp_path, monkeypatch, PARENT)
    run(handover.take_over(hass, types.SimpleNamespace(entry_id="ra1")))
    assert core.released == [[ENTITY_ID]] and registry.moved == [(ENTITY_ID, DOMAIN, "ra1")]
    run(handover.take_over(hass, types.SimpleNamespace(entry_id="ra1")))
    assert len(registry.moved) == 1, "already its own"


def test_given_back_under_whatever_the_user_named_it(tmp_path, monkeypatch):
    hass, _core, registry = _with_sensor(tmp_path, monkeypatch, DOMAIN, entity_id="sensor.strangers")
    handover.give_back(hass)
    assert registry.moved == [("sensor.strangers", PARENT, "s1")]


def test_the_sensor_writes_only_changes(tmp_path):
    hass, core, _ = house(tmp_path)
    entity, writes = sensor.UntrackedSensor(), []
    entity.async_write_ha_state = lambda: writes.append((entity.native_value, entity.extra_state_attributes))
    entity.async_on_remove = lambda fn: None
    run(entity.async_added_to_hass())
    run(engine._radar_cycle(hass))
    run(engine._radar_cycle(hass))
    assert [w[0] for w in writes] == [1] and writes[0][1]["rooms"] == ["Office"]
    assert (entity.entity_id, entity.unique_id) == (ENTITY_ID, UNIQUE_ID)

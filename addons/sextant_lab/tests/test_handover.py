"""Who answers the six commands as Sextant: Lab comes and goes: the core's own handlers, asked as the panel asks them."""
import asyncio

import pytest
from homeassistant.exceptions import ConfigEntryNotReady

import sextant
import sextant_lab as lab
from house import LabApi
from sextant import ws
from sextant_lab.const import DOMAIN, INTERFACES, MIN_SEXTANT
from test_proxies import _Conn
from test_setup import COMMANDS, _house, _set_up

DOWN = "Sextant: Lab is not installed, or not running"
HANDLERS = {"sextant/kpi": ws.ws_kpi, "sextant/kpi/baselines": ws.ws_kpi_baselines, "sextant/kpi/baseline/save": ws.ws_kpi_baseline_save,
            "sextant/kpi/baseline/delete": ws.ws_kpi_baseline_delete, "sextant/receiver_report": ws.ws_receiver_report,
            "sextant/advice": ws.ws_advice}
# What the core's own say in this empty house.
OWN = {"sextant/kpi": "'entities': {}", "sextant/kpi/baselines": "{'baselines': []}", "sextant/kpi/baseline/save": "nothing to save",
       "sextant/kpi/baseline/delete": "no KPI baseline named", "sextant/receiver_report": "No floor plan yet", "sextant/advice": "No floor plan yet"}


@pytest.fixture
def house(tmp_path, monkeypatch):
    def says(name):
        async def answer(_hass, _msg):
            return {"lab": name}
        return answer

    monkeypatch.setattr(lab, "_COMMANDS", {name: says(name) for name in lab._COMMANDS})
    house = _house(tmp_path)
    house.hass.states.async_all = lambda domain=None: []
    house.lab = house.cores.pop()   # not installed yet
    assert house.lab.domain == DOMAIN
    return house


def _who(house):
    """Who answers: "lab", "down" (nobody) or "core", the same for all six."""
    found = set()
    assert set(HANDLERS) == COMMANDS
    for name, handler in HANDLERS.items():
        conn = _Conn()
        asyncio.run(handler(house.hass, conn, {"id": 1, "type": name, "name": "x", "hours": 6.0}))
        said = str(conn.error or conn.result)
        found.add("lab" if conn.result == {"lab": name} else "down" if said == DOWN else "core" if OWN[name] in said else said)
    (who,) = found
    return who


def _core_starts(house):
    house.api = house.hass.data.setdefault("sextant", {})["api"] = LabApi(house.hass)
    house.api.interface, house.api.release = INTERFACES[-1], MIN_SEXTANT


def _unload(house):
    asyncio.run(lab.async_unload_entry(house.hass, house.entry))
    while house.entry.on_unload:
        house.entry.on_unload.pop()()


def test_installed_after_the_core_and_removed_again(house):
    assert _who(house) == "core"
    house.cores.append(house.lab)   # Home Assistant adds the entry, then sets it up
    assert _who(house) == "down"
    _set_up(house)
    assert _who(house) == "lab"
    _unload(house)
    house.cores.remove(house.lab)
    assert _who(house) == "core"


def test_set_up_before_the_core_it_waits_and_then_answers(house):
    house.cores.append(house.lab)
    house.hass.data.pop("sextant")
    with pytest.raises(ConfigEntryNotReady):
        _set_up(house)
    assert _who(house) == "down"
    _core_starts(house)
    _set_up(house)
    assert _who(house) == "lab"


def test_a_code_reload_of_the_core_keeps_it_answering(house):
    house.cores.append(house.lab)
    _set_up(house)
    asyncio.run(sextant._reset_runtime_state(house.hass))
    assert "sextant" not in house.hass.data
    _core_starts(house)
    assert _who(house) == "lab" and house.reloads == []
    _unload(house)   # its removers are from before the reload
    assert house.api.commands == {} and _who(house) == "down"


def test_its_own_reload_and_disabling_it(house):
    house.cores.append(house.lab)
    _set_up(house)
    _unload(house)
    assert _who(house) == "down"
    _set_up(house)
    assert _who(house) == "lab"
    _unload(house)
    house.lab.disabled_by = "user"   # the entry stays, so the core does not take the tools back
    assert _who(house) == "down"
    house.lab.disabled_by = None
    _set_up(house)
    assert _who(house) == "lab"


def test_a_failed_setup_leaves_nobody_answering_until_it_works_or_is_removed(house, monkeypatch):
    house.cores.append(house.lab)

    async def fails(*_args):
        raise OSError("no such file")

    with monkeypatch.context() as patch:
        patch.setattr(lab.resources, "async_load", fails)
        with pytest.raises(OSError):
            _set_up(house)
    assert house.api.commands == {} and house.entry.on_unload == [] and _who(house) == "down"
    _set_up(house)
    assert _who(house) == "lab"
    _unload(house)
    house.cores.remove(house.lab)
    assert _who(house) == "core"

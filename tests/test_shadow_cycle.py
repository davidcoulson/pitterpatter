"""The shadow floor beside real engine passes: what it adds, and that it changes nothing else. Each evening
(cycle_house.live_evening) is lived in a process of its own: the stand-in Home Assistant takes a process over."""
import asyncio
import contextlib
import copy
import json
import sys
import types
from pathlib import Path

import pytest

import cycle_house   # first: it puts the stubbed homeassistant in place
from test_cycle_run import _python

import cycle_standin  # test_cycle_run has put tools/ on the path

import pitterpatter
from conftest import make_hass
from pitterpatter import api, barometer, election_log, shadow, storage, ws
from pitterpatter.const import SHADOW_ANSWERS_ENTITY_ID
from test_services import _Call, _hass, run

QUIETED = "No more shadow floor for"
RAW, TIE, BAROMETER = "_pitterpatter_raw_3d_floor", "_pitterpatter_tie_breaker_floor", "_pitterpatter_barometer_floor"


class _Upstairs:
    """A model that has everything upstairs, or raises, or knows no floor."""

    def __init__(self, mode):
        self.mode = mode

    def solve(self, raw, *_a):
        if self.mode == "broken":
            raise ValueError("a broken model")
        if self.mode == "silent":
            return {}
        return {"F": (0.5, 1.0, 1.0, "Kitchen"), "Up": (0.1, 2.0, 1.0, "Bedroom")}


def _live(tmp_path, mode):
    folder = tmp_path / mode
    folder.mkdir()
    done = _python(__file__, folder, mode)
    assert done.returncode == 0, done.stderr
    return json.loads((folder / "evening.json").read_text())


@pytest.fixture(scope="module")
def evenings(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shadow")
    return {mode: _live(folder, mode) for mode in ("off", "3d", "upstairs", "enabled", "broken", "silent", "barometer", "upstairs-live", "broken-live", "silent-live", "off-live", "anchored-live", "radar-live", "pet-live", "faint-live", "narrow", "narrow-live", "switched")}


def _published(lines):
    """Every state written, in order and with all it said, but for the shadow's own sensors."""
    return [line for line in lines if line.get("k") == "state" and line["e"] != SHADOW_ANSWERS_ENTITY_ID and not line["e"].endswith((RAW, TIE))]


@pytest.mark.parametrize("mode", ["3d", "upstairs", "enabled", "broken", "silent"])
def test_with_the_shadow_on_everything_else_is_as_it_was(evenings, mode):
    off, on = evenings["off"], evenings[mode]
    assert len({line["e"] for line in _published(off["lines"])}) > 20
    assert _published(on["lines"]) == _published(off["lines"])
    assert on["runtime"] == off["runtime"], "the elections, the filters and the rooms as they are kept for a restart"
    assert [{k: v for k, v in row.items() if k != "shadow"} for row in on["log"]] == off["log"] != []
    events = [line for line in on["lines"] if line.get("k") == "event" and shadow.EVENT not in json.dumps(line)]
    assert events == [line for line in off["lines"] if line.get("k") == "event"]


def _states(lines, entity_id):
    return [line["state"] for line in lines if line.get("k") == "state" and line["e"] == entity_id]


def test_off_adds_nothing(evenings):
    off = evenings["off"]
    assert not any("shadow" in row for row in off["log"])
    assert not any(line.get("e", "").endswith((RAW, TIE, BAROMETER)) or line.get("e") == SHADOW_ANSWERS_ENTITY_ID for line in off["lines"])


@pytest.mark.parametrize(("mode", "models"), [("off", {"published"}), ("barometer", {"published", "barometer"}), ("upstairs", {"published", "shadow", "raw"})])
def test_the_dashboard_card_has_what_was_published_and_what_the_models_said_in_the_same_cycle(evenings, mode, models):
    last = [row for row in evenings[mode]["log"] if row["ent"] == "phone"][-1]
    kept = evenings[mode]["card"]["phone"]
    assert set(kept["said"]) == models and kept["t"] == pytest.approx(last["t"], abs=0.001)
    assert kept["said"]["published"] == {"floor": last["floor"], "room": last["zone"]}
    if mode == "upstairs":
        assert kept["said"]["raw"] == {"floor": "Up", "room": "Bedroom"} and kept["said"]["shadow"]["floor"] == last["shadow"]["floor"]


def test_the_barometer_is_read_logged_and_shown_with_the_shadow_off(evenings):
    off, on = evenings["off"], evenings["barometer"]
    rows = [row["baro"] for row in on["log"] if row["ent"] == "phone"]
    assert rows[-1] == {"floor": "Up", "pa": pytest.approx(-11.8 * 3, abs=1), "offset": 40.0}
    assert _states(on["lines"], f"sensor.phone{BAROMETER}") == ["unknown", "unknown", "Up"]
    assert not any("baro" in row for row in on["log"] if row["ent"] != "phone")
    assert [line for line in on["lines"] if line.get("k") == "state" and not line["e"].endswith(BAROMETER)] == [line for line in off["lines"] if line.get("k") == "state"]


def test_on_each_thing_says_what_the_shadow_says(evenings):
    on = evenings["3d"]
    rows = [row for row in on["log"] if row["ent"] == "phone"]
    assert rows[-1]["shadow"]["floor"] == "F" and rows[-1]["shadow"]["room"] in ("Kitchen", "Dining")
    assert set(rows[-1]["shadow"]["costs"]) == {"F", "Up"} and len(rows[-1]["shadow"]["spot"]) == 2
    assert _states(on["lines"], f"sensor.phone{TIE}") == ["unknown", "unknown", "F"], "made, the cycle before the model is built, and then only a change"


def test_a_model_that_leans_a_near_tie_moves_the_shadow_alone(evenings):
    on = evenings["upstairs"]
    apart = [row for row in on["log"] if "shadow" in row and row["shadow"]["floor"] != row["floor"]]   # none before the model is built
    assert apart and {row["shadow"]["floor"] for row in apart} == {"Up"}


def test_without_a_spot_of_its_own_the_shadow_is_placed_as_the_thing_is(evenings):
    """The same fix through the same blend, filter, snap and room rules, a shut door among them: only the state is another."""
    log = evenings["silent"]["log"]
    rows = [row for row in log if "shadow" in row]
    assert {row["ent"] for row in rows} == {"cat", "phone"} and len({row["zone"] for row in rows}) > 1
    assert evenings["silent"]["shut_in"][0] == evenings["silent"]["shut_in"][1] != {}, "the door shut behind the phone"
    for row in rows:
        assert row["shadow"]["floor"] == row["floor"]
        assert row["shadow"]["cords"] == pytest.approx(row["cords"], abs=0.01) and row["shadow"]["room"] == row["zone"]


def test_the_shadow_places_a_thing_after_the_live_cycle_has(evenings):
    """Its work is not in the live filter's elapsed time, and the rules that look at other things see this cycle's rooms."""
    order = evenings["silent"]["order"]
    assert {who for who, _ent, _same in order} == {"live", "shadow", "without"}
    for before, (who, ent, same) in zip([None, *order], order, strict=False):
        assert who == "live" or (before[:2] == ["live", ent] and same), (before, who, ent)


def test_the_models_spot_is_where_the_shadow_is_drawn_to(evenings):
    """Up is a floor it was not on before: the filter starts there, and the room is the engine's election's."""
    rows = [row["shadow"] for row in evenings["upstairs"]["log"] if row["ent"] == "phone" and "shadow" in row and row["shadow"]["floor"] == "Up"]
    assert rows[-1]["cords"] == pytest.approx([200, 100], abs=60) and rows[-1]["room"] == "Bedroom"


def test_the_raw_floor_is_written_only_once_someone_enables_its_sensor_and_logged_either_way(evenings):
    made, enabled = evenings["upstairs"], evenings["enabled"]
    assert {line["e"] for line in made["lines"] if line.get("k") == "entity" and line["e"].endswith(RAW)} == {f"sensor.cat{RAW}", f"sensor.phone{RAW}"}
    assert not [line for line in made["lines"] if line.get("k") == "state" and line["e"].endswith(RAW)]
    assert _states(made["lines"], f"sensor.phone{TIE}")[-1] == "Up"
    assert _states(enabled["lines"], f"sensor.phone{RAW}") == ["unknown", "unknown", "Up"], "made, the cycle before the model is built, and the first floor it says"
    assert made["log"] == enabled["log"] and {shadow.raw_floor(row["shadow"]) for row in made["log"] if "shadow" in row} == {"Up"}


def test_a_broken_model_is_said_once_a_thing_and_that_is_all(evenings):
    broken = evenings["broken"]
    assert not any("shadow" in row for row in broken["log"])
    things = {"cat", "phone"}   # the two of the evening's things with a class it runs for
    assert len([line for line in broken["lines"] if line["k"] == "error"]) == len(things) == sum(QUIETED in str(line) for line in broken["lines"])


# --- Things set to the 3D model ---

def _alike(a, b):
    """The same, but for where a solve started ("hint": afresh when only the 3D model's place is known) and its last digits."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() - {"hint"} == b.keys() - {"hint"} and all(_alike(a[k], b[k]) for k in a.keys() - {"hint"})
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_alike, a, b))
    return a == b or (isinstance(a, float) and isinstance(b, float) and a == pytest.approx(b, abs=1e-3))


FIT, SAID = ("fit_model", "fit_why", "fit_spot"), "extra_state_attributes"


def _without_fit(lines, off):
    """The lines without what they say of the model. One that ``off`` has not was written for that alone, and is left out."""
    kept, last, fits, written = [], {}, {}, {(line["i"], line["e"]) for line in off}
    for line in lines:
        rest, fit = ({k: v for k, v in line[SAID].items() if (k in FIT) == want} for want in (False, True))
        said = line.get("state"), {k: v for k, v in rest.items() if k not in pitterpatter.NOISY_ATTRIBUTES}
        if (line["i"], line["e"]) in written:
            kept.append({**line, SAID: rest})
        else:
            assert said == last[line["e"]] and fit != fits[line["e"]], line
        last[line["e"]], fits[line["e"]] = said, fit
    return kept


def _fits(lines, entity_id="sensor.phone_pitterpatter_location"):
    """What the sensor said of the model, each time that changed."""
    said = [{k: v for k, v in line[SAID].items() if k in FIT} for line in lines if line.get("k") == "state" and line["e"] == entity_id]
    return [fit for i, fit in enumerate(said) if not i or fit != said[i - 1]]


def test_the_location_sensor_says_which_model_placed_a_thing_that_is_set_to_3d(evenings):
    assert _fits(evenings["upstairs"]["lines"]) == [{}], "set to nothing, it says nothing"
    assert _fits(evenings["upstairs-live"]["lines"])[-2:] == [{"fit_model": "standard", "fit_why": "building"}, {"fit_model": "3d"}]
    for mode, why in {"off": "off", "broken": "error", "silent": "no_spot"}.items():
        assert _fits(evenings[f"{mode}-live"]["lines"])[-1] == {"fit_model": "standard", "fit_why": why}
    said = {line["e"] for line in evenings["upstairs-live"]["lines"] if line.get("k") == "state" and FIT[0] in line[SAID]}
    assert all(e.endswith(("_pitterpatter_location", "_pitterpatter_person_location", "_pitterpatter_pet_location")) for e in said)


def test_a_cat_beside_a_proxy_is_on_the_floor_the_3d_model_chose_and_its_spot_is_the_proxys(evenings):
    """2026-12-30: a still cat set to 3D, on the proxy by the couch, had no word of the model."""
    for sensor in ("sensor.cat_pitterpatter_location", "sensor.felix_pitterpatter_pet_location"):
        assert _fits(evenings["anchored-live"]["lines"], sensor)[-1] == {"fit_model": "3d", "fit_spot": "proxy"}
    row = [row for row in evenings["anchored-live"]["log"] if row["ent"] == "cat"][-1]
    assert row["model"] == "3d" and row["anchor"], "as the log had it"


def test_a_place_a_radar_gives_is_on_the_floor_the_3d_model_chose(evenings):
    assert _fits(evenings["radar-live"]["lines"])[-1] == {"fit_model": "3d", "fit_spot": "radar"}


def test_a_pet_that_is_outside_by_its_faint_signal_says_so_beside_the_model(evenings):
    lines = [line for line in evenings["faint-live"]["lines"] if line.get("k") == "state" and line["e"] == "sensor.cat_pitterpatter_location"]
    assert {"fit_model": "3d"} in _fits(evenings["upstairs-live"]["lines"], "sensor.cat_pitterpatter_location")
    outside = [line for line in lines if line.get("state") == "Outside"]
    assert outside and all(line[SAID].get("fit_spot") == "faint" for line in outside), "though a proxy anchors it"
    assert any(line[SAID].get(FIT[0]) == "3d" for line in outside)


def test_the_faint_signal_that_put_a_dog_outside_is_remembered_until_it_is_back_or_far():
    state = types.SimpleNamespace(outside_state={})
    said = lambda now, dist, faint, margin=2.0: (pitterpatter._outside_election(state, "dog", dist, margin, 10, now, faint), bool(state.outside_state["dog"].get("faint")))   # noqa: E731
    said(0, 0.0, "out")
    assert said(10, 0.0, "out") == said(20, 0.0, "between") == (True, True)
    assert said(30, 0.0, "in") == (True, True), "on the way back in it is still what said Outside"
    assert said(50, 0.0, "in")[0] is False
    said(60, 5.0, "in")
    assert said(70, 5.0, "in") == said(71, 0.0, "in") == (True, False), "the distance did"
    state.outside_state.clear()
    said(0, 5.0, "out", 0)
    assert said(10, 5.0, "out", 0) == (True, True), "no distance rule"


def test_a_persons_location_sensor_says_the_model_of_the_thing_that_speaks_for_them(evenings):
    robin = "sensor.robin_pitterpatter_person_location"
    assert _fits(evenings["upstairs"]["lines"], robin) == [{}]
    assert _fits(evenings["upstairs-live"]["lines"], robin)[-1] == {"fit_model": "3d"}
    assert _fits(evenings["silent-live"]["lines"], robin)[-1] == {"fit_model": "standard", "fit_why": "no_spot"}


@pytest.mark.parametrize("mode", ["off", "broken", "silent"])
def test_a_thing_set_to_a_model_that_has_no_answer_is_published_as_ever(evenings, mode):
    off, live = evenings["off"], evenings[f"{mode}-live"]
    assert _alike(_without_fit(_published(live["lines"]), _published(off["lines"])), _published(off["lines"])) and _alike(live["runtime"], off["runtime"])
    assert _alike([{k: v for k, v in row.items() if k != "shadow"} for row in live["log"]], off["log"])
    assert not any("shadow" in row for row in live["log"]), "there is no other to hold it against"
    assert live["card"]["phone"]["why"] == {"off": "off", "broken": "error", "silent": "no_spot"}[mode] and "model" not in live["card"]["phone"]


def test_a_thing_set_to_the_3d_model_is_published_where_its_shadow_was_and_the_two_change_places(evenings):
    """The evening's things meet none of the steps the shadow never ran, so the two are each other's."""
    shadowed = [row for row in evenings["upstairs"]["log"] if "shadow" in row]
    live = [row for row in evenings["upstairs-live"]["log"] if "shadow" in row]
    assert [(row["t"], row["ent"]) for row in live] == [(row["t"], row["ent"]) for row in shadowed] != []
    assert all(row["model"] == "3d" for row in live) and {row["floor"] for row in live} == {"F", "Up"}
    for was, now in zip(shadowed, live, strict=True):
        assert (now["floor"], now["zone"]) == (was["shadow"]["floor"], was["shadow"]["room"])
        # Its first minute: it starts at the model's own first spot, where the shadow walked there from the standard fit's.
        assert now["cords"] == pytest.approx(was["shadow"]["cords"], abs=0.02 if now["t"] - live[0]["t"] > 60 else 100.1)
        assert (now["shadow"]["floor"], now["shadow"]["room"]) == (was["floor"], was["zone"])
        assert now["shadow"]["cords"] == pytest.approx(was["cords"], abs=15)   # its filter started afresh, not from what was restored: a few cm apart on a walk


def test_set_to_the_3d_model_halfway_each_model_goes_on_as_if_nothing_had_happened(evenings):
    """What is published from then on is what the shadow would have gone on to say, and the other way round: floor, room and spot."""
    never = [row for row in evenings["upstairs"]["log"] if "shadow" in row]
    now = [row for row in evenings["switched"]["log"] if "shadow" in row]
    assert [(row["t"], row["ent"]) for row in now] == [(row["t"], row["ent"]) for row in never]
    half = next(n for n, row in enumerate(now) if row.get("model"))
    assert 10 < half < len(now) - 10 and all(row.get("model") for row in now[half:])
    assert any(row["zone"] != row["shadow"]["room"] or row["floor"] != row["shadow"]["floor"] for row in never[half:])
    for n, (was, row) in enumerate(zip(never, now, strict=True)):
        published, beside = (row["floor"], row["zone"]), (row["shadow"]["floor"], row["shadow"]["room"])
        assert (published, beside)[::1 if n < half else -1] == ((was["floor"], was["zone"]), (was["shadow"]["floor"], was["shadow"]["room"]))
        assert (row["cords"], row["shadow"]["cords"])[::1 if n < half else -1] == (pytest.approx(was["cords"], abs=0.02), pytest.approx(was["shadow"]["cords"], abs=0.02))


def test_what_the_fits_teach_is_as_if_every_thing_were_on_standard(evenings):
    """The fingerprint's gain is every thing's, and learned beside the range scale: the floor a thing on 3D is published on must not move the others."""
    off, live = evenings["off"]["learned"], evenings["upstairs-live"]["learned"]
    assert len(off) == len(live) > 20 and {"cat", "phone"} <= {what for what, *_rest in off}
    for was, now in zip(off, live, strict=True):
        assert was[0] == now[0] and was[1:] == pytest.approx(now[1:], abs=1e-3)


def test_the_standard_models_floor_is_solved_though_it_is_not_among_the_nearest(evenings):
    """The published floor and the nearest are solved; the one the standard model holds, when that is neither, has to be as well."""
    was, now = ([row for row in evenings[mode]["log"] if "shadow" in row] for mode in ("narrow", "narrow-live"))
    assert [(row["t"], row["ent"]) for row in now] == [(row["t"], row["ent"]) for row in was] != []
    held = [row["shadow"]["floor"] for row in now]
    assert held == [row["floor"] for row in was] and ("F", "Up") in {(floor, row["floor"]) for floor, row in zip(held, now, strict=True)}
    assert [what for what, *_rest in evenings["narrow-live"]["learned"]] == [what for what, *_rest in evenings["narrow"]["learned"]]


def test_the_tie_breakers_sensor_stays_the_tie_breakers(evenings):
    made, live = evenings["upstairs"], evenings["upstairs-live"]
    assert _states(live["lines"], f"sensor.phone{TIE}") == _states(made["lines"], f"sensor.phone{TIE}")
    assert _states(live["lines"], "sensor.phone_pitterpatter_floor")[-1] == "Up"
    assert live["card"]["phone"]["model"] == "3d" and live["card"]["phone"]["said"]["raw"] == {"floor": "Up", "room": "Bedroom"}


# --- The service, the pin and the sensor ---

@pytest.fixture
def runner(monkeypatch):
    now = pitterpatter.time.time()
    monkeypatch.setattr(pitterpatter.time, "time", lambda: now)   # an answer is to what was said lately
    fresh = shadow.Shadow()
    monkeypatch.setattr(pitterpatter, "_shadow_floor", fresh)
    return fresh


def _apart(runner):
    runner.said["meg"] = {"t": pitterpatter.time.time(), "published": {"floor": "F", "room": "Kitchen"}, "shadow": {"floor": "Up", "room": "Bedroom"}}


def test_the_service_keeps_an_answer_or_says_there_was_no_question(tmp_path, runner):
    hass, handlers = _hass(tmp_path)
    with pytest.raises(Exception, match="nothing to answer") as refused:
        run(handlers["shadow_answer"](_Call(thing="meg", answer="shadow")))
    assert refused.value.translation_key == "no_shadow_question"
    _apart(runner)
    run(handlers["shadow_answer"](_Call(thing="meg", answer="shadow")))
    assert runner.answers.counts()["shadow_right"] == 1
    assert run(storage.load_shadow(hass))["answers"][0]["thing"] == "meg"


def test_the_sensor_counts(runner):
    said = {}
    hass = make_hass()
    hass.data["pitterpatter_sensors"] = {SHADOW_ANSWERS_ENTITY_ID: types.SimpleNamespace(
        hass=hass, _state=None, _attrs={}, async_write_ha_state=lambda: said.update(n=said.get("n", 0) + 1))}
    _apart(runner)
    run(runner.answered(hass, "meg", "neither"))
    runner.show(hass)
    sensor = hass.data["pitterpatter_sensors"][SHADOW_ANSWERS_ENTITY_ID]
    assert sensor._attrs.pop("card")["answers"] == 0   # what was tapped on the dashboard card, counted apart
    assert sensor._attrs.pop("witness")["answers"] == 0   # and what the rooms' witnesses said
    assert sensor._attrs.pop("asked_where")["answers"] == 0   # and what was answered to an automation
    assert sensor._state == 0 and sensor._attrs == {"published_right": 0, "shadow_right": 0, "neither": 1, "both_right": 0, "barometer_published_right": 0, "barometer_shadow_right": 0,
                                                       "standard_right": 0, "tie_breaker_right": 0, "barometer_standard_right": 0, "barometer_tie_breaker_right": 0}


@pytest.mark.parametrize("fails", [False, True])
def test_saving_a_pin_is_an_answer_and_deleting_it_takes_the_answer_back(tmp_path, runner, monkeypatch, fails):
    """Also when the pin is saved and what is worked out from the pins then fails."""
    zone = {"entity_id": "Kitchen", "poly": True, "cords": [{"x": 0, "y": 0}, {"x": 500, "y": 0}, {"x": 500, "y": 500}, {"x": 0, "y": 500}]}
    hass, _handlers = _hass(tmp_path)
    run(storage.save_layout(hass, {"floor": [{"name": "Up", "scale": 100.0, "receivers": [], "subzones": [], "zones": [zone]}]}))
    monkeypatch.setattr(ws, "_evaluate_mark", _no_rows)
    monkeypatch.setattr(ws.truth_mod, "pin_samples", lambda *_a: ([{"t": n} for n in range(20)], None))

    save_truth = ws.save_truth

    async def moved_on(*a):   # a cycle ends while the pin is being saved, and the two now say otherwise
        await save_truth(*a)
        runner.said["meg"] = {**runner.said["meg"], "published": {"floor": "Up", "room": "Bedroom"}, "shadow": {"floor": "F", "room": "Kitchen"}}

    async def worked_out(_hass, _marks):
        if fails:
            raise RuntimeError("no references")

    monkeypatch.setattr(ws, "save_truth", moved_on)
    monkeypatch.setattr(pitterpatter, "_replace_truth_marks", worked_out)
    sent = []
    connection = types.SimpleNamespace(send_result=lambda _id, answer: sent.append(answer), send_error=lambda *a: sent.append(a))
    _apart(runner)
    pin = {"id": 1, "type": "pitterpatter/truth/mark", "entity": "meg", "floor": "Up", "x": 1.0, "y": 1.0, "window_secs": 60.0}
    with pytest.raises(RuntimeError) if fails else contextlib.nullcontext():
        run(ws.ws_truth_mark(hass, connection, pin))
    run(ws.ws_truth_mark(hass, connection, pin))   # sent twice: the same pin
    assert runner.answers.counts()["shadow_right"] == 1
    with pytest.raises(RuntimeError) if fails else contextlib.nullcontext():
        run(ws.ws_truth_delete(hass, connection, {"id": 2, "mark_id": sent[0]["mark"]["id"]}))
    assert runner.answers.counts()["shadow_right"] == 0
    pitterpatter._set_truth_marks([])


def test_a_pets_location_sensor_says_the_model_of_its_collar(evenings):
    collar, felix = (_fits(evenings["pet-live"]["lines"], f"sensor.{e}") for e in ("cat_pitterpatter_location", "felix_pitterpatter_pet_location"))
    assert collar[-1] == felix[-1] == {"fit_model": "3d"}


async def _no_rows(*_a, **_kw):
    return []


if __name__ == "__main__":   # test_shadow_cycle.py <folder> <mode>: the evening with the shadow so; evening.json is what came of it
    folder, mode = sys.argv[1:]
    mode, live = mode.removesuffix("-live"), mode.endswith("-live")
    plan = cycle_house._evening_layout

    def _plan():
        layout = plan()
        for floor in layout["floor"]:   # floors that can be laid over each other
            floor["pins"] = [{"name": name, "cords": {"x": x, "y": y}} for name, x, y in (("a", 0, 0), ("b", 1000, 0), ("c", 0, 800))]
        layout["tuning"].update(election_log_hours=24.0, **({} if mode in ("off", "barometer") else {"shadow_model": "3d"}))
        if live:   # every thing is set to the 3D model
            layout["thing_fit_models"] = dict.fromkeys(("cat", "phone", *layout.get("thing_classes", {})), "3d")
        if mode in ("pet", "anchored"):
            layout["thing_owners"]["cat"], layout["thing_classes"]["cat"] = "person.felix", "cat"
        if mode == "barometer":
            layout["tuning"]["pressure_reference"], layout["thing_pressure_entity"] = "sensor.house", {"phone": "sensor.phone"}
        return layout

    cycle_house._evening_layout = _plan
    if mode == "enabled":   # as Home Assistant adds a sensor someone has enabled
        add_entities = cycle_standin._add

        async def _add_enabled(hass, entities):
            for entity in entities:
                if entity.entity_id.endswith(RAW):
                    entity._attr_entity_registry_enabled_default = True
            await add_entities(hass, entities)

        cycle_standin._add = _add_enabled
    if mode == "narrow":   # one floor is solved beside the incumbent's: F at first, then Up
        pitterpatter.FLOOR_CANDIDATES, ranked, asked = 1, pitterpatter.extract_candidate_floors, []

        def _ranked(*a):
            asked.append(a)
            return sorted(ranked(*a), key=lambda c: (c["name"] == "F") == (len(asked) > 10))

        pitterpatter.extract_candidate_floors = _ranked
    if mode in ("anchored", "radar", "faint"):   # a radar and a faint signal say more than the proxy
        pitterpatter._elect_anchor = lambda *_a, **_kw: {"slug": "p", "x": 300.0, "y": 200.0}
    if mode == "radar":
        pitterpatter.hooks.adjusted_fix = lambda *_a, **_kw: {"cords": (300.0, 200.0), "by": "r", "conf": 0.9}
    if mode == "faint":
        pitterpatter._ground_floor = lambda *_a: True
        pets = pitterpatter._pets
        pitterpatter._pets = lambda engine: types.SimpleNamespace(**{name: getattr(pets(engine), name) for name in api.PET_CALLS} | {"outside": lambda *_a: "out"})
    if mode == "switched":   # set to the 3D model after 20 cycles
        cycles, refresh = [], shadow.Shadow.refresh
        shadow.Shadow.refresh = lambda self, *a: (cycles.append(1), refresh(self, *a))[1]
        shadow.leads = lambda *_a: len(cycles) > 20
    if mode in ("upstairs", "switched", "narrow", "enabled", "broken", "silent", "anchored", "radar", "pet"):
        shadow.MODELS["3d"] = lambda *_a, **_kw: _Upstairs(mode)
    if mode == "barometer":   # a phone upstairs, whatever PitterPatter says
        barometer._reading = lambda _hass, entity_id: (100000.0 + (40 - 11.8 * 3 if entity_id == "sensor.phone" else 0), pitterpatter.time.time())
        pitterpatter._shadow_floor.barometer.load({"phone": {"offset": 40.0, "of": ["sensor.phone", "sensor.house"]}})
    kept, lines, order = [], [], []
    elect_zone, place = pitterpatter._elect_zone, shadow.Shadow.place
    learned, learn = [], pitterpatter._learn_range_scale
    pitterpatter._learn_range_scale = lambda *a: (learned.append(a), learn(*a))

    def _elected(state, entity, *a, **kw):
        order.append(["live" if state is pitterpatter._engine else "shadow", entity, True])
        return elect_zone(state, entity, *a, **kw)

    def _place(self, case, *a):
        place(self, case, *a)
        if self.model is not None and case.entity not in case.state.shadow:
            order.append(["without", case.entity, self.beside.zone_state.get(case.entity) is case.state.zone_state.get(case.entity)])

    pitterpatter._elect_zone, shadow.Shadow.place = _elected, _place
    add = election_log.ElectionLog.add
    election_log.ElectionLog.add = lambda self, row, now: (kept.append(copy.deepcopy(election_log.slim(row, now))), add(self, row, now))[1]
    house = cycle_house.house

    async def _overheard(config_dir, patch, write, **kw):
        return await house(config_dir, patch, lambda line: (lines.append(copy.deepcopy(line)), QUIETED in str(line) or write(line)), **kw)

    cycle_house.house = _overheard
    lived = asyncio.run(cycle_house.live_evening(folder))
    Path(folder, "evening.json").write_text(cycle_standin.text({"runtime": lived[0], "lines": lines, "log": kept, "card": pitterpatter._shadow_floor.feedback.now, "order": order, "learned": learned,
        "shut_in": [state.shut_in for state in (pitterpatter._engine, pitterpatter._shadow_floor.beside)]}))


def test_the_answers_are_read_after_the_elections_are_restored(monkeypatch, runner):
    """A slow read must not make the saved elections too old to take back."""
    order = []

    def noted(name, answer=None):
        async def step(*_a, **_kw):
            order.append(name)
            return answer
        return step

    monkeypatch.setattr(pitterpatter, "_restore_runtime", noted("runtime"))
    monkeypatch.setattr(shadow, "load_shadow", noted("shadow", {}))
    monkeypatch.setattr(pitterpatter, "load_fp_refs", noted("refs", {}))
    run(pitterpatter._start_engine(make_hass()))
    assert order == ["refs", "runtime", "shadow"]


def test_the_service_answers_the_question_it_names(tmp_path, runner):
    hass, handlers = _hass(tmp_path)
    runner.answers.ask("meg", {"t": 100, "published": {"floor": "F"}, "shadow": {"floor": "Up"}})
    runner.answers.ask("meg", {"t": 900, "published": {"floor": "Up"}, "shadow": {"floor": "F"}})
    run(handlers["shadow_answer"](_Call(thing="meg", answer="shadow", question=100)))
    assert runner.answers.answers[0]["shadow"] == {"floor": "Up"}
    with pytest.raises(Exception, match="nothing to answer"):
        run(handlers["shadow_answer"](_Call(thing="meg", answer="shadow", question=101)))

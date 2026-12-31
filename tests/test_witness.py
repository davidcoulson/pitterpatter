"""witness: a room's entity that names the thing that is there, as an answer nobody has to give."""
import asyncio
import json
import types

import pytest

import pitterpatter
from conftest import make_hass
from pitterpatter import election_log, rooms, shadow, storage, witness

NOW = 1_000_000.0
BOX, OTHER = "sensor.box_cat_inside", "sensor.box_2_cat_inside"
LAYOUT = {
    "floor": [{"name": "Basement", "level": 0, "scale": 100.0, "receivers": [], "zones": [{"entity_id": "Store", "witness": f"{BOX}, {OTHER}"}, {"entity_id": "Hall"}]},
              {"name": "Second", "level": 2, "scale": 100.0, "receivers": [], "zones": [{"entity_id": "Bedroom"}]}],
    "thing_classes": {"tag_a": "cat", "tag_b": "cat", "tag_c": "cat", "phone": "phone"},
    "thing_names": {"tag_a": "Pip", "tag_b": "Moth", "phone": "Phone"},
    "thing_owners": {"tag_c": "person.sable", "phone": "person.sam"}, "tuning": {"shadow_model": "3d"}}
STORE, HALL, BEDROOM = {"floor": "Basement", "room": "Store"}, {"floor": "Basement", "room": "Hall"}, {"floor": "Second", "room": "Bedroom"}
SAID = {"published": BEDROOM, "shadow": STORE, "raw": HALL}


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A house whose cats are placed every cycle. -> its ``cycle(secs later, box state, other box's)``, the shadow and hass."""
    clock, layout = {"t": NOW}, json.loads(json.dumps(LAYOUT))
    monkeypatch.setattr(pitterpatter.time, "time", lambda: clock["t"])
    hass = make_hass(tmp_path)
    states = {BOX: "None", OTHER: "None", "sensor.sable_pitterpatter_pet_location": "x"}
    attributes = {"person.sable": {"friendly_name": "Sable"}, "person.sam": {"friendly_name": "Sam"},
                  "sensor.sable_pitterpatter_pet_location": {"via": "tag_c", "source": "ble"}, "sensor.sam_pitterpatter_person_location": {"via": "phone", "source": "ble"}}
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [], get=lambda e: types.SimpleNamespace(
        attributes=attributes.get(e, {}), state=states.get(e, "home")) if e in states or e in attributes else None)
    hass.data["pitterpatter"] = {}
    hass.async_create_task = run
    run(storage.save_layout(hass, layout))
    runner = shadow.Shadow()
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    run(runner.load(hass))

    def cycle(secs, box="None", other="None", heard=("tag_a", "tag_b", "tag_c", "phone"), said=SAID, **by):
        clock["t"] += secs
        states.update({BOX: box, OTHER: other})
        for entity in (BOX, OTHER):
            if states[entity] is None:
                del states[entity]
        for thing in heard:
            runner.feedback.now[thing] = {"t": clock["t"], "said": json.loads(json.dumps(said)), **by}
        runner.witnessed(hass, layout, rooms.room_keys(layout))
        return runner.feedback.answers
    cycle.layout, cycle.runner, cycle.hass = layout, runner, hass
    return cycle


def test_a_visit_is_one_answer_with_what_the_models_said_as_it_was_named(house, tmp_path):
    house(0)
    assert house(10, "Pip") == [], "the name has to stand first"
    for _ in range(40):                      # the cat stays ten minutes, and the models change their minds
        house(15, "Pip", said={"published": STORE})
    (answer,) = house(15)
    assert answer == {"id": answer["id"], "t": answer["t"], "thing": "tag_a", "shown": NOW + 10, "truth": {**STORE, "none": False}, "said": SAID,
                      "source": "witness", "entity": BOX}
    assert len(house(3600, "pip ")) == 1 and len(house(30, "pip ")) == 2, "an hour later it is another visit, whatever the case"
    log = election_log.get(house.hass)
    run(log.flush(24, now=NOW))
    assert [line["answer"]["source"] for line in election_log.iter_rows(log.dirpath)] == ["witness"] * 2
    again = shadow.Shadow()
    run(again.load(house.hass))
    assert again.feedback.answers == house.runner.feedback.answers


def test_a_state_that_flaps_or_a_second_box_in_the_room_is_the_same_visit(house):
    house(0)
    house(10, "Pip"), house(40)
    house(60, "Pip"), house(40)
    assert len(house(60, other="Pip")) == 1 == len(house(40, other="Pip"))


def test_a_name_that_never_goes_is_one_visit_and_hides_no_other_box(house):
    house(0)
    house(10, "Pip")
    for _ in range(100):
        house(60, "Pip")
    assert len(house.runner.feedback.answers) == 1
    house(10, "Pip", "Pip")
    assert len(house(30, "Pip", "Pip")) == 2, "the first box only never changed: this one saw the cat now"


@pytest.mark.parametrize("before", ["unavailable", "unknown", None])
def test_what_stood_there_at_the_start_or_after_the_entity_was_gone_is_no_visit(house, before):
    house(0, "Pip"), house(30, "Pip")
    house(10, before), house(10, "Pip"), house(60, "Pip")
    assert house.runner.feedback.answers == []
    house(10, before), house(10, "Moth")
    assert house(60, "Moth") == []


def test_a_box_that_says_unknown_for_a_visitor_it_could_not_name_is_heard_again_after(house):
    house(0, "Pip")
    house(700, "Unknown"), house(700, "Pip")
    assert len(house(30, "Pip")) == 1


def test_another_name_soon_after_corrects_the_first(house):
    house(0)
    house(10, "Pip"), house(10, "Moth")
    assert [a["thing"] for a in house(40, "Moth")] == ["tag_b"]
    house(700), house(10, "Pip")
    assert [a["thing"] for a in house(40, "Moth")] == ["tag_b", "tag_a"], "after half a minute it is the next visitor"


def test_a_pet_is_the_thing_that_speaks_for_it_and_a_person_is_nobody(house):
    house(0)
    house(10, "Sable"), house(40)
    assert [a["thing"] for a in house.runner.feedback.answers] == ["tag_c"]
    house(10, "Sam"), house(40, "Sam"), house(10, "Garfield"), house(40, "Garfield")
    assert len(house.runner.feedback.answers) == 1


def test_a_name_two_things_share_is_nobodys(house):
    house.layout["thing_names"]["tag_b"] = "PIP"
    house(0), house(10, "Pip")
    assert house(40, "Pip") == []


def test_a_name_is_shared_with_a_thing_nobody_has_heard_yet_too(house):
    house.layout["thing_names"]["tag_b"] = "Pip"
    house(0, heard=("tag_a",)), house(10, "Pip", heard=("tag_a",))
    assert house(60, heard=("tag_a",)) == []


@pytest.mark.parametrize("empty", ["", "  "])
def test_a_box_that_says_nothing_names_nobody(house, monkeypatch, empty):
    monkeypatch.setattr("pitterpatter.ws._thing_names", lambda hass, things, layout=None: {t: "Moth" if t == "tag_b" else "" for t in things if t != "phone"})
    house.layout["thing_classes"] = {"tag_a": "cat"}
    house(0, heard=("tag_a",)), house(10, empty, heard=("tag_a",))
    assert house(60, heard=("tag_a",)) == []


def test_a_name_that_comes_back_while_it_waits_keeps_its_first_moment(house):
    house(0), house(10, "Pip"), house(5), house(5, "pip", said={"published": STORE})
    (answer,) = house(20, "pip")
    assert answer["shown"] == NOW + 10 and answer["said"] == SAID


def test_two_rooms_on_one_display_are_two_visits(house):
    house.layout["floor"][0]["zones"][0]["witness"], house.layout["floor"][0]["zones"][1]["witness"] = BOX, OTHER
    house(0), house(10, "Pip"), house(5, None, "Pip", heard=())
    assert [a["truth"]["room"] for a in house(40)] == ["Store", "Hall"]


def test_an_older_pitterpatter_finds_only_the_taps_among_the_cards_answers(house):
    house(0), house(10, "Pip"), house(40)
    run(house.runner.tapped(house.hass, "tag_a", NOW + 10, SAID, {**HALL, "none": False}))
    stored = run(storage.load_shadow(house.hass))
    assert [a.get("source") for a in stored["card"]] == [None] and [a["source"] for a in stored["witness"]] == ["witness"]


def test_a_thing_not_placed_lately_or_never_is_not_judged(house, caplog):
    house(0, heard=("tag_a",))
    house(300, "Pip", heard=()), house(40, "Pip", heard=())
    house(10, "Sable", heard=())             # its pet's thing was never heard at all
    assert house(40, "Sable", heard=()) == [] and not caplog.records


def test_an_entity_in_two_rooms_says_nothing_and_one_taken_off_its_room_drops_what_waits(house):
    zones = house.layout["floor"][0]["zones"]
    zones[1]["witness"] = OTHER
    house(0), house(10, "Pip", "Moth")
    zones[0]["witness"], zones[1]["witness"] = "", ""
    assert house(40, "Pip", "Moth") == []


def test_it_is_counted_apart_and_a_tap_on_the_same_display_stands_beside_it(house, monkeypatch):
    house(0), house(10, "Pip")
    run(house.runner.tapped(house.hass, "tag_a", NOW + 10, SAID, {**HALL, "none": False}))
    house(30, "Pip")
    kept = house.runner.feedback
    assert [a.get("source") for a in kept.answers] == [None, "witness"]
    assert kept.tally["answers"] == kept.witnessed["answers"] == 1
    assert kept.tally["raw"]["room_right"] == kept.witnessed["shadow"]["room_right"] == kept.witnessed["published"]["floor_wrong"] == 1
    shown = []
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda _h, _e, _state, attrs: shown.append(attrs))
    house.runner.show(house.hass)
    assert shown[0]["card"] == kept.tally and shown[0]["witness"] == kept.witnessed


def test_a_visit_of_a_thing_on_the_3d_model_counts_for_the_model_that_was_published(house):
    house(0)
    house(10, "Pip", model="3d")
    house(20, "Pip", said={"published": STORE})   # back on the standard one while the name still waits
    (answer,) = house(20, "Pip")
    assert answer["model"] == "3d" and answer["source"] == "witness"
    assert house.runner.feedback.witnessed["tie_breaker"]["floor_wrong"] == house.runner.feedback.witnessed["standard"]["room_right"] == 1


def test_many_visits_push_out_no_tap(monkeypatch):
    from pitterpatter import feedback
    monkeypatch.setattr(feedback, "KEEP", 3)
    kept = feedback.Feedback()
    kept.add("tag_a", NOW, SAID, STORE, NOW)
    for n in range(1, 6):
        kept.add("tag_a", NOW + n, SAID, STORE, NOW + n, source="witness")
    assert [a["shown"] - NOW for a in kept.answers] == [0, 3, 4, 5]
    again = feedback.Feedback()
    again.load([*kept.answers, {**kept.answers[0], "source": ["x"]}])
    assert again.answers == kept.answers


def test_what_goes_wrong_is_said_once_and_costs_the_cycle_nothing(house, monkeypatch, caplog):
    monkeypatch.setattr(witness.Witnesses, "read", lambda *a: 1 / 0)
    house(0), house(10)
    assert caplog.text.count("witness") >= 1 and caplog.text.count("Traceback") == 1


def test_the_cycle_reads_the_rooms_witnesses(house, monkeypatch):
    seen = []
    monkeypatch.setattr(shadow.Shadow, "witnessed", lambda _self, _hass, _layout, keys: seen.append([k["witness"] for k in keys]))
    monkeypatch.setattr(pitterpatter, "_publish_rooms", lambda _hass: None)
    pitterpatter._maintain_rooms(house.hass)
    assert seen == [[[BOX, OTHER], [], []]]

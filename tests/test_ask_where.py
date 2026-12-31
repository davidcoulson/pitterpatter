"""pitterpatter.ask_where and answer_where: an automation asks what the feedback card asks, and its answers are counted apart."""
import json
import types
from pathlib import Path

import pytest
from homeassistant.exceptions import HomeAssistantError, Unauthorized

import pitterpatter
from pitterpatter import election_log, feedback, shadow, storage, ws
from pitterpatter.sensor import remove_sensors_for_things
from test_feedback import DOG, FOYER, GROUND, LAYOUT, MORNING, NOW, OFFICE, OUTSIDE, _get, _hear, _lay, _says, _tap, house, run  # noqa: F401 - house is a fixture

TABLE = json.loads((Path(__file__).parent / "feedback_answers.json").read_text())


@pytest.fixture
def actions(house):
    """The house with its actions. -> (call, the shadow, the clock, hass)."""
    hass, runner, clock = house
    handlers = {}
    hass.services = types.SimpleNamespace(async_register=lambda _domain, name, handler, schema=None, **_kw: handlers.__setitem__(name, handler))
    pitterpatter._register_calibration_services(hass)

    async def get_user(user_id):
        return {"boss": types.SimpleNamespace(is_admin=True), "guest": types.SimpleNamespace(is_admin=False)}.get(user_id)
    hass.auth = types.SimpleNamespace(async_get_user=get_user)

    def call(name, user=None, **data):
        """``user`` None: an automation's own context, which has none. Unless said, the answer is about the collar."""
        data = {"thing": "collar", **data} if name == "answer_where" else data
        return run(handlers[name](types.SimpleNamespace(data=data, context=types.SimpleNamespace(user_id=user))))
    return call, runner, clock, hass


@pytest.mark.parametrize("row", TABLE, ids=[row["case"] for row in TABLE])
def test_the_answers_are_the_cards_buttons(row):
    """frontend/feedback.test.mjs holds the page's own to the same table."""
    got = feedback.answers({model: {"floor": floor, "room": room} for model, (floor, room) in row["said"].items()})
    assert [[a["label"], [a["floor"], a["room"]], a["models"]] for a in got] == row["answers"]
    assert [a["answer"] for a in got] == [str(n + 1) for n in range(len(got))]


def test_it_asks_with_what_every_model_says_now(actions):
    call, runner, _clock, _hass = actions
    asked = call("ask_where", thing="collar")
    question = asked.pop("question")
    assert type(question) is int and asked == {
        "thing": "collar", "person": None, "name": "Primrose", "word": None, "expires": NOW + 90, "expires_in": 90, "answers": [
            {"answer": "1", "label": "Foyer", "floor": "Ground", "room": "Foyer", "models": ["published", "shadow", "barometer"]},
            {"answer": "2", "label": "Morning Room", "floor": "Ground", "room": "Morning Room", "models": ["raw", "barometer"]}]}
    assert call("ask_where", thing="collar")["question"] != question, "in the same instant too"
    assert runner.feedback.answers == [], "asking keeps nothing"


def test_an_answer_is_to_what_was_said_when_it_was_asked(actions):
    call, runner, clock, hass = actions
    asked = call("ask_where", thing="collar")
    clock["t"] = NOW + 60
    _hear(runner, "collar", {"published": OFFICE}, NOW + 60)
    got = call("answer_where", question=asked["question"], answer="2")
    (kept,) = runner.feedback.answers
    assert kept == {"id": kept["id"], "t": NOW + 60, "thing": "collar", "shown": NOW, "said": DOG, "truth": {**MORNING, "none": False}, "source": "asked"}
    assert got == {"id": kept["id"]}


def test_an_answer_about_a_thing_on_the_3d_model_counts_for_the_model_that_was_published(actions):
    call, runner, _clock, _hass = actions
    runner.feedback.now["collar"]["model"] = "3d"
    asked = call("ask_where", thing="collar")
    _hear(runner, "collar", DOG)   # back on the standard one before the answer
    call("answer_where", question=asked["question"], answer="1")
    (kept,) = runner.feedback.answers
    assert kept["model"] == "3d" and kept["source"] == "asked"
    call("answer_where", question=call("ask_where", thing="collar")["question"], answer="1")
    assert "model" not in runner.feedback.answers[-1], "an answer about the standard one names none"


@pytest.mark.parametrize(("given", "until", "at", "kept"), [({}, 90, 90, 1), ({}, 90, 91, 0), ({}, 90, -400, 0),
                                                            ({"valid_for": 300}, 300, 300, 1), ({"valid_for": 300}, 300, 301, 0)])
def test_an_answer_is_taken_for_a_time_from_the_placing_not_from_the_asking(actions, given, until, at, kept):
    """Who has walked on since would mark a model wrong that was right."""
    call, runner, clock, _hass = actions
    clock["t"] = NOW + 40   # it was placed 40 s ago
    asked = call("ask_where", thing="collar", **given)
    assert (asked["expires"], asked["expires_in"]) == (NOW + until, until - 40)
    clock["t"] = NOW + at
    if kept:
        call("answer_where", question=asked["question"], answer="1")
    else:
        with pytest.raises(HomeAssistantError, match="too long ago"):
            call("answer_where", question=asked["question"], answer="1")
    assert len(runner.feedback.answers) == kept


@pytest.mark.parametrize(("given", "late", "asked"), [({}, 45, True), ({}, 46, False), ({"valid_for": 200}, 100, True), ({"valid_for": 200}, 101, False)])
def test_a_place_too_old_to_answer_about_in_time_is_not_asked_about(actions, given, late, asked):
    call, runner, clock, _hass = actions
    clock["t"] = NOW + late   # the card still has its button
    got = call("ask_where", thing="collar", **given)
    assert (got["question"] is not None, bool(got["answers"]), got["word"]) == (asked, asked, None if asked else "not placed")
    assert len(runner.feedback.questions) == asked


def test_an_answer_goes_with_the_thing_that_was_asked_about(actions):
    """Set up for two, either could answer what the other was asked."""
    call, runner, _clock, hass = actions
    _hear(runner, "watch", {"published": OFFICE})
    _says(hass, "sensor.david_pitterpatter_person_location", via="watch", source="ble", presence="here")
    collar, david = (call("ask_where", thing=thing)["question"] for thing in ("collar", "person.david"))
    for question, thing in ((david, "collar"), (collar, "watch"), (collar, "person.david"), (collar, "person.other")):
        with pytest.raises(HomeAssistantError, match="not about"):
            call("answer_where", question=question, thing=thing, answer="1")
    assert runner.feedback.answers == []
    call("answer_where", question=collar, thing="collar", answer="1")
    for thing in ("person.david", "watch"):   # as it was asked, and as the answer named it
        call("answer_where", question=david, thing=thing, answer="1")
    assert [a["thing"] for a in runner.feedback.answers] == ["collar", "watch"]


def test_the_number_of_a_question_says_nothing_of_the_next(actions):
    call, *_ = actions
    numbers = [call("ask_where", thing="collar")["question"] for _ in range(20)]
    assert len(set(numbers)) == 20 and all(0 < n < 2 ** 53 for n in numbers), "a number the page and a template keep whole"
    assert min(abs(a - b) for a, b in zip(numbers, numbers[1:])) > 1000


def test_a_thing_forgotten_since_is_not_answered_about(actions):
    call, runner, _clock, hass = actions
    _hear(runner, "watch", {"published": OFFICE})
    collar, watch = (call("ask_where", thing=thing)["question"] for thing in ("collar", "watch"))
    runner.forget("collar")
    _hear(runner, "collar", DOG)   # another of that name
    with pytest.raises(HomeAssistantError, match="too long ago"):
        call("answer_where", question=collar, answer="1")
    call("answer_where", question=watch, thing="watch", answer="1")
    assert [a["thing"] for a in runner.feedback.answers] == ["watch"]


def test_a_thing_untracked_since_is_neither_asked_about_nor_answered_about(actions):
    """Another device may go by its name next."""
    call, runner, _clock, hass = actions
    asked = call("ask_where", thing="collar")
    runner.answers.questions = [{"thing": "collar"}]
    remove_sensors_for_things(hass, ["collar"])
    assert runner.answers.questions, "the shadow's own stay: a tag Bermuda has yet to hear after a restart is taken off too"
    with pytest.raises(HomeAssistantError, match="too long ago"):
        call("answer_where", question=asked["question"], answer="1")
    with pytest.raises(HomeAssistantError, match="does not track"):
        call("ask_where", thing="collar")
    assert "collar" not in runner.feedback.now


def test_no_question_after_the_clock_was_set_back(actions):
    """Its answer would be refused at once."""
    call, _runner, clock, _hass = actions
    clock["t"] = NOW - 150
    assert (asked := call("ask_where", thing="collar"))["question"] is None and asked["word"] == "not placed"


def test_no_question_about_a_floor_that_is_not_on_the_plan_any_more(actions):
    """Every answer to it would be refused, none too."""
    call, runner, _clock, _hass = actions
    _hear(runner, "collar", {**DOG, "raw": {"floor": "Attic", "room": None}})
    assert (asked := call("ask_where", thing="collar"))["question"] is None and asked["answers"] == [] and runner.feedback.questions == {}


def test_a_question_that_expired_is_forgotten(actions):
    call, runner, clock, _hass = actions
    call("ask_where", thing="collar")
    clock["t"] = NOW + 301
    _hear(runner, "collar", DOG, NOW + 301)
    call("ask_where", thing="collar")
    assert len(runner.feedback.questions) == 1


def test_somewhere_else_is_none_of_them_with_the_place_if_it_is_known(actions):
    call, runner, _clock, _hass = actions
    for place, truth in (({}, {"floor": None, "room": None}), ({"floor": "Second"}, {"floor": "Second", "room": None}), ({"floor": "Second", "room": "Office"}, OFFICE), ({"floor": "Outside"}, OUTSIDE)):
        call("answer_where", question=call("ask_where", thing="collar")["question"], answer="none", **place)
        assert runner.feedback.answers[-1]["truth"] == {**truth, "none": True}


def test_a_second_answer_to_a_question_takes_the_place_of_the_first(actions):
    call, runner, _clock, _hass = actions
    question = call("ask_where", thing="collar")["question"]
    for answer in ("1", "2"):
        call("answer_where", question=question, answer=answer)
    assert [a["truth"]["room"] for a in runner.feedback.answers] == ["Morning Room"]


@pytest.mark.parametrize(("data", "why"), [
    ({"answer": "3"}, "'3' is not one of the answers"), ({"answer": "0"}, "not one of"), ({"answer": "Foyer"}, "not one of"),
    ({"answer": "1", "floor": "Second"}, "only with none"), ({"answer": "2", "room": "Office"}, "only with none"),
    ({"answer": "none", "floor": "Attic"}, "not on the plan"), ({"answer": "none", "room": "Office"}, "not on that floor"),
    ({"answer": "none", "floor": "Ground", "room": "Office"}, "not on that floor")])
def test_an_answer_that_makes_no_sense_is_refused(actions, data, why):
    call, runner, _clock, _hass = actions
    question = call("ask_where", thing="collar")["question"]
    with pytest.raises(HomeAssistantError, match=why):
        call("answer_where", question=question, **data)
    assert runner.feedback.answers == []


def test_a_question_nobody_asked_is_refused(actions):
    call, runner, _clock, _hass = actions
    with pytest.raises(HomeAssistantError, match="too long ago"):   # or from before a restart
        call("answer_where", question=12345, answer="1")


@pytest.mark.parametrize(("seen", "word"), [(None, "not heard"), (3, "not placed")])
def test_there_is_no_question_about_a_thing_the_card_has_no_button_for(actions, monkeypatch, seen, word):
    call, runner, _clock, _hass = actions
    _hear(runner, "collar", DOG, NOW - 400)
    if seen:
        monkeypatch.setattr(pitterpatter, "_last_seen", {"collar": {"updated": NOW - seen}})
    asked = call("ask_where", thing="collar")
    assert (asked["question"], asked["answers"], asked["word"], asked["expires"], asked["expires_in"]) == (None, [], word, None, None)
    assert runner.feedback.questions == {}


def test_a_person_is_asked_about_through_the_thing_that_speaks_for_them(actions):
    call, runner, _clock, hass = actions
    _hear(runner, "watch", {"published": OFFICE})
    _hear(runner, "phone", {"published": FOYER})
    _says(hass, "sensor.david_pitterpatter_person_location", via="watch", source="ble", presence="here")
    asked = call("ask_where", thing="person.david")
    assert (asked["thing"], asked["person"], asked["name"], [a["label"] for a in asked["answers"]]) == ("watch", "person.david", "David", ["Office"])
    call("answer_where", question=asked["question"], thing="person.david", answer="1")
    assert runner.feedback.answers[0]["thing"] == "watch"


@pytest.mark.parametrize(("tracker", "word"), [("not_home", "away"), ("home", "not heard")])
def test_a_person_nothing_speaks_for_is_not_asked_about(actions, tracker, word):
    call, runner, _clock, hass = actions
    _hear(runner, "phone", {"published": FOYER})   # left at home: the card has its line, and it does not say where they are
    _says(hass, "device_tracker.david_pitterpatter", tracker)
    asked = call("ask_where", thing="person.david")
    assert (asked["question"], asked["thing"], asked["name"], asked["word"], asked["answers"]) == (None, None, "David", word, [])


@pytest.mark.parametrize(("tracker", "word"), [("not_home", "away"), ("home", "not placed")])
def test_a_person_whose_phone_is_heard_but_not_placed(actions, monkeypatch, tracker, word):
    call, _runner, _clock, hass = actions
    monkeypatch.setattr(pitterpatter, "_last_seen", {"phone": {"updated": NOW - 3}})
    _says(hass, "device_tracker.david_pitterpatter", tracker)
    assert call("ask_where", thing="person.david")["word"] == word


def test_a_person_with_only_gps_is_known_and_not_asked_about(actions):
    call, _runner, _clock, hass = actions
    _lay(hass, person_trackers={"person.gps": ["device_tracker.gps"]})
    asked = call("ask_where", thing="person.gps")
    assert (asked["question"], asked["thing"], asked["word"], asked["answers"]) == (None, None, "not heard", [])


@pytest.mark.parametrize("thing", ["nobody", "person.nobody"])
def test_a_thing_pitterpatter_does_not_know_is_an_error(actions, thing):
    call, *_ = actions
    with pytest.raises(HomeAssistantError, match=f"does not track.*{thing}"):
        call("ask_where", thing=thing)


def test_a_thing_known_but_never_placed_since_the_start_is_no_error(actions):
    call, _runner, _clock, hass = actions
    hass.data["pitterpatter_sensors"] = {"sensor.phone_pitterpatter_room": object()}
    assert call("ask_where", thing="phone")["word"] == "not heard"


def test_with_the_shadow_off_the_published_place_is_asked_about_alone(actions):
    call, _runner, _clock, hass = actions
    _lay(hass, tuning={"shadow_model": "off"})
    assert [(a["label"], a["models"]) for a in call("ask_where", thing="collar")["answers"]] == [("Foyer", ["published", "barometer"])]


def test_its_answers_are_counted_apart_from_the_taps_and_survive_a_restart(actions, monkeypatch):
    call, runner, _clock, hass = actions
    _tap(hass, _get(hass, things=["collar"])["rows"][0], FOYER)
    call("answer_where", question=call("ask_where", thing="collar")["question"], answer="2")
    assert len(runner.feedback.answers) == 2, "two answers about one moment"
    tap, asked = runner.feedback.tally, runner.feedback.asked
    assert (tap["answers"], tap["published"]["room_right"], asked["answers"], asked["published"]["room_wrong"]) == (1, 1, 1, 1)
    assert _get(hass, things=["collar"])["tally"] == tap
    shown = []
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda _h, _e, state, attrs: shown.append((state, attrs)))
    runner.show(hass)
    assert shown[0][0] == 0 and (shown[0][1]["card"], shown[0][1]["asked_where"]) == (tap, asked)
    stored = run(storage.load_shadow(hass))
    assert [len(stored[k]) for k in ("card", "asked_where")] == [1, 1], "a PitterPatter from before this would take them for taps"
    again = shadow.Shadow()
    run(again.load(hass))
    assert (again.feedback.answers, again.feedback.tally, again.feedback.asked) == (runner.feedback.answers, tap, asked)


def test_the_taps_do_not_push_the_asked_ones_out(actions, monkeypatch):
    call, runner, _clock, _hass = actions
    monkeypatch.setattr(feedback, "KEEP", 2)
    call("answer_where", question=call("ask_where", thing="collar")["question"], answer="1")
    for n in range(3):
        runner.feedback.add("collar", NOW + n, DOG, {**FOYER, "none": False}, NOW + n)
    assert [a.get("source") for a in runner.feedback.answers] == ["asked", None, None]


def test_its_line_in_the_election_log_says_where_it_came_from(actions):
    call, runner, _clock, hass = actions
    call("answer_where", question=call("ask_where", thing="collar")["question"], answer="1")
    log = election_log.get(hass)
    run(log.flush(24, now=NOW))
    (line,) = election_log.iter_rows(log.dirpath)
    assert line["answer"] == {k: v for k, v in runner.feedback.answers[0].items() if k != "t"} and line["answer"]["source"] == "asked"


@pytest.mark.parametrize("name", ["ask_where", "answer_where"])
def test_only_an_administrator_or_an_automation_uses_them(actions, name):
    call, runner, _clock, _hass = actions
    question = call("ask_where", thing="collar")["question"]
    data = {"thing": "collar"} if name == "ask_where" else {"question": question, "answer": "1"}
    for user in ("guest", "somebody deleted"):
        with pytest.raises(Unauthorized):
            call(name, user=user, **data)
    assert runner.feedback.answers == []
    call(name, user="boss", **data)
    call(name, **data)


def test_the_card_can_take_back_what_was_answered_to_a_question(actions):
    call, runner, _clock, hass = actions
    number = call("answer_where", question=call("ask_where", thing="collar")["question"], answer="1")["id"]
    assert run(runner.untapped(hass, number)) and runner.feedback.asked["answers"] == 0

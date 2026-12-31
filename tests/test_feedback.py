"""feedback: what each model says of a thing, and what a person tapped on the dashboard card."""
import asyncio
import json
import types

import pytest
from homeassistant.exceptions import Unauthorized

import pitterpatter
from conftest import make_hass
from pitterpatter import election_log, engine_state, feedback, shadow, storage, ws

NOW = 1_000_000.0
LAYOUT = {
    "floor": [{"name": "Ground", "level": 0, "scale": 100.0, "receivers": [], "zones": [{"entity_id": "Foyer"}, {"entity_id": "Morning Room"}]},
              {"name": "Second", "level": 1, "scale": 100.0, "receivers": [], "zones": [{"entity_id": "Office"}]}],
    "thing_classes": {"collar": "dog", "phone": "phone", "watch": "watch"},
    "thing_owners": {"collar": "person.primrose", "phone": "person.david", "watch": "person.david"},
    "thing_icons": {"phone": "phone.png"}, "tuning": {"shadow_model": "3d"}}
FOYER, MORNING, OFFICE = ({"floor": "Ground", "room": "Foyer"}, {"floor": "Ground", "room": "Morning Room"}, {"floor": "Second", "room": "Office"})
GROUND, OUTSIDE = {"floor": "Ground", "room": None}, {"floor": "Outside", "room": None}
NOWHERE = {"floor": None, "room": None}
DOG = {"published": FOYER, "shadow": FOYER, "raw": MORNING, "barometer": GROUND}


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# --- What each model says ---

def test_each_models_place_is_kept_as_the_cycle_left_it():
    kept = feedback.Feedback()
    answer = {"Ground": (0.1, 1.0, 1.0, "Morning Room"), "Second": (0.3, 1.0, 1.0, "Office")}
    kept.heard("collar", NOW, "Ground", "Foyer", answer, {"floor": "Second", "room": "Office", "cords": None, "costs": {"Ground": 0.1, "Second": 0.3}}, {"floor": "Ground"})
    assert kept.now["collar"] == {"t": NOW, "said": {"published": FOYER, "shadow": OFFICE, "raw": MORNING, "barometer": GROUND}}


@pytest.mark.parametrize("room", [None, "", "unknown"])
def test_a_place_without_a_room_has_none_and_a_model_that_says_nothing_is_not_there(room):
    kept = feedback.Feedback()
    kept.heard("collar", NOW, "Ground", room, {}, None, {"floor": None})
    assert kept.now["collar"]["said"] == {"published": GROUND}


def test_where_each_model_has_it_is_kept_beside_what_an_answer_is_stored_with():
    kept = feedback.Feedback()
    answer = {"Ground": (0.1, 1.004, 2.0, "Morning Room"), "Second": (0.3, 5.0, 5.0, "Office")}
    shadow = {"floor": "Second", "room": "Office", "cords": [3.0, 4.0], "costs": {}}
    kept.heard("collar", NOW, "Ground", "Foyer", answer, shadow, None, {"Ground": {"ok": True, "theta": 0.0, "tx": 0.0, "ty": 0.0, "scale": 50.0}})
    assert kept.now["collar"] == {"t": NOW, "said": {"published": FOYER, "shadow": OFFICE, "raw": MORNING}, "at": {
        "shadow": {"floor": "Second", "cords": [3.0, 4.0]}, "raw": {"floor": "Ground", "cords": [50.2, 100.0]}}}
    kept.heard("collar", NOW, "Ground", "Foyer", answer, {**shadow, "cords": None}, None, {})   # a floor without a frame has no plan to be on
    assert "at" not in kept.now["collar"]


def test_a_thing_outside_is_published_as_outside_and_the_models_still_say_theirs():
    kept = feedback.Feedback()
    kept.heard("collar", NOW, None, None, {"Ground": (0.1, 1.0, 1.0, "Morning Room")}, {"floor": "Ground", "room": "Morning Room", "cords": None, "costs": {"Ground": 0.1}}, None)
    assert kept.now["collar"]["said"] == {"published": OUTSIDE, "shadow": MORNING, "raw": MORNING}


# --- Right and wrong ---

@pytest.mark.parametrize(("model", "said", "truth", "floor", "room"), [
    ("published", FOYER, FOYER, True, True),
    ("published", FOYER, MORNING, True, False),
    ("raw", OFFICE, MORNING, False, False),
    ("barometer", GROUND, MORNING, True, None),                          # it names no room
    ("shadow", GROUND, MORNING, True, None),
    ("published", FOYER, GROUND, True, None),                            # a tap on the barometer's own floor
    ("raw", OFFICE, GROUND, False, False),                               # which the room upstairs is not on
    ("published", FOYER, {**GROUND, "none": True}, True, False),         # none of them, but this floor
    ("published", FOYER, {**NOWHERE, "none": True}, None, False),        # none of them, and nobody knows
    ("barometer", GROUND, {**NOWHERE, "none": True}, None, None),
    ("published", OUTSIDE, {**NOWHERE, "none": True}, False, None),      # outside is an answer too, and none is right
    ("published", OUTSIDE, MORNING, False, None),
    ("published", OUTSIDE, OUTSIDE, True, None),
    ("published", FOYER, OUTSIDE, False, False),
    ("raw", MORNING, OUTSIDE, None, None),                               # it cannot say outside
])
def test_a_model_is_judged_on_what_it_said_and_what_the_answer_settles(model, said, truth, floor, room):
    assert feedback.score(model, said, truth) == (floor, room)


def test_the_tally_counts_floors_and_rooms_apart_for_each_model():
    kept = feedback.Feedback()
    kept.add("collar", NOW, DOG, MORNING, NOW)
    kept.add("collar", NOW + 10, {"published": FOYER}, FOYER, NOW + 11)
    none = {"floor_right": 0, "floor_wrong": 0, "room_right": 0, "room_wrong": 0}
    assert kept.tally == {
        "answers": 2, "published": {**none, "floor_right": 2, "room_right": 1, "room_wrong": 1},
        "shadow": {**none, "floor_right": 1, "room_wrong": 1}, "raw": {**none, "floor_right": 1, "room_right": 1},
        "barometer": {"floor_right": 1, "floor_wrong": 0},
        "standard": kept.tally["published"], "tie_breaker": kept.tally["shadow"]}


# --- Keeping them ---

def test_a_second_answer_to_one_display_takes_the_place_of_the_first():
    kept = feedback.Feedback()
    first, _ = kept.add("collar", NOW, DOG, FOYER, NOW + 1)
    second, replaced = kept.add("collar", NOW, DOG, MORNING, NOW + 1)
    assert replaced == first["id"] != second["id"]
    kept.add("phone", NOW, DOG, FOYER, NOW + 1)
    assert [(a["thing"], a["truth"]) for a in kept.answers] == [("collar", MORNING), ("phone", FOYER)]


def test_an_undone_answer_is_gone_from_the_counts():
    kept = feedback.Feedback()
    answer, _ = kept.add("collar", NOW, DOG, MORNING, NOW)
    assert kept.undo(answer["id"]) is True and kept.answers == [] and kept.tally["answers"] == 0
    assert kept.undo(answer["id"]) is False


def test_only_the_newest_are_kept(monkeypatch):
    monkeypatch.setattr(feedback, "KEEP", 3)
    kept = feedback.Feedback()
    for n in range(5):
        kept.add("collar", NOW + n, DOG, FOYER, NOW + n)
    assert [a["shown"] for a in kept.answers] == [NOW + 2, NOW + 3, NOW + 4] and kept.tally["answers"] == 3


@pytest.mark.parametrize("bad", [
    None, 7, {}, {"id": 1}, {"id": "1", "t": 1, "thing": "x", "shown": 1, "truth": FOYER, "said": DOG},
    {"id": 1, "t": 1, "thing": "x", "shown": 1, "truth": None, "said": DOG}, {"id": 1, "t": 1, "thing": "x", "shown": 1, "truth": FOYER, "said": {"published": 3}},
    {"id": 1, "t": 1, "thing": "x", "shown": 1, "truth": {"floor": 3, "room": None}, "said": DOG}])
def test_a_damaged_answer_in_the_store_is_left_out(bad):
    kept = feedback.Feedback()
    good, _ = kept.add("collar", NOW, DOG, MORNING, NOW)
    again = feedback.Feedback()
    again.load([bad, json.loads(json.dumps(good))])
    assert again.answers == [good] and again.tally == kept.tally
    again.load("nonsense")
    assert again.answers == [good]


# --- The shadow's store, counts and cycle ---

@pytest.fixture
def house(tmp_path, monkeypatch):
    """A house with the dog heard a moment ago. -> (hass, the shadow, the clock)."""
    clock = {"t": NOW}
    monkeypatch.setattr(pitterpatter.time, "time", lambda: clock["t"])
    hass = make_hass(tmp_path)
    states = {"person.primrose": {"friendly_name": "Primrose", "entity_picture": "/api/image/p"}, "person.david": {"friendly_name": "David", "entity_picture": "/api/image/d"}}
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [], get=lambda e: types.SimpleNamespace(attributes=states[e], state="home") if e in states else None)
    hass.data["pitterpatter"] = {}
    run(storage.save_layout(hass, json.loads(json.dumps(LAYOUT))))
    runner = shadow.Shadow()
    monkeypatch.setattr(pitterpatter, "_shadow_floor", runner)
    monkeypatch.setattr(pitterpatter, "_last_seen", {})
    run(runner.load(hass))
    _hear(runner, "collar", DOG)
    return hass, runner, clock


def _hear(runner, thing, said, t=NOW):
    runner.feedback.now[thing] = {"t": t, "said": json.loads(json.dumps(said))}


class _Conn:
    def __init__(self, admin=True):
        self.results, self.errors, self.user = [], [], types.SimpleNamespace(is_admin=admin)

    def send_result(self, _id, result=None):
        self.results.append(result)

    def send_error(self, _id, code, message):
        self.errors.append((code, message))


def _ask(hass, command, admin=True, **msg):
    conn = _Conn(admin)
    run(command(hass, conn, {"id": 1, **msg}))
    assert len(conn.results) + len(conn.errors) == 1
    return conn.results[0] if conn.results else conn.errors[0][1]


def _get(hass, admin=True, **msg):
    return _ask(hass, ws.ws_feedback_get, admin, **{"things": [], "classes": [], **msg})


def _tap(hass, row, truth, admin=True, **msg):
    return _ask(hass, ws.ws_feedback_answer, admin, **{"thing": row["thing"], "t": row["t"], "said": row["said"], "truth": truth, "none": False, "model": row["model"], **msg})


def test_the_card_reads_what_each_model_says_with_the_pets_name_and_picture(house):
    hass, _runner, clock = house
    clock["t"] += 4
    got = _get(hass, admin=False, things=["collar"])
    assert got["rows"] == [{"thing": "collar", "name": "Primrose", "via": None, "person": None, "speaks": False, "word": None, "picture": "/api/image/p", "class": "dog",
                            "t": NOW, "age": 4.0, "fresh": True, "said": DOG, "at": None, "model": None, "why": None}]
    assert got["floors"] == [{"name": "Ground", "level": 0, "rooms": ["Foyer", "Morning Room"]}, {"name": "Second", "level": 1, "rooms": ["Office"]}]
    assert got["tally"]["answers"] == 0


def _says(hass, entity_id, state="x", **attributes):
    """What PitterPatter's own entity says of a person."""
    before, st = hass.states.get, types.SimpleNamespace(attributes=attributes, state=state)
    hass.states.get = lambda e: st if e == entity_id else before(e)


def _lay(hass, **change):
    run(storage.save_layout(hass, json.loads(json.dumps({**LAYOUT, **change}))))


def _lines(got):
    return [(r["name"], r["thing"], r["speaks"]) for r in got["rows"]]


def test_a_person_has_a_line_for_each_thing_that_can_stand_for_them(house):
    hass, runner, _clock = house
    _hear(runner, "watch", {"published": OFFICE}, NOW - 2)
    _hear(runner, "phone", {"published": FOYER, "raw": OFFICE}, NOW - 5)
    _says(hass, "sensor.david_pitterpatter_person_location", via="watch", source="ble", presence="here")
    got = _get(hass, things=["person.david"])
    assert _lines(got) == [("David", "phone", False), ("David", "watch", True)], "in the order of their names, whoever speaks"
    assert [(r["person"], r["picture"], r["said"], r["fresh"]) for r in got["rows"]] == [
        ("person.david", "/api/image/d", {"published": FOYER, "raw": OFFICE}, True), ("person.david", "/api/image/d", {"published": OFFICE}, True)]


def test_an_answer_on_a_persons_line_is_about_that_thing(house):
    """The phone on its charger and the watch on the wrist are in two places, and both answers are right."""
    hass, runner, _clock = house
    _hear(runner, "phone", {"published": FOYER})
    _hear(runner, "watch", {"published": OFFICE})
    phone, watch = _get(hass, things=["person.david"])["rows"]
    _tap(hass, phone, FOYER)
    _tap(hass, watch, OFFICE)
    assert [(a["thing"], a["truth"]["room"]) for a in runner.feedback.answers] == [("phone", "Foyer"), ("watch", "Office")]


@pytest.mark.parametrize("tracker, word", [("not_home", "away"), ("Work", "away"), ("home", "not heard"),   # home by GPS or the Wi-Fi
                                          ("unknown", "not heard"), ("unavailable", "not heard"), (None, "not heard")])
def test_someone_out_is_not_read_through_the_luggage_they_left(house, tracker, word):
    """Michelle was away on 2026-12-30, and the card had her in the Master Bedroom: her luggage's place."""
    hass, runner, _clock = house
    _lay(hass, thing_classes={**LAYOUT["thing_classes"], "luggage": "luggage"}, thing_owners={**LAYOUT["thing_owners"], "luggage": "person.david"})
    _hear(runner, "luggage", {"published": OFFICE})
    _hear(runner, "phone", {"published": FOYER}, NOW - 5 * 3600)
    if tracker:
        _says(hass, "device_tracker.david_pitterpatter", tracker)
    (row,) = _get(hass, things=["person.david"])["rows"]
    assert (row["name"], row["thing"], row["word"], row["said"], row["fresh"], row["speaks"]) == ("David", None, word, {}, False, False)
    assert [r["thing"] for r in _get(hass, things=["person.david"], classes=["luggage"])["rows"]] == [None, "luggage"], "by its class it is itself"


def test_a_thing_heard_but_not_placed_keeps_its_line(house, monkeypatch):
    """One proxy still hears it: too few to say where, and no reason to call it away."""
    hass, runner, _clock = house
    _hear(runner, "phone", {"published": FOYER}, NOW - 5 * 3600)
    for unheard, word, age in ((3, "not placed", 5 * 3600), (600, "not heard", 600)):   # each time is the one its word is about
        monkeypatch.setattr(pitterpatter, "_last_seen", {"phone": {"updated": NOW - unheard}})
        (row,) = _get(hass, things=["person.david"])["rows"]
        assert (row["thing"], row["fresh"], row["word"], row["age"]) == ("phone", False, word, age)


def test_a_thing_heard_and_not_placed_since_the_start_has_its_line(house, monkeypatch):
    hass, _runner, _clock = house
    monkeypatch.setattr(pitterpatter, "_last_seen", {"phone": {"updated": NOW - 3}})
    (row,) = _get(hass, things=["person.david"], classes=["phone"])["rows"]
    assert (row["thing"], row["fresh"], row["word"], row["age"], row["said"]) == ("phone", False, "not placed", None, {})


def test_a_thing_stands_for_its_owner_as_the_engine_has_it(house):
    """By the thing's own setting before its class."""
    hass, runner, _clock = house
    _lay(hass, thing_classes={**LAYOUT["thing_classes"], "buds": "headphones"}, thing_owners={**LAYOUT["thing_owners"], "buds": "person.david"},
         thing_locates_owner={"buds": True, "watch": False})
    for thing in ("buds", "phone", "watch"):
        _hear(runner, thing, {"published": FOYER})
    assert [r["thing"] for r in _get(hass, things=["person.david"])["rows"]] == ["buds", "phone"]


@pytest.mark.parametrize("things", [["person.david"], ["person.david", "watch"], ["watch", "person.david"]])
def test_a_thing_under_its_person_is_not_shown_again(house, things):
    """David was on the card twice on 2026-12-30: through his phone, and as his watch by its class."""
    hass, runner, _clock = house
    _lay(hass, thing_classes={**LAYOUT["thing_classes"], "spare": "phone", "old": "phone"}, thing_owners={**LAYOUT["thing_owners"], "old": "person.david"})
    for thing in ("phone", "watch", "spare"):
        _hear(runner, thing, {"published": FOYER})
    _hear(runner, "old", {"published": FOYER}, NOW - 5 * 3600)   # nor is the one that is too long unheard to be a line
    got = _get(hass, things=things, classes=["phone", "watch"])["rows"]
    assert [(r["name"], r["thing"]) for r in got] == [("David", "phone"), ("David", "watch"), ("spare", "spare")]
    assert [r["thing"] for r in _get(hass, classes=["phone", "watch"])["rows"]] == ["old", "phone", "spare", "watch"], "without the person each is itself"


@pytest.mark.parametrize("owners, thing", [({"phone": "person.david", "watch": "person.primrose"}, "phone"), ({"watch": "person.primrose"}, None)])
def test_a_person_is_not_read_through_a_thing_that_is_no_longer_theirs(house, owners, thing):
    """An answer is kept as the truth about a person, so it must not be another's."""
    hass, runner, _clock = house
    _hear(runner, "phone", {"published": FOYER}, NOW - 5)
    _hear(runner, "watch", {"published": OFFICE})
    _says(hass, "sensor.david_pitterpatter_person_location", via="watch", source="ble", presence="here")   # from the cycle before
    _lay(hass, thing_owners=owners)
    (row,) = _get(hass, things=["person.david"])["rows"]
    assert (row["thing"], row["name"], bool(row["said"]), row["speaks"]) == (thing, "David", thing is not None, False)


@pytest.mark.parametrize("stale, age, fresh", [(600, 299, True), (600, 301, False), (45, 46, False)])
def test_a_card_offers_no_answer_that_would_be_refused(house, stale, age, fresh):
    hass, _runner, clock = house
    run(storage.save_layout(hass, json.loads(json.dumps({**LAYOUT, "tuning": {**LAYOUT["tuning"], "stale_after_secs": stale}}))))
    t = _get(hass, things=["collar"])["rows"][0]["t"]
    clock["t"] = t + age
    row = _get(hass, things=["collar"])["rows"][0]
    assert row["fresh"] is fresh
    if fresh:
        assert _tap(hass, row, MORNING)["id"]


def test_classes_take_the_things_heard_and_a_thing_is_there_once(house):
    hass, runner, _clock = house
    _hear(runner, "phone", {"published": FOYER})
    rows = _get(hass, things=["collar"], classes=["paw", "phone"])["rows"]
    assert [r["thing"] for r in rows] == ["collar", "phone"]
    assert rows[1]["picture"] == "/pitterpatter/phone.png" and rows[1]["via"] is None


def test_a_thing_not_heard_lately_is_not_fresh_and_one_never_heard_says_nothing(house):
    hass, _runner, clock = house
    clock["t"] += 121
    rows = _get(hass, things=["collar", "keys", "person.nobody"])["rows"]
    assert [(r["fresh"], r["age"]) for r in rows] == [(False, 121.0), (False, None), (False, None)]
    assert rows[1]["said"] == rows[2]["said"] == {}


def test_the_answer_holds_what_was_on_screen_when_a_model_changes_before_the_tap(house):
    hass, runner, clock = house
    (row,) = _get(hass, things=["collar"])["rows"]
    row = json.loads(json.dumps(row))
    clock["t"] += 10
    _hear(runner, "collar", {**DOG, "published": MORNING, "raw": OFFICE}, NOW + 10)
    got = _tap(hass, row, MORNING)
    (kept,) = runner.feedback.answers
    assert kept["said"] == DOG and kept["truth"] == {**MORNING, "none": False} and kept["shown"] == NOW and kept["id"] == got["id"]
    assert got["tally"]["raw"]["room_right"] == 1 and got["tally"]["published"]["room_wrong"] == 1


def test_an_answer_is_stored_counted_apart_and_survives_a_restart(house):
    hass, runner, _clock = house
    (row,) = _get(hass, things=["collar"])["rows"]
    number = _tap(hass, row, MORNING)["id"]
    counts = runner.answers.counts()
    assert not any(counts.values()), "no answer to a disagreement, no barometer's and no pin"
    again = shadow.Shadow()
    run(again.load(hass))
    assert [a["id"] for a in again.feedback.answers] == [number]
    assert again.feedback.answers == runner.feedback.answers and again.feedback.tally == runner.feedback.tally


def test_the_counts_sensor_has_the_cards_tally(house, monkeypatch):
    hass, runner, _clock = house
    _tap(hass, _get(hass, things=["collar"])["rows"][0], MORNING)
    shown = []
    monkeypatch.setattr(pitterpatter, "update_pitterpatter_sensor_state", lambda _h, _e, state, attrs: shown.append((state, attrs)))
    runner.show(hass)
    assert shown[0][0] == 0 and shown[0][1]["card"] == runner.feedback.tally


def test_undo_takes_it_back_from_the_store_too(house):
    hass, runner, _clock = house
    got = _tap(hass, _get(hass, things=["collar"])["rows"][0], MORNING)
    assert _ask(hass, ws.ws_feedback_undo, answer=got["id"])["tally"]["answers"] == 0
    assert run(storage.load_shadow(hass))["card"] == []
    assert "not kept" in _ask(hass, ws.ws_feedback_undo, answer=got["id"])


def test_an_undo_before_the_store_is_read_reaches_what_is_in_it(house, monkeypatch):
    """The page outlives a restart of Home Assistant."""
    hass, runner, _clock = house
    got = _tap(hass, _get(hass, things=["collar"])["rows"][0], MORNING)
    _hear(runner, "phone", {"published": OFFICE})
    other = _tap(hass, _get(hass, things=["phone"])["rows"][0], OFFICE)
    run(runner.answered(hass, "collar", "neither"))
    fresh = shadow.Shadow()
    monkeypatch.setattr(pitterpatter, "_shadow_floor", fresh)
    assert _ask(hass, ws.ws_feedback_undo, answer=got["id"])["tally"]["answers"] == 0
    run(fresh.load(hass))
    stored = run(storage.load_shadow(hass))
    assert [a["id"] for a in fresh.feedback.answers] == [a["id"] for a in stored["card"]] == [other["id"]]
    assert stored["answers"] == runner.answers.stored()["answers"], "the undo did not write over what was not read"


def test_an_undo_that_could_not_be_saved_is_saved_at_the_unload(house, monkeypatch):
    """Also when it was the only thing there was to keep."""
    hass, runner, _clock = house
    got = _tap(hass, _get(hass, things=["collar"])["rows"][0], MORNING)

    async def full(_hass, _data):
        raise OSError("no space left")
    with monkeypatch.context() as m:
        m.setattr(shadow, "save_shadow", full)
        _ask(hass, ws.ws_feedback_undo, answer=got["id"])
    assert len(run(storage.load_shadow(hass))["card"]) == 1
    run(runner.close(hass))
    assert run(storage.load_shadow(hass))["card"] == []


def _on_disk(hass, path, monkeypatch):
    """Give the shadow's store a file, written as Home Assistant's does: one at a time, and the newest data whoever's turn it is.
    -> what may hold it up: {"full": the disk is, "wait": a coroutine function run before each write}."""
    store, disk, queue, turn = storage._shadow_store(hass), {"full": False, "wait": None}, {}, asyncio.Lock()

    async def save(data):
        queue["data"] = data
        async with turn:
            if (newest := queue.pop("data", None)) is None:
                return
            if disk["wait"]:
                await disk["wait"]()
            if not disk["full"]:   # else it is logged, and it returns as if all were well
                path.write_text(json.dumps({"data": newest}))

    async def load():
        return json.loads(path.read_text())["data"] if path.exists() else None

    monkeypatch.setattr(store, "path", str(path), raising=False)
    monkeypatch.setattr(store, "async_save", save)
    monkeypatch.setattr(store, "async_load", load)
    return disk


def test_an_undo_that_home_assistant_only_logged_as_not_written_is_saved_at_the_unload(house, tmp_path, monkeypatch, caplog):
    """Some releases log a full disk and return."""
    hass, runner, _clock = house
    disk = _on_disk(hass, tmp_path / "shadow.json", monkeypatch)
    got = _tap(hass, _get(hass, things=["collar"])["rows"][0], MORNING)
    disk["full"] = True
    _ask(hass, ws.ws_feedback_undo, answer=got["id"])
    assert "Could not save" in caplog.text and len(run(storage.load_shadow(hass))["card"]) == 1
    disk["full"] = False
    run(runner.close(hass))
    assert run(storage.load_shadow(hass))["card"] == []


def test_two_saves_at_once_are_both_kept_and_neither_is_called_a_failure(house, tmp_path, monkeypatch, caplog):
    hass, runner, _clock = house
    disk = _on_disk(hass, tmp_path / "shadow.json", monkeypatch)
    disk["wait"] = lambda: asyncio.sleep(0)
    said = {"published": {"floor": "Ground", "room": "Foyer"}}

    async def both():
        await asyncio.gather(*(runner.tapped(hass, "collar", shown, said, MORNING) for shown in (NOW, NOW + 1, NOW + 2)))
    run(both())
    assert len(run(storage.load_shadow(hass))["card"]) == 3 and not runner._unsaved
    assert "Could not save" not in caplog.text


def test_a_save_while_home_assistant_stops_is_not_called_a_failure(house, tmp_path, monkeypatch, caplog):
    """Its store writes that one last of all."""
    hass, runner, _clock = house
    disk = _on_disk(hass, tmp_path / "shadow.json", monkeypatch)
    disk["full"] = True   # nothing is written yet
    monkeypatch.setattr(hass, "is_stopping", True, raising=False)
    run(runner.tapped(hass, "collar", NOW, {"published": {"floor": "Ground", "room": "Foyer"}}, MORNING))
    assert "Could not save" not in caplog.text


@pytest.mark.parametrize("change", [{"tuning": {}}, {"thing_classes": {"collar": "keys"}}])
def test_a_shadow_no_longer_there_says_nothing_on_the_card(house, change):
    """Also for a thing that no cycle has placed since the setting changed."""
    hass, _runner, _clock = house
    run(storage.save_layout(hass, json.loads(json.dumps({**LAYOUT, **change}))))
    assert _get(hass, things=["collar"])["rows"][0]["said"] == {"published": FOYER, "barometer": GROUND}


def test_before_there_is_a_plan_the_card_is_empty(house, monkeypatch):
    hass, runner, _clock = house
    runner.forget("collar")
    monkeypatch.setattr(ws, "get_layout", lambda _hass: [])
    got = _get(hass, things=["collar"], classes=["dog"])
    assert got["floors"] == [] and got["rows"][0]["said"] == {}


def test_a_stored_place_without_its_room_is_left_out():
    """What the store has is not all this module's: a damaged answer must not take the others with it."""
    good = {"id": 1, "t": NOW, "thing": "collar", "shown": NOW, "truth": {**FOYER, "none": False}, "said": {"published": FOYER}}
    kept = feedback.Feedback()
    kept.load([{**good, "id": 2, "shown": 5.0, "said": {"published": {"floor": "Ground"}}}, good])
    assert kept.answers == [good] and kept.tally["published"]["room_right"] == 1


@pytest.mark.parametrize("command", [ws.ws_feedback_answer, ws.ws_feedback_undo])
def test_only_an_administrator_answers(house, command):
    hass, runner, _clock = house
    row = _get(hass, admin=False, things=["collar"])["rows"][0]
    with pytest.raises(Unauthorized):
        _ask(hass, command, admin=False, thing="collar", t=row["t"], said=row["said"], truth=MORNING, none=False, answer=1)
    assert runner.feedback.answers == []


@pytest.mark.parametrize(("change", "why"), [
    ({"t": NOW - 400}, "Look again"), ({"t": NOW + 400}, "Look again"), ({"t": float("nan")}, "Look again"), ({"thing": "nobody"}, "does not track"),
    ({"said": {}}, "nothing"), ({"said": {"gps": FOYER}}, "nothing"), ({"said": {"published": {"floor": "Attic", "room": None}}}, "plan"),
    ({"said": {"published": {"floor": "Ground", "room": ["x"]}}}, "nothing"),
    ({"truth": {"floor": "Attic", "room": None}}, "plan"), ({"truth": {"floor": "Second", "room": "Foyer"}}, "plan"), ({"truth": {"floor": None, "room": "Foyer"}}, "plan"),
    ({"truth": NOWHERE}, "nothing"),
])
def test_what_makes_no_sense_is_refused(house, change, why):
    hass, runner, _clock = house
    row = _get(hass, things=["collar"])["rows"][0]
    assert why in _tap(hass, row, **{"truth": MORNING, **change})
    assert runner.feedback.answers == []


def test_none_of_them_may_leave_the_place_unknown_or_name_it(house):
    hass, runner, _clock = house
    row = _get(hass, things=["collar"])["rows"][0]
    _tap(hass, row, NOWHERE, none=True)
    assert runner.feedback.answers[0]["truth"] == {**NOWHERE, "none": True}
    _tap(hass, row, {"floor": "Outside", "room": None}, none=True)
    assert [a["truth"] for a in runner.feedback.answers] == [{**OUTSIDE, "none": True}], "the same display: a change of mind"


def test_a_room_that_is_on_screen_but_not_on_the_plan_can_be_tapped(house):
    """What was published is what it was, whatever the plan calls the room by now."""
    hass, runner, _clock = house
    _hear(runner, "collar", {"published": {"floor": "Ground", "room": "Hall"}})
    _tap(hass, _get(hass, things=["collar"])["rows"][0], {"floor": "Ground", "room": "Hall"})
    assert len(runner.feedback.answers) == 1


def test_each_answer_is_a_line_of_the_election_log_that_its_readers_pass_over(house, tmp_path):
    hass, _runner, _clock = house
    row = _get(hass, things=["collar"])["rows"][0]
    first = _tap(hass, row, FOYER)["id"]
    second = _tap(hass, row, MORNING)["id"]
    _ask(hass, ws.ws_feedback_undo, answer=second)
    log = election_log.get(hass)
    assert run(log.flush(24, now=NOW)) == 4
    lines = list(election_log.iter_rows(log.dirpath))
    assert [line["t"] for line in lines] == [NOW] * 4 and not any("ent" in line for line in lines)
    assert lines[0]["answer"] == {"id": first, "thing": "collar", "shown": NOW, "truth": {**FOYER, "none": False}, "said": DOG}
    assert [line["answer"] for line in lines[1:]] == [{"undo": first}, {**lines[0]["answer"], "id": second, "truth": {**MORNING, "none": False}}, {"undo": second}]
    from pitterpatter import api, replay
    assert list(api.PitterPatterApi.log_rows(types.SimpleNamespace(_hass=hass), 0)) == [] and replay.load_rows(log.dirpath, 1, NOW) == []


def test_a_thing_forgotten_says_nothing_any_more(house):
    _hass, runner, _clock = house
    runner.forget("collar")
    assert runner.feedback.now == {}


def test_publish_hands_the_card_the_models_and_only_whats_published_with_the_shadow_off():
    hass, state, runner = make_hass(), engine_state.EngineState(), shadow.Shadow()
    runner.show_card(state, "collar", NOW, "Ground", "Foyer", None, None)
    assert runner.feedback.now["collar"]["said"] == {"published": FOYER}
    runner.enter(state, "collar", "Ground")
    own = state.shadow["collar"]
    own.room, own.answer, runner.model = "Foyer", {"Ground": (0.1, 1.0, 1.0, "Morning Room")}, object()
    runner.show_card(state, "collar", NOW, "Ground", "Foyer", runner.publish(hass, state, "collar", "Ground", "Foyer"), {"floor": "Ground"})
    assert runner.feedback.now["collar"]["said"] == DOG


def test_a_page_from_before_the_fit_model_cannot_answer(house):
    """It does not say which model it showed as the published one, and could be counted the wrong way round: the thing may have been
    on another model when the page was drawn."""
    hass, _runner, _clock = house
    row = _get(hass, things=["collar"])["rows"][0]
    truth = row["said"]["published"]
    old = {"thing": row["thing"], "t": row["t"], "said": row["said"], "truth": truth, "none": False}
    layout = pitterpatter.get_layout(hass)
    for models in ({row["thing"]: "3d"}, {}):
        layout["thing_fit_models"] = models
        assert "Reload" in _ask(hass, ws.ws_feedback_answer, True, **old)
        assert "id" in _tap(hass, row, truth)

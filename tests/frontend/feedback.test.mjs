// The card that asks which model is right: equal answers are one button, and a tap sends what was on screen.
import test from "node:test";
import assert from "node:assert/strict";
import { answers, answerMessage, noneMessage, placeText, tallyLine, ago } from "../../custom_components/sextant/frontend/sextant-feedback.js";

const FOYER = { floor: "Ground", room: "Foyer" }, MORNING = { floor: "Ground", room: "Morning Room" }, OFFICE = { floor: "Second", room: "Office" };
const GROUND = { floor: "Ground", room: null }, OUTSIDE = { floor: "Outside", room: null };
const seen = (said) => answers(said).map((a) => [a.label, a.models]);

test("each distinct answer is one button, with the models that give it", () => {
  assert.deepEqual(seen({ published: FOYER, shadow: MORNING, raw: MORNING }), [["Foyer", "published"], ["Morning Room", "tie-breaker, 3D"]]);
});

test("all agreeing is still one button", () => {
  assert.deepEqual(seen({ published: FOYER, shadow: FOYER, raw: FOYER }), [["Foyer", "published, tie-breaker, 3D"]]);
  assert.deepEqual(seen({ published: FOYER }), [["Foyer", "published"]]);
});

test("the floor is named only when the answers are on different ones", () => {
  assert.deepEqual(seen({ published: FOYER, raw: OFFICE }), [["Foyer, Ground", "published"], ["Office, Second", "3D"]]);
  assert.deepEqual(seen({ published: OUTSIDE, raw: OFFICE }), [["Outside", "published"], ["Office, Second", "3D"]]);
});

test("the barometer joins every answer on its floor, and has a button of its own on another", () => {
  assert.deepEqual(seen({ published: FOYER, raw: MORNING, barometer: GROUND }), [["Foyer", "published, barometer"], ["Morning Room", "3D, barometer"]]);
  assert.deepEqual(seen({ published: OFFICE, barometer: GROUND }), [["Office, Second", "published"], ["Ground", "barometer"]]);
});

test("a model that names no room does not pass for one that does", () => {
  assert.deepEqual(seen({ published: GROUND, raw: MORNING }), [["Ground", "published"], ["Morning Room", "3D"]]);
});

test("rooms of one name on two floors are two answers", () => {
  assert.deepEqual(seen({ published: { floor: "Ground", room: "Hall" }, raw: { floor: "Second", room: "Hall" } }), [["Hall, Ground", "published"], ["Hall, Second", "3D"]]);
});

test("nothing said is no button", () => assert.deepEqual(answers({}), []));

test("a tap sends the row as it was drawn, whatever has come since", () => {
  const row = { thing: "collar", t: 1000.5, said: { published: FOYER, raw: MORNING } };
  const drawn = answers(row.said)[1];
  const msg = answerMessage(row, drawn.place);
  const next = { ...row, t: 1010.5, said: { published: OFFICE } };   // what the next reading brings
  assert.ok(next);
  assert.deepEqual(msg, { type: "sextant/feedback/answer", thing: "collar", t: 1000.5, said: { published: FOYER, raw: MORNING }, truth: MORNING, none: false });
});

test("none of them, with a place or without", () => {
  const row = { thing: "collar", t: 5, said: { published: FOYER } };
  assert.deepEqual(noneMessage(row, "", ""), { type: "sextant/feedback/answer", thing: "collar", t: 5, said: row.said, truth: { floor: null, room: null }, none: true });
  assert.deepEqual(noneMessage(row, "Second", "Office").truth, OFFICE);
  assert.deepEqual(noneMessage(row, "Second", "").truth, { floor: "Second", room: null });
});

test("what was kept, in words", () => {
  assert.equal(placeText({ floor: null, room: null }), "none of them, place unknown");
  assert.equal(placeText(GROUND), "Ground");
  assert.equal(placeText(MORNING), "Morning Room");
});

test("the tally: each model's rooms and floors, and nothing for one that was never judged", () => {
  const none = { floor_right: 0, floor_wrong: 0, room_right: 0, room_wrong: 0 };
  assert.equal(tallyLine({ answers: 0, published: none, shadow: none, raw: none, barometer: { floor_right: 0, floor_wrong: 0 } }), "");
  assert.equal(tallyLine({ answers: 1, published: { ...none, room_wrong: 1 }, shadow: none, raw: none, barometer: { floor_right: 0, floor_wrong: 0 } }), "1 answer. Right so far: published 0 of 1 rooms");
  assert.equal(tallyLine({ answers: 12, published: { floor_right: 11, floor_wrong: 1, room_right: 7, room_wrong: 3 }, shadow: none,
    raw: { ...none, room_right: 9, room_wrong: 1 }, barometer: { floor_right: 5, floor_wrong: 0 } }),
  "12 answers. Right so far: published 7 of 10 rooms, 11 of 12 floors; 3D 9 of 10 rooms; barometer 5 of 5 floors");
});

test("how long ago", () => assert.deepEqual([4, 90, 3600 * 5, null].map(ago), ["4 s", "2 min", "5 h", ""]));

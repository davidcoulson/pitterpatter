// The card that asks which model is right: equal answers are one button, and a tap sends what was on screen.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { answers, answerMessage, noneMessage, placeText, tallyLine, ago, shownGroups, emptyText, deviceName, who, otherModels, fittedBy } from "../../custom_components/pitterpatter/frontend/pitterpatter-feedback.js";

const FOYER = { floor: "Ground", room: "Foyer" }, MORNING = { floor: "Ground", room: "Morning Room" }, OFFICE = { floor: "Second", room: "Office" };
const GROUND = { floor: "Ground", room: null }, OUTSIDE = { floor: "Outside", room: null };
const seen = (said) => answers(said).map((a) => [a.label, a.models]);

test("each distinct answer is one button, with the models that give it", () => {
  assert.deepEqual(seen({ published: FOYER, shadow: MORNING, raw: MORNING }), [["Foyer", "standard (published)"], ["Morning Room", "3D fit, raw 3D"]]);
});

test("all agreeing is still one button", () => {
  assert.deepEqual(seen({ published: FOYER, shadow: FOYER, raw: FOYER }), [["Foyer", "standard (published), 3D fit, raw 3D"]]);
  assert.deepEqual(seen({ published: FOYER }), [["Foyer", "standard (published)"]]);
});

test("the floor is named only when the answers are on different ones", () => {
  assert.deepEqual(seen({ published: FOYER, raw: OFFICE }), [["Foyer, Ground", "standard (published)"], ["Office, Second", "raw 3D"]]);
  assert.deepEqual(seen({ published: OUTSIDE, raw: OFFICE }), [["Outside", "standard (published)"], ["Office, Second", "raw 3D"]]);
});

test("the barometer joins every answer on its floor, and has a button of its own on another", () => {
  assert.deepEqual(seen({ published: FOYER, raw: MORNING, barometer: GROUND }), [["Foyer", "standard (published), barometer"], ["Morning Room", "raw 3D, barometer"]]);
  assert.deepEqual(seen({ published: OFFICE, barometer: GROUND }), [["Office, Second", "standard (published)"], ["Ground", "barometer"]]);
});

test("a model that names no room does not pass for one that does", () => {
  assert.deepEqual(seen({ published: GROUND, raw: MORNING }), [["Ground", "standard (published)"], ["Morning Room", "raw 3D"]]);
});

test("rooms of one name on two floors are two answers", () => {
  assert.deepEqual(seen({ published: { floor: "Ground", room: "Hall" }, raw: { floor: "Second", room: "Hall" } }), [["Hall, Ground", "standard (published)"], ["Hall, Second", "raw 3D"]]);
});

// The action pitterpatter.ask_where groups them in Python (test_ask_where.py), from the same table.
for (const { case: name, said, answers: want } of JSON.parse(readFileSync(new URL("../feedback_answers.json", import.meta.url)))) test(`as the action groups them: ${name}`, () => {
  const place = ([floor, room]) => ({ floor, room }), names = { published: "standard (published)", shadow: "3D fit", raw: "raw 3D", barometer: "barometer" };
  assert.deepEqual(answers(Object.fromEntries(Object.entries(said).map(([model, at]) => [model, place(at)]))),
    want.map(([label, at, models]) => ({ place: place(at), models: models.map((m) => names[m]).join(", "), label })));
});

test("nothing said is no button", () => assert.deepEqual(answers({}), []));

test("an answer is the row as it was read, with the true place", () => {
  const row = { thing: "collar", t: 1000.5, said: { published: FOYER, raw: MORNING }, name: "Primrose" };
  assert.deepEqual(answerMessage(row, answers(row.said)[1].place), { type: "pitterpatter/feedback/answer", thing: "collar", t: 1000.5, said: { published: FOYER, raw: MORNING }, truth: MORNING, none: false });
});

test("none of them, with a place or without", () => {
  const row = { thing: "collar", t: 5, said: { published: FOYER } };
  assert.deepEqual(noneMessage(row, "", ""), { type: "pitterpatter/feedback/answer", thing: "collar", t: 5, said: row.said, truth: { floor: null, room: null }, none: true });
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
  assert.equal(tallyLine({ answers: 0, standard: none, tie_breaker: none, raw: none, barometer: { floor_right: 0, floor_wrong: 0 } }), "");
  assert.equal(tallyLine({ answers: 1, standard: { ...none, room_wrong: 1 }, tie_breaker: none, raw: none, barometer: { floor_right: 0, floor_wrong: 0 } }), "1 answer. Right so far: standard 0 of 1 rooms");
  assert.equal(tallyLine({ answers: 12, standard: { floor_right: 11, floor_wrong: 1, room_right: 7, room_wrong: 3 }, tie_breaker: none,
    raw: { ...none, room_right: 9, room_wrong: 1 }, barometer: { floor_right: 5, floor_wrong: 0 } }),
  "12 answers. Right so far: standard 7 of 10 rooms, 11 of 12 floors; raw 3D 9 of 10 rooms; barometer 5 of 5 floors");
});

test("how long ago", () => assert.deepEqual([4, 90, 3600 * 5, null].map(ago), ["4 s", "2 min", "5 h", ""]));

const DOG = { thing: "collar", name: "Primrose", via: null, said: { published: FOYER, raw: MORNING } };
const DAVID = { thing: "watch", person: "person.david", name: "David", via: "David's Watch", said: { published: OFFICE, shadow: OFFICE } };
const PHONE = { ...DAVID, thing: "phone", via: "iPhone of David" };
const CAT = { thing: "fry", name: "Fry", via: null, said: { published: FOYER, raw: FOYER, barometer: GROUND } };
const shown = (rows, filter) => shownGroups(rows, { search: "", disagreeing: false, picking: null, ...filter });
const named = (filter) => shown([DOG, DAVID, CAT], filter).map((g) => g.lines[0].name);

test("the lines of one person are one row, where the first of them is", () => {
  const rows = [PHONE, DAVID, DOG, { thing: null, person: "person.eve", name: "Eve", said: {} }];
  assert.deepEqual(shown(rows).map((g) => [g.key, g.lines.map((r) => r.thing)]), [["person.david", ["phone", "watch"]], ["collar", ["collar"]], ["person.eve", [null]]]);
});

test("a person's row is found by any of their things, and stays whole", () => {
  const all = (filter) => shown([PHONE, DAVID, DOG], filter).map((g) => g.lines.map((r) => r.thing));
  assert.deepEqual(all({ search: "watch" }), [["phone", "watch"]]);
  assert.deepEqual(all({ search: "iphone" }), [["phone", "watch"]]);
  const apart = { ...PHONE, said: { published: FOYER, raw: OFFICE } };
  assert.deepEqual(shown([apart, DAVID, CAT], { disagreeing: true }).map((g) => g.lines.map((r) => r.thing)), [["phone", "watch"]]);
  assert.deepEqual(shown([PHONE, DAVID], { disagreeing: true }), [], "two things in two places are no disagreement of the models");
  assert.equal(shown([PHONE, DAVID], { search: "nobody", picking: "watch" })[0].lines.length, 2);
});

test("a thing under its person goes without the person's name", () => {
  const short = (via, name = "David Smith") => deviceName({ name, via });
  assert.deepEqual([short("David's Watch"), short("david smith\u2019s iPhone"), short("iPhone"), short("Davida's Watch")], ["Watch", "iPhone", "iPhone", "Davida's Watch"]);
  assert.equal(who(DAVID), "David, Watch");
  assert.equal(who(DOG), "Primrose");
});

test("the search finds a part of the name, or of the device beside it, whatever the case", () => {
  assert.deepEqual(named({}), ["Primrose", "David", "Fry"]);
  assert.deepEqual(named({ search: "r" }), ["Primrose", "Fry"]);
  assert.deepEqual(named({ search: " PRIM " }), ["Primrose"]);
  assert.deepEqual(named({ search: "watch" }), ["David"]);
  assert.deepEqual(named({ search: "collar" }), [], "not by what is not on the card");
});

test("disagreeing only: more than one button, so a barometer on the floor of an answer is none", () => {
  assert.deepEqual(named({ disagreeing: true }), ["Primrose"]);
  assert.equal(shown([{ ...CAT, said: { published: OFFICE, barometer: GROUND } }, { ...DOG, said: {} }], { disagreeing: true }).length, 1);
});

test("both together", () => {
  assert.deepEqual(named({ search: "prim", disagreeing: true }), ["Primrose"]);
  assert.deepEqual(named({ search: "fry", disagreeing: true }), []);
});

test("the row with an open picker stays, in its place", () => {
  assert.deepEqual(named({ search: "prim", disagreeing: true, picking: "fry" }), ["Primrose", "Fry"]);
  assert.deepEqual(named({ search: "nobody", picking: "watch" }), ["David"]);
});

test("why nothing is there", () => {
  assert.equal(emptyText(" zz ", false), "Nothing here matches \u201czz\u201d.");
  assert.equal(emptyText("", true), "Nothing here disagrees right now.");
  assert.equal(emptyText("fry", true), "Nothing that matches \u201cfry\u201d disagrees right now.");
});

test("a model differs by its floor, or by a room when it has one", () => {
  const FOYERS = { floor: "Ground", room: "Foyer" };
  const differs = (raw, published = FOYERS) => otherModels({ published, raw })[0].differs;
  assert.deepEqual([differs(FOYERS), differs({ floor: "Ground", room: null }), differs({ floor: "Ground", room: "Office" }), differs({ floor: "Second", room: null })], [false, false, true, true]);
  assert.equal(differs(FOYERS, { floor: "Outside", room: null }), true);
  assert.deepEqual(otherModels({ published: FOYERS, barometer: { floor: "Ground", room: null }, shadow: FOYERS }).map((m) => [m.label, m.text]), [["3D fit", "Ground \u00b7 Foyer"], ["Barometer", "Ground"]]);
  assert.deepEqual([otherModels(undefined), otherModels({})], [[], []]);
});

test("a room its position is not in is held, and the row says which room that is", () => {
  const room = (entity_id, x, more = {}) => ({ entity_id, cords: [[x, 0], [x + 100, 0], [x + 100, 100], [x, 100]].map(([px, y]) => ({ x: px, y })), ...more });
  const layout = { floor: [{ name: "Ground", zones: [room("Foyer", 0), room("Stairs", 200, { no_go: true }), room("Morning Room", 100), room("Nook", 60)] }, { name: "Second", zones: [room("Office", 0)] }] };
  const text = (x, { floor = "Ground", said = FOYER, plan = layout } = {}) => otherModels({ published: MORNING, shadow: said }, null, { shadow: { floor, cords: [x, 50] } }, plan)[0].text;
  assert.equal(text(150), "Ground \u00b7 Foyer (held), position in Morning Room");
  assert.equal(text(50), "Ground \u00b7 Foyer");
  assert.equal(text(80), "Ground \u00b7 Foyer", "in two rooms that overlap, and one is its own");
  for (const x of [250, 900]) assert.equal(text(x), "Ground \u00b7 Foyer", "in no room: a no-go zone, and off the plan");
  const closet = { floor: [{ name: "Ground", zones: [...layout.floor[0].zones, room("Closet", 140, { no_go: true })] }] };
  assert.equal(text(150, { plan: closet }), "Ground \u00b7 Foyer", "in a no-go zone drawn over a room");
  const renamed = { floor: [{ name: "Ground", zones: [room("Hall", 0), room("Morning Room", 100)] }] };
  assert.equal(text(50, { plan: renamed }), "Ground \u00b7 Foyer", "its room was renamed since it answered");
  assert.equal(text(150, { said: GROUND }), "Ground");
  assert.equal(text(50, { floor: "Second" }), "Ground \u00b7 Foyer", "a mark on another floor says nothing of this room");
  for (const plan of [null, {}, { floor: [{ name: "Ground" }] }]) assert.equal(text(150, { plan }), "Ground \u00b7 Foyer");
  assert.equal(otherModels({ published: MORNING, shadow: FOYER }, null, null, layout)[0].text, "Ground \u00b7 Foyer");
});

test("for a thing on the 3D model the two change places, and each keeps its name", () => {
  const said = { published: MORNING, shadow: FOYER, raw: MORNING };
  assert.deepEqual(answers(said, "3d").map((a) => [a.label, a.models]), [["Foyer", "standard"], ["Morning Room", "3D fit (published), raw 3D"]]);
  assert.deepEqual(otherModels(said, "3d").map((m) => [m.model, m.label, m.differs]), [["shadow", "Standard", true], ["raw", "Raw 3D", false]]);
  const row = { thing: "collar", t: 5, said, model: "3d" };
  assert.equal(answerMessage(row, FOYER).model, "3d");
  assert.equal(answerMessage({ ...row, model: null }, FOYER).model, null, "the standard one, said outright: a page that does not know the field leaves it out");
  assert.equal("model" in answerMessage({ ...row, model: undefined }, FOYER), false, "a PitterPatter that does not know the field would refuse it");
});

test("which model is published, and why not the one that was asked for", () => {
  const said = { published: FOYER, shadow: FOYER };
  assert.equal(fittedBy({ said }), "Standard (published)");
  assert.equal(fittedBy({ said, model: "3d" }), "3D fit (published)");
  assert.equal(fittedBy({ said: { published: FOYER } }), "", "with no other model there is nothing to tell apart");
  for (const why of ["off", "class", "building", "error", "no_spot"]) assert.match(fittedBy({ said: { published: FOYER }, why }), /^Standard \(published\): .*3D model/, why);
});

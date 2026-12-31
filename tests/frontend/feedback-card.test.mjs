// The feedback card itself, with Home Assistant's replies held back and let go by hand. The element is built as it is and
// render() is read as text and handlers; nothing is committed to a DOM.
import test from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
globalThis.HTMLElement = class { attachShadow() { return { appendChild() {} }; } dispatchEvent() {} setAttribute() {} addEventListener() {} };
const elements = new Map();
globalThis.customElements = { get: (n) => elements.get(n), define: (n, c) => elements.set(n, c), whenDefined: () => new Promise(() => {}) };
globalThis.window = Object.assign(globalThis.window ?? {}, { customCards: [], addEventListener() {}, removeEventListener() {} });
globalThis.document = { createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub, addEventListener() {}, removeEventListener() {}, head: stub, body: stub };
await import("../../custom_components/pitterpatter/frontend/pitterpatter-feedback-card.js");

const FOYER = { floor: "Ground", room: "Foyer" }, MORNING = { floor: "Ground", room: "Morning Room" }, OFFICE = { floor: "Second", room: "Office" };
const none = { floor_right: 0, floor_wrong: 0, room_right: 0, room_wrong: 0 };
const tally = (answers) => ({ answers, standard: none, tie_breaker: none, raw: none, barometer: { floor_right: 0, floor_wrong: 0 } });
const row = (o = {}) => ({ thing: "collar", name: "Primrose", class: "dog", t: 1000, age: 1, fresh: true, said: { published: FOYER, raw: MORNING }, ...o });
const reading = (rows, answers = 0) => ({ rows, floors: [{ name: "Ground", level: 0, rooms: ["Foyer"] }], tally: tally(answers) });
const settle = () => new Promise((done) => setImmediate(done));

/** A card on a page. `calls`: what it asked, each with ok(reply) and no(error). */
function onPage(config = { things: ["collar"] }) {
  const card = new (elements.get("pitterpatter-feedback-card"))(), calls = [];
  card.requestUpdate = () => {};
  card.hass = { user: { is_admin: true }, hassUrl: (u) => u, callWS: (msg) => new Promise((ok, no) => calls.push({ msg, ok, no })) };
  card.setConfig(config);
  const next = async (type, reply, error) => {
    const i = calls.findIndex((c) => c.msg.type === `pitterpatter/feedback/${type}`);
    assert.ok(i >= 0, `the card asked for ${type}`);
    const [call] = calls.splice(i, 1);
    if (error) call.no(error); else call.ok(reply);
    await settle();
    return call.msg;
  };
  return { card, calls, next };
}

/** What is drawn: the text, and each button's handler by the text of it. */
function drawn(card) {
  const buttons = [], inputs = [], keys = [];
  const text = (v) => {
    if (v == null || typeof v === "symbol" || typeof v === "function" || typeof v === "boolean") return "";
    if (Array.isArray(v)) return v.map(text).join("");
    if (v._$litDirective$) keys.push(v.values[0].map((item) => v.values[1](item)));
    if (v._$litDirective$) return v.values[0].map((item) => text(v.values.at(-1)(item))).join("");   // repeat(items, key, template)
    if (!v.strings) return String(v);
    const out = v.strings.reduce((all, s, i) => all + s + (i < v.values.length ? text(v.values[i]) : ""), "");
    if (v.strings.some((s) => s.includes("<input"))) inputs.push(...v.values.filter((x) => typeof x === "function"));
    if (/^\s*<button/.test(v.strings[0])) buttons.push([out, v.values.find((x) => typeof x === "function")]);
    return out;
  };
  const all = text(card.render());
  // A template that has more than the button in it: its own handlers are reached through the card's methods instead.
  return { all, keys, tap: (what) => { const b = buttons.find(([t]) => t.includes(what)); assert.ok(b, `a button with ${what}`); b[1](); },
    type: (value) => inputs[0]({ target: { value } }), check: (checked) => inputs[1]({ target: { checked } }) };
}

test("a tap sends what was drawn, though a later reading has come in by then", async () => {
  const { card, next, calls } = onPage();
  await next("get", reading([row()]));
  const screen = drawn(card);
  card._load();
  await next("get", reading([row({ t: 1010, said: { published: OFFICE } })]));
  screen.tap("Morning Room");
  const { msg } = calls.at(-1);
  assert.deepEqual([msg.t, msg.said, msg.truth], [1000, { published: FOYER, raw: MORNING }, MORNING]);
});

test("another configuration takes the old rows, the confirmation and the picker away at once", async () => {
  const { card, next } = onPage();
  await next("get", reading([row()]));
  card._kept = { id: 7, text: "Primrose: Foyer" };
  card._picking = { row: row(), floor: "", room: "" };
  card.setConfig({ things: ["fry"] });
  assert.doesNotMatch(drawn(card).all, /Primrose|Undo|Cancel/);
});

test("the reply to an answer given before the configuration changed is not drawn", async () => {
  const { card, next } = onPage();
  await next("get", reading([row()]));
  drawn(card).tap("Morning Room");
  card.setConfig({ things: ["fry"] });
  await next("answer", { id: 7, tally: tally(1) });
  await next("get", reading([row({ thing: "fry", name: "Fry" })], 1));
  assert.doesNotMatch(drawn(card).all, /Primrose|Undo/);
  drawn(card).tap("Morning Room");
  await next("answer", { id: 8, tally: tally(2) });
  assert.match(drawn(card).all, /Fry: Morning Room/, "and the card still takes answers");
});

test("a reading from before an undo does not bring the old counts back", async () => {
  const { card, next, calls } = onPage();
  await next("get", reading([row()], 1));
  card._kept = { id: 7, text: "Primrose: Foyer" };
  card._load();                      // asked before the undo
  const [before] = calls.splice(0, 1);
  card._undo();
  await next("undo", { tally: tally(0) });
  before.ok(reading([row()], 1));    // and answered after it
  await settle();
  assert.equal(card._data.tally.answers, 0);
});

test("an answer that is not kept any more has no Undo", async () => {
  const { card, next } = onPage();
  await next("get", reading([row()]));
  card._kept = { id: 7, text: "Primrose: Foyer" };
  card._undo();
  await next("undo", null, { code: "not_kept", message: "That answer is not kept any more" });
  assert.equal(card._kept, null);
  assert.match(drawn(card).all, /not kept any more/);
  card._kept = { id: 8, text: "Primrose: Foyer" };
  card._undo();
  await next("undo", null, { code: "pitterpatter_error", message: "No" });
  assert.ok(card._kept, "after any other error it can be tried again");
});

test("the picker of a thing that left the card does not come back with it", async () => {
  const { card, next } = onPage();
  await next("get", reading([row()]));
  card._picking = { row: row(), floor: "Ground", room: "" };
  card._load();
  await next("get", reading([row({ said: { published: OFFICE } })]));
  assert.ok(card._picking, "it stays while the thing is there");
  card._load();
  await next("get", reading([]));
  card._load();
  await next("get", reading([row()]));
  assert.equal(card._picking, null);
});

test("a card taken off the page and put back asks again, and draws no reply from before", async () => {
  const { card, calls, next } = onPage();
  const [lost] = calls.splice(0, 1);
  card.disconnectedCallback();
  card._load();
  await next("get", reading([row({ name: "Now" })]));
  lost.ok(reading([row({ name: "Before" })]));
  await settle();
  assert.equal(card._data.rows[0].name, "Now");
});

test("every button and picker says whose it is", async () => {
  const { card, next } = onPage();
  await next("get", reading([row()]));
  card._picking = { row: row(), floor: "Ground", room: "" };
  const { all } = drawn(card);
  for (const label of ["None of them, for Primrose", "Primrose: floor", "Primrose: room"]) assert.ok(all.includes(`aria-label="${label}"`) || all.includes(`aria-label=${label}`), label);
});

const PHONE = row({ thing: "phone", person: "person.david", name: "David", via: "David's iPhone", class: "phone" });
const WATCH = { ...PHONE, thing: "watch", via: "David's Watch", class: "watch", speaks: true, said: { published: OFFICE } };

test("a person's things are lines of one row, each with its own answers", async () => {
  const { card, next, calls } = onPage({ things: ["person.david"] });
  await next("get", reading([PHONE, WATCH]));
  const screen = drawn(card);
  assert.equal(screen.all.match(/<li/g).length, 1);
  assert.deepEqual(screen.keys.slice(0, 2), [["person.david"], ["phone", "watch"]], "each is known by what it is, not by its place");
  assert.match(screen.all, /iPhone[^]*Watch[^]*speaks for David/);
  assert.equal(screen.all.match(/speaks for/g).length, 1);
  for (const label of ["David, iPhone is in Foyer, as standard (published) says", "David, Watch is in Office, as standard (published) says", "None of them, for David, Watch"]) assert.ok(screen.all.includes(label), label);
  screen.tap("David, Watch is in Office");
  assert.deepEqual([calls.at(-1).msg.thing, calls.at(-1).msg.truth], ["watch", OFFICE]);
  await next("answer", { id: 1, tally: tally(1) });
  assert.match(drawn(card).all, /Saved\. David, Watch: Office/);
});

test("none of them opens under the line it was tapped on", async () => {
  const { card, next } = onPage({ things: ["person.david"] });
  await next("get", reading([PHONE, WATCH]));
  drawn(card).tap("None of them, for David, Watch");
  const { all } = drawn(card);
  assert.ok(all.includes("David, Watch: floor") && !all.includes("David, iPhone: floor"));
  card._load();
  await next("get", reading([{ ...PHONE, speaks: true }, { ...WATCH, speaks: false }]));   // the phone takes over meanwhile
  assert.match(drawn(card).all, /iPhone[^]*speaks for David[^]*Watch/);
  assert.equal(drawn(card).all.match(/speaks for/g).length, 1);
});

test("someone who is out has one line that says so, and nothing to tap", async () => {
  const { card, next } = onPage({ things: ["person.eve"] });
  await next("get", reading([{ thing: null, person: "person.eve", name: "Eve", via: null, word: "away", t: null, age: null, fresh: false, said: {} }]));
  const { all } = drawn(card);
  assert.match(all, /Eve[^]*away/);
  assert.doesNotMatch(all, /not heard|<button/);
});

test("a line without answers to tap says what it has been without, and for how long", async () => {
  for (const [word, age, text] of [["not placed", 18000, "not placed for 5 h"], ["not placed", null, "not placed yet"], ["not heard", 600, "not heard for 10 min"], ["not heard", null, "not heard yet"]]) {
    const { card, next } = onPage();
    await next("get", reading([{ ...PHONE, fresh: false, word, age }]));
    assert.ok(drawn(card).all.includes(text), text);
  }
});

const FRY = row({ thing: "fry", name: "Fry", said: { published: FOYER } });

test("the search and the filter hide rows without asking for anything", async () => {
  const { card, next, calls } = onPage();
  await next("get", reading([row(), FRY]));
  assert.match(drawn(card).all, /Primrose[^]*Fry/);
  drawn(card).type("fr");
  assert.doesNotMatch(drawn(card).all, /Primrose/);
  drawn(card).check(true);
  assert.match(drawn(card).all, /Nothing that matches \u201cfr\u201d disagrees right now/);
  drawn(card).type("");
  assert.match(drawn(card).all, /Primrose/);
  assert.doesNotMatch(drawn(card).all, /Fry/);
  assert.equal(calls.length, 0);
});

test("an open picker and the last answer stay whatever the filters say", async () => {
  const { card, next } = onPage();
  await next("get", reading([row(), FRY]));
  card._picking = { row: FRY, floor: "Ground", room: "" };
  card._kept = { id: 7, text: "Meg: Office" };
  drawn(card).type("nobody");
  drawn(card).check(true);
  card._load();
  await next("get", reading([row(), { ...FRY, t: 1010 }]));   // nor does a reading take any of it away
  const { all } = drawn(card);
  assert.deepEqual([card._search, card._disagreeing, card._picking.floor], ["nobody", true, "Ground"]);
  assert.match(all, /Fry: floor[^]*Meg: Office[^]*Undo/);
  assert.doesNotMatch(all, /Primrose|Nothing/);
});

test("the option starts the filter on, and a page can turn it off", async () => {
  const { card, next } = onPage({ things: ["collar"], disagreeing: true });
  await next("get", reading([FRY]));
  assert.match(drawn(card).all, /Nothing here disagrees right now/);
  drawn(card).check(false);
  assert.match(drawn(card).all, /Fry/);
  drawn(card).type("fr");
  card.setConfig({ things: ["fry"], disagreeing: true });
  assert.deepEqual([card._search, card._disagreeing], ["", true], "another configuration starts anew");
  assert.equal(onPage().card._disagreeing, false);
});

test("the editor leaves the option out when it is off", () => {
  const editor = new (elements.get("pitterpatter-feedback-card-editor"))();
  editor.setConfig({ type: "x", things: ["a"], disagreeing: true });
  editor._changed({ stopPropagation() {}, detail: { value: { things: ["a"], classes: [], disagreeing: false } } });
  assert.deepEqual(editor._config, { type: "x", things: ["a"] });
});

test("the editor draws again for its own changes, not for every state in the house", () => {
  const editor = new (elements.get("pitterpatter-feedback-card-editor"))();
  const draws = (...changed) => editor.shouldUpdate(new Map(changed));
  assert.equal(draws(["hass", { states: {} }]), false);
  assert.equal(draws(["hass", undefined]), true, "the first one");
  assert.equal(draws(["hass", { states: {} }], ["_config", {}]), true);
  assert.equal(draws(["_ready", false]), true);
});

test("the editor opens before there is a layout", () => {
  const editor = new (elements.get("pitterpatter-feedback-card-editor"))();
  editor.hass = { states: {} };
  editor.setConfig({ type: "x" });
  editor._layout = { entities: ["collar"], names: {}, layout: null };
  assert.deepEqual(editor._things(), [{ value: "collar", label: "collar" }]);
});

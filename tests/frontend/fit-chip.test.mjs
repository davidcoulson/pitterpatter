// What says that a place is the 3D fit model's: the popup's chip and the Where card's badge. render is read as text; nothing is committed to a DOM.
import test from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
globalThis.HTMLElement = class { attachShadow() { return { appendChild() {} }; } };
globalThis.customElements = { get: () => undefined, define() {}, whenDefined: () => new Promise(() => {}) };
globalThis.window = Object.assign(globalThis.window ?? {}, { customCards: [], addEventListener() {}, removeEventListener() {} });
globalThis.document = { createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub, addEventListener() {}, removeEventListener() {}, head: stub, body: stub };
const { details } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-history.js");
const cards = {};
globalThis.customElements.define = (name, cls) => { cards[name] = cls; };
await import("../../custom_components/pitterpatter/frontend/pitterpatter-where-card.js");
const PitterPatterWhereCard = cards["pitterpatter-where-card"];
await import("../../custom_components/pitterpatter/frontend/pitterpatter-occupancy.js");
const { chipDetail } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-occupancy-data.js");

const text = (t) => Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : "";

/** David at his desk; `person` is what their location sensor adds. The server says the model on it (persons), so the phone's own is not read. */
function popup(person = {}, full = true) {
  const at = { room: "Office", floor: "Ground", presence: "here" };
  const states = {
    "person.david": { state: "home", attributes: { friendly_name: "David" } },
    "sensor.david_pitterpatter_person_location": { state: "Office", attributes: { ...at, source: "ble", via: "phone", conf: 0.9, ...person } },
    "sensor.phone_pitterpatter_location": { state: "Office", attributes: at },
  };
  return text(details({}, chipDetail(states, "David", {}), false, full, "David"));
}

test("the popup is as it was for a thing on the standard model", () => {
  assert.ok(popup().includes("Office"));
  assert.doesNotMatch(popup(), /3D|Standard fit/);
});

test("a place of the 3D fit model says so", () => {
  const shown = popup({ fit_model: "3d" });
  assert.match(shown, /icon=mdi:test-tube[^>]*><\/ha-icon>3D fit<\/span>/);
  assert.match(shown, /style=--c: var\(--purple-color, #926bc7\) title=[^>]*><ha-icon icon=mdi:test-tube>/);
  assert.match(String(PitterPatterWhereCard.styles?.cssText ?? PitterPatterWhereCard.styles), /\.badge\.fit \{ background: var\(--purple-color, #926bc7\);/);   // the card's badge is the same
  assert.match(shown, /<div class="why">Placed by the 3D fit model/);   // written out in the sheet: a phone has no hover
  const hover = popup({ fit_model: "3d" }, false);
  assert.doesNotMatch(hover, /class="why"/);
  assert.match(hover, /title=Placed by the 3D fit model/);
});

test("a thing set to 3D and fitted the standard way says that, and why", () => {
  const shown = popup({ fit_model: "standard", fit_why: "no_spot" });
  assert.match(shown, /icon=mdi:test-tube-off[^>]*><\/ha-icon>Standard fit<\/span>/);
  assert.doesNotMatch(shown, />3D fit</);
  assert.match(shown, /Set to the 3D fit model, but placed by the standard one: the 3D model had no spot on this floor just now/);
  assert.match(popup({ fit_model: "standard", fit_why: "a later one" }), /the 3D model gave no answer/);
});

test("the chip does not claim a spot that a proxy, a radar or a faint signal gave", () => {
  const cat = { fit_model: "3d", via_class: "cat", activity: "still", spot: "Couch" };
  for (const [by, says] of [["proxy", "The spot comes from the proxy right beside it."], ["radar", "The spot comes from a radar."], ["faint", "Outside comes from its faint signal."]]) {
    const shown = popup({ ...cat, fit_spot: by });
    assert.match(shown, />3D fit</);
    assert.ok(shown.includes(`<div class="why">The 3D fit model chose the floor. ${says}</div>`), shown);
    assert.ok(popup({ ...cat, fit_spot: by }, false).includes(says), "a tooltip on hover");
    assert.doesNotMatch(shown, /Placed by the 3D/);
  }
  assert.match(popup({ fit_model: "standard", fit_why: "building", fit_spot: "proxy" }), />Standard fit<[^]*The spot comes from the proxy right beside it\./);
});

test("a thing without a person has its own", () => {
  const states = { "sensor.tag_pitterpatter_location": { state: "Office", attributes: { room: "Office", floor: "Ground", fit_model: "3d" } } };
  const said = () => text(details({}, chipDetail(states, "Tag", { Tag: "tag" }), true, false, "Tag"));
  assert.match(said(), />3D fit</);
  states["sensor.tag_pitterpatter_location"].attributes.presence = "away";   // given up on: its last place is no place now
  assert.doesNotMatch(said(), /3D fit/);
});

/** The people card's portraits, as text: each badge's place on the right edge and its icon. */
function badges(attributes, { layout = "rings", id = "sensor.david_pitterpatter_person_location", rooms = [], state = "Office" } = {}) {
  const card = new PitterPatterWhereCard();
  card.setAttribute = () => {};
  card.style = {};
  card.setConfig({ layout, entities: [{ entity: id, name: "David" }], rooms: ["binary_sensor.office_pitterpatter_occupancy"] });
  card.hass = { states: {
    [id]: { state, attributes: { room: "Office", floor: "Ground", kind: "room", presence: "here", source: "ble", conf: 0.9, via: "phone", via_class: "phone", ...attributes } },
    "binary_sensor.office_pitterpatter_occupancy": { state: "on", attributes: { room: "Office", ...rooms } },
  } };
  return [...text(card.render()).matchAll(/class="?badge ([^">]*)"?[^>]*><ha-icon icon=([^>]*)>/g)].map((m) => [...m[1].trim().split(/\s+/), m[2]].join(" "));
}

test("the card: a test tube under the device badge, for a place of the 3D model alone", () => {
  assert.deepEqual(badges({}), ["r0 mdi:cellphone"]);
  assert.deepEqual(badges({ fit_model: "3d" }), ["r0 mdi:cellphone", "r1 fit mdi:test-tube"]);
  assert.deepEqual(badges({ fit_model: "standard", fit_why: "building" }), ["r0 mdi:cellphone"]);
  assert.deepEqual(badges({ fit_model: "3d", kind: "zone", presence: "away" }).filter((b) => b.includes("test-tube")), []);
  assert.deepEqual(badges({ fit_model: "3d" }, { state: "unavailable" }).filter((b) => b.includes("test-tube")), []);
});

test("the card: the badges stack down the right edge from the top place, the test tube last", () => {
  assert.deepEqual(badges({ fit_model: "3d", via_class: null }), ["r0 fit mdi:test-tube"]);   // no device badge: the first there is takes its place
  assert.deepEqual(badges({ fit_model: "3d", via_class: null }, { rooms: { mode: "TV" } }), ["r0 mode mdi:television-play", "r1 fit mdi:test-tube"]);
  assert.deepEqual(badges({}, { rooms: { mode: "TV" } }), ["r0 mdi:cellphone", "r1 mode mdi:television-play"]);
  assert.deepEqual(badges({ fit_model: "3d" }, { rooms: { mode: "TV" } }), ["r0 mdi:cellphone", "r1 mode mdi:television-play", "r2 fit mdi:test-tube"]);
});

test("the card: a room's mode has the Occupancy page's colour, which is not the test tube's", () => {
  const css = (cls) => [cls.styles].flat().map((s) => s.cssText).join("");
  const page = css(cards["pitterpatter-occupancy"]).match(/\.src \.mi \{[^}]*color: ([^;]+);/)[1];
  assert.equal(page, "var(--accent-color, #ff9800)");
  assert.ok(css(PitterPatterWhereCard).includes(`.badge.mode { background: ${page}; color: #23272e; }`));   // a dark icon: white on this orange is 2:1
  assert.ok(css(PitterPatterWhereCard).includes(`.badge.mode { color: color(from ${page} xyz-d65 `));   // black or white by the theme's accent, where the browser can
});

test("the card: people as tiles and the pets have it too, a small face has no badges", () => {
  assert.deepEqual(badges({ fit_model: "3d" }, { layout: "tiles" }), ["r0 mdi:cellphone", "r1 fit mdi:test-tube"]);
  assert.deepEqual(badges({ fit_model: "3d", via_class: "cat" }, { layout: "pets", id: "sensor.david_pitterpatter_pet_location" }), ["r0 fit mdi:test-tube"]);
  assert.deepEqual(badges({ fit_model: "3d", fit_spot: "proxy", via_class: "cat", activity: "still" }, { layout: "pets", id: "sensor.david_pitterpatter_pet_location" }), ["r0 fit mdi:test-tube"]);
  assert.deepEqual(badges({ fit_model: "3d" }, { layout: "strip" }), []);
});

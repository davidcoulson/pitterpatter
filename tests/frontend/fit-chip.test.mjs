// The chip of the person's and pet's popup that says the place is the 3D fit model's. render is read as text; nothing is committed to a DOM.
import test from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
globalThis.HTMLElement = class { attachShadow() { return { appendChild() {} }; } };
globalThis.customElements = { get: () => undefined, define() {}, whenDefined: () => new Promise(() => {}) };
globalThis.window = Object.assign(globalThis.window ?? {}, { customCards: [], addEventListener() {}, removeEventListener() {} });
globalThis.document = { createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub, addEventListener() {}, removeEventListener() {}, head: stub, body: stub };
const { details } = await import("../../custom_components/sextant/frontend/sextant-history.js");
const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");

const text = (t) => Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : "";

/** David at his desk: `phone` is what the phone's own location sensor adds, `person` what theirs does. */
function popup({ phone = {}, person = {}, watch = {}, full = true } = {}) {
  const at = { room: "Office", floor: "Ground", presence: "here" };
  const states = {
    "person.david": { state: "home", attributes: { friendly_name: "David" } },
    "sensor.david_sextant_person_location": { state: "Office", attributes: { ...at, source: "ble", via: "phone", conf: 0.9, ...person } },
    "sensor.phone_sextant_location": { state: "Office", attributes: { ...at, ...phone } },
    "sensor.watch_sextant_location": { state: "Office", attributes: { ...at, ...watch } },
  };
  return text(details({}, chipDetail(states, "David", {}), false, full, "David"));
}

test("the popup is as it was for a thing on the standard model", () => {
  assert.ok(popup().includes("Office"));
  assert.doesNotMatch(popup(), /3D|Standard fit/);
});

test("a place of the 3D fit model says so", () => {
  const shown = popup({ phone: { fit_model: "3d" } });
  assert.match(shown, /<\/ha-icon>3D fit<\/span>/);
  assert.match(shown, /<div class="why">Placed by the 3D fit model/);   // written out in the sheet: a phone has no hover
  assert.doesNotMatch(popup({ phone: { fit_model: "3d" }, full: false }), /class="why"/);
  assert.match(popup({ phone: { fit_model: "3d" }, full: false }), /title=Placed by the 3D fit model|title="?Placed by the 3D fit model/);
});

test("a thing set to 3D and fitted the standard way says that, and why", () => {
  const shown = popup({ phone: { fit_model: "standard", fit_why: "no_spot" } });
  assert.match(shown, /<\/ha-icon>Standard fit<\/span>/);
  assert.doesNotMatch(shown, />3D fit</);
  assert.match(shown, /Set to the 3D fit model, but placed by the standard one: the 3D model had no spot on this floor just now/);
  assert.match(popup({ phone: { fit_model: "standard", fit_why: "a later one" } }), /the 3D model gave no answer/);
});

test("it is the device that speaks for them that counts, and only while it does", () => {
  assert.doesNotMatch(popup({ watch: { fit_model: "3d" } }), /3D/);
  assert.match(popup({ person: { via: "watch" }, watch: { fit_model: "3d" } }), />3D fit</);
  assert.match(popup({ person: { source: "held", presence: "quiet" }, phone: { fit_model: "3d" } }), />3D fit</);
  assert.doesNotMatch(popup({ person: { source: "wifi", via: "device_tracker.phone" }, phone: { fit_model: "3d" } }), /3D/);
  assert.doesNotMatch(popup({ person: { source: "gps", kind: "zone", zone: "work" }, phone: { fit_model: "3d" } }), /3D/);
});

test("a thing without a person has its own", () => {
  const states = { "sensor.tag_sextant_location": { state: "Office", attributes: { room: "Office", floor: "Ground", fit_model: "3d" } } };
  assert.match(text(details({}, chipDetail(states, "Tag", { Tag: "tag" }), true, false, "Tag")), />3D fit</);
});

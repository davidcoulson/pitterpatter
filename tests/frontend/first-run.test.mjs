// The first-run checklist, and the floor editor's room lock. Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/pitterpatter/frontend/";
globalThis.localStorage ??= { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.ResizeObserver ??= class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame ??= () => 0;
globalThis.cancelAnimationFrame ??= () => {};
await import(root + "pitterpatter-panel.js");
const { setupSteps } = await import(root + "pitterpatter-setup.js");
const { PitterPatterMap } = await import(root + "pitterpatter-map.js");
const text = (t) => (Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("") : typeof t === "string" || typeof t === "number" ? String(t) : "");

const rect = (x0, y0, x1, y1) => [{ x: x0, y: y0 }, { x: x1, y: y0 }, { x: x1, y: y1 }, { x: x0, y: y1 }];
const floor = (more = {}) => ({ name: "Ground", scale: 100, zones: [{ entity_id: "Den", cords: rect(0, 0, 9, 9) }], receivers: [{ entity_id: "den", cords: { x: 1, y: 1 } }], ...more });
const data = (floors, more = {}) => ({ layout: { floor: floors }, entities: [], scanners: {}, addons: [], app_version: "1", ...more });
const hass = (components = ["bermuda"]) => ({ config: { components } });
const done = (d, h = hass()) => setupSteps(d, h).steps.filter((s) => s.done).map((s) => s.id);

test("each step is ticked by what is there", () => {
  assert.deepEqual(done(data([])), []);
  assert.deepEqual(done(data([], { scanners: { a: { last_seen_age: 4 }, b: { last_seen_age: 9999 } } })), ["bluetooth"]);
  assert.deepEqual(done(data([floor({ scale: null, zones: [], receivers: [] })])), ["floor"]);
  assert.deepEqual(done(data([floor({ zones: [{ entity_id: "", no_go: true }] })], { entities: [{}] })), ["bluetooth", "floor", "scale", "proxies", "someone"]);
  assert.deepEqual(done(data([floor()], { last_seen: { phone: {} } })), ["bluetooth", "floor", "scale", "rooms", "proxies", "someone"]);
});

test("what cannot be used does not tick a step, and with no floor there is nothing to add someone to", () => {
  assert.deepEqual(done(data([floor({ zones: [{ cords: [{ x: 1, y: 1 }] }], receivers: [{}] })], { scanners: { a: { last_seen_age: null } } })), ["floor", "scale"]);
  const someone = (d, p) => setupSteps(d, hass(), p).steps.at(-1);
  assert.equal(someone(data([])).go, null);
  assert.equal(someone(data([floor()]), [{ ent: "phone" }]).done, true);
});

test("Bermuda is named only when it is missing", () => {
  const first = (h) => setupSteps(data([floor()]), h).steps[0];
  assert.match(first(hass([])).hint, /Bermuda/);
  assert.equal(first(hass([])).done, false);
  for (const h of [hass(), {}]) assert.doesNotMatch(first(h).hint, /Bermuda/);
});

test("the editor opens on the floor that is furthest along", () => {
  const steps = setupSteps(data([floor({ name: "Loft", scale: null, zones: [], receivers: [] }), floor({ receivers: [] })]), hass()).steps;
  assert.deepEqual(steps.find((s) => s.id === "proxies").go, { mode: "edit", tool: "receiver", floor: "Ground" });
});

function panel(d, { admin = true } = {}) {
  const el = new (elements.get("pitterpatter-panel"))();
  Object.assign(el, { performUpdate() {}, requestUpdate() {}, hass: { user: { is_admin: admin }, states: {}, config: { components: ["bermuda"] }, callWS: async () => ({}) }, _data: d });
  return el;
}

test("a set-up installation goes to its map, whether or not it has rooms or anything to show", () => {
  for (const d of [data([floor()], { entities: [{}] }), data([floor({ zones: [] })]), data([floor(), floor({ name: "Loft", scale: null })])]) {
    assert.equal(panel(d)._setup(), null);
    assert.doesNotMatch(text(panel(d)._renderMode()), /find your household/);
  }
});

test("a new one gets the checklist, until the floor is set up and somebody is added", async () => {
  const el = panel(data([]));
  assert.match(text(el._renderMode()), /find your household[\s\S]*Add your floor plan/);
  assert.doesNotMatch(text(el._renderMode()), /Show the map|an administrator/);
  el._data = data([floor()]);
  assert.match(text(el._renderMode()), /Add someone/, "still there for the last step");
  assert.match(text(el._renderMode()), /Show the map/);
  el._data = data([floor()], { entities: [{}] });
  assert.equal(el._setup(), null);
});

test("a non-admin reads it, and nothing in it opens the editor", () => {
  const page = text(panel(data([floor({ scale: null })]), { admin: false })._renderMode());
  assert.match(page, /Ask an administrator/);
  assert.doesNotMatch(page, /mdi:chevron-right/);
});

test("a step opens the editor with its tool; Show the map stays shown", async () => {
  const el = panel(data([floor({ receivers: [] })]));
  await el._setMode(setupSteps(el._data, el.hass).steps.find((s) => s.id === "proxies").go);
  assert.deepEqual([el._mode, el._editTool, el._floor], ["edit", "receiver", "Ground"]);
  await el._setMode("live");
  el._skipSetup = true;
  assert.equal(el._setup(), null);
  el._data = data([]);
  assert.ok(el._setup(), "with no floor there is no map to skip to");
});

test("the reload after a save keeps the draft, selection and undo; a changed plan replaces them", () => {
  const el = new (elements.get("pitterpatter-edit"))();
  const map = { setFloor() {}, setOffline() {}, setPinGhosts() {}, setSelection(s) { this.selection = s; } };
  const layout = () => ({ floor: [floor({ receivers: [{ entity_id: "den", cords: { x: 1, y: 1 }, correction: 1 }] })] });
  Object.assign(el, { performUpdate() {}, requestUpdate() {}, _map: map, _refreshAlignment() {}, floor: "Ground", hass: { states: {} }, data: { layout: layout() } });
  el._syncDraft(true);
  const draft = el._draft, selection = { kind: "zone", index: 0 };
  el._selection = selection;
  el._undo = ["step"];
  // The server's copy: keys in another order, and a correction calibration has since written.
  const stored = layout().floor[0];
  stored.receivers[0].correction = 1.2;
  el.data = { layout: { floor: [Object.fromEntries(Object.entries(stored).reverse())] } };
  el._syncDraft(true);
  assert.equal(el._draft, draft);
  assert.deepEqual([el._selection, map.selection, el._undo], [selection, selection, ["step"]]);
  assert.equal(draft.floor[0].receivers[0].correction, 1.2);
  el.data = { layout: { floor: [floor({ scale: 50 })] } };
  el._syncDraft(true);
  assert.notEqual(el._draft, draft);
  assert.deepEqual([el._selection, el._undo], [null, []]);
});

test("rooms held for 'others': only the selected one has corners and moves", () => {
  const ctx = new Proxy({}, { get: () => () => ({ addColorStop() {} }), set: () => true });
  const map = new PitterPatterMap({ style: {}, width: 800, height: 800, getContext: () => ctx, addEventListener() {}, removeEventListener() {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 800 }) }, {});
  map.floor = { name: "F", scale: 100, zones: [{ entity_id: "Den", cords: rect(100, 100, 400, 400) }], subzones: [], receivers: [], pins: [], remarks: [] };
  map.view = { k: 1, tx: 0, ty: 0 };
  map.invalidate = () => {};
  map.setMode("edit");
  map.setLocks({ zone: "others" });
  assert.equal(map.hitTest({ x: 250, y: 250 }).locked, true);
  map.setSelection({ kind: "zone", index: 0 });
  assert.equal(map.hitTest({ x: 250, y: 250 }).locked, undefined);
  assert.equal(map.hitTest({ x: 400, y: 400 }).vertex, 2);
  // Something sitting on a corner: the selected room's corner wins, and deselected it is reachable again.
  map.floor.pins = [{ name: "Anchor 1", cords: { x: 400, y: 400 } }];
  map.floor.receivers = [{ entity_id: "den", cords: { x: 100, y: 100 } }];
  assert.equal(map.hitTest({ x: 400, y: 400 }).vertex, 2);
  assert.equal(map.hitTest({ x: 100, y: 100 }).vertex, 0);
  map.setSelection(null);
  assert.equal(map.hitTest({ x: 400, y: 400 }).kind, "pin");
  map.pinsFirst = false;   // the editor's, outside the Anchor tool
  assert.equal(map.hitTest({ x: 100, y: 100 }).kind, "receiver");
  // A proxy on an anchor: the proxy, except with the Anchor tool.
  map.floor.receivers[0].cords = { x: 400, y: 400 };
  assert.equal(map.hitTest({ x: 400, y: 400 }).kind, "receiver");
  map.pinsFirst = true;   // the Anchor tool
  assert.equal(map.hitTest({ x: 400, y: 400 }).kind, "pin");
});

test("a room's sensors are one list, and its timings and No-go area are Expert's", () => {
  const el = new (elements.get("pitterpatter-edit"))();
  Object.assign(el, { performUpdate() {}, requestUpdate() {}, hass: { states: {}, entities: {}, areas: {} }, data: {} });
  const room = { entity_id: "Den", cords: rect(0, 0, 9, 9) };
  const simple = text(el._renderSensors(room));
  assert.match(simple, /Sensors in this room/);
  assert.doesNotMatch(simple, /Blank timings|type="number"/);
  el.expert = true;
  assert.match(text(el._renderSensors(room)), /Blank timings/);
  assert.ok(text(el._renderSensors(room)).length > simple.length);
});

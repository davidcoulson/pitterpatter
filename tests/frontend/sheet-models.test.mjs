// The person's and pet's sheet shows where the other floor models have the tag, to administrators with Expert on. node --test
import test from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
const defined = {};
globalThis.HTMLElement = class { attachShadow() { return { appendChild() {} }; } };
globalThis.customElements = { get: (n) => defined[n], define: (n, c) => { defined[n] = c; }, whenDefined: () => new Promise(() => {}) };
globalThis.window = Object.assign(globalThis.window ?? {}, { customCards: [], addEventListener() {}, removeEventListener() {} });
globalThis.document = { createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub, addEventListener() {}, removeEventListener() {}, head: stub, body: stub };
await import("../../custom_components/pitterpatter/frontend/pitterpatter-history.js");

const said = { published: { floor: "G", room: "Kitchen" }, shadow: { floor: "G", room: "Hall" }, raw: { floor: "Up", room: "Bed" } };
const at = { shadow: { floor: "G", cords: [30, 40] }, raw: { floor: "Up", cords: [1, 2] } };

async function sheet(isAdmin, expert) {
  const el = new (defined["pitterpatter-history"])();
  const asked = [];
  el.hass = { user: { is_admin: isAdmin }, async callWS(msg) {
    asked.push(msg.type);
    if (msg.type === "frontend/get_user_data") return { value: expert };
    return { rows: [{ fresh: true, said, at }] };
  } };
  el.layout = { floor: [{ name: "G", zones: [{ entity_id: "Kitchen" }] }] };
  el._subject = { kind: "person", name: "Cat" }; el._thing = "cat_tag";
  await el._loadModels();
  return { el, asked };
}

test("an administrator with Expert on gets rows, and marks for the floor shown", async () => {
  const { el } = await sheet(true, true);
  const v = el._mapView({ name: "Cat" }, { room: "Kitchen", floor: "G", thing: "cat_tag" });
  assert.deepEqual(v.marks.map((m) => [m.model, m.cords]), [["shadow", [30, 40]]]);
  assert.equal(el._modelsBlock("cat_tag").length, 2);
  // another tag now places them: nothing of the old one's
  assert.deepEqual(el._mapView({ name: "Cat" }, { room: "Kitchen", floor: "G", thing: "other" }).marks, []);
});

test("without Expert, or without being an administrator, nothing is read", async () => {
  for (const [admin, expert] of [[true, false], [false, true]]) {
    const { el, asked } = await sheet(admin, expert);
    assert.ok(!asked.includes("pitterpatter/feedback/get"));
    assert.ok(!el._models);
  }
});

test("another tag placing them is asked about at once, and a mark that moves is framed afresh", async () => {
  const { el } = await sheet(true, true);
  let loads = 0, fits = 0;
  const load = el._loadModels.bind(el);
  el._loadModels = () => { loads++; return load(); };
  el._drawPlan = () => {};
  el.updated(new Map());
  assert.equal(loads, 0);
  el._thing = "other_tag";
  el.updated(new Map());
  assert.equal(loads, 1);
  delete el._drawPlan;
  const canvas = {};
  el.shadowRoot = { querySelector: (q) => (q === "canvas.plan" ? canvas : null) };
  el._plan = { canvas, setFloor() {}, setOptions() {}, setThings() {}, setModelMarks() {}, setFocusZone() { fits++; } };
  const v = (x) => ({ floor: { name: "G" }, room: "Kitchen", radii: [], row: { cords: [0, 0] }, scale: 100, marks: [{ model: "raw", cords: [x, 0] }] });
  for (const x of [10, 20, 900]) el._drawPlan({ name: "Cat" }, v(x));
  assert.equal(fits, 2);
});

// The editor's tools as a list (pitterpatter-addons.js "tools"), with PitterPatter: Wi-Fi's on it.
// Run: node --test tests/frontend
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = globalThis.window || { devicePixelRatio: 1 };
const root = "../../custom_components/pitterpatter/frontend/";
const addonsJs = await import(root + "pitterpatter-addons.js");
const { slot, guarded, answered, said, toolRows, mapTool } = addonsJs;
globalThis.window.dispatchEvent ||= () => {};
await import("../../addons/pitterpatter_wifi/custom_components/pitterpatter_wifi/frontend/pitterpatter-tool-wifi.js");
const { layers, tools } = globalThis.pitterpatterAddons;   // the tool, and the layer its items are on

const { roomRows } = await import(root + "pitterpatter-settings.js");

const said_ = [], asked = [], heard = {};
const source = readFileSync(new URL(root + "pitterpatter-edit.js", import.meta.url), "utf8");
const { PitterPatterEdit, TOOLS, BASIC_TOOLS } = runInNewContext(source.replace(/^import .*;$/gm, "") + "\n({ PitterPatterEdit, TOOLS, BASIC_TOOLS });", {
  LitElement: class { connectedCallback() {} disconnectedCallback() {} }, window: { addEventListener: (name, fn) => { heard[name] = fn; }, removeEventListener() {} },
  roomRows, ROOM_STEPS: [], mapUrlFor: () => null, proxyName: String, uiSwitch: (o) => o, uiColour: (o) => o, uiField: (o) => o, thingHue: () => 0, sameName: () => false, slugTwin: () => null, clearTimeout, answered, css: () => "", pickedStyle: "", sharedStyles: "", widgetStyles: "", mapOverlayStyles: "",
  planKey: JSON.stringify, CustomEvent, customElements: { get: () => true }, performance, setTimeout, setInterval, clearInterval, slot, guarded, drawn: addonsJs.drawn, said, toolRows, mapTool, nothing: "",
  lit: { html: (s, ...v) => ({ s, v }), nothing: "" },
  ui: { uiButton: (o) => o, uiIconButton: (o) => o, uiSelect: (o) => o, uiSwitch: (o) => o, uiField: (o) => o, fmtLen: String, lenUnit: () => "m", toDisplayLen: (v) => v, fromDisplayLen: Number, isImperial: () => false }, html: (s, ...v) => ({ s, v }), uiButton: (o) => o, uiSelect: (o) => o, fmtLen: String,
  freeName: (base) => base, uid: (kind) => kind, fmtScale: String, fromDisplayLen: Number,
  toast: (_el, text) => said_.push(text), confirmAsync: async (text) => { asked.push(text); heard.asking?.(); return true; },
});

beforeEach(() => { globalThis.pitterpatterAddons = { interface: 1, pictures: [], layers: [...layers], tools: [...tools] }; said_.length = 0; asked.length = 0; });
const register = (kind, r) => ((globalThis.pitterpatterAddons ||= { interface: 1, pictures: [] })[kind] ||= []).push(r);
const core = () => TOOLS.map(([id, label, icon, tip, order]) => ({ id, label, icon, tip, order }));
const rows = (opts = {}) => toolRows(core(), slot("tools"), { admin: true, basic: BASIC_TOOLS, ...opts });

function editor(floor) {
  const el = new PitterPatterEdit();
  const map = { layers: {}, setSelection() {}, invalidate() {}, setTool(t) { this.tool = t; }, cancelDraft() {}, setLayerData(id, v) { this.layers[id] = v; }, destroy() {}, setFloor() {}, setOffline() {}, setPinGhosts() {} };
  Object.assign(el, { _map: map, _draft: { floor: [floor] }, floor: floor.name, hass: { user: { is_admin: true }, areas: {}, callWS: async () => null }, data: {}, requestUpdate() {} });
  el._floorObj = () => floor;
  el._mapPoint = (e) => ({ x: e.x, y: e.y });
  return el;
}
const addonLayer = { id: "cams", list: "cameras", kind: "camera", radius: () => 10, itemId: (c) => c.id, draw() {} };

test("the toolbar order is today's", () => {
  assert.deepEqual(rows().map((t) => t.id), ["select", "receiver", "zone", "subzone", "circle", "nogo", "measure", "pin", "ap", "remark"]);
  assert.deepEqual(rows().filter((t) => t.basic).map((t) => t.id), ["select", "receiver", "zone", "subzone", "remark"]);
  assert.deepEqual(rows().filter((t) => t.id === "ap").map((t) => [t.label, t.icon]), [["Wi-Fi", "mdi:wifi"]]);
  register("tools", { id: "cams", create: () => ({}) });
  assert.equal(rows().at(-1).id, "cams", "an add-on's tool with no order comes last");
});

test("an admin tool is left out for others", () => {
  register("tools", { id: "cams", admin: true, create: () => ({}) });
  assert.ok(rows().some((t) => t.id === "cams"));
  assert.ok(!rows({ admin: false }).some((t) => t.id === "cams"));
});

test("a tool that goes away while chosen falls back to select", () => {
  let stopped = 0;
  register("tools", { id: "cams", create: () => ({ stop: () => stopped++ }) });
  const el = editor({ name: "F" });
  el._startTools(true);
  el._setTool("cams");
  el._dirty = true;
  globalThis.pitterpatterAddons.tools.length = 0;
  el._startTools(false);
  assert.equal(el._tool, "select");
  assert.equal(stopped, 1);
  assert.equal(el._dirty, true, "unsaved edits stay");
});

test("placement tools are the built-in ones plus every registered tool with place", () => {
  for (const id of ["select", "receiver", "measure", "pin", "remark", "radar", "ap", "cams"]) assert.equal(mapTool(id), "select", id);
  for (const id of ["zone", "subzone", "circle", "nogo"]) assert.equal(mapTool(id), id);
});

test("a later tool with the same id stops the old one first", () => {
  const log = [];
  const make = (name) => ({ id: "cams", create: () => (log.push(`create ${name}`), { stop: () => log.push(`stop ${name}`) }) });
  register("tools", make("a"));
  const el = editor({ name: "F" });
  el._startTools(true);
  el._startTools(true);
  register("tools", make("b"));
  el._startTools(false);
  assert.deepEqual(log, ["create a", "stop a", "create b"]);
});

test("Delete on an add-on's item leaves the spot at the same index", async () => {
  register("layers", addonLayer);
  const floor = { name: "F", subzones: [{ entity_id: "Couch" }], cameras: [{ id: "c1", name: "Door camera", cords: { x: 1, y: 1 } }] };
  const el = editor(floor);
  el._selection = { kind: "camera", index: 0 };
  const card = el._renderSelection(el._selection, floor);
  assert.ok(card.v.includes("Door camera"));
  await el._deleteSelection();
  assert.deepEqual([floor.cameras.length, floor.subzones.length], [0, 1]);
  assert.deepEqual(asked, ['Delete item "Door camera"?']);
  assert.equal(el._undo.length, 1);
});

test("a kind nobody knows gives an empty list, and Delete and edit do nothing", async () => {
  const floor = { name: "F", subzones: [{ entity_id: "Couch" }] };
  const el = editor(floor);
  el._selection = { kind: "camera", index: 0 };
  assert.equal(el._listFor("camera", floor).length, 0);
  await el._deleteSelection();
  el._edit("name", "x");
  assert.deepEqual(floor, { name: "F", subzones: [{ entity_id: "Couch" }] });
  assert.equal(el._undo.length, 0);
});

test("the Wi-Fi tool places the picked access point in one undo step, and drops the pick when left", async () => {
  const floor = { name: "F" };
  const el = editor(floor);
  el.data = { access_points: [{ mac: "aa", name: "Hall AP" }] };
  el._startTools(true);
  el._setTool("ap");
  const wifi = el._toolFor(slot("tools").find((t) => t.id === "ap"));
  el._onCanvasClick({ x: 1, y: 2 });
  assert.equal(floor.access_points, undefined, "nothing picked: nothing placed");
  wifi.mac = "aa";
  assert.equal(el.atRest, false);
  el._setTool("select");
  assert.equal(wifi.mac, null);
  el._setTool("ap");
  wifi.mac = "aa";
  el._onCanvasClick({ x: 1.00049, y: 2 });
  assert.deepEqual(floor.access_points.map(({ mac, name, cords }) => [mac, name, cords.x]), [["aa", "Hall AP", 1]]);
  assert.equal(el._undo.length, 1);
  assert.equal(el._selection.kind, "ap");
  await el._deleteSelection();
  assert.deepEqual(asked, ['Delete access point "Hall AP"?']);
});

test("a renamed room takes the radars limited to it along, with no mmWave tool to do it", () => {
  const floor = { name: "F", zones: [{ entity_id: "Den" }], radars: [{ room: "Den" }, { room: "*" }, {}] };
  const el = editor(floor);
  el._selection = { kind: "zone", index: 0 };
  el._edit("entity_id", "Study");
  assert.deepEqual(floor.radars, [{ room: "Study" }, { room: "*" }, {}]);
});

test("a tool that throws in place() shows a message and keeps the draft", async () => {
  register("tools", { id: "cams", label: "Cameras", create: ({ editor }) => ({ place: () => editor.change(() => { throw new Error("no"); }) }) });
  register("tools", { id: "slow", label: "Slow", create: () => ({ place: async () => { throw new Error("later"); } }) });
  const warn = console.warn; console.warn = () => {};
  try {
    const el = editor({ name: "F" });
    el._startTools(true);
    el._setTool("cams");
    el._onCanvasClick({ x: 1, y: 1 });
    el._setTool("slow");
    el._onCanvasClick({ x: 1, y: 1 });
    await new Promise((r) => setTimeout(r));
    assert.deepEqual(said_, ["Cameras: no", "Slow: later"]);
    assert.ok(el._draft);
  } finally { console.warn = warn; }
});

test("a tap waited for ends with its tool", () => {
  let got = 0;
  const tool = (extra) => ({ id: "cams", create: ({ editor }) => ({ start: () => editor.awaitTap(() => got++), ...extra }) });
  for (const end of [
    (el) => { globalThis.pitterpatterAddons.tools.length = 0; el._startTools(false); },
    (el) => { globalThis.pitterpatterAddons.tools[0] = { id: "cams", create: () => ({}) }; el._startTools(false); },
    (el) => el.disconnectedCallback(),
  ]) {
    globalThis.pitterpatterAddons = undefined;
    register("tools", tool());
    const el = editor({ name: "F" });
    el._startTools(true);
    assert.ok(el._waiting());
    end(el);
    assert.ok(!el._waiting());
    el._mapTap({ x: 0, y: 0 });
  }
  assert.equal(got, 0);
});

test("a tap that throws is reported and does not reach the map", () => {
  register("tools", { id: "cams", create: ({ editor }) => ({ start: () => editor.awaitTap(() => { throw new Error("boom"); }) }) });
  const el = editor({ name: "F" });
  el._startTools(true);
  assert.doesNotThrow(() => el._mapTap({ x: 0, y: 0 }));   // a throw here would leave the browser click to place something
});

test("delete still asks when the tool's name() fails, and not when it answers nothing", async () => {
  for (const [name, item, want] of [
    [() => { throw new Error("boom"); }, { name: "Porch" }, 'Delete camera "Porch"?'],
    [() => { throw new Error("boom"); }, {}, 'Delete camera "camera"?'],
    [async () => { throw new Error("boom"); }, { name: "Porch" }, 'Delete camera "Porch"?'],
    [() => "", { name: "Porch" }, null],
  ]) {
    globalThis.pitterpatterAddons = undefined; asked.length = 0;
    register("layers", addonLayer);
    register("tools", { id: "cams", kind: "camera", noun: "camera", create: () => ({ name }) });
    const floor = { name: "F", cameras: [{ id: "c1", ...item }] };
    const el = editor(floor);
    el._selection = { kind: "camera", index: 0 };
    el._snapshot = () => {};
    await el._deleteSelection();
    assert.deepEqual(asked, want ? [want] : []);
  }
});

/** A tool "cams" and the editor it was handed. */
function handed(more = {}) {
  let api;
  register("tools", { id: "cams", kind: "camera", create: ({ editor }) => (api = editor, {}), ...more });
  register("layers", addonLayer);
  const floor = { name: "F", zones: [{ entity_id: "Den" }], cameras: [{ id: "c1", cords: { x: 1, y: 1 } }] };
  const el = editor(floor);
  el._floorObj = () => el._draft.floor[0];
  el._refreshAlignment = () => {};
  el._startTools(true);
  return { el, api, floor };
}

test("a change() that throws puts the draft back: no undo step, nothing unsaved, redo kept", () => {
  const { el, api, floor } = handed();
  el._redo = ["kept"];
  const before = JSON.stringify(floor);
  assert.throws(() => api.change(() => { api.floor().cameras.length = 0; api.floor().zones = []; throw new Error("half"); }), /half/);
  assert.equal(JSON.stringify(el._draft.floor[0]), before);
  assert.deepEqual([el._undo.length, el._redo.length, el._redo[0], !!el._dirty], [0, 1, "kept", false]);
});

test("a change() that answers a rejected promise is reported", async () => {
  const { api } = handed();
  const warn = console.warn, warnings = []; console.warn = (...a) => warnings.push(a.join(" "));
  try {
    api.change(async () => { throw new Error("later"); });
    await new Promise((r) => setTimeout(r));
    assert.match(warnings.join(), /cams: change/);
  } finally { console.warn = warn; }
});

test("an editor whose tool was replaced, removed or taken off the page does nothing", () => {
  const all = (api) => {
    api.change(() => { api.floor().zones = []; });
    api.select("zone", 0);
    api.awaitTap(() => {});
    api.message("hello");
    api.refresh();
    api.useSelect();
    api.map.setLayerData("cams", 1);
  };
  const untouched = (el) => assert.deepEqual([el._draft.floor[0].zones.length, el._selection, el._tap, said_.length, el._undo.length, el._map.layers.cams, el._tool],
    [1, null, null, 0, 0, undefined, "cams"]);
  for (const end of [
    (el) => { globalThis.pitterpatterAddons.tools[0] = { id: "cams", create: () => ({}) }; el._startTools(false); },
    (el) => { globalThis.pitterpatterAddons.tools.length = 0; el._startTools(false); el._tool = "cams"; },
    (el) => { el.isConnected = false; el.disconnectedCallback(); },
  ]) {
    globalThis.pitterpatterAddons = undefined; said_.length = 0;
    const { el, api } = handed();
    el._tool = "cams";
    let asked = 0; el.requestUpdate = () => asked++;
    end(el);
    asked = 0;
    all(api);
    untouched(el);
    assert.equal(asked, 0);
  }
  globalThis.pitterpatterAddons = undefined;
  const { el, api } = handed();
  el.isConnected = false; el.disconnectedCallback(); el.isConnected = true;
  api.map.setLayerData("cams", 2);
  assert.equal(el._map.layers.cams, 2, "attached again, it works again");
});

test("edit() and remove() act only on a selection of the tool's own kind", async () => {
  const { el, api } = handed();
  el._selection = { kind: "zone", index: 0 };
  api.edit("entity_id", "Other");
  await api.remove();
  assert.deepEqual([el._draft.floor[0].zones.map((z) => z.entity_id), asked.length], [["Den"], 0]);
  el._selection = { kind: "camera", index: 0 };
  api.edit("name", "Porch");
  assert.equal(el._draft.floor[0].cameras[0].name, "Porch");
  await api.remove();
  assert.equal(el._draft.floor[0].cameras.length, 0);
});

test("a room option's edit() acts only on the room it was drawn for", () => {
  let edit;
  register("roomOptions", { id: "r", render: (ctx) => (edit = ctx.edit, "") });
  const floor = { name: "F", zones: [{ entity_id: "Den" }, { entity_id: "Hall" }] };
  const el = editor(floor);
  el._renderSelection({ kind: "zone", index: 0 }, floor);
  el._selection = { kind: "zone", index: 1 };
  edit("hold_s", 5);
  assert.deepEqual(floor.zones.map((z) => z.hold_s), [undefined, undefined]);
  el._selection = { kind: "zone", index: 0 };
  edit("hold_s", 5);
  assert.deepEqual(floor.zones.map((z) => z.hold_s), [5, undefined]);
});

test("a tool whose members or answers throw when read stops neither setup, drawing nor teardown", () => {
  const boom = (name) => Object.defineProperty({}, name, { get() { throw new Error(name); }, enumerable: true });
  const warn = console.warn; console.warn = () => {};
  try {
    for (const made of [...["then", "start", "stop", "left", "place", "placing", "name", "renamedRoom", "renderPicker", "renderSelection"].map(boom),
      { start: () => boom("then"), stop: () => boom("then"), renderPicker: () => boom("then") }]) {
      globalThis.pitterpatterAddons = undefined;
      const { el, floor } = handed({ create: () => made });
      register("tools", { id: "next", create: () => ({ start: () => { floor.started = true; } }) });
      el._startTools(false);
      el._setTool("cams");
      el._onCanvasClick({ x: 5, y: 5 });
      el._renderLayerItem({ kind: "camera", index: 0 }, floor.cameras[0], floor);
      el.render?.toString();
      el._renamedByTools?.();
      el._selection = { kind: "zone", index: 0 };
      el._edit("entity_id", "Study");
      el._waiting(); el.atRest;
      el._setTool("select");
      el.willUpdate(new Map([["_selection", null]]));
      el.disconnectedCallback();
      assert.ok(floor.started);
      assert.equal(el._tap, null);
    }
  } finally { console.warn = warn; }
});

test("a tap is taken once, and choosing another tool clears it", () => {
  let got = 0;
  const { el, api } = handed();
  el._tool = "cams";
  api.awaitTap(() => { got++; throw new Error("boom"); });
  const warn = console.warn; console.warn = () => {};
  try { el._mapTap({ x: 0, y: 0 }); el._mapTap({ x: 0, y: 0 }); } finally { console.warn = warn; }
  assert.equal(got, 1);
  api.awaitTap(() => got++);
  el._setTool("cams");
  assert.ok(el._waiting(), "the same tool again keeps it");
  el._setTool("remark");
  assert.ok(!el._waiting());
});

test("undo and redo keep an add-on's own fields, and drop only what a save drops", () => {
  const floor = { name: "F", receivers: [{ entity_id: "p", label: "shown", unmatched: true }], pins: [{ name: "a", linked: true, miss: 1, missLabel: "x" }],
    cameras: [{ label: "Door", linked: "yes", miss: 2, missLabel: "m", unmatched: false }] };
  const el = editor(floor);
  const back = JSON.parse(el._serial()).floor[0];
  assert.deepEqual(back.cameras, floor.cameras);
  assert.deepEqual([back.receivers, back.pins], [[{ entity_id: "p" }], [{ name: "a" }]]);
});

test("a tool a render made first is started, once", () => {
  let starts = 0;
  const el = editor({ name: "F" });
  el._startTools(true);
  register("tools", { id: "cams", create: () => ({ start: () => starts++ }) });
  el._toolFor(slot("tools").find((t) => t.id === "cams"));
  el._startTools(false);
  el._startTools(false);
  assert.equal(starts, 1);
});

test("an add-on arriving in Edit leaves unsaved edits, the selection, undo and the tool", () => {
  const floor = { name: "F", zones: [{ entity_id: "Den" }] };
  const el = editor(floor);
  el.connectedCallback();
  el._selection = { kind: "zone", index: 0 };
  el._edit("entity_id", "Study");
  el._setTool("measure");
  const had = [el._draft, el._selection, el._undo, el._dirty, el._tool];
  let started = 0;
  register("tools", { id: "cams", create: () => ({ start: () => started++ }) });
  heard["pitterpatter-addons"]();
  assert.equal(started, 1);
  [el._draft, el._selection, el._undo, el._dirty, el._tool].forEach((now, i) => assert.equal(now, had[i]));
  assert.equal(floor.zones[0].entity_id, "Study");
});

test("Leave on a floor switch throws the unsaved draft away; a save on its way keeps it", async () => {
  const stored = { floor: [{ name: "F", zones: [] }, { name: "G", zones: [] }] };
  const leaving = async (saving) => {
    const el = editor({ name: "F", zones: [] });
    el.data = { layout: stored };
    el._draft = { floor: [{ name: "F", zones: [{ zone_id: "new" }] }, { name: "G", zones: [] }] };
    Object.assign(el, { _dirty: true, _saving: saving?.(el), _autosave: true, _editedAt: -1e9, _markPins() {}, _refreshAlignment() {} });
    let saves = 0;
    el._saveNow = async () => { saves++; };
    const answer = el.confirmLeave("Switch to G");
    el._autosaveTick();
    assert.equal(saves, 0, "auto-save waits for the answer");
    assert.equal(await answer, true);
    return el;
  };
  const el = await leaving();
  assert.equal(asked.length, 1);
  assert.equal(el.unsaved, false);
  assert.equal(JSON.stringify(el._draft), JSON.stringify(stored));
  const later = (dirty) => async (el) => { await new Promise((r) => setTimeout(r)); el._dirty = dirty; };
  assert.equal((await leaving(later(false)))._draft.floor[0].zones.length, 1, "saved: the draft is the stored plan");
  assert.equal((await leaving(later(true)))._draft.floor[0].zones.length, 0, "the save failed: thrown away after all");
});

test("the toolbar is short: No-go and Anchor are Expert's, Scale is up front until the floor has one", () => {
  const el = editor({ name: "F", scale: null });
  const ids = (rows) => rows.filter((t) => t.basic).map((t) => t.id);
  assert.deepEqual(ids(el._toolRows()), ["select", "receiver", "zone", "subzone", "measure", "remark"]);
  el._floorObj().scale = 100;
  assert.deepEqual(ids(el._toolRows()), ["select", "receiver", "zone", "subzone", "remark"]);
  assert.ok(el._toolRows().every((t) => !["nogo", "pin"].includes(t.id)));
  el.expert = true;
  assert.equal(el._toolRows().filter((t) => ["nogo", "pin"].includes(t.id)).length, 2);
});

test("a second floor is offered Anchor until the server registers every floor", () => {
  const el = editor({ name: "B" });
  el._draft.floor.push({ name: "A" });
  const offered = () => el._toolRows().some((t) => t.id === "pin");
  assert.ok(offered());
  el._alignment = { floors: { A: { ok: true, pins: 3 }, B: { ok: false, pins: 3 } } };   // each shares names, not two with a registered floor
  assert.ok(offered());
  el._alignment.floors.B.ok = true;
  assert.ok(!offered());
  el._alignment.floors.A.pins = 1;   // a reference nothing can register against
  assert.ok(offered());
});

test("only Select drags a room, and Discard holds auto-save while it asks", async () => {
  const el = editor({ name: "B" }), locks = [];
  el._map.setLocks = (l) => locks.push(l.zone);
  el._setTool("receiver");
  el._setTool("select");
  assert.deepEqual(locks, [true, "others"]);
  let held;
  el._dirty = true;
  el._syncDraft = () => {};
  el.dispatchEvent = () => {};
  heard.asking = () => { held = el._leaving; };
  await el._discard();
  delete heard.asking;
  assert.deepEqual([held, el._leaving], [true, false]);
});

test("an add-on's tool cannot take the id of a tool that is only hidden", () => {
  register("tools", { id: "nogo", create: () => ({}) });
  assert.ok(!editor({ name: "B" })._toolRows().some((t) => t.id === "nogo"));
});

test("auto-save is on unless it was turned off", () => {
  assert.equal(new PitterPatterEdit()._autosave, true);
});

test("a tool that ends by itself hands the rooms back to Select", () => {
  const floor = { name: "F", scale: 50, zones: [], receivers: [] };
  const el = editor(floor);
  const locks = {};
  Object.assign(el._map, { setLocks: (l) => Object.assign(locks, l), finishDraft: () => [{ x: 0, y: 0 }, { x: 9, y: 0 }, { x: 9, y: 9 }] });
  el._pushFloor = () => {};
  el._setTool("zone");
  assert.equal(locks.zone, true);
  el._closeDraft();
  assert.deepEqual([el._tool, locks.zone, floor.zones.length], ["select", "others", 1]);
  el._setTool("receiver");
  el._placing = "aa:bb";
  el._placeReceiver({ x: 1, y: 1 });
  assert.deepEqual([el._tool, locks.zone, floor.receivers.length], ["select", "others", 1]);
  el._setTool("measure");
  el._measure = { a: { x: 0, y: 0 }, b: { x: 100, y: 0 } };
  el._applyMeasure(1);
  assert.deepEqual([el._tool, locks.zone, floor.scale], ["select", "others", 100]);
});

test("deleting a floor ends the undo history, which has the floor and not its picture", async () => {
  const kept = { name: "F" }, gone = { name: "Up", zones: [], receivers: [] };
  const el = editor(gone);
  Object.assign(el, { _draft: { floor: [kept, gone] }, _undo: ["a step with the floor in it"], _redo: ["another"], _pushFloor() {}, dispatchEvent() {} });
  el._save = async () => false;       // a save that failed: nothing is deleted, and nothing forgotten
  await el._removeFloor();
  assert.deepEqual([[...el._draft.floor], [...el._undo], [...el._redo]], [[kept, gone], ["a step with the floor in it"], ["another"]]);
  let during;
  el._save = async () => { during = el._undo.length; return true; };       // no Undo while the save is on its way
  await el._removeFloor();
  assert.deepEqual([[...el._draft.floor], [...el._undo], [...el._redo], during], [[kept], [], [], 0]);
});

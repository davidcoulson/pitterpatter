// The mmWave tool in PitterPatter's own editor: placing, the live targets, lining a sensor up, and a room's settings.
// Run: node --test tests/frontend/tool-radar.test.mjs
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = Object.assign(new EventTarget(), { devicePixelRatio: 1 });
const root = "../../../../custom_components/pitterpatter/frontend/";
const addonsJs = await import(root + "pitterpatter-addons.js");
const { slot, guarded, answered, said, toolRows, mapTool } = addonsJs;
await import("../../custom_components/pitterpatter_radar/frontend/pitterpatter-tool-radar.js");
await import("../../custom_components/pitterpatter_radar/frontend/pitterpatter-room-mmwave.js");
const { roomRows } = await import(root + "pitterpatter-settings.js");

const said_ = [], asked = [], heard = {};
const source = readFileSync(new URL(root + "pitterpatter-edit.js", import.meta.url), "utf8");
const { PitterPatterEdit } = runInNewContext(source.replace(/^import .*;$/gm, "") + "\n({ PitterPatterEdit });", {
  LitElement: class { connectedCallback() {} disconnectedCallback() {} }, window: { addEventListener: (name, fn) => { heard[name] = fn; }, removeEventListener() {} },
  roomRows, ROOM_STEPS: [], mapUrlFor: () => null, proxyName: String, uiSwitch: (o) => o, uiColour: (o) => o, uiField: (o) => o, thingHue: () => 0, sameName: () => false, slugTwin: () => null, clearTimeout, answered, css: () => "", pickedStyle: "", sharedStyles: "", widgetStyles: "", mapOverlayStyles: "",
  planKey: JSON.stringify, customElements: { get: () => true }, performance, setTimeout, setInterval, clearInterval, slot, guarded, drawn: addonsJs.drawn, said, toolRows, mapTool, nothing: "",
  lit: { html: (s, ...v) => ({ s, v }), nothing: "" },
  ui: { uiButton: (o) => o, uiIconButton: (o) => o, uiSelect: (o) => o, uiSwitch: (o) => o, uiField: (o) => o, fmtLen: String, lenUnit: () => "m", toDisplayLen: (v) => v, fromDisplayLen: Number, isImperial: () => false }, html: (s, ...v) => ({ s, v }), uiButton: (o) => o, uiSelect: (o) => o, fmtLen: String,
  toast: (_el, text) => said_.push(text), confirmAsync: async (text) => { asked.push(text); return true; },
});

beforeEach(() => { said_.length = 0; asked.length = 0; });

function editor(floor) {
  const el = new PitterPatterEdit();
  const map = { layers: {}, setSelection() {}, invalidate() {}, setTool(t) { this.tool = t; }, cancelDraft() {}, setLayerData(id, v) { this.layers[id] = v; }, destroy() {}, setFloor() {}, setOffline() {}, setPinGhosts() {} };
  Object.assign(el, { _map: map, _draft: { floor: [floor] }, floor: floor.name, hass: { user: { is_admin: true }, areas: {}, callWS: async () => null }, data: {}, requestUpdate() {} });
  el._floorObj = () => floor;
  el._mapPoint = (e) => ({ x: e.x, y: e.y });
  return el;
}

test("a sensor is deleted without asking", async () => {
  const floor = { name: "F", radars: [{ room: "Den" }] };
  const el = editor(floor);
  el._selection = { kind: "radar", index: 0 };
  await el._deleteSelection();
  assert.deepEqual([floor.radars.length, asked.length], [0, 0]);
});

test("the mmWave tool places, polls and renders with only what it is handed, and stop() ends the poll", async () => {
  const floor = { name: "F", scale: 100, zones: [{ entity_id: "Den" }] }, sent = [];
  const el = editor(floor);
  el.hass.callWS = async (m) => (sent.push(m.type), m.type.endsWith("devices")
    ? { devices: [{ device_id: "d1", name: "R", range_m: 6, has_z: false }] }
    : { targets: [{ index: 1, cords: [1, 2] }], room: "Den" });
  const o = () => "";
  const reg = slot("tools").find((t) => t.id === "radar"), radar = reg.create({
    lit: { html: (s, ...v) => ({ s, v }), nothing: "" },
    ui: { uiButton: o, uiIconButton: o, uiSelect: o, uiSwitch: o, uiField: o, fmtLen: o, lenUnit: o, toDisplayLen: () => 1, fromDisplayLen: o, isImperial: () => false },
    editor: el._editor(reg),
  });
  el._made.set(reg.id, { reg, tool: radar });
  await radar.start();
  assert.ok(el._map.layers.radars.d1);
  radar.place({ x: 1, y: 2 });
  assert.equal(floor.radars.length, 1);
  assert.equal(el._undo.length, 1);
  floor.radars[0].device_id = "d1";
  assert.ok(radar.renderSelection(floor.radars[0]));
  await new Promise((r) => setTimeout(r));
  assert.equal(el._map.layers.radar_live.targets.length, 1);
  radar.calib = { stage: "done", result: { turn: 5, heading: 5, height: 2, reportedM: 3, actualM: 2 } };
  assert.ok(radar.renderSelection(floor.radars[0]));
  radar.stop();
  assert.deepEqual([radar.timer, radar.calib, el._map.layers.radar_live], [null, null, null]);
});

/** An editor with the mmWave tool made and its one sensor selected, a target in view. */
async function radarSelected() {
  const floor = { name: "F", scale: 1, radars: [{ radar_id: "r1", device_id: "d1", cords: { x: 1, y: 2 } }] };
  const el = editor(floor);
  el.hass.callWS = async (m) => m.type === "pitterpatter/radar/targets" ? { targets: [{ index: 1, cords: [1, 1] }] } : { devices: [] };
  el._selection = { kind: "radar", index: 0 };
  const radar = el._toolFor(slot("tools").find((t) => t.id === "radar"));
  const render = () => el._renderLayerItem(el._selection, floor.radars[0], floor);
  render();
  await new Promise((r) => setTimeout(r));
  return { el, floor, radar, render };
}

test("no poll starts while the editor is off the page", async () => {
  const { el, radar, render } = await radarSelected();
  assert.ok(radar.timer);
  el.isConnected = false;
  el.disconnectedCallback();
  render();   // Lit still renders a detached element
  const timer = radar.timer;
  radar.stop();
  assert.equal(timer, null);
  el.isConnected = true;
  el.connectedCallback();
  render();
  assert.ok(radar.timer, "back on the page it polls again");
  radar.stop();
});

test("selecting the selected sensor again keeps its targets", async () => {
  const { el, radar, render } = await radarSelected();
  const old = el._selection;
  el._selection = { kind: "radar", index: 0 };
  el.willUpdate(new Map([["_selection", old]]));
  assert.equal(radar.live?.length, 1);
  assert.equal(el._map.layers.radar_live?.targets.length, 1);
  render();
  el._selection = null;
  el.willUpdate(new Map([["_selection", old]]));
  assert.deepEqual([radar.live, radar.timer, el._map.layers.radar_live], [null, null, null]);
});

test("lining an mmWave sensor up still takes its tap after another tool was chosen", async () => {
  const { el, floor, radar, render } = await radarSelected();
  el._floorObj = () => floor;
  radar.calibStart();
  el._selection = { kind: "radar", index: 0 };
  radar.calibFreeze({ index: 1, cords: [1, 1], x_m: 0, y_m: 2 });
  el._setTool("remark");
  render();
  assert.ok(el._waiting());
  el._mapTap({ x: 4, y: 4 });
  assert.equal(radar.calib.stage, "done");
  radar.stop();
});

test("the mmWave rows edit hold_s and presence_entity", () => {
  const edits = [];
  const [rows] = roomRows(true, { lit: { html: (strings, ...values) => ({ strings, values }) }, ui: { uiSelect: (o) => o, uiField: (o) => o }, room: { hold_s: 30 }, edit: (...a) => edits.push(a), data: {}, hass: { states: {} } });
  const [hold, sensor] = rows.values;
  assert.equal(hold.label, "Stays occupied for (s)");
  assert.equal(hold.value, 30);
  assert.equal(sensor.label, "Presence sensor");
  hold.onChange("60");
  sensor.onChange("binary_sensor.x");
  sensor.onChange("");
  assert.deepEqual(edits, [["hold_s", "60"], ["presence_entity", "binary_sensor.x"], ["presence_entity", undefined]]);
});

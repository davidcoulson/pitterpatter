// The Lab and Advice tabs: how they register, what they ask the core, and that every card draws what it is answered.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { recall, register, remember, tabs as mine } from "../../custom_components/pitterpatter_lab/frontend/lab-model.js";

const CORE = new URL("../../../../custom_components/pitterpatter/frontend/", import.meta.url);

// Enough of a browser to define the elements and call their methods: nothing is drawn.
globalThis.HTMLElement = class extends EventTarget {};
globalThis.document = Object.assign(new EventTarget(), { createTreeWalker: () => ({}), createComment: () => ({}), visibilityState: "visible" });
globalThis.window = new EventTarget();
const store = new Map();
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
const defined = new Map();
globalThis.customElements = {
  get: (name) => defined.get(name),
  define(name, cls) { if (defined.has(name)) throw new Error(`${name} is already defined`); defined.set(name, cls); },
};
const lit = await import(new URL("lit.js", CORE)), realUi = await import(new URL("pitterpatter-ui.js", CORE));
const map = await import(new URL("pitterpatter-map.js", CORE));
const { panelTabs, tabTag, tabs } = await import(new URL("pitterpatter-addons.js", CORE));

let said, agreed;
const ui = {
  ...realUi,
  toast: (_el, text) => said.push(text),
  confirmAsync: async () => agreed,
  callWS: async (_el, hass, msg) => { try { return await hass.callWS(msg); } catch (err) { said.push(err.message); return null; } },
};
const [advice, lab] = mine;
const tags = { lab: await lab.load({ lit, ui, map }), advice: await advice.load({ lit, ui, map }) };

const square = [{ x: 0, y: 0 }, { x: 400, y: 0 }, { x: 400, y: 400 }, { x: 0, y: 400 }];
const layout = () => ({ floor: [{ name: "F", scale: 100, zones: [{ entity_id: "Hall", cords: square }], receivers: [{ entity_id: "a", cords: { x: 1, y: 2 } }] }], tuning: {} });

/** An element of a tab's, as the panel makes it, with the core answering from `answers`. */
function open(which, answers = {}) {
  const el = new (defined.get(tags[which]))();
  const asked = [], fired = [];
  el.hass = {
    user: { is_admin: true }, config: { unit_system: { length: "km" } }, states: {},
    callWS: async (msg) => {
      asked.push(msg);
      const a = answers[msg.type];
      if (a instanceof Error) throw a;
      return typeof a === "function" ? a(msg) : a ?? null;
    },
  };
  el.data = { layout: layout(), tuning_spec: { zone_switch_secs: { type: "float", default: 20, label: "Switch hold" } } };
  for (const name of ["layout-changed", "show-spots"]) el.addEventListener(name, (e) => fired.push(e));
  return { el, asked, fired };
}

/** The text of a template and all in it; a card that names something undefined throws here. */
function text(t) {
  if (Array.isArray(t)) return t.map(text).join("");
  if (t?.strings) return t.strings.reduce((out, s, i) => out + s + (i < t.values.length ? text(t.values[i]) : ""), "");
  return ["string", "number"].includes(typeof t) ? String(t) : "";
}

beforeEach(() => {
  delete globalThis.pitterpatterAddons;
  store.clear();
  said = [];
  agreed = true;
});

test("the panel takes both tabs: Advice in the core's place, Lab as a new one, for administrators, behind Setup", () => {
  mine.forEach(register);
  mine.forEach(register);   // the module can be loaded twice
  assert.equal(globalThis.pitterpatterAddons.tabs.length, 2);
  const core = { modes: [["live", "Live", "mdi:map"], ["advice", "Advice", "mdi:x"]], setup: ["advice"], floors: new Set(["live"]), admin: new Set(["advice"]) };
  const shown = panelTabs(core, tabs());
  assert.deepEqual(shown.modes.map(([id]) => id), ["live", "advice", "lab"]);
  assert.deepEqual([...shown.addon.keys()].sort(), ["advice", "lab"]);
  assert.ok(["advice", "lab"].every((id) => shown.admin.has(id) && [...shown.setup].includes(id)));
});

test("the panel's own loader finds each tab's element, and a page without the map says to reload", async () => {
  for (const [tab, tag] of [[lab, "pitterpatter-lab-tab"], [advice, "pitterpatter-lab-advice"]]) {
    assert.equal(await tabTag(tab, { lit, ui, map }, (t) => defined.get(t)), tag);
  }
  const { define } = await import("../../custom_components/pitterpatter_lab/frontend/advice-tab.js");
  const was = defined.get("pitterpatter-lab-advice");
  defined.delete("pitterpatter-lab-advice");
  assert.throws(() => define({ lit, ui }), /reload/);
  defined.set("pitterpatter-lab-advice", was);
});

test("a broken global costs the tabs, not the page", () => {
  globalThis.pitterpatterAddons = { tabs: "?" };
  mine.forEach(register);
  assert.equal(globalThis.pitterpatterAddons.tabs, "?");
});

test("the Lab page draws before anything was asked", () => {
  const { el } = open("lab");
  const page = text(el.render());
  for (const title of ["Stability", "Accuracy", "Try a room setting", "Proxy self-test", "Proxies against real fixes"]) assert.match(page, new RegExp(title));
  assert.match(page, /Switch hold/, "a setting to try goes by the server's label");
});

test("stability: a window, a baseline saved, compared with and deleted", async () => {
  const room = { changes_per_thing_hour: 1.5, flip_ratio: 0.2, median_of_median_dwell_s: 300, far_moves_per_thing_day: 2 };
  let kept = [];
  const { el, asked } = open("lab", {
    "pitterpatter/kpi": (m) => ({
      hours: m.hours, summary: { pitterpatter_room: room }, entities: { "sensor.fry_pitterpatter_room": { changes_per_hour: 2, flip_ratio: 0.5, median_dwell_s: 60, dead: 0 } },
      ...(m.baseline ? { baseline: { name: m.baseline }, deltas: { summary: { pitterpatter_room: room }, entities: {} } } : {}),
    }),
    "pitterpatter/kpi/baselines": () => ({ baselines: kept }),
    "pitterpatter/kpi/baseline/save": (m) => { kept = [{ name: m.name, hours: m.hours, saved_at: "2026-12-27" }]; return { name: m.name, things: 1 }; },
    "pitterpatter/kpi/baseline/delete": () => { kept = []; return { deleted: "before" }; },
  });
  el._baselineName = " before ";
  await el._saveBaseline();
  assert.equal(el._baseline, "before");
  await el._runKpi();
  assert.deepEqual(asked.at(-1), { type: "pitterpatter/kpi", hours: 12, baseline: "before" });
  assert.match(text(el.render()), /vs before[\s\S]*Δ chg\/h/);
  await el._deleteBaseline("before");
  assert.equal(el._baseline, "");
  assert.equal(el._kpi.deltas, undefined);
  assert.doesNotMatch(text(el.render()), /vs before/);
});

test("the pins' accuracy, a replay and the proxy report are drawn as answered", async () => {
  const counts = { switches: 9, bounces: 2 };
  const { el, asked } = open("lab", {
    "pitterpatter/truth/evaluate": { marks: [1], things: { fry: { marks: 1, mean_m: 1.2, room_ok: 0.75 } } },
    "pitterpatter/replay": { things: 1, hours: 6, base: { ...counts, agree: 0.8 }, trial: { switches: 7, bounces: 3 }, logged: counts, things_changed: { fry: { base: counts, trial: counts } } },
    "pitterpatter/receiver_report": { hours: 6, rows: [{ floor: "F", receiver: "a", heard: 60, bias_m: -2.5, off_m: 2.6 }], silent: [{ floor: "F", receiver: "b" }] },
  });
  await el._runReplay();
  assert.deepEqual([said, asked], [["Enter a value to try"], []]);
  el._replayValue = "30";
  await el._runReplay();
  assert.deepEqual(asked.at(-1), { type: "pitterpatter/replay", tuning: { zone_switch_secs: 30 }, hours: 6 });
  await el._runAccuracy();
  await el._runReport();
  const page = text(el.render());
  assert.match(page, /75%/);
  assert.match(page, /not much at this match/);
  assert.match(page, /1 placed prox/);
});

const misplaced = { entity: "a", floor: "F", room: "Hall", misplaced: true, known: [1, 2], est: [50, 60], est_room: "Den", heard_by: 5, error_m: 4, fit_m: 0.5, placed_fit_m: 3 };
const selftest = { state: 1.4, breakdown: { floors: [{ floor: "F", solved: 1, unsolved: 1 }], rooms: [{ floor: "F", room: "Hall", solved: 1, unsolved: 0, cep95_m: 2 }] },
  result: { receivers: [misplaced], unsolved: [{ entity: "b", floor: "F", heard_by: 0 }] } };

test("a misplaced proxy is moved on the plan as it is stored now, and the panel hears of it", async () => {
  const { el, asked, fired } = open("lab", { "pitterpatter/selftest": selftest, "pitterpatter/layout/get": () => ({ layout: layout() }), "pitterpatter/layout/save": {} });
  await el._runSelftest();
  assert.match(text(el.render()), /proxies agree/);
  agreed = false;
  await el._moveProxy(misplaced);
  assert.equal(asked.length, 1);
  agreed = true;
  await el._moveProxy(misplaced);
  const saved = asked.find((m) => m.type === "pitterpatter/layout/save").layout.floor[0].receivers[0];
  assert.deepEqual(saved.cords, { x: 50, y: 60 });
  assert.deepEqual(fired.map((e) => [e.type, e.bubbles, e.composed]), [["layout-changed", true, true]]);
});

test("a proxy moved since its self-test is left where it is", async () => {
  const moved = layout();
  moved.floor[0].receivers[0].cords = { x: 90, y: 90 };
  const { el, asked, fired } = open("lab", { "pitterpatter/selftest": selftest, "pitterpatter/layout/get": { layout: moved } });
  await el._moveProxy(misplaced);
  assert.ok(!asked.some((m) => m.type === "pitterpatter/layout/save"));
  assert.equal(fired.length, 0);
});

const spot = { x: 10, y: 20 };
const answer = () => ({
  summary: { rooms: 1, to_add: 1, issues: { "no proxy": 1 } }, model: { calibrated: true, pairs: 12 }, usage_hours: 5,
  rooms: [{ floor: "F", room: "Hall", issue: "no proxy", proxies: 0, solved: 0, add: 1, spots: [spot], note: "add one", time_share: 0.5, bounces: 1 }],
  unplaced: [{ name: "Spare", address: "cc", suggest: { room: "Hall", floor: "F", ...spot } }], ignored: [],
  maps: { F: { grid: {}, stars: [spot], bad: [{ x: 0, y: 0, size: 50, kinds: { pin: 1 }, hours: 2, things: ["a"] }] } },
});

test("advice: analysed, drawn, kept in the browser, and still right after a proxy is ignored", async () => {
  const { el, fired } = open("advice", { "pitterpatter/advice": answer, "pitterpatter/scanner/ignore": { ignored: [{ name: "Spare", address: "cc" }] } });
  assert.match(text(el.render()), /Where a proxy would help[\s\S]*Location pins/);
  await el._runAdvice();
  assert.match(text(el.render()), /Heard but not placed[\s\S]*Predicted error/);
  el._errClick({ x: 10, y: 10 });
  assert.match(text(el.render()), /Measured bad here[\s\S]*1 pin placed 3 m or more off/);
  el._errClick({ x: 200, y: 200 });
  assert.match(text(el.render()), /errcard[\s\S]*Hall/);
  await el._ignoreScanner("cc", true);
  assert.deepEqual(open("advice").el._advice.unplaced, []);   // a new element, as after a visit to another page
  el._showSpots("F", [{ ...spot, room: "Hall" }]);
  assert.deepEqual([fired[0].type, fired[0].bubbles, fired[0].composed, fired[0].detail.floor], ["show-spots", true, true, "F"]);
  el.data.layout.floor[0].scale = 50;
  assert.match(text(el.render()), /has changed since this analysis/);
});

test("an answer that comes after the page was left makes no map on it", () => {
  const { el } = open("advice");
  let looked = 0;
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => { looked++; return null; } } });
  el.isConnected = false;
  el.updated();
  assert.equal(looked, 0);
  el.isConnected = true;
  el.updated();
  assert.equal(looked, 1);
});

test("pins: checked, and forgotten after a confirmation", async () => {
  const pin = { id: 3, entity: "fry", floor: "F", t: 1, reasons: ["hurts"], hurts: 1, used_by: 2, net_m: 1, worst: { id: 4, m: 2 } };
  let pins = [pin];
  const { el, asked } = open("advice", {
    "pitterpatter/truth/health": () => ({ checked: 2, history_hours: 24, pins, gaps: [{ entity: "fry", floor: "F", room: "Hall", hours: 2, nearest_pin_m: null, ...spot }] }),
    "pitterpatter/truth/delete": () => { pins = []; return {}; },
  });
  await el._runPinHealth();
  assert.match(text(el.render()), /Pins to look at again[\s\S]*Places without a pin/);
  agreed = false;
  await el._forgetPins([3], "pin 3");
  assert.equal(asked.length, 1);
  agreed = true;
  await el._forgetPins([3], "pin 3");
  assert.deepEqual(asked[1], { type: "pitterpatter/truth/delete", mark_id: 3 });
  assert.doesNotMatch(text(el.render()), /Pins to look at again/);
});

test("a refusal is said, frees the buttons and keeps what was shown", async () => {
  const { el } = open("lab", { "pitterpatter/selftest": new Error("PitterPatter is not running") });
  el._selftest = { ...selftest, at: Date.now() };
  await el._runSelftest();
  assert.deepEqual([said, el._busy], [["PitterPatter is not running"], null]);
  assert.match(text(el.render()), /proxies agree/);
});

test("what the browser keeps lasts a day, and is the core page's own", () => {
  store.set("pitterpatter.selftest", JSON.stringify({ at: Date.now() - 1000, value: { state: 1 } }));
  assert.equal(recall("selftest").state, 1);
  store.set("pitterpatter.selftest", JSON.stringify({ at: Date.now() - 25 * 3600e3, value: { state: 1 } }));
  assert.equal(recall("selftest"), null);
  remember("advice", { rooms: [] });
  assert.deepEqual(recall("advice").rooms, []);
});

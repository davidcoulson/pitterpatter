// The add-on's part of the panel: how it registers, and its section on the core's real Things page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import * as settings from "../../../../custom_components/pitterpatter/frontend/pitterpatter-settings.js";
import { slot } from "../../../../custom_components/pitterpatter/frontend/pitterpatter-addons.js";

const MODULE = "../../custom_components/pitterpatter_vacuums/frontend/pitterpatter-vacuums.js";
let told = 0;
globalThis.window = new EventTarget();
window.addEventListener("pitterpatter-addons", () => { told++; });
// A page that has an older version of the module: this one takes its place, and leaves the others'.
const old = { id: "robots", create: () => ({}) }, other = { id: "theirs", create: () => ({ render: () => "" , load() {}, stop() {} }) };
globalThis.pitterpatterAddons = { interface: 1, thingsSections: [old, other] };
await import(MODULE);

test("each part is registered once, in place of the older one, and the pages are told", () => {
  const { liveDetails, ownPlaces, thingsSections } = globalThis.pitterpatterAddons;
  assert.deepEqual([liveDetails, ownPlaces, thingsSections].map((l) => l.map((r) => r.id)), [["robot"], ["robot"], ["robots", "theirs"]]);
  assert.notEqual(thingsSections[0], old);
  assert.equal(told, 3);
});

test("the panel has the add-on's section once, beside another add-on's", () => {
  assert.deepEqual(slot("thingsSections").map((r) => r.id).sort(), ["robots", "theirs"]);
});

test("a vacuum's details, its dock's words and what marking it says", async () => {
  const [details] = globalThis.pitterpatterAddons.liveDetails, [place] = globalThis.pitterpatterAddons.ownPlaces;
  const thing = { robot: "vacuum.rocky", robot_state: "docked", rms_m: 0.4 };
  assert.ok(details.applies(thing) && place.applies(thing) && !details.applies({}) && !place.applies({}));
  const [row] = details.rows({ lit: { html }, ui: { fmtLen: (m) => `${m} m` }, thing, hass: { states: {} } });
  assert.equal(row.label, "Placed from");
  assert.deepEqual(row.value.values, ["docked", "0.4 m"]);
  assert.match(place.words({ name: "Rocky", floor: "G" }).prompt, /Rocky's dock is on the G plan/);
  const sent = [], answers = [{ fit: { pairs: [1, 2, 3], rms_m: 0.126 } }, { fit: { pairs: [1], rms_m: null } }, {}, null];
  const mark = () => place.mark({ thing, floor: "G", x: 1, y: 2, call: async (m) => { sent.push(m); return answers.shift(); } });
  assert.equal(await mark(), "Dock marked: 3 points agree to 0.13 m");
  assert.equal(await mark(), "Dock marked: 1 points agree to \u2014 m");
  assert.equal(await mark(), "Dock marked");
  assert.equal(await mark(), null);
  assert.deepEqual(sent[0], { type: "pitterpatter/robot/dock", vacuum: "vacuum.rocky", floor: "G", x: 1, y: 2 });
});

const frontend = (file) => readFileSync(new URL(`../../../../custom_components/pitterpatter/frontend/${file}`, import.meta.url), "utf8");
const html = (strings, ...values) => ({ strings, values });
const toasts = [];
const ui = {
  uiSelect: (o) => o, uiField: (o) => o, uiSwitch: (o) => o, uiButton: (o) => o,
  callWS: (host, hass, message) => hass.callWS(message), toast: (host, message) => toasts.push(message), fmtNum: String, confirmAsync: async () => true,
};
const Page = runInNewContext(frontend("pitterpatter-devices.js").replace(/^import .*;$/gm, "") + "\nPitterPatterDevices;", {
  ...ui, ...settings, lit: { html, nothing: "" }, ui, html, nothing: "", css: () => "",
  LitElement: class { connectedCallback() {} disconnectedCallback() {} }, customElements: { get: () => true, define() {} },
  window: { addEventListener() {}, removeEventListener() {} }, setInterval: () => 0, clearInterval() {}, setTimeout, clearTimeout,
  CustomEvent: class { constructor(type) { this.type = type; } },
  pickedStyle: "", sharedStyles: "", widgetStyles: "", thingColor: () => "", classIcon: () => null, pronounKey: () => "it", lenUnit: () => "m",
  toDisplayLen: (v) => v ?? "", fromDisplayLen: Number, THING_CLASSES: [["tag", "Tag"]], PET_CLASSES: [],
});

/** Every string and every field label in what was rendered. */
const said = (t) => (Array.isArray(t) ? t.map(said).join(" ") : t?.strings ? t.strings.join(" ") + said(t.values) : typeof t === "string" ? t : t?.label ?? "");
const find = (t, label) => (Array.isArray(t) ? t.map((v) => find(v, label)).find(Boolean) : t?.strings ? find(t.values, label) : t?.label === label ? t : undefined);

/** The page's robot section, with a robot list and a Line up that answers when told to. */
function robots() {
  const calls = [];
  let answer;
  const hass = { user: { is_admin: true }, states: {}, callWS: async (m) => {
    calls.push(m.type);
    if (m.type === "pitterpatter/robot/list") return { action_available: true, robots: [{ vacuum: "v.r", name: "Rocky", provider: "ecovacs", map_id: 1, rooms: [{ id: 3, name: "Den" }] }], geometry_sensors: [] };
    return new Promise((resolve) => { answer = resolve; });
  } };
  const layout = { floor: [{ name: "Down", zones: [{ entity_id: "Office" }] }, { name: "Up", zones: [{ entity_id: "Office" }] }] };
  let changed = 0, draws = 0;
  const page = Object.assign(new Page(), { hass, data: { layout }, requestUpdate: () => { draws++; }, dispatchEvent: () => { changed++; }, _refresh() {} });
  const settle = () => new Promise((r) => setTimeout(r));
  const draw = () => page._sections.render(true)[0];
  return { page, calls, draw, settle, answer: (v) => answer(v), changed: () => changed };
}

test("detaching and reattaching keeps what was picked, and a Line up in progress finishes on the page", async () => {
  const { page, calls, draw, settle, answer, changed } = robots();
  page.connectedCallback();
  page._sections.load(true);
  await settle();
  find(draw(), "Floor").onChange("Up");
  find(draw(), "Map geometry sensor").onChange("sensor.map");
  find(draw(), "Match Den").onChange("Office");
  find(draw(), "Line up").onClick();
  page.disconnectedCallback();
  page.connectedCallback();
  assert.equal(find(draw(), "Floor").value, "Up");
  assert.equal(find(draw(), "Map geometry sensor").value, "sensor.map");
  assert.equal(find(draw(), "Match Den").value, "Office");
  assert.equal(find(draw(), "Reading its map…").disabled, true);
  answer({ name: "Rocky" });
  await settle();
  assert.ok(find(draw(), "Line up"));
  assert.equal(page._busy, null);
  assert.equal(changed(), 1);
  assert.deepEqual(calls, ["pitterpatter/robot/list", "pitterpatter/robot/align", "pitterpatter/robot/list"]);
});

test("the first draw and the page's load make one robot list call", async () => {
  const { page, calls, draw, settle } = robots();
  page.connectedCallback();
  draw();
  page._sections.load(true);
  await settle();
  assert.deepEqual(calls, ["pitterpatter/robot/list"]);
});

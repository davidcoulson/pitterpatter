// What the panel does for PitterPatter: Lab: a tab gets the map code, "show-spots" opens the editor, and Advice is one line
// until the add-on's tab takes its place.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/pitterpatter/frontend/";
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
globalThis.OffscreenCanvas ??= class { getContext() { return null; } };
await import(root + "pitterpatter-panel.js");
const map = await import(root + "pitterpatter-map.js");
const lab = { id: "lab", label: "Lab", icon: "mdi:flask", admin: true, setup: true, floors: false, load: () => "x-lab" };

beforeEach(() => { delete globalThis.pitterpatterAddons; });

test("a tab is loaded with the panel's map code", async () => {
  let ctx;
  elements.set("x-lab", class {});
  const el = new (elements.get("pitterpatter-addon-tab"))();
  el.requestUpdate = () => {};
  const tab = { ...lab, load: (given) => { ctx = given; return "x-lab"; } };
  el.tab = tab;
  await el._open(tab);
  assert.deepEqual(Object.keys(ctx), ["lit", "ui", "map"]);
  assert.equal(ctx.map.PitterPatterMap, map.PitterPatterMap);
});

test("show-spots opens the editor on that floor with the spots, from each of Lab's tabs", () => {
  const el = new (elements.get("pitterpatter-panel"))();
  Object.assign(el, { requestUpdate() {}, performUpdate() {}, hass: { user: { is_admin: true }, states: {} }, _mode: "advice" });
  const spots = [{ x: 1, y: 2 }];
  const { _onShowSpots } = el;
  const advice = { ...lab, id: "advice", label: "Advice" };
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [advice, lab] };
  for (const mode of ["lab", "advice"]) {
    Object.assign(el, { _mode: mode, _data: { layout: { floor: [] } } });
    const page = el._renderMode();
    assert.match(page.strings[page.values.indexOf(_onShowSpots)], /@show-spots=$/, mode);
  }
  _onShowSpots({ detail: { floor: "Up", spots } });
  assert.deepEqual([el._mode, el._floor], ["edit", "Up"]);
  assert.equal(el._spots, spots);
});

const text = (t) => (Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("") : typeof t === "string" ? t : "");

test("without PitterPatter: Lab the Advice page says which add-on it comes with, and asks the server for nothing", () => {
  const el = new (elements.get("pitterpatter-health"))();
  const asked = [];
  Object.assign(el, { performUpdate() {}, section: "advice", hass: { user: { is_admin: true }, callWS: async (m) => { asked.push(m.type); return {}; } }, data: {} });
  el.updated(new Map());
  const page = text(el.render());
  assert.match(page, /come with the add-on <a href="https:\/\/github\.com\/davidcoulson\/pitterpatter-lab"[^>]*>PitterPatter: Lab<\/a>/);
  assert.doesNotMatch(page, /button/);
  assert.deepEqual(asked, []);
});

test("Tuning and the Proxies fold say what comes with PitterPatter: Lab, only while its tab is not there", () => {
  const el = new (elements.get("pitterpatter-health"))();
  Object.assign(el, { performUpdate() {}, expert: true, hass: { user: { is_admin: true }, states: {} }, data: {} });
  const page = (section) => { el.section = section; return text(el.render()); };
  const link = '<a href="https://github.com/davidcoulson/pitterpatter-lab" target="_blank" rel="noopener">PitterPatter: Lab</a>';
  const tuning = `The stability figures, accuracy and trying a setting come with the add-on ${link}.`;
  const proxies = `The proxy self-test and the report on proxies against real fixes come with the add-on ${link}.`;
  assert.ok(page("tuning").includes(tuning));
  assert.ok(page("proxies").split('<details class="fold"')[1].includes(proxies), "in the fold");
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [lab] };
  for (const section of ["tuning", "proxies"]) assert.doesNotMatch(page(section), /PitterPatter: Lab/, section);
});

test("Advice keeps its place among the tabs, and the add-on's takes it", () => {
  const el = new (elements.get("pitterpatter-panel"))();
  Object.assign(el, { requestUpdate() {}, performUpdate() {}, hass: { user: { is_admin: true }, states: {} } });
  const ids = () => el._tabs().modes.map(([id]) => id);
  const before = ids();
  assert.ok(before.includes("advice"));
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [{ ...lab, id: "advice", label: "Advice" }, lab] };
  assert.deepEqual(ids(), [...before, "lab"]);
  Object.assign(el, { _mode: "advice", _data: { layout: { floor: [] } } });
  assert.match(el._renderMode().strings[0], /<pitterpatter-addon-tab/);
});

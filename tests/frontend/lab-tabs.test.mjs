// What the panel does for Sextant: Lab: a tab gets the map code, "show-spots" opens the editor, and the cards that Lab
// draws are left out of the core's pages while its tab is there.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/sextant/frontend/";
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
globalThis.OffscreenCanvas ??= class { getContext() { return null; } };
await import(root + "sextant-panel.js");
const map = await import(root + "sextant-map.js");
const lab = { id: "lab", label: "Lab", icon: "mdi:flask", admin: true, setup: true, floors: false, load: () => "x-lab" };

beforeEach(() => { delete globalThis.sextantAddons; });

test("a tab is loaded with the panel's map code", async () => {
  let ctx;
  elements.set("x-lab", class {});
  const el = new (elements.get("sextant-addon-tab"))();
  el.requestUpdate = () => {};
  const tab = { ...lab, load: (given) => { ctx = given; return "x-lab"; } };
  el.tab = tab;
  await el._open(tab);
  assert.deepEqual(Object.keys(ctx), ["lit", "ui", "map"]);
  assert.equal(ctx.map.SextantMap, map.SextantMap);
});

test("show-spots opens the editor on that floor with the spots, from a tab as from the core's page", () => {
  const el = new (elements.get("sextant-panel"))();
  Object.assign(el, { requestUpdate() {}, performUpdate() {}, hass: { user: { is_admin: true }, states: {} }, _mode: "advice" });
  const spots = [{ x: 1, y: 2 }];
  const { _onShowSpots } = el;
  globalThis.sextantAddons = { interface: 1, pictures: [], tabs: [lab] };
  for (const mode of ["lab", "advice"]) {
    Object.assign(el, { _mode: mode, _data: { layout: { floor: [] } } });
    const page = el._renderMode();
    assert.match(page.strings[page.values.indexOf(_onShowSpots)], /@show-spots=$/, mode);
  }
  _onShowSpots({ detail: { floor: "Up", spots } });
  assert.deepEqual([el._mode, el._floor], ["edit", "Up"]);
  assert.equal(el._spots, spots);
});

test("the cards of Lab's tab are left out while it is there", () => {
  const el = new (elements.get("sextant-health"))();
  const cards = ["_renderKpi", "_renderAccuracy", "_renderReplay", "_renderSelftest", "_renderReport", "_renderTuning", "_renderHistory", "_renderReceivers", "_renderProblem"];
  const drawn = (section) => {
    const seen = [];
    for (const name of cards) el[name] = () => { seen.push(name); return ""; };
    Object.assign(el, { performUpdate() {}, section, hass: { user: { is_admin: true } }, data: {} });
    el._sections = { render: () => { seen.push("sections"); return ""; }, sync() {} };
    el.render();
    return seen.sort();
  };
  assert.deepEqual(drawn("tuning"), ["_renderAccuracy", "_renderHistory", "_renderKpi", "_renderReplay", "_renderTuning"]);
  assert.deepEqual(drawn("proxies"), ["_renderProblem", "_renderReceivers", "_renderReport", "_renderSelftest", "sections"]);
  globalThis.sextantAddons = { interface: 1, pictures: [], tabs: [lab] };
  assert.deepEqual(drawn("tuning"), ["_renderHistory", "_renderTuning"]);
  assert.deepEqual(drawn("proxies"), ["_renderProblem", "_renderReceivers", "sections"]);
});

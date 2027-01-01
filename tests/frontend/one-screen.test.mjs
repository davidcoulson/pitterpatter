// The panel as one screen: what Settings lists for whom, and the way back from each page.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/pitterpatter/frontend/";
globalThis.localStorage ??= { getItem: () => null, setItem() {}, removeItem() {} };
await import(root + "pitterpatter-panel.js");
const text = (t) => (Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("") : typeof t === "string" || typeof t === "number" ? String(t) : "");

beforeEach(() => { delete globalThis.pitterpatterAddons; });

function panel({ admin = true, addons = [] } = {}) {
  const el = new (elements.get("pitterpatter-panel"))();
  Object.assign(el, { performUpdate() {}, requestUpdate() {}, hass: { user: { is_admin: admin }, states: {}, callWS: async () => ({}) }, _data: { layout: { floor: [] }, addons, app_version: "1" } });
  return el;
}
const rows = (page) => [...text(page).matchAll(/<span class="navtext"><span>([^<]*)<\/span>/g)].map((m) => m[1]);
const lab = { id: "lab", label: "Lab", icon: "mdi:flask", admin: true, setup: true, floors: false, load: () => "x-lab" };

test("Settings lists an administrator's pages, and a non-admin's two", () => {
  assert.deepEqual(rows(panel()._renderSettings()), ["Is it working?", "Household", "Edit floor plan", "Map look", "Privacy and data", "Extras", "About", "Expert tools"]);
  assert.deepEqual(rows(panel({ admin: false })._renderSettings()), ["Is it working?", "Map look", "About"]);
  for (const admin of [true, false]) assert.match(text(panel({ admin })._renderSettings()), /> Expert<\/label>/, "anyone can switch Expert on");
});

test("Expert tools has Tuning only in Expert, and an add-on's tabs either way", () => {
  const el = panel();
  assert.deepEqual(rows(el._renderTools()), ["Proxies", "Find My and Tiles"], "the proxies table needs no Expert switch");
  assert.ok(!rows(panel({ admin: false })._renderSettings()).includes("Expert tools"));
  el._expert = true;
  assert.deepEqual(rows(el._renderTools()), ["Proxies", "Find My and Tiles", "Tuning"]);
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [lab] };
  el._expert = false;
  assert.ok(rows(el._renderSettings()).includes("Expert tools"));
  assert.deepEqual(rows(el._renderTools()), ["Proxies", "Find My and Tiles", "Lab"]);
});

test("Back goes the way the page was reached, and by the page that lists it after a reload", async () => {
  const el = panel();
  for (const mode of ["settings", "edit", "privacy", "edit"]) await el._setMode(mode);
  assert.deepEqual([el._mode, el._trail], ["edit", ["live", "settings"]]);
  await el._back();
  assert.equal(el._mode, "settings");
  await el._back();
  assert.deepEqual([el._mode, el._trail], ["live", []]);
  for (const [remembered, parent] of [["proxies", "tools"], ["status", "live"], ["privacy", "settings"], ["tuning", "tools"], ["settings", "live"]]) {
    const again = panel();
    again._expert = true;
    again._mode = remembered;
    await again._back();
    assert.equal(again._mode, parent, remembered);
  }
});

test("Back after a reload ends at the map, not between a page and its parent", async () => {
  for (const [remembered, way] of [["proxies", ["tools", "settings", "live"]], ["status", ["live"]], ["tuning", ["tools", "settings", "live"]]]) {
    const el = panel(), went = [];
    el._expert = true;
    el._mode = remembered;
    while (el._mode !== "live" && went.length < 5) { await el._back(); went.push(el._mode); }
    assert.deepEqual(went, way, remembered);
  }
});

test("an add-on in a core page's place is listed once, where its setup flag says", () => {
  const el = panel();
  el._expert = true;
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [{ ...lab, id: "tuning", label: "My tuning", setup: false }, { ...lab, id: "proxies", label: "My proxies" }] };
  const settings = rows(el._renderSettings()), tools = rows(el._renderTools());
  assert.deepEqual([settings.filter((r) => r === "My tuning").length, tools.includes("My tuning")], [1, false]);
  assert.deepEqual([settings.includes("My proxies"), tools.filter((r) => r === "My proxies").length], [false, 1]);
});

test("Expert off takes Tuning away from the way back too", () => {
  const el = panel();
  el._expert = true;
  for (const mode of ["settings", "tools", "tuning"]) el._setMode(mode);
  el._setExpert(false);
  assert.equal(el._mode, "settings");
  assert.ok(!el._trail.includes("tuning"));
});

test("Extras says which add-ons are installed", () => {
  const page = text(panel({ addons: ["pitterpatter_lab"] })._renderExtras());
  assert.equal(rows(panel()._renderExtras()).length, 9);
  assert.equal([...page.matchAll(/>installed<\/span>/g)].length, 1);
});

test("a remembered Occupancy page opens the map's list by room", (t) => {
  const kept = globalThis.localStorage, store = { "pitterpatter.mode": "occupancy" };
  t.after(() => { globalThis.localStorage = kept; });
  globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem() {} };
  assert.equal(panel()._mode, "live");
  assert.equal(new (elements.get("pitterpatter-live"))()._group, "rooms");
  const moved = (store["pitterpatter.mode"] = "occupancy") && panel();
  assert.deepEqual(moved._show, { view: "rooms" }, "a phone opens on Rooms, not the map");
  const live = new (elements.get("pitterpatter-live"))();
  live._showOnMap(moved._show);
  assert.deepEqual([live._mapOpen, live._group], [false, "rooms"]);
  store["pitterpatter.live.group"] = "who";   // chosen since: a reload keeps it
  panel();
  assert.equal(store["pitterpatter.live.group"], "who");
});

test("a phone's floor picker is the map's: slotted under its view switch, unslotted on other pages", () => {
  const el = panel(), floors = [{ name: "Ground" }], bar = (slotted) => text(el._renderFloorBar(el._mode, floors, slotted));
  el._data.layout.floor = [{ name: "Ground", scale: 100, receivers: [{ cords: { x: 1, y: 1 } }], zones: [] }];
  el._skipSetup = true;
  el._mode = "live";
  assert.match(bar(true), /floor-tabs/);
  assert.equal(bar(false), "", "not above the switch too");
  el._property = true;                     // Property takes Live's place: the switch and the picker stay
  assert.match(bar(false), /views narrow-only[\s\S]*floor-tabs/);
  el._property = false;
  el._mode = "edit";
  assert.match(bar(false), /floor-tabs/);
});

test("a phone shows one view, and a name tapped in Rooms opens the map on them", () => {
  const live = new (elements.get("pitterpatter-live"))(), went = [], picked = [];
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, floor: "Ground", _allRows: () => [{ ent: "biscuit", floor: "Loft" }] });
  live._select = (ent) => picked.push(ent);
  live.dispatchEvent = (e) => went.push(e.detail);
  for (const view of ["who", "rooms", "map"]) { live._setView(view); assert.equal(live._mapOpen ? "map" : live._group, view); }
  const tap = { detail: { ent: "biscuit", floor: "Ground" }, preventDefault() { this.taken = true; } };
  live._narrow = () => false;
  live._onThingPicked(tap);
  assert.deepEqual([tap.taken, picked], [undefined, []], "a wide screen keeps the history sheet");
  live._narrow = () => true;
  live._onThingPicked(tap);
  assert.deepEqual([tap.taken, picked, went], [true, ["biscuit"], ["Loft"]]);
  const gone = { ...tap, taken: undefined, detail: { ent: "nobody", floor: "Ground" } };
  live._onThingPicked(gone);
  assert.equal(gone.taken, undefined, "no row for the map to show: the history still opens");
});

test("Settings and back keeps Live's view and pick, from the map or from a list", async () => {
  for (const [mapOpen, group, view] of [[true, "who", "map"], [false, "rooms", "rooms"]]) {
    const el = panel(), left = { _selected: "pepper", _mapOpen: mapOpen, _group: group };
    el.renderRoot = { querySelector: (q) => (q === "pitterpatter-live" ? left : null) };
    el._mode = "live";
    await el._setMode("settings");
    el._setExpert(true);
    await el._setMode("tools");
    await el._back();
    await el._back();
    assert.deepEqual([el._mode, el._show], ["live", { thing: "pepper", view }]);
    const live = new (elements.get("pitterpatter-live"))(), picked = [];
    Object.assign(live, { _select(ent) { picked.push(ent); this._mapOpen = true; }, _setGroup(g) { this._group = g; } });
    live._showOnMap(el._show);
    assert.deepEqual([picked, live._mapOpen, mapOpen || live._group], [["pepper"], mapOpen, mapOpen || "rooms"]);
  }
});

test("an explicit thing to show beats the one kept", async () => {
  const el = panel();
  el._kept = { thing: "pepper", view: "map" };
  el._mode = "status";
  await el._setMode({ mode: "live", show: { proxy: "hall" } });
  assert.deepEqual(el._show, { proxy: "hall" });
});

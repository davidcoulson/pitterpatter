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

test("Settings lists an administrator's pages, with Advanced under them, and a non-admin's three", () => {
  const page = panel()._renderSettings();
  assert.deepEqual(rows(page), ["Is it working?", "Household", "Edit floor plan", "Map look", "Privacy and data", "Extras", "About", "Proxies", "Tuning", "More tools"]);
  assert.match(text(page), /<h3>Advanced<\/h3>/);
  assert.deepEqual(rows(panel({ admin: false })._renderSettings()), ["Is it working?", "Map look", "About"]);
  assert.doesNotMatch(text(panel({ admin: false })._renderSettings()), /Advanced|Expert/);
});

test("More tools lists what Advanced does not name, an add-on's tabs among them", () => {
  const el = panel();
  assert.deepEqual(rows(el._renderTools()), ["Find My and Tiles"]);
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [lab] };
  assert.deepEqual(rows(el._renderTools()), ["Find My and Tiles", "Lab"]);
});

test("Back goes the way the page was reached, and by the page that lists it after a reload", async () => {
  const el = panel();
  for (const mode of ["settings", "edit", "privacy", "edit"]) await el._setMode(mode);
  assert.deepEqual([el._mode, el._trail], ["edit", ["live", "settings"]]);
  await el._back();
  assert.equal(el._mode, "settings");
  await el._back();
  assert.deepEqual([el._mode, el._trail], ["live", []]);
  for (const [remembered, parent] of [["proxies", "settings"], ["bermuda", "tools"], ["status", "live"], ["privacy", "settings"], ["tuning", "settings"], ["settings", "live"]]) {
    const again = panel();
    again._mode = remembered;
    await again._back();
    assert.equal(again._mode, parent, remembered);
  }
});

test("Back after a reload ends at the map, not between a page and its parent", async () => {
  for (const [remembered, way] of [["proxies", ["settings", "live"]], ["status", ["live"]], ["bermuda", ["tools", "settings", "live"]]]) {
    const el = panel(), went = [];
    el._mode = remembered;
    while (el._mode !== "live" && went.length < 5) { await el._back(); went.push(el._mode); }
    assert.deepEqual(went, way, remembered);
  }
});

test("an add-on in a core page's place is listed once, where its setup flag says", () => {
  const el = panel();
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tabs: [{ ...lab, id: "tuning", label: "My tuning", setup: false }, { ...lab, id: "proxies", label: "My proxies" }] };
  const settings = rows(el._renderSettings()), tools = rows(el._renderTools());
  assert.deepEqual([settings.filter((r) => r === "My tuning").length, tools.includes("My tuning")], [1, false]);
  assert.deepEqual([settings.filter((r) => r === "My proxies").length, tools.includes("My proxies")], [1, false]);
});

test("Back closes what is open on the map, then goes back a page; the browser keeps one entry for each", async () => {
  const stack = [null], went = [];
  globalThis.location = { pathname: "/pitterpatter" };
  globalThis.history = { get state() { return stack.at(-1); }, pushState: (s) => stack.push(s), go: (n) => { went.push(n); stack.length += n; } };
  const el = panel(), map = { _selected: "pepper", depth: 0, closeTop() { this.depth -= 1; } };
  el.renderRoot = { querySelector: (q) => (q === "pitterpatter-live" ? map : null) };
  Object.assign(el, { isConnected: true, _path: "/pitterpatter", _mode: "live", _popping: false, _backing: false });
  const back = async () => { stack.pop(); await el._onPop(); };
  map.depth = 2;   // a card, and "That's wrong" over it
  el._syncHistory();
  assert.equal(stack.length, 3);
  await back();
  assert.deepEqual([map.depth, stack.length], [1, 2]);
  await el._setMode("settings");   // the card is kept for the way back
  el._syncHistory();
  assert.equal(history.state.pitterpatter, 2);
  await back();
  assert.deepEqual([el._mode, el._show.thing], ["live", "pepper"]);
  map.depth = 0;   // closed with its own button: our entry is taken back
  el._show = null;
  el._syncHistory();
  assert.deepEqual([went, stack], [[-1], [null]]);
  await el._onPop();
  delete globalThis.location; delete globalThis.history;
});

test("Escape closes the card, and leaves a field or a dialog its own", () => {
  const el = panel(), map = { closed: 0, closeTop() { this.closed += 1; } };
  el.renderRoot = { querySelector: () => map };
  el._mode = "live";
  const press = (path, over) => el._onEscape({ key: "Escape", defaultPrevented: false, composedPath: () => path, ...over });
  press([{ localName: "div" }]);
  press([{ localName: "input" }]);
  press([{ localName: "ha-more-info-dialog" }]);
  press([{ localName: "div" }], { defaultPrevented: true });
  press([{ localName: "div" }], { key: "Enter" });
  assert.equal(map.closed, 1);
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
  assert.equal(live._group, "rooms");
  store["pitterpatter.live.group"] = "who";   // chosen since: a reload keeps it
  panel();
  assert.equal(store["pitterpatter.live.group"], "who");
});

test("a phone's floor picker is the map's: slotted into it, unslotted on other pages", () => {
  const el = panel(), floors = [{ name: "Ground" }], bar = (slotted) => text(el._renderFloorBar(el._mode, floors, slotted));
  el._data.layout.floor = [{ name: "Ground", scale: 100, receivers: [{ cords: { x: 1, y: 1 } }], zones: [] }];
  el._skipSetup = true;
  el._mode = "live";
  assert.match(bar(true), /floor-tabs/);
  assert.equal(bar(false), "", "not above the map too");
  el._mode = "edit";
  assert.match(bar(false), /floor-tabs/);
});

test("a name tapped in Rooms on a phone shows them on the map", () => {
  const live = new (elements.get("pitterpatter-live"))(), went = [], picked = [];
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, floor: "Ground", _allRows: () => [{ ent: "biscuit", floor: "Loft" }] });
  live._select = (ent) => picked.push(ent);
  live.dispatchEvent = (e) => went.push(e.detail);
  for (const [view, group] of [["who", "who"], ["rooms", "rooms"], ["map", "rooms"]]) { live._setView(view); assert.equal(live._group, group); }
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
  for (const group of ["who", "rooms"]) {
    const el = panel(), left = { _selected: "pepper", _group: group };
    el.renderRoot = { querySelector: (q) => (q === "pitterpatter-live" ? left : null) };
    el._mode = "live";
    await el._setMode("settings");
    await el._setMode("tools");
    await el._back();
    await el._back();
    assert.deepEqual([el._mode, el._show], ["live", { thing: "pepper", view: group }]);
    const live = new (elements.get("pitterpatter-live"))(), picked = [];
    Object.assign(live, { _select(ent) { picked.push(ent); }, _setGroup(g) { this._group = g; } });
    live._showOnMap(el._show);
    assert.deepEqual([picked, live._group], [["pepper"], group]);
  }
});

test("an explicit thing to show beats the one kept", async () => {
  const el = panel();
  el._kept = { thing: "pepper", view: "map" };
  el._mode = "status";
  await el._setMode({ mode: "live", show: { proxy: "hall" } });
  assert.deepEqual(el._show, { proxy: "hall" });
});

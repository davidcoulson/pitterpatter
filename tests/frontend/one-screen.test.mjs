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

test("a phone opens on Rooms until a floor is picked, and a wide screen on the map", (t) => {
  const kept = globalThis.localStorage, asked = globalThis.window.matchMedia, store = {};
  t.after(() => { globalThis.localStorage = kept; globalThis.window.matchMedia = asked; });
  globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem() {} };
  const open = (narrow) => { globalThis.window.matchMedia = () => ({ matches: narrow }); return new (elements.get("pitterpatter-live"))(); };
  assert.deepEqual([open(false)._group, open(true)._group], ["who", "rooms"]);
  open(true)._showOnMap({ view: "rooms" });   // back from Settings: no choice was made
  assert.equal(store["pitterpatter.live.group"], undefined);
  open(false)._showOnMap({ view: "rooms" });   // the same, and the screen turned in between
  assert.equal(store["pitterpatter.live.group"], undefined);
  open(true)._setGroup("who");
  assert.equal(open(true)._group, "who", "the choice wins");
  globalThis.localStorage = { getItem() { throw new Error("private"); }, setItem() { throw new Error("private"); } };
  assert.equal(open(true)._group, "rooms");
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

// A browser history as a stack, and a panel that reads it. ``go`` moves at once; no popstate is sent.
function browsing(t) {
  const stack = [null], went = [];
  globalThis.location = { pathname: "/pitterpatter" };
  globalThis.history = { get state() { return stack.at(-1); }, pushState: (s) => stack.push(s), go: (n) => { went.push(n); stack.length += n; } };
  t.after(() => { delete globalThis.location; delete globalThis.history; });
  const el = panel(), editor = { unsaved: false, asked: 0, answer: true, async confirmLeave() { this.asked += 1; this.meanwhile?.(); return this.answer; } };
  el.renderRoot = { querySelector: (q) => (q === "pitterpatter-edit" ? editor : null) };
  Object.assign(el, { isConnected: true, _path: "/pitterpatter", _mode: "live", _popping: false, _backing: false });
  return { el, editor, stack, went, back: async () => { stack.pop(); await el._onPop(); } };
}

test("Forward is left alone", async (t) => {
  const { el, went } = browsing(t);
  history.pushState({ pitterpatter: 1 });   // the browser's Forward, onto an entry of a page already left
  await el._onPop();
  assert.deepEqual([el._mode, went], ["live", []]);
});

test("further Back presses over the unsaved-plan question cannot leave the panel", async (t) => {
  const { el, editor, stack, back } = browsing(t);
  await el._setMode("edit");   // as from the first-run checklist: one entry of ours
  el._syncHistory();
  editor.unsaved = true;
  const depths = [];
  editor.meanwhile = () => {
    for (let i = 0; i < 3; i++) { stack.pop(); el._onPop(); depths.push(stack.length); }
  };
  editor.answer = false;
  await back();
  assert.deepEqual([el._mode, editor.asked, stack.length, depths], ["edit", 1, 2, [2, 2, 2]]);
  editor.answer = true;
  await back();
  assert.deepEqual([el._mode, editor.asked], ["live", 2]);
});

test("Back closes a proxy's card and a replay before the thing's card", () => {
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, _proxy: { slug: "p" }, _history: { ent: "a" }, _selected: "a", _optionsOpen: false, _pin: null, hass: { user: { is_admin: true }, states: {} } });
  live._loadHistory = (e) => { live._history = e; };
  assert.equal(live.depth, 3);
  live.closeTop();
  assert.deepEqual([live._proxy, !!live._history], [null, true]);
  live.closeTop();
  assert.deepEqual([live._history, live._selected], [null, "a"]);
});

test("picking another thing ends a replay, and a replay takes only its own marker", () => {
  const live = new (elements.get("pitterpatter-live"))();
  const ended = [], drawn = [];
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, _history: { ent: "bag", points: [] }, _selected: "bag", _scrub: 5, floor: "F",
    hass: { user: { is_admin: true }, states: {}, callWS: async () => ({}) }, data: { layout: { floor: [], thing_owners: { bag: "person.alex" } } } });
  live._map = { setThings: (v) => drawn.push(v.map((x) => x.ent)), clearTrails() {}, setTrail() {}, setOffline() {}, setOptions() {}, setLayerData() {}, setMarks() {} };
  live._markers = () => [{ ent: "watch", key: "person.alex", floor: "F" }, { ent: "bag", key: "person.alex", floor: "F", faint: true }];
  live._pushThings();
  assert.deepEqual(drawn.at(-1), ["watch"]);
  live._loadHistory = (e) => { ended.push(e); live._history = null; };
  live._select(null);
  assert.deepEqual(ended, [null]);
});

test("an add-on's administrators' detail is not drawn for others", () => {
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], liveDetails: [{ id: "deep", expert: true, rows: () => [{ label: "L", value: "V" }] }] };
  const shown = (admin) => {
    const live = new (elements.get("pitterpatter-live"))();
    live.hass = { user: { is_admin: admin }, states: {} };
    return live._liveDetails({ ent: "a" }, true).length;
  };
  assert.deepEqual([shown(true), shown(false)], [1, 0]);
});

test("a replay of the selected thing leaves its owner's marker, worn as the other", () => {
  const live = new (elements.get("pitterpatter-live"))();
  const row = (ent) => ({ ent, floor: "F", zone: "Hall", cords: [1, 1] });
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, hass: { user: { is_admin: true }, states: {} }, positions: { positions: [row("bag"), row("watch")] },
    data: { layout: { floor: [], thing_owners: { bag: "person.alex", watch: "person.alex" }, thing_classes: { watch: "watch" } } }, _selected: "bag" });
  live._label = (e) => e;
  assert.deepEqual(live._markers().map((m) => m.ent), ["bag"]);
  Object.assign(live, { _history: { ent: "bag", points: [] }, _scrub: 5 });
  assert.deepEqual(live._markers().map((m) => m.ent), ["watch"]);
});

test("the map names a person by first name, or in full while anyone else tracked shares it, home or not", () => {
  const live = new (elements.get("pitterpatter-live"))();
  const named = { "person.sam": "Sam Reed", "person.robin": "Robin Reed", "person.pepper": "Pepper Pot" };
  const labels = (names, { home = ["sam", "robin", "pepper"], gone = {} } = {}) => {
    const things = Object.keys({ ...names, ...gone }).map((p) => [p.slice(7), p]), pet = (ent) => ["pepper", "cat"].includes(ent);
    Object.assign(live, { performUpdate() {}, requestUpdate() {},
      hass: { user: { is_admin: true }, states: Object.fromEntries(Object.entries(names).map(([p, n]) => [p, { attributes: { friendly_name: n } }])) },
      positions: { positions: home.map((ent) => ({ ent, floor: "F", zone: "Hall", cords: [1, 1] })) },
      data: { layout: { floor: [], thing_owners: { ...Object.fromEntries(things), bag: "none" }, thing_classes: Object.fromEntries(things.map(([e]) => [e, pet(e) ? "cat" : "watch"])) } } });
    return live._markers().map((m) => m.label);
  };
  assert.deepEqual(labels(named), ["Sam", "Robin", "Pepper Pot"]);
  assert.deepEqual(labels({ ...named, "person.sam_2": "sam Hill" }), ["Sam Reed", "Robin", "Pepper Pot"]);
  assert.deepEqual(labels({ ...named, "person.sam_2": "Sam Hill" }, { home: ["sam", "sam_2"] }), ["Sam Reed", "Sam Hill"]);
  assert.deepEqual(labels({ ...named, "person.cat": "Robin" }), ["Sam", "Robin Reed", "Pepper Pot"]);
  assert.deepEqual(labels({ "person.sam_2": "Sam Reed" }, { home: ["sam_2"], gone: { "person.sam": true } }), ["Sam"]);   // an owner deleted from Home Assistant
});

test("a watch that locks, or a charger, redraws the map with nothing selected", () => {
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, _group: "who", _selected: null,
    data: { layout: { thing_owners: { watch: "person.alex" }, thing_charging_entity: { watch: "sensor.charge" } } } });
  const moved = (was, cur) => { live.hass = { user: {}, states: cur }; return live.shouldUpdate(new Map([["hass", { user: {}, states: was }]])); };
  const a = {}, b = {};
  assert.equal(moved({ "sensor.charge": a, "sensor.other": a }, { "sensor.charge": a, "sensor.other": b }), false);
  assert.equal(moved({ "sensor.charge": a }, { "sensor.charge": b }), true);
  assert.equal(moved({ "sensor.alex_pitterpatter_person_location": a }, { "sensor.alex_pitterpatter_person_location": b }), true);
});

test("a proxy card put away stays away when its question then fails", async () => {
  const live = new (elements.get("pitterpatter-live"))();
  let fail;
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, floor: "F", data: { layout: { floor: [{ name: "F", receivers: [{ entity_id: "p" }] }] } },
    hass: { user: { is_admin: true }, states: {}, callWS: () => new Promise((_, reject) => { fail = reject; }) } });
  const asked = live._openProxy(0);
  live._proxy = null;
  fail(new Error("gone"));
  await asked;
  assert.equal(live._proxy, null);
});

test("Rooms is a tab beside the floors: the list without the map, until a floor or a pick brings it back", async () => {
  const el = panel(), floors = [{ name: "Ground" }], calls = [];
  el._data.layout.floor = [{ name: "Ground", scale: 100, receivers: [{ cords: { x: 1, y: 1 } }], zones: [] }];
  Object.assign(el, { _skipSetup: true, _mode: "live", _floor: "Ground" });
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, _group: "who" });
  live._select = (ent) => calls.push(["select", ent]);
  live._loadHistory = (ent) => calls.push(["history", ent]);
  el.renderRoot = { querySelector: () => live };
  assert.match(text(el._renderFloorAndStamp(floors)), />Rooms<\/button>/);
  el._pickRooms();
  assert.deepEqual([live._group, calls], ["rooms", [["select", null], ["history", null]]]);
  assert.equal(live._roomsView(), true);
  for (const open of [{ _selected: "pepper" }, { _spotlight: {} }, { _optionsOpen: true }, { _history: {} }, { _pin: {} }]) {
    Object.assign(live, open);
    assert.equal(live._roomsView(), false, Object.keys(open)[0]);
    for (const key of Object.keys(open)) live[key] = null;
  }
  el._rooms = true;
  const bar = text(el._renderFloorAndStamp(floors));
  assert.match(bar, /class=active aria-selected=[^>]*title="Rooms/);
  assert.equal(bar.match(/class=active/g).length, 1, "the floor is not the tab shown");
  await el._pickFloor("Ground");
  assert.equal(live._group, "who", "the same floor's tab goes back to its map");
  el._mode = "edit";
  assert.doesNotMatch(text(el._renderFloorAndStamp(floors)), />Rooms</, "Live's tab only");
});

test("Who lists people, then pets, then everything else", () => {
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, data: { layout: { thing_classes: { rover: "robot", pepper: "cat", spare: "phone", tag: "person" } } }, hass: { states: {} } });
  live._renderRow = (p) => p.ent;
  live._renderNobody = (o) => o.person;
  const being = (ent) => ({ person: null, lead: { ent }, list: [{ ent }] });
  const owned = { person: "person.sam", lead: { ent: "watch" }, list: [{ ent: "watch" }] };
  assert.deepEqual(live._groupedRows([being("pepper"), being("rover"), owned, being("spare"), being("tag")], [{ person: "person.robin", list: [{ ent: "bag" }] }]),
    [["People", ["watch", "tag", "person.robin"]], ["Pets", ["pepper"]], ["Other", ["rover", "spare"]]]);
  assert.deepEqual(live._groupedRows([being("rover")], []), [["Other", ["rover"]]], "an empty group has no heading");
});

test("in the whole house a floor's tab lights that floor, again puts them all back", () => {
  const live = Object.create(customElements.get("pitterpatter-live").prototype, Object.fromEntries(Object.entries({
    _options: { view: "3d", house: true }, _lit: null, _selected: "pepper", positions: { positions: [{ ent: "pepper", floor: "Upstairs" }] },
    _shown: () => ({ house: true }),
  }).map(([k, value]) => [k, { value, writable: true }])));
  const picked = [];
  live._select = (ent) => picked.push(ent);
  live._lightFloor("Ground");
  assert.deepEqual([live._lit, picked], ["Ground", [null]], "someone picked on another floor is let go");
  live._lightFloor("Ground");
  assert.equal(live._lit, null);
  live._lit = "Ground";
  live._options = { view: "2d" };
  live._lightFloor("Upstairs");
  assert.equal(live._lit, null, "not kept for the next look at the whole house");
});

test("only the map and the editor have a floor picker: Proxies lists every floor already", () => {
  assert.deepEqual([...panel()._tabs().floors], ["live", "edit"]);
});

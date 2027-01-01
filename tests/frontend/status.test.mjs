// "Is it working?": what counts as needing somebody, and the dot and page that say it.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/pitterpatter/frontend/";
globalThis.localStorage ??= { getItem: () => null, setItem() {}, removeItem() {} };
const { statusOf } = await import(root + "pitterpatter-status.js");
await import(root + "pitterpatter-panel.js");
const { VERSION: PANEL_VERSION } = await import(root + "pitterpatter-version.js");
const text = (t) => (Array.isArray(t) ? t.map(text).join("") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("") : typeof t === "string" || typeof t === "number" ? String(t) : "");

const NOW = 1_000_000;
const rx = (id, address) => ({ entity_id: id, address, cords: { x: 1, y: 1 } });
const house = (over = {}) => ({
  layout: { floor: [{ name: "Ground", receivers: [rx("hall", "aa"), rx("kitchen", "bb"), rx("shed", "cc")] }], ignored_scanners: ["cc"], thing_names: {}, ...over.layout },
  offline_receivers: [], entities: [], last_seen: {}, addons: [], app_version: PANEL_VERSION,
  scanners: { aa: { slug: "hall", name: "Hall", last_seen_age: 600 }, dd: { slug: "spare", last_seen_age: 5 }, ee: { slug: "old", last_seen_age: 9999 } },
  ...over, ...(over.layout ? { layout: { floor: [{ name: "Ground", receivers: [rx("hall", "aa")] }], ...over.layout } } : {}),
});
const run = (data, { states = {}, positions, ...more } = {}) => statusOf({ data, hass: { states }, positions: positions || { stamp: NOW, positions: [], offline_receivers: [] }, now: NOW, loadedAt: NOW - 600, version: PANEL_VERSION, ...more });
const sensor = (state) => ({ state: String(state) });

test("a quiet proxy is a fault with its age; an ignored or unplaced one is not", () => {
  const got = run(house({ offline_receivers: ["hall"] }), { positions: { stamp: NOW, positions: [], offline_receivers: ["hall", "shed"] } });
  assert.deepEqual(got.faults.map((f) => [f.kind, f.show.proxy.slug]), [["proxy", "hall"]]);
  assert.match(got.faults[0].detail, /for 20 min/);
  assert.deepEqual([got.proxies.placed, got.proxies.unplaced], [2, 1]);
  assert.deepEqual(run(house()).faults, []);
  // Quiet since the layout was read: the age from then says nothing.
  assert.doesNotMatch(run(house(), { positions: { stamp: NOW, positions: [], offline_receivers: ["hall"] } }).faults[0].detail, /for \d/);
});

test("a thing is unheard by the dead-thing repair's rule", () => {
  const seen = (hours) => ({ zone: "Kitchen", floor: "Ground", updated: NOW - hours * 3600 });
  const last_seen = { phone: seen(100), keys: seen(2), cat: seen(25), bag: seen(2) };
  const got = run(house({ last_seen, layout: { thing_classes: { phone: "phone", cat: "cat" }, thing_home_entity: { bag: "person.x" } } }),
    { states: { "sensor.keys_pitterpatter_battery": sensor(3), "person.x": { state: "home", last_changed: new Date((NOW - 7200) * 1000).toISOString() } } });
  assert.deepEqual(got.faults.map((f) => [f.kind, f.show.thing]).sort(), [["thing", "bag"], ["thing", "cat"], ["thing", "keys"]]);
  // Heard since the layout was read: the panel remembers it, so it is here.
  assert.deepEqual(run(house({ last_seen: { cat: seen(25) }, layout: { thing_classes: { cat: "cat" } } }), { heard: { cat: { updated: NOW } } }).faults, []);
  // Heard later than the layout, somewhere else: the newer place goes with the newer time.
  const moved = run(house({ last_seen: { cat: seen(100) }, layout: { thing_classes: { cat: "cat" } } }), { heard: { cat: { updated: NOW - 90000, zone: "Loft", floor: "Up" } } }).faults[0];
  assert.deepEqual([moved.show.floor, moved.detail.startsWith("Last in Loft, Up.")], ["Up", true]);
});

test("a low battery, but not a phone's own, nor one on its charger", () => {
  const positions = { stamp: NOW, offline_receivers: [], positions: ["collar", "phone", "tag", "full"].map((ent) => ({ ent, updated: NOW, floor: "Ground" })) };
  const got = run(house({ layout: { thing_classes: { collar: "cat", phone: "phone" }, thing_battery_entity: { phone: "sensor.p" }, thing_charging_entity: { tag: "sensor.c" } } }),
    { positions, states: { "sensor.collar_pitterpatter_battery": sensor(18), "sensor.p": sensor(5), "sensor.tag_pitterpatter_battery": sensor(10), "sensor.c": sensor("Charging"), "sensor.full_pitterpatter_battery": sensor(21) } });
  assert.deepEqual(got.faults.map((f) => [f.kind, f.show.thing]), [["battery", "collar"]]);
  assert.deepEqual([got.things, got.lowBatteries], [{ total: 4, heard: 4 }, 1]);
  // Flat and unheard: one card, and still a low battery.
  const flat = run(house({ last_seen: { keys: { updated: NOW - 7200 } } }), { states: { "sensor.keys_pitterpatter_battery": sensor(3) } });
  assert.deepEqual([flat.faults.map((f) => f.kind), flat.lowBatteries], [["thing"], 1]);
});

test("updates, a missing plan and stopped updates are faults", () => {
  assert.deepEqual(run(house({ restart_needed: true })).faults.map((f) => f.kind), ["restart"]);
  assert.deepEqual(run(house({ app_version: "2" })).faults.map((f) => f.kind), ["reload"]);
  assert.deepEqual(run(house({ layout: { floor: [] } })).faults.map((f) => f.kind), ["setup"]);
  assert.deepEqual(run(house(), { error: "lost" }).faults.map((f) => f.kind), ["error"]);
});

function panel(admin, data = house(), offline = ["hall"]) {
  const el = new (elements.get("pitterpatter-panel"))();
  Object.assign(el, { performUpdate() {}, requestUpdate() {}, _load() {}, hass: { user: { is_admin: admin }, states: {}, callWS: async () => ({}) }, _data: data, _now: NOW, _positions: { stamp: NOW, positions: [], offline_receivers: offline } });
  return el;
}

test("the chip words the fault, the page shows the fault, and only an admin gets the proxies table", () => {
  assert.match(text(panel(true)._renderChip()), /1 proxy quiet/);
  assert.equal(text(panel(true, house(), [])._renderChip()), "");
  for (const admin of [true, false]) {
    const page = text(panel(admin)._renderStatus());
    assert.match(page, /Hall went quiet|hall went quiet/i);
    assert.match(page, /1 of 2 proxies working/);
    assert.doesNotMatch(page, /Bermuda|receiver/i);
  }
});

test("with no layout the page still reports a problem; a failed subscription outlives a reload", () => {
  const el = panel(false);
  Object.assign(el, { _data: null, _error: "boom" });
  assert.match(text(el._renderChip()), /Updates stopped/);
  assert.match(text(el._renderStatus()), /did not load.*boom/s);
  assert.match(text(el._renderStatus()), /Something wrong/);
  const up = panel(false, house(), []);
  Object.assign(up, { _subError: "lost", _error: null });
  assert.equal(up._status().faults[0].title, "Live updates stopped");
});

test("a selected thing with no class keeps its row once it is away", () => {
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, hass: { states: {} }, data: house({ last_seen: { keys: { updated: NOW, zone: "Kitchen", floor: "Ground" } } }) });
  assert.deepEqual(live._allRows(), []);
  live._selected = "keys";
  assert.deepEqual(live._allRows().map((r) => [r.ent, r.zone]), [["keys", "Kitchen"]]);
});

test("a sighting with no row reaches the panel, and a reload forgets the cache", async () => {
  const el = panel(false);
  delete el._load;
  el._data = house({ last_seen: { keys: { updated: NOW - 5000, zone: "Kitchen", floor: "Ground" } } });
  el.hass.connection = { subscribeMessage: (cb) => { cb({ stamp: NOW, positions: [], offline_receivers: [], seen: { keys: NOW } }); return Promise.resolve(() => {}); } };
  el._subscribe();
  assert.deepEqual(el._heard.keys, { updated: NOW, zone: "Kitchen", floor: "Ground" });
  el.hass.callWS = async () => house();
  await el._load();
  assert.deepEqual(el._heard, {});
});

test("Show it on the map goes to the proxy's floor", async () => {
  const el = panel(false);
  await el._setMode({ mode: "live", show: { proxy: { slug: "hall", floor: "Ground" }, floor: "Ground" } });
  assert.deepEqual([el._mode, el._floor, el._show.proxy.slug], ["live", "Ground", "hall"]);
});

test("Live shows a proxy whatever the switches say, until something else is picked", () => {
  const live = new (elements.get("pitterpatter-live"))();
  Object.assign(live, { performUpdate() {}, requestUpdate() {}, expert: false, hass: { states: {} }, data: house() });
  live._options = { ...live._options, receivers: false, labels: false };
  live._showOnMap({ proxy: { slug: "hall", floor: "Ground" } });
  assert.deepEqual([live._shown().receivers, live._shown().labels], [true, true]);
  live._select(null);
  assert.deepEqual([live._spotlight, live._shown().receivers], [null, false]);
});

test("the chip names one kind of fault, and counts a mix", async () => {
  const { chipText } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-status.js");
  const of = (...kinds) => chipText(kinds.map((kind) => ({ kind })));
  assert.deepEqual([of("proxy", "proxy"), of("battery"), of("thing"), of("setup"), of("proxy", "battery")],
    ["2 proxies quiet", "1 battery low", "1 not heard", "Setup needed", "2 things need you"]);
});

test("an ignored warning is off the list, named on its own, and stays named once the trouble is over", () => {
  const data = house({ offline_receivers: ["hall"] }), positions = { stamp: NOW, positions: [], offline_receivers: ["hall"] };
  data.layout.ignored_warnings = ["proxy:aa", "battery:pepper"];
  const got = run(data, { positions });
  assert.deepEqual(got.faults, []);
  assert.deepEqual(got.ignored.map((i) => i.key), ["battery:pepper", "proxy:aa"]);
  assert.match(got.ignored[1].title, /Hall went quiet/);
  assert.equal(got.ignored[0].detail, "Nothing to report just now.");
  assert.deepEqual(run(house()).ignored, []);
});

test("a layout changed elsewhere is read again on the live and status pages only", () => {
  let push;
  const el = new (customElements.get("pitterpatter-panel"))();
  el.hass = { states: {}, connection: { subscribeMessage: (cb) => { push = cb; return Promise.resolve(() => {}); } } };
  el._data = { version: 1 };
  let loads = 0;
  el._load = () => { loads++; };
  el._subscribe();
  const at = (mode, version) => { el._mode = mode; push({ stamp: NOW, positions: [], layout_version: version }); return loads; };
  assert.equal(at("live", 1), 0);
  assert.equal(at("edit", 2), 0);
  assert.equal(at("live", 2), 1);
  assert.equal(at("status", 2), 2);
});

const LOST = () => ({ type: "result", success: false, error: { code: 3, message: "Connection lost" } });

test("a read cut off by a dropped connection is asked again, and says nothing", async () => {
  const el = panel(false), real = globalThis.setTimeout;
  delete el._load;
  let asked = 0;
  el.hass.callWS = async () => { if (!asked++) throw LOST(); return house(); };
  globalThis.setTimeout = (f) => { f(); return 0; };
  try { await el._load(); } finally { globalThis.setTimeout = real; }
  assert.equal(asked, 2);
  assert.equal(el._error, null);
  assert.ok(el._data);
});

test("a failed read of the layout is tried again once Home Assistant is back, data on screen or not", () => {
  const el = panel(false);
  let loads = 0;
  Object.assign(el, { _data: house(), _unsub: {}, _loadFailedAt: 1, _load: () => loads++, _autoReload() {}, _depth: () => el._depthWas });
  el.updated(new Map([["hass", null]]));
  assert.equal(loads, 1);
  el._loadFailedAt = 0;
  el.updated(new Map([["hass", null]]));
  assert.equal(loads, 1);
});

test("a read overtaken by a newer one neither retries nor reports", async () => {
  const el = panel(false);
  delete el._load;
  let fail, asked = 0;
  el.hass.callWS = () => (asked++ ? Promise.resolve(house()) : new Promise((_, reject) => { fail = reject; }));
  const old = el._load();
  await el._load();
  fail(new Error("boom"));
  await old;
  assert.equal(asked, 2);
  assert.equal(el._error, null);
  assert.equal(el._loading, false);
});

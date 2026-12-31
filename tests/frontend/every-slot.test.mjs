// An add-on in every place on PitterPatter's pages (fixtures/every-slot-addon.js): the real pages draw the good one and
// every built-in, whatever the bad ones do.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { register, BAD } from "./fixtures/every-slot-addon.js";

const events = new EventTarget();
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
globalThis.Path2D = class { moveTo() {} lineTo() {} arc() {} closePath() {} rect() {} };
globalThis.window = {
  customCards: [], devicePixelRatio: 1, dispatchEvent: (e) => events.dispatchEvent(e),
  addEventListener: (...a) => events.addEventListener(...a), removeEventListener: (...a) => events.removeEventListener(...a),
};
const warnings = [];
console.warn = (...a) => warnings.push(a.join(" "));

const timer = globalThis.setTimeout;   // a toast's few seconds do not hold up the end of the run
globalThis.setTimeout = (fn, ms, ...rest) => { const t = timer(fn, ms, ...rest); return ms >= 1000 ? t.unref() : t; };
const FRONTEND = "../../custom_components/pitterpatter/frontend/";
const lit = await import(`${FRONTEND}lit.js`);
const ui = await import(`${FRONTEND}pitterpatter-ui.js`);
const addons = await import(`${FRONTEND}pitterpatter-addons.js`);
const { thingDraft, saveSettings } = await import(`${FRONTEND}pitterpatter-settings.js`);
const { PitterPatterMap } = await import(`${FRONTEND}pitterpatter-map.js`);
await import(`${FRONTEND}pitterpatter-panel.js`);
await import(`${FRONTEND}pitterpatter-where-card.js`);

const settle = () => new Promise((r) => setTimeout(r));

/** A template as the text it puts on the page. An add-on's is in a box: the real element draws what Lit can draw
 * without a browser, which is where "throws while drawn" happens. */
function text(t) {
  if (t === lit.nothing || t == null || typeof t === "function" || typeof t === "boolean") return "";
  if (Array.isArray(t)) return t.map(text).join(" ");
  if (t.strings) return t.strings.reduce((out, s, i) => out + s + (i < t.values.length ? text(t.values[i]) : ""), "");
  if (t.registration) {
    if (t.value.strings) return text(t.value);
    const box = new (elements.get("pitterpatter-addon-box"))();
    box.draw = t;
    return box.textContent;
  }
  return typeof t === "object" ? "" : String(t);
}
const said = (t) => text(t).replace(/\s+/g, " ");

const hass = () => ({
  states: { "sensor.phone_pitterpatter_battery": { entity_id: "sensor.phone_pitterpatter_battery", attributes: {}, state: "8" } }, areas: {}, user: { is_admin: true },
  config: { unit_system: { length: "m" } },
  callWS: async () => ({}),
});
const element = (name, over) => {
  const el = new (elements.get(name))();
  Object.assign(el, { performUpdate() {}, hass: hass(), data: { layout: {} }, ...over });
  Object.defineProperty(el, "renderRoot", { value: { querySelectorAll: () => [], querySelector: () => null, appendChild() {} }, configurable: true });
  return el;
};

/** The pages, built once: each test draws them again after its add-on has registered. */
function pages() {
  const live = element("pitterpatter-live", { data: { layout: {}, floor: [] }, floor: "F" });
  live.positions = { positions: [{ ent: "phone", zone: "Office", floor: "F", updated: Date.now() / 1000 },
    { ent: "tablet", zone: "Office", floor: "F", updated: Date.now() / 1000 }] };
  Object.defineProperty(live, "renderRoot", { value: { querySelector: () => ({ appendChild() {}, children: [] }) } });   // the toasts
  const card = element("pitterpatter-where-card", { _config: { entities: [] } });
  const things = element("pitterpatter-devices", { expert: true });
  const edit = element("pitterpatter-edit", { floor: "F" });
  edit._map = { setSelection() {}, invalidate() {}, setTool() {}, cancelDraft() {}, setLayerData() {}, destroy() {}, toMap: (p) => p,
    canvas: { getBoundingClientRect: () => ({ left: 0, top: 0 }) } };
  const proxies = element("pitterpatter-health");
  return { live, card, things, edit, proxies };
}

const floorFor = (layers) => ({
  name: "F", scale: 100, receivers: [], subzones: [], zones: [{ entity_id: "Office", cords: [] }],
  ...Object.fromEntries(layers.filter((l) => l.list).map((l, i) => [l.list, [{ id: `i${i}`, mac: "aa", cords: { x: 100, y: 100 + 40 * i } }]])),
});

/** Everything the slots give each page, run as the page runs it. */
async function visit({ live, card, things, edit, proxies }) {
  const out = {};
  const row = live.positions.positions[0];
  out.badges = said(live._renderRow(row));
  out.details = said(live._liveDetails(row));
  out.quick = said(live._renderQuick(row));
  out.marked = [];
  for (const ent of ["phone", "tablet"]) {
    const own = live._ownPlace(ent);
    out.marked.push(own && await live._markOwn(own, { x: 1, y: 1 }));
  }

  live._map = new Proxy({}, { get: () => () => {} });
  live._pushThings();
  let overlays = [];
  live._map = new Proxy({}, { get: (t, k) => (k === "setOverlays" ? (l) => { overlays = l; } : () => {}) });
  live._options = { ...live._options, ...Object.fromEntries(addons.slot("liveOverlays").map((r) => [r.toggle.option, true])) };
  live._syncOverlays();
  out.legends = said(live._renderOverlays());

  out.cardBadges = said(card._badges({ id: "sensor.meg", name: "Meg" }));
  out.badgeEntities = card._badgeEntities({ entity: "sensor.meg" });
  out.pictures = addons.pictureFrom({ entity: "sensor.meg" }, {});
  out.pictureEntities = addons.pictureEntities({ entity: "sensor.meg" });

  things._sections.load(true);
  await settle();
  out.sections = said(things._sections.render(true));
  things._people = () => ["person.a"];
  out.people = said(things._renderHousehold());
  proxies._sections.load(true);
  await settle();
  out.proxies = said(proxies._sections.render(true));
  proxies._sections.stop();
  proxies._sections.attach();
  things._track = async () => true;
  things._startTrack({ config_value: "AA", address: "AA", kind: "tile", name: "T" });
  out.options = said(things._renderWizard());
  out.saved = saveSettings({ name: "n" }, things._wizard.extra, things._optionThing(things._wizard), true);
  things._wizard = null;
  things._sections.stop();
  things._sections.attach();

  // The editor: every tool chosen, its item selected, a click, a rename, the delete question, gone again.
  const floor = floorFor(addons.slot("layers"));
  edit._draft = { floor: [floor] };
  edit.expert = true;   // No-go and Anchor are Expert's
  edit._floorObj = () => floor;
  edit._startTools(true);
  edit._updateTools();
  const rows = edit._toolRows();
  out.toolbar = rows.map((t) => t.id);
  const drawnTools = [];
  for (const reg of edit._toolRegs()) {
    edit._setTool(reg.id);
    const tool = edit._toolFor(reg);
    if (tool?.renderPicker) drawnTools.push(said(edit._view(reg, "renderPicker", () => tool.renderPicker())));
    edit._onCanvasClick({ clientX: 1, clientY: 1 });
    const layer = addons.slot("layers").find((l) => l.kind === reg.kind);
    if (layer) {
      edit._selection = { kind: layer.kind, index: 0 };
      drawnTools.push(said(edit._renderSelection(edit._selection, floor)));
      edit.willUpdate(new Map([["_selection"]]));
      edit._deleteSelection().catch(() => {});   // the question stays open here
      edit._selection = null;
    }
    edit._setTool("select");
  }
  out.tools = drawnTools.join(" ");
  Object.assign(edit, { _tool: "select", _dirty: false, _redo: [], _measure: null, _placing: null });
  out.atRest = edit.atRest;
  floor.zones[0].entity_id = "Office";
  edit._selection = { kind: "zone", index: 0 };
  out.room = said(edit._renderSelection(edit._selection, floor));
  edit._edit("entity_id", "Den");
  edit._selection = null;

  const calls = [];
  const ctx = new Proxy({}, { get: (t, k) => t[k] ?? (k === "globalAlpha" ? 1 : (...a) => { calls.push(a[0]); return { width: 10, addColorStop() {} }; }), set: (t, k, v) => { t[k] = v; return true; } });
  const map = new PitterPatterMap({ style: {}, width: 800, height: 800, getContext: () => ctx, addEventListener() {}, removeEventListener() {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 800 }) }, {});
  const plan = floorFor(addons.slot("layers"));
  map.floor = plan;
  map.view = { k: 1, tx: 0, ty: 0 };
  map._fitted = true;
  map.invalidate = () => {};
  map.isAdmin = true;
  map.setOverlays(overlays);
  map.draw();
  map._pointOverlays({ x: 1, y: 1 });
  out.overlays = calls.filter((c) => typeof c === "string" && c.startsWith("overlay of")).join(" ");
  calls.length = 0;
  live._options = { ...live._options, ...Object.fromEntries(addons.slot("liveOverlays").map((r) => [r.toggle.option, false])) };
  live._syncOverlays();
  live._map = null;
  map.setMode("edit");
  map.draw();
  out.layers = calls.filter((c) => typeof c === "string" && c.startsWith("drawn by")).join(" ");
  out.hits = addons.slot("layers").filter((l) => l.kind && l.list).map((l) => map.hitTest(plan[l.list][0].cords)?.kind);

  const table = addons.panelTabs({ modes: [["live", "Live", "mdi:map"], ["edit", "Edit", "mdi:pencil"]], setup: [], floors: [], admin: [] });
  out.tabs = table.modes.map(([id]) => id);
  out.tabLoads = await Promise.all([...table.addon.values()].map((t) => addons.tabTag(t, { lit, ui }, (tag) => tag === "every-tab").then((v) => v, () => "failed")));
  await settle();
  return out;
}

beforeEach(() => { delete globalThis.pitterpatterAddons; warnings.length = 0; });

function checkBuiltins(out) {
  assert.ok(out.atRest, "a bad placing() does not hold the page as in use");
  assert.match(out.badges, /batterybadge/);
  assert.match(out.people, /comes with the add-on PitterPatter: Wi-Fi/);
  assert.match(out.options, /Battery sensor/);
  assert.ok("battery_entity" in out.saved);
  assert.deepEqual(out.toolbar.slice(0, 9), ["select", "receiver", "zone", "subzone", "circle", "nogo", "measure", "pin", "remark"]);
  assert.deepEqual(out.tabs.slice(0, 2), ["live", "edit"]);
}

function checkGood(out) {
  assert.match(out.badges, /badge of good/);
  assert.match(out.quick, /label of good/);
  assert.equal(out.marked[0], true);
  assert.ok(!out.marked[1], "a mark that fails is not said to have worked");
  assert.match(out.details, /Detail good<\/dt><dd>.*value of good/);
  assert.match(out.cardBadges, /card badge of good/);
  assert.ok(out.badgeEntities.includes("sensor.card_good"));
  assert.equal(out.pictures, "/local/good.png");
  assert.ok(out.pictureEntities.includes("sensor.every_good"));
  assert.match(out.sections, /section of good/);
  assert.match(out.options, /option of good/);
  assert.match(out.legends, /legend of good/);
  assert.match(out.overlays, /overlay of good/);
  assert.match(out.people, /row of good for/);
  assert.match(out.proxies, /proxy section of good/);
  assert.equal(out.saved.color, "good");
  assert.match(out.room, /room option of good/);
  assert.match(out.tools, /picker of good/);
  assert.match(out.tools, /card of good/);
  assert.match(out.layers, /drawn by good/);
  assert.ok(out.hits.includes("every-good"));
  assert.ok(out.toolbar.includes("every-good"));
  assert.ok(out.tabs.includes("every-good"));
  assert.ok(out.tabLoads.includes("every-tab"));
}

/** Each failure is reported, and none twice. A tab's load is reported by the panel's page, not here. */
function checkReported() {
  for (const name of BAD.filter((n) => n !== "tabs.load")) {
    const [, f] = name.split(".");
    const id = `every-bad-${f}`;
    assert.ok(warnings.some((w) => w.includes(`add-on ${id}:`)), `${name} is reported`);
  }
  assert.equal(new Set(warnings).size, warnings.length, "no failure twice");
}

for (const [how, title] of [["throws", "throws"], ["rejects", "answers with a rejected promise"], ["draws", "throws while drawn"]]) {
  test(`every slot shows the good one and survives a bad one that ${title}`, async () => {
    register(how);
    const out = await visit(pages());
    checkGood(out);
    checkBuiltins(out);
    checkReported();
  });
}

test("loaded before the page or after it, the result is the same", async () => {
  register();
  const early = await visit(pages());
  delete globalThis.pitterpatterAddons;
  const late = pages();
  await visit(late);
  register();
  assert.deepEqual(await visit(late), early);
});

test("a second registration under the same id replaces the first", async () => {
  register();
  const shown = pages();
  await visit(shown);
  const all = globalThis.pitterpatterAddons;
  const again = (kind, over) => all[kind].push({ ...all[kind].find((r) => r.id === "every-good"), ...over });
  again("liveBadges", { render: () => "badge again" });
  again("roomOptions", { render: () => "room again" });
  again("thingsSections", { create: () => ({ load() {}, render: () => "section again", stop() {} }) });
  again("layers", { draw: (ctx) => ctx.fillText("drawn by again", 0, 0) });
  const out = await visit(shown);
  for (const [at, now, before] of [["badges", /badge again/, /badge of good/], ["room", /room again/, /room option of good/],
    ["sections", /section again/, /section of good/], ["layers", /drawn by again/, /drawn by good/]]) {
    assert.match(out[at], now);
    assert.doesNotMatch(out[at], before);
  }
  assert.equal(out.badges.match(/badge again/g).length, 1);
});

test("an add-on that knows only pictures and tabs still works", async () => {
  globalThis.pitterpatterAddons = {
    interface: 1,
    pictures: [{ id: "old", picture: () => "/local/old.png" }],
    tabs: [{ id: "old", label: "Old", icon: "mdi:puzzle", admin: false, setup: false, floors: false, load: async () => "every-tab" }],
  };
  const out = await visit(pages());
  checkBuiltins(out);
  assert.equal(out.pictures, "/local/old.png");
  assert.deepEqual(out.tabs, ["live", "edit", "old"]);
  assert.deepEqual(out.tabLoads, ["every-tab"]);
  assert.deepEqual(warnings, []);
  assert.equal(globalThis.pitterpatterAddons.interface, 1);
});

test("Edit says that access points come with PitterPatter: Wi-Fi, until it has an entry", () => {
  const floor = { name: "F", scale: 100, zones: [], subzones: [], receivers: [], access_points: [{ mac: "aa", cords: { x: 1, y: 1 } }] };
  const el = element("pitterpatter-edit", { floor: "F" });
  Object.assign(el, { _draft: { floor: [floor] }, _setup() {}, toggleAttribute() {} });
  const says = (addons) => { el.data = { ...el.data, addons }; return said(el.render()); };
  const line = 'Placing Wi-Fi access points, and seeing them on the plan, comes with the add-on <a href="https://github.com/davidcoulson/pitterpatter-wifi" target="_blank" rel="noopener">PitterPatter: Wi-Fi</a>.';
  assert.ok(says(["pitterpatter_radar"]).includes(line));
  assert.doesNotMatch(says(["pitterpatter_wifi"]), /PitterPatter: Wi-Fi/);
  assert.doesNotMatch(says(undefined), /PitterPatter: Wi-Fi/, "an older server does not say who is there");
});

test("Edit says that mmWave comes with PitterPatter: Radar, until its tool is there", () => {
  delete globalThis.pitterpatterAddons;
  const floor = { name: "F", scale: 100, zones: [], subzones: [], receivers: [] };
  const el = element("pitterpatter-edit", { floor: "F" });
  Object.assign(el, { _draft: { floor: [floor] }, _setup() {}, toggleAttribute() {} });
  el.connectedCallback();
  const line = 'The mmWave tool and a room\'s mmWave settings come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-radar" target="_blank" rel="noopener">PitterPatter: Radar</a>.';
  assert.ok(said(el.render()).includes(line));
  let drawn = 0;
  el.requestUpdate = () => drawn++;
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], tools: [{ id: "radar", order: 85, label: "mmWave", icon: "mdi:radar", tip: "", create: () => ({}) }] };
  window.dispatchEvent(new Event("pitterpatter-addons"));
  assert.ok(drawn > 0, "drawn again when it arrives");
  assert.doesNotMatch(said(el.render()), /PitterPatter: Radar/);
  el.disconnectedCallback();
});

// What add-ons put on Live and on the where card: badges on a thing's picture and rows in its details.
// The elements are built as they are and render() is read as text; nothing is committed to a DOM.
// Run: node --test tests/frontend/*.test.mjs
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInThisContext } from "node:vm";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
globalThis.HTMLElement = class {
  style = { getPropertyValue: () => "", setProperty() {}, removeProperty() {} };
  attachShadow() { return { appendChild() {} }; }
  dispatchEvent() {}
  setAttribute() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 800 }; }
};
const elements = new Map();
globalThis.customElements = { get: (n) => elements.get(n), define: (n, c) => elements.set(n, c), whenDefined: () => new Promise(() => {}) };
const events = new EventTarget();
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
globalThis.window = Object.assign(globalThis.window ?? {}, {
  customCards: [],
  addEventListener: (...a) => events.addEventListener(...a), removeEventListener: (...a) => events.removeEventListener(...a),
});
globalThis.document = {
  createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub,
  addEventListener() {}, removeEventListener() {}, head: stub, body: stub,
};
const timer = globalThis.setTimeout;   // a toast's few seconds do not hold up the end of the run
globalThis.setTimeout = (fn, ms, ...rest) => { const t = timer(fn, ms, ...rest); return ms >= 1000 ? t.unref() : t; };
const FRONTEND = "../../custom_components/pitterpatter/frontend/";
const { nothing } = await import(`${FRONTEND}lit.js`);
await import(`${FRONTEND}pitterpatter-panel.js`);
await import(`${FRONTEND}pitterpatter-where-card.js`);

const warnings = [];
console.warn = (...a) => warnings.push(a.join(" "));
afterEach(() => { delete globalThis.pitterpatterAddons; warnings.length = 0; });
/** PitterPatter: Vacuums' own page parts, registered again for this test. */
const vacuums = () => runInThisContext(`{${readFileSync(new URL("../../addons/pitterpatter_vacuums/custom_components/pitterpatter_vacuums/frontend/pitterpatter-vacuums.js", import.meta.url), "utf8")}\n}`);
const register = (kind, ...r) => { (globalThis.pitterpatterAddons ||= { interface: 1, pictures: [] })[kind] = r; };

/** A template as the text it would put on the page. */
function text(t) {
  if (t === nothing || t == null || typeof t === "function" || typeof t === "boolean") return "";
  if (Array.isArray(t)) return t.map(text).join("");
  if (t.strings?.[0].startsWith("<pitterpatter-addon-box")) return text(t.values[0].value);   // an add-on's, in its box
  if (t.strings) return t.strings.reduce((out, s, i) => out + s + (i < t.values.length ? text(t.values[i]) : ""), "");
  return typeof t === "object" ? "" : String(t);
}
const flat = (t) => text(t).replace(/\s+/g, " ").replace(/> </g, "><");

const hass = (over = {}) => ({ states: {}, areas: {}, user: { is_admin: true }, config: { unit_system: { length: "m" } }, ...over });
const NOW_MS = 1_800_000_000_000;   // a clock that stands still, for t.mock.method(Date, "now", ...)
function live({ row = {}, states = {}, layout = {}, selected = null, admin = true, expert = true } = {}) {
  const el = new (elements.get("pitterpatter-live"))();
  el.performUpdate = () => {};
  el.hass = hass({ states, user: { is_admin: admin } });
  el.data = { layout, floor: [] };
  el.floor = "Ground";
  el._selected = selected;
  el._detailsOpen = expert;
  el.positions = { positions: [{ ent: "phone", zone: "Office", floor: "Ground", updated: Date.now() / 1000, ...row }] };
  return el;
}
const rowOf = (el) => flat(el._renderRow(el.positions.positions[0]));
const battery = (v) => ({ "sensor.phone_pitterpatter_battery": { state: String(v) } });

test("the battery badge comes out the same", () => {
  const low = rowOf(live({ states: battery(8) }));
  assert.match(low, /<span class="avslot" title=>.*<ha-icon class="batterybadge crit" icon=mdi:battery-alert-variant-outline title=Battery 8% - replace it soon; a dead tag reads exactly like one that has left><\/ha-icon><\/span><span class="name">/);
  assert.match(rowOf(live({ states: battery(19) })), /<ha-icon class="batterybadge " icon=mdi:battery-low title=Battery 19%><\/ha-icon><\/span>/);
  assert.doesNotMatch(rowOf(live({ states: battery(80) })), /avslot|batterybadge/);
  for (const level of [undefined, 80]) assert.doesNotMatch(rowOf(live({ states: level ? battery(level) : {}, layout: { thing_classes: { phone: "cat" } } })), /batterybadge/, "a pet's too: only a low one");
  assert.match(rowOf(live({ states: battery(8), layout: { thing_classes: { phone: "cat" } } })), /batterybadge crit/);
});

test("badges combine in order, after the state badge, and are handed a thing they cannot change", () => {
  const seen = [];
  register("liveBadges",
    { id: "b", order: 200, render: () => "[late]" },
    { id: "a", order: 1, render: ({ lit, ui, thing, hass, data }) => { seen.push({ lit, ui, thing, hass, data }); return lit.html`[early ${thing.ent}]`; } });
  const el = live({ states: battery(8), row: { away: true, floors: { Ground: 1 } } });
  assert.match(rowOf(el), /ghostbadge.*\[early phone\]<ha-icon class="batterybadge crit".*\[late\]<\/span>/);
  const [{ lit, ui, thing, data }] = seen;
  assert.equal(typeof lit.html, "function");
  assert.equal(typeof ui.fmtLen, "function");
  assert.equal(data, el.data);
  assert.notEqual(thing, el.positions.positions[0]);
  assert.ok(Object.isFrozen(thing));
  assert.notEqual(thing.floors, el.positions.positions[0].floors);
});

test("a badge that throws leaves the row and the other badges", async () => {
  register("liveBadges",
    { id: "bad", order: 1, render: () => { throw new Error("boom"); } },
    { id: "later", order: 2, render: async () => { throw new Error("later"); } },
    { id: "good", order: 3, render: () => "[good]" });
  const row = rowOf(live({ states: battery(8) }));
  assert.match(row, /\[good\]<ha-icon class="batterybadge crit".*<span class="name">/);
  assert.doesNotMatch(row, /object Promise/);
  await new Promise((r) => setTimeout(r));
  assert.equal(warnings.length, 2);
});

test("an admin-only badge or detail is not drawn for others", () => {
  register("liveBadges", { id: "x", admin: true, render: () => "[admin]" });
  register("liveDetails", { id: "y", admin: true, rows: () => [{ label: "Secret", value: 1 }] });
  assert.match(flat(live({ selected: "phone" }).render()), /<dt>Secret<\/dt>.*\[admin\]/);
  assert.doesNotMatch(flat(live({ selected: "phone", admin: false }).render()), /\[admin\]|Secret/);
});

const PLACED = /<dl><dt>Placed from<\/dt><dd>its own map <span class="muted small">\(docked; the map fits this floor to 0\.\d+ m\)<\/span><\/dd><\/dl>/;

test("Placed from sits in the same place for a robot and is absent for others", () => {
  vacuums();
  const robot = flat(live({ selected: "phone", row: { robot: "vacuum.r", rms_m: 0.2 }, states: { "vacuum.r": { state: "docked" } } }).render());
  assert.match(robot, PLACED);
  assert.doesNotMatch(robot, /<dt>Location from<\/dt>/);
  const phone = flat(live({ selected: "phone" }).render());
  assert.match(phone, /<dt>Location from<\/dt><dd>0 proxies/);
  assert.doesNotMatch(phone, /Placed from/);
});

test("detail rows combine in order, and a broken registration is left out of them", async () => {
  register("liveDetails",
    { id: "two", order: 200, rows: () => [{ label: "Two", value: "2" }] },
    { id: "throws", order: 1, rows: () => { throw new Error("boom"); } },
    { id: "shape", order: 2, rows: () => [null, { get label() { throw new Error("x"); } }] },
    { id: "no", order: 3, applies: () => false, rows: () => [{ label: "No", value: "" }] },
    { id: "async", order: 5, rows: async () => { throw new Error("later"); } },
    { id: "one", order: 4, applies: (thing) => thing.ent === "phone", rows: () => [{ label: "One", value: "1" }] });
  const got = flat(live({ selected: "phone" }).render());
  assert.match(got, /<dl><dt>One<\/dt><dd>1<\/dd><dt>Two<\/dt><dd>2<\/dd><\/dl>/);
  assert.doesNotMatch(got, /<dt>No<\/dt>/);
  await new Promise((r) => setTimeout(r));
  assert.ok(warnings.some((w) => w.includes("async: rows")));
});

test("Live redraws when an add-on arrives late, and stops listening when it goes", () => {
  const el = live();
  el._setup = () => {};
  let asked = 0;
  el.connectedCallback();
  el.requestUpdate = () => { asked++; };
  events.dispatchEvent(new Event("pitterpatter-addons"));
  assert.equal(asked, 1);
  el.disconnectedCallback();
  events.dispatchEvent(new Event("pitterpatter-addons"));
  assert.equal(asked, 1);
});

let asks = [];
function card(layout, { admin = true } = {}) {
  const el = new (elements.get("pitterpatter-where-card"))();
  el.performUpdate = () => {};
  el.setConfig({ layout, entities: ["sensor.fry_pitterpatter_pet_location"] });
  Object.defineProperty(el, "renderRoot", { value: { querySelectorAll: () => [], querySelector: () => null }, configurable: true });
  el.hass = hass({
    user: { is_admin: admin },
    states: { "sensor.fry_pitterpatter_pet_location": { state: "Office", attributes: { room: "Office" }, last_changed: new Date().toISOString() } },
    connection: { sendMessagePromise: (m) => { asks.push(m); return Promise.resolve(); } },
  });
  el._fetchDays = () => {};
  return el;
}
const LAYOUTS = ["tiles", "rooms", "strip", "rings", "pets", "glance", "faces"];
const badge = { id: "c", entities: () => ["sensor.fry_extra", 5], render: ({ row }) => `[${row.name}]` };

test("a card badge is drawn over the picture in every layout, and the markup is unchanged with none", () => {
  for (const layout of LAYOUTS) {
    const bare = flat(card(layout).render());
    assert.doesNotMatch(bare, /class="cb"/, layout);
    register("cardBadges", { id: "quiet", render: () => nothing });
    assert.equal(flat(card(layout).render()), bare, layout);
    register("cardBadges", badge);
    assert.match(flat(card(layout).render()), /<span class="cb">\[Fry\]<\/span>/, layout);
    delete globalThis.pitterpatterAddons;
  }
});

test("the card asks for a badge's entities", () => {
  asks = [];
  register("cardBadges", badge, { id: "bad", entities: () => { throw new Error("boom"); }, render: () => { throw new Error("boom"); } },
    { id: "admins", admin: true, entities: () => ["sensor.admins"], render: () => "[admins]" });
  const el = card("tiles", { admin: false });
  el.updated(new Map());
  assert.deepEqual(asks, [{ type: "strimmer/want", entity_ids: ["sensor.fry_extra"] }]);
  assert.match(flat(el.render()), /<span class="cb">\[Fry\]<\/span>/);
});

test("the card redraws when an add-on arrives late", () => {
  asks = [];
  const el = card("tiles");
  let asked = 0;
  el.connectedCallback();
  el.requestUpdate = () => { asked++; };
  el.updated(new Map());
  register("cardBadges", badge);
  events.dispatchEvent(new Event("pitterpatter-addons"));
  assert.equal(asked, 1);
  el.updated(new Map());
  assert.match(flat(el.render()), /\[Fry\]/);
  assert.equal(asks.length, 1);
  el.disconnectedCallback();
});

test("the row is copied once, however many badges a thing or a card picture has", () => {
  const things = [], cards = [];
  const take = (to, key) => ({ render: (ctx) => (to.push(ctx[key]), "x") });
  register("liveBadges", { id: "a", ...take(things, "thing") }, { id: "b", ...take(things, "thing") });
  globalThis.pitterpatterAddons.cardBadges = [{ id: "a", ...take(cards, "row") }, { id: "b", ...take(cards, "row") }];
  rowOf(live());
  new (elements.get("pitterpatter-where-card"))()._badges({ id: "sensor.meg" });
  assert.equal(things[0], things[1]);
  assert.equal(cards[0], cards[1]);
});

test("Live's map follows a change of admin at once", () => {
  const el = live();
  let drawn = 0;
  el._map = { isAdmin: true, invalidate: () => drawn++, setAreas() {}, setModelMarks() {}, setOverlays() {}, setLayerData() {} };
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([el._map.isAdmin, drawn], [false, 1]);
  el.updated(new Map([["hass", old]]));
  assert.equal(drawn, 1);
});

await import(`${FRONTEND}pitterpatter-map-card.js`);
function mapCard({ admin }) {
  const el = new (elements.get("pitterpatter-map-card"))();
  el.performUpdate = () => {};
  el.hass = hass({ user: { is_admin: admin } });
  Object.assign(el, { _config: {}, _data: {}, _unsub: Promise.resolve(() => {}) });
  return el;
}

test("the map card's map follows a change of admin at once", () => {
  const el = mapCard({ admin: true });
  let drawn = 0;
  el._map = { isAdmin: true, invalidate: () => drawn++, setAreas() {} };
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([el._map.isAdmin, drawn], [false, 1]);
});

test("an answer that comes after the map card was removed builds no map", () => {
  const el = mapCard({ admin: true });
  let asked = 0;
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => { asked++; return null; } }, configurable: true });
  el.isConnected = false;
  el.updated(new Map([["_data", null]]));
  assert.equal(asked, 0);
});

test("with no card badge no row is copied, and each list is looked up once per render", () => {
  const badges = () => new (elements.get("pitterpatter-where-card"))()._badges({ id: "sensor.meg", f() {} });   // a function cannot be copied
  assert.doesNotThrow(badges);
  let asked = 0;
  const count = { id: "n", get admin() { return false; }, render: () => nothing };
  register("cardBadges", count);
  const el = card("tiles");
  el._cardBadges = ((inner) => () => (asked++, inner.call(el)))(el._cardBadges);
  el.hass = { ...el.hass, states: { ...el.hass.states, "sensor.meg_pitterpatter_pet_location": el.hass.states["sensor.fry_pitterpatter_pet_location"] } };
  el.setConfig({ layout: "tiles", entities: ["sensor.fry_pitterpatter_pet_location", "sensor.meg_pitterpatter_pet_location"] });
  flat(el.render());
  assert.equal(asked, 1);
  const panel = live();
  panel.positions.positions.push({ ...panel.positions.positions[0], ent: "tag" });
  let looked = 0;
  panel._slot = ((inner) => (kind) => (kind === "liveBadges" && looked++, inner.call(panel, kind)))(panel._slot);
  flat(panel.render());
  assert.equal(looked, 1);
});

const OWN = { icon: "mdi:own", label: "Own", tip: "own tip", prompt: "own prompt", title: "own title", marking: "own marking", where: "own where?", ring: "own ring", place: "own place" };
const settle = () => new Promise((r) => setTimeout(r));
/** Live with one thing selected, what it sends and whether it said the layout changed. */
function marking(over, answer) {
  const el = live({ selected: "phone", ...over }), seen = { sent: [], changed: 0 };
  el.hass.callWS = async (m) => { seen.sent.push(m); if (answer instanceof Error) throw answer; return answer; };
  el.dispatchEvent = (e) => { if (e.type === "layout-changed") seen.changed += 1; };
  el._loadMarks = () => {};
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => stub } });
  return { el, seen };
}

test("a robot's dock is marked from the plan and from the phone's ring", async () => {
  vacuums();
  const fit = { fit: { pairs: [1, 2, 3], rms_m: 0.123 } };
  const { el, seen } = marking({ row: { robot: "vacuum.r" } }, fit);
  assert.match(flat(el._renderQuick(el.positions.positions[0])), /title=Mark the dock: tap where Phone's dock is.*icon=mdi:home-import-outline><\/ha-icon><span>Dock<\/span>/);
  const dock = { type: "pitterpatter/robot/dock", vacuum: "vacuum.r", floor: "Ground", x: 3, y: 4 };
  el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
  el._endPin = () => { el._pin = null; };
  el._pin = { step: "where", ent: "phone" };
  assert.match(flat(el._renderPinWhere()), /Where is Phone's dock\?.*ring is on the dock<.*icon=mdi:home-import-outline><\/ha-icon>Mark Phone's dock here</);
  await el._pinPlace();
  assert.deepEqual([seen.sent, seen.changed, el._pin], [[dock], 1, null]);
});

test("a dock that could not be marked leaves the wizard where it was", async () => {
  vacuums();
  const { el, seen } = marking({ row: { robot: "vacuum.r" } }, new Error("no"));
  el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
  const pin = el._pin = { step: "where", ent: "phone" };
  await el._pinPlace();
  assert.deepEqual([seen.sent.length, seen.changed, el._pin], [1, 0, pin]);
});

test("an add-on's own place takes over the button and hides what is about proxies", async () => {
  const marks = [];
  register("ownPlaces", { id: "mower", applies: (t) => t.ent === "phone", words: () => OWN, mark: (m) => { marks.push(m); return "done"; } });
  const { el, seen } = marking({}, null);
  const page = flat(el.render());
  assert.match(page, /own title/);
  assert.doesNotMatch(page, /<dt>Location from<\/dt>|>Check location again</);
  el._pinUnderRing = () => ({ m: { x: 1, y: 2 }, room: "Office" });
  el._endPin = () => {};
  el._pin = { step: "where", ent: "phone" };
  await el._pinPlace();
  await settle();
  assert.deepEqual([marks[0].thing.ent, marks[0].floor, marks[0].x, marks[0].y, typeof marks[0].call], ["phone", "Ground", 1, 2, "function"]);
  assert.deepEqual([seen.sent, seen.changed], [[], 1]);
});

test("a broken own place leaves an ordinary thing, and a mark that throws is reported", async () => {
  const boom = () => { throw new Error("boom"); }, good = { applies: () => true, words: () => OWN, mark: boom };
  register("ownPlaces", { ...good, id: "a", applies: boom }, { ...good, id: "b", words: boom },
    { ...good, id: "c", words: () => ({ ...OWN, ring: undefined }) }, { ...good, id: "d", words: async () => OWN });
  assert.match(flat(live({ selected: "phone" }).render()), /<dt>Location from<\/dt>/);
  assert.equal(warnings.length, 3);
  register("ownPlaces", { ...good, id: "e" });
  const { el, seen } = marking({}, null);
  el._pinUnderRing = () => ({ m: { x: 1, y: 2 }, room: "Office" });
  el._pin = { step: "where", ent: "phone" };
  await el._pinPlace();
  await settle();
  assert.deepEqual([seen.changed, warnings.length], [0, 4]);
});

test("words are read once, and what mark answers must be a text", async () => {
  let reads = 0;
  const own = (more) => Object.defineProperties({ ...OWN }, Object.getOwnPropertyDescriptors(more));
  register("ownPlaces", { id: "once", applies: () => true, mark: () => "x", words: () => { reads = 0; return own({ get label() { return reads++ ? {} : "Own"; } }); } });
  assert.match(flat(live()._renderQuick({ ent: "phone" })), /<span>Own<\/span>/);
  register("ownPlaces", { id: "a", applies: () => true, mark: () => "x", words: () => own({ get tip() { throw new Error("boom"); } }) });
  assert.match(flat(live({ selected: "phone" }).render()), /<dt>Location from<\/dt>/);
  assert.equal(warnings.length, 1);
  for (const [n, answer] of [{}, true, { toString() { throw new Error("boom"); } }].entries()) {
    register("ownPlaces", { id: `m${n}`, applies: () => true, words: () => OWN, mark: () => answer });
    const { el, seen } = marking({}, null);
    el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
    const pin = el._pin = { step: "where", ent: "phone" };
    await el._pinPlace();
    assert.deepEqual([seen.changed, el._pin === pin, !!el._pin.busy, warnings.length], [0, true, false, n + 2]);
  }
});

test("a mark that answers late leaves a wizard started since alone", async () => {
  for (const fails of [false, true]) {
    let finish;
    register("ownPlaces", { id: `late${fails}`, applies: () => true, words: () => OWN, mark: () => new Promise((ok, no) => { finish = () => (fails ? no(new Error("no")) : ok("done")); }) });
    const { el } = marking({}, null);
    el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
    el._pin = { step: "where", ent: "phone" };
    const placing = el._pinPlace();
    assert.equal(el._pin.busy, true);
    const other = el._pin = { step: "who" };
    finish();
    await placing;
    assert.equal(el._pin, other);
  }
});

test("a layer's data in Live follows the positions, and a broken one gets none", async () => {
  const asked = [], el = live({ selected: "phone" }), given = {};
  register("layers", { id: "beams", draw() {}, live: (m) => { asked.push(m); return [m.floor]; } }, { id: "plain", draw() {} },
    { id: "bad", draw() {}, live: () => { throw new Error("boom"); } }, { id: "late", draw() {}, live: async () => [1] },
    { id: "secret", admin: true, draw() {}, live: () => [1] });
  el._map = new Proxy({ setLayerData: (id, value) => { given[id] = value; } }, { get: (t, k) => t[k] || (() => {}) });
  el._pushThings();
  assert.deepEqual(given, { beams: ["Ground"], bad: null, late: null, secret: [1] });
  assert.deepEqual(asked, [{ positions: el.positions, data: el.data, floor: "Ground", selected: "phone", scrubbed: false }]);
  assert.equal(warnings.length, 1);
  el._loadMarks = el._loadLinks = () => {};
  el._select("tablet");
  assert.equal(asked.at(-1).selected, "tablet");
  el.positions = null;
  el.hass = hass({ user: { is_admin: false } });
  delete given.secret;
  el._pushThings();
  assert.equal("secret" in given, false);
});

test("a layer that arrives late, or that a new administrator may see, has its data at once", () => {
  const el = live({ admin: false }), given = {};
  el._setup = () => {};
  el.connectedCallback();
  el._map = new Proxy({ isAdmin: false, setLayerData: (id, value) => { given[id] = value; } }, { get: (t, k) => t[k] ?? (() => {}) });
  register("layers", { id: "beams", draw() {}, live: () => 1 }, { id: "secret", admin: true, draw() {}, live: () => 2 });
  events.dispatchEvent(new Event("pitterpatter-addons"));
  assert.deepEqual(given, { beams: 1 });
  const old = el.hass;
  el.hass = hass({ areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.equal(given.secret, 2);
  el.disconnectedCallback();
});

test("a Live overlay is made while its switch is on, and stopped when it goes off, the user loses admin or the page goes", () => {
  const el = live(), told = [];
  let shown = null;
  el._map = { isAdmin: true, invalidate() {}, setAreas() {}, setModelMarks() {}, setLayerData() {}, setOptions() {}, setMarks() {}, destroy() {}, setOverlays: (l) => { shown = l.map((o) => o.reg.id); } };
  register("liveOverlays", { id: "mine", admin: true, toggle: { option: "mine", label: "My map", tip: "", icon: "mdi:map" },
    create: ({ host }) => { told.push("create"); return { update: ({ options, name }) => told.push(`update ${name} ${options.mine}`), render: () => `legend of ${host.options.mine}`, stop: () => told.push("stop") }; } });
  const turn = (options) => { el._options = { ...el._options, ...options }; el._syncOverlays(); };
  turn({});
  assert.deepEqual([told, shown], [[], []]);
  turn({ mine: true });
  assert.deepEqual(told, ["create", `update ${el.floor} true`]);
  assert.deepEqual(shown, ["mine"]);
  assert.match(flat(el._renderOverlays()), /legend of true/);
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  assert.doesNotMatch(flat(el._renderOverlays()), /legend/, "gone from the page before the next look");
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([told.at(-1), shown], ["stop", []]);
  el.hass = old;
  turn({});
  told.length = 0;
  turn({ mine: false });
  assert.deepEqual(told, ["stop"]);
  turn({ mine: true });
  el.disconnectedCallback();
  assert.equal(told.at(-1), "stop");
});

test("an overlay's first legend is drawn without waiting for anything else, and it stops before the map goes", () => {
  const el = live(), told = [];
  el._map = { isAdmin: true, setLayerData() {}, setOverlays: (l) => told.push(`overlays ${l.length}`), destroy: () => told.push("destroy") };
  register("liveOverlays", { id: "mine", toggle: { option: "mine", label: "My map" }, create: () => ({ render: () => "at once", stop: () => told.push("stop") }) });
  let asked = 0;
  el.requestUpdate = () => { asked++; };
  el._options = { ...el._options, mine: true };
  el._syncOverlays();
  assert.equal(asked, 1);
  el._syncOverlays();
  assert.equal(asked, 1, "once, not at every look");
  told.length = 0;
  el.disconnectedCallback();
  assert.deepEqual(told, ["stop", "overlays 0", "destroy"]);
});

test("a switch whose tip or icon is no text is left out, and a layer's modes cannot be changed later", async () => {
  const { slot } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-addons.js");
  const modes = ["live"], toggle = { option: "mine", label: "My map" };
  register("liveOverlays", { id: "tip", toggle: { ...toggle, tip: Symbol() }, create() {} }, { id: "icon", toggle: { ...toggle, icon: {} }, create() {} }, { id: "good", toggle, create() {} });
  assert.deepEqual(slot("liveOverlays").map((r) => r.id), ["good"]);
  register("layers", { id: "mine", modes, draw() {} });
  const mine = slot("layers").find((r) => r.id === "mine");
  modes.push("edit");
  assert.deepEqual(mine.modes, ["live"]);
});

const GROUND = { floor: "Ground", room: "Sewing Room" }, UP = { floor: "Second", room: "Landing" };
const panel = (said, admin = true) => { const el = live({ selected: "phone", admin }); el._models = { ent: "phone", said }; return flat(el.render()); };

test("the other fit is under Details, raw 3D and the barometer under Troubleshooting, and the ones that differ stand out", () => {
  const said = { published: GROUND, shadow: GROUND, raw: UP, barometer: { floor: "Second", room: null } };
  const page = panel(said);
  assert.match(page, /<dt>Fitted by<\/dt><dd>Standard \(published\)<\/dd><dt>3D fit<\/dt><dd class= title=>Ground · Sewing Room<\/dd><dt>Location from/);
  assert.match(page, /<summary>Troubleshooting .*<dt>Raw 3D<\/dt><dd class=warn title=[^>]+>Second · Landing<\/dd><dt>Barometer<\/dt><dd class=warn title=[^>]+>Second<\/dd><dt>Estimator/);
  const home = panel(said, false);
  assert.match(home, /<dt>3D fit<\/dt>/);
  assert.doesNotMatch(home, /<dt>Raw 3D<\/dt>|<dt>Barometer<\/dt>/);
});

test("a thing on the 3D model has the standard one beside it, or the reason that it was published after all", () => {
  const el = live({ selected: "phone" });
  el._models = { ent: "phone", said: { published: GROUND, shadow: UP, raw: GROUND }, model: "3d", at: { shadow: { floor: "Ground", cords: [30, 40] } } };
  assert.match(flat(el.render()), /<dt>Fitted by<\/dt><dd>3D fit \(published\)<\/dd><dt>Standard<\/dt><dd class=warn/);
  assert.deepEqual(el._modelMarks().map((m) => m.label), ["Standard"]);
  el._models = { ent: "phone", said: { published: GROUND }, why: "building" };
  assert.match(flat(el.render()), /<dt>Fitted by<\/dt><dd>Standard \(published\): [^<]*built/);
});

test("a model that holds a room its position has left says so", () => {
  const square = (entity_id, x) => ({ entity_id, cords: [[x, 0], [x + 100, 0], [x + 100, 100], [x, 100]].map(([px, y]) => ({ x: px, y })) });
  const el = live({ selected: "phone", layout: { floor: [{ name: "Ground", zones: [square("Sewing Room", 0), square("Office", 100)] }] } });
  el._models = { ent: "phone", said: { published: GROUND, shadow: GROUND }, at: { shadow: { floor: "Ground", cords: [150, 50] } } };
  assert.match(flat(el.render()), /<dt>3D fit<\/dt><dd class= title=>Ground · Sewing Room \(held\), position in Office<\/dd>/);
});

test("no row for a model with nothing to say, nor for another thing's answers", () => {
  const bare = flat(live({ selected: "phone" }).render());
  for (const said of [{}, { published: GROUND }]) assert.equal(panel(said), bare);
  const el = live({ selected: "phone" });
  el._models = { ent: "keys", said: { published: GROUND, raw: UP } };
  assert.equal(flat(el.render()), bare);
});

test("no model rows beside a thing that is not heard any more, though nothing has been read since", () => {
  const el = live({ selected: "phone", row: { updated: Date.now() / 1000 - 1000 } }), bare = flat(el.render());
  el._models = { ent: "phone", said: { published: GROUND, raw: UP } };
  assert.equal(flat(el.render()), bare);
});

test("the radars' own pushes between two cycles do not read the models again", () => {
  const el = live({ selected: "phone" }), asked = [];
  el.hass = hass({ callWS: async (m) => { if (m.type === "pitterpatter/feedback/get") asked.push(m.things); return {}; } });
  el._map = new Proxy({}, { get: () => () => {} });
  const push = (payload) => { const old = el.positions; el.positions = payload; el.updated(new Map([["positions", old]])); };
  push({ ...el.positions, radar_targets: [1] });
  assert.equal(asked.length, 0);
  push({ positions: [...el.positions.positions] });
  assert.equal(asked.length, 1);
});

test("the models are read again with every update while a thing is open, and a late answer about another is dropped", async () => {
  const el = live(), asked = [], answer = [];
  el.hass = hass({ callWS: (m) => (m.type === "pitterpatter/feedback/get" ? new Promise((yes, no) => { asked.push(m.things); answer.push({ yes, no }); }) : Promise.resolve({})) });
  el._map = new Proxy({}, { get: () => () => {} });
  const settle = () => new Promise((r) => setTimeout(r));
  el.updated(new Map([["positions", null]]));
  assert.deepEqual(asked, [], "nothing is open");
  el._select("phone");
  el.updated(new Map([["positions", null]]));
  assert.deepEqual(asked, [["phone"], ["phone"]]);
  const row = (raw, o) => ({ rows: [{ fresh: true, said: { raw }, ...o }] });
  answer[1].yes(row(UP)); await settle();
  answer[0].yes(row(GROUND)); await settle();
  assert.deepEqual(el._models, { ent: "phone", said: { raw: UP }, at: undefined, model: undefined, why: undefined }, "the last asked counts, whichever comes last");
  el._select("keys");
  assert.equal(el._models, null);
  el._select("phone");
  assert.equal(el._models, null, "not what was said before it was closed");
  answer[3].yes(row(UP)); await settle();
  answer[2].yes(row(GROUND)); await settle();
  assert.deepEqual(el._models, { ent: "phone", said: { raw: UP }, at: undefined, model: undefined, why: undefined });
  el.updated(new Map([["positions", null]]));
  answer[4].yes(row(UP, { fresh: false })); await settle();
  assert.equal(el._models, null, "of a thing not heard no model says anything now");
  el.updated(new Map([["positions", null]]));
  answer[5].yes(row(UP)); await settle();
  el.updated(new Map([["positions", null]]));
  answer[6].no(new Error("gone")); await settle();
  assert.equal(el._models, null, "none rather than old ones");
});

test("the open thing's 3D fit and raw 3D are marks of their own on the map, each on its own floor", (t) => {
  t.mock.method(Date, "now", () => NOW_MS);
  const el = live({ selected: "phone", layout: { thing_colors: { phone: "#123456" } } });
  const at = { raw: { floor: "Ground", cords: [50, 60] }, shadow: { floor: "Ground", cords: [30, 40] } };
  el._models = { ent: "phone", said: { published: GROUND, shadow: GROUND, raw: GROUND }, at };
  const shadow = { model: "shadow", ent: "phone", cords: [30, 40], color: "#123456", label: "3D fit" };
  const raw = { ...shadow, model: "raw", cords: [50, 60], label: "Raw 3D" };
  assert.deepEqual(el._modelMarks(), [shadow, raw]);
  assert.doesNotMatch(flat(el.render()), /floor.s map/);
  el._history = { ent: "phone", points: [] }; el._scrub = 5;
  assert.deepEqual(el._modelMarks(), [], "the past is on the map, and this is now");
  el._history = el._scrub = null;
  el._models = { ...el._models, at: { ...at, raw: { floor: "Second", cords: [50, 60] } } };
  assert.deepEqual(el._modelMarks(), [shadow]);
  assert.match(flat(el.render()), /Raw 3D<\/dt>.*?its mark is on that floor's map/);
  assert.doesNotMatch(flat(el.render()), /3D fit<\/dt>.*?floor.s map.*?Raw 3D/);
  el._models = { ...el._models, at: { ...at, shadow: { floor: "Second", cords: [30, 40] } } };
  assert.deepEqual(el._modelMarks(), [raw]);
  assert.match(flat(el.render()), /3D fit<\/dt>.*?its mark is on that floor's map.*?Raw 3D/);
  el._models = { ...el._models, at: null };   // the shadow is off
  assert.deepEqual(el._modelMarks(), []);
  assert.doesNotMatch(flat(el.render()), /floor.s map/);
  el._models = { ent: "keys", said: { shadow: GROUND, raw: GROUND }, at };
  assert.deepEqual(el._modelMarks(), [], "of another thing");
});

test("a thing that is not heard any more has no marks of the models", (t) => {
  t.mock.method(Date, "now", () => NOW_MS);
  const el = live({ selected: "phone", row: { updated: Date.now() / 1000 - 4000 } });
  el._models = { ent: "phone", said: { published: GROUND, shadow: GROUND }, at: { shadow: { floor: "Ground", cords: [30, 40] } } };
  assert.deepEqual(el._modelMarks(), []);
});

test("a new layout takes the marks on the old plan away until the models are read again", async (t) => {
  t.mock.method(Date, "now", () => NOW_MS);
  const el = live({ selected: "phone" }), answer = [], pushed = [];
  const said = { published: GROUND, shadow: GROUND }, at = { shadow: { floor: "Ground", cords: [30, 40] } };
  el.hass = hass({ callWS: (m) => (m.type === "pitterpatter/feedback/get" ? new Promise((yes) => answer.push(yes)) : Promise.resolve({})) });
  el._map = new Proxy({}, { get: (_t, k) => (k === "setModelMarks" ? (list) => pushed.push(list.length) : () => {}) });
  el._pushFloor = el._pushThings = el._pushHeat = el._syncOverlays = () => {};
  const settle = () => new Promise((r) => setTimeout(r));
  const update = (key) => { const changed = new Map([[key, null]]); el.willUpdate(changed); el.updated(changed); };
  update("positions");   // asked of the old plan
  el._models = { ent: "phone", said, at };
  update("data");
  assert.deepEqual([el._models.said, el._modelMarks(), pushed.at(-1)], [said, [], 0], "the rows stay");
  answer[0]({ rows: [{ fresh: true, said, at }] }); await settle();   // and which model is published is kept with the rest, below
  assert.deepEqual(el._modelMarks(), [], "an answer from before the new layout is dropped");
  answer[1]({ rows: [{ fresh: true, said, at, model: "3d", why: null }] }); await settle();
  assert.deepEqual(el._models, { ent: "phone", said, at, model: "3d", why: null });
  assert.equal(el._modelMarks().length, 1);
  el.positions.positions[0].updated -= 4000;   // no positions come any more, and Home Assistant's own states go on
  update("hass");
  assert.equal(pushed.at(-1), 0, "gone with the rows");
});

test("a map built again when the page is attached a second time gets the marks back", (t) => {
  t.mock.method(Date, "now", () => NOW_MS);
  const el = live({ selected: "phone" }), pushed = [];
  el._models = { ent: "phone", said: { published: GROUND, shadow: GROUND }, at: { shadow: { floor: "Ground", cords: [30, 40] } } };
  el._setup = () => { el._map = new Proxy({}, { get: (_t, k) => (k === "setModelMarks" ? (list) => pushed.push(list.length) : () => {}) }); };
  el._pushMarks = el._pushHeat = el._syncOverlays = el._pushFocusRoom = () => {};
  el.hasUpdated = el._tornDown = true;
  el.connectedCallback();
  assert.deepEqual(pushed, [1]);
  el._map = null;
  el.disconnectedCallback();
});

// ---- What an administrator gets and nobody else

/** A thing's Live card and its row in the list, as text. */
function thingCard({ admin, age = 0 }) {
  const el = live({ admin, selected: "phone", row: { updated: Date.now() / 1000 - age, radii: [] }, layout: {} });
  el._links = [];
  el._optionsOpen = true;
  return flat(el.render()) + flat(el._renderQuick(el.positions.positions[0]));
}

test("a non-admin gets no control the server refuses, and can still ask where it has been", () => {
  for (const age of [0, 600, 100_000]) {
    const said = thingCard({ admin: false, age });
    assert.doesNotMatch(said, /mdi:map-marker-check|mdi:delete-outline|type="range"|Trails|>Check location again</, `${age} s`);
    assert.match(said, /Where has Phone been\?/);
  }
});

test("an administrator keeps them all", () => {
  const said = thingCard({ admin: true });
  for (const re of [/mdi:map-marker-check/, /Where has Phone been\?/, /Heat map and replay/, /Trails/, /type="range"/, />Check location again</]) assert.match(said, re);
});

const SAM = { "person.sam": { state: "home", attributes: { friendly_name: "Sam Hill", device_trackers: [] } }, "sensor.sam_pitterpatter_person_room": { state: "Office", attributes: {} } };
/** Sam, tracked by a phone and a watch, with the phone in front; what the button asks the history for. */
function samsCard({ admin = false, selected = "phone", states = SAM } = {}) {
  const el = live({ admin, selected, states, row: { radii: [] }, layout: { thing_owners: { phone: "person.sam", watch: "person.sam" } } });
  el.positions.positions.push({ ent: "watch", zone: "Office", floor: "Ground", updated: Date.now() / 1000, radii: [] });
  const lead = el.positions.positions[0];
  el._beings = (rows) => [{ person: states["person.sam"] ? "person.sam" : null, of: null, list: rows, lead, name: "Sam Hill" }];
  el._timeline = { ent: selected, stays: [{ start: Date.now() / 1000 - 7200, end: Date.now() / 1000, room: "Office", floor: "Ground" }] };
  const opened = [];
  Object.defineProperty(el, "renderRoot", { value: { querySelector: (q) => (q === "pitterpatter-history" ? { open: (...a) => opened.push(a) } : null) } });
  return { el, opened, said: flat(el.render()) };
}
/** The click of the button that reads ``label``. */
function clickOf(t, label) {
  if (Array.isArray(t)) return t.map((x) => clickOf(x, label)).find(Boolean);
  if (!t?.strings) return undefined;
  if (t.strings[0].startsWith("<button class=\"qa") && flat(t).includes(`<span>${label}</span>`)) return t.values.find((v) => typeof v === "function");
  return t.values.map((x) => clickOf(x, label)).find(Boolean);
}

test("a person's card asks where the person has been, and opens the history Rooms opens", () => {
  for (const admin of [false, true]) {
    const { el, opened, said } = samsCard({ admin });
    assert.match(said, /Where has Sam been\?/);
    assert.match(said, /<pitterpatter-history/);
    assert.doesNotMatch(said, /<details class="timeline"/, "nothing until their own rooms are read, rather than the phone's, which can disagree");
    const button = {};
    clickOf(el._renderQuick(el.positions.positions[0]), "Where has Sam been?")({ currentTarget: button });
    assert.deepEqual(opened, [[{ kind: "person", id: "person.sam", name: "Sam Hill", label: "Sam", pet: false }, button]]);
  }
});

/** Sam's card after the recorder answered with these rooms, [room, seconds ago] oldest first. */
async function samsRooms(rooms, { answer, states = {} } = {}) {
  const { el } = samsCard(), asked = [];
  const row = ([s, ago]) => ({ s, lu: agoS(ago) });
  el.hass = hass({ states: { ...SAM, ...states }, callWS: async (m) => {
    asked.push(m);
    if (m.type === "pitterpatter/history/timeline") return { stays: el._timeline.stays };   // the phone's own: two hours in the Office
    if (m.type !== "history/history_during_period") throw new Error("not this one");
    return answer ? answer() : { "sensor.sam_pitterpatter_person_room": rooms.map(row), "sensor.sam_pitterpatter_person_floor": [row(["Ground", rooms[0]?.[1]])] };
  } });
  el._selected = "phone";
  await el._loadTimeline("phone");
  await new Promise((done) => setTimeout(done));
  return { el, asked, said: flat(el.render()) };
}
const timelineOf = (said) => said.match(/<details class="timeline".*?<\/details>/)?.[0] || "";
const placesOf = (said) => [...timelineOf(said).matchAll(/<span class="to">([^<]*)</g)].map((m) => m[1]);

test("a person's card lists their last few rooms from the history its button opens", async () => {
  const { asked, said } = await samsRooms([["Attic", 80000], ["Hall", 20000], ["Den", 15000], ["Hall", 12000], ["Kitchen", 9000], ["Hall", 4000], ["Bath", 3960], ["Office", 3900]]);
  const msg = asked.find((m) => m.type === "history/history_during_period");
  assert.deepEqual(msg.entity_ids, ["sensor.sam_pitterpatter_person_room", "sensor.sam_pitterpatter_person_floor"]);
  assert.deepEqual(placesOf(said), ["Office", "Kitchen", "Hall", "Den", "Hall"], "five, without the ones passed through");
  assert.match(timelineOf(said), /now · 1h/);
  assert.match(timelineOf(said), /under 3 min are left out/);
  assert.doesNotMatch(timelineOf(said), /linkbtn/, "the rest is behind the button above");
  assert.match(said, /Where has Sam been\?/);
});

test("a move shows on a person's timeline before the recorder is read again", async () => {
  const { el } = await samsRooms([["Kitchen", 9000], ["Office", 3900]]);
  const id = "sensor.sam_pitterpatter_person_room";
  el.hass = { ...el.hass, states: { ...el.hass.states, [id]: { ...SAM[id], state: "Hall", last_changed: new Date(Date.now() - 20_000).toISOString() } } };
  const said = flat(el.render());
  assert.deepEqual(placesOf(said), ["Hall", "Office", "Kitchen"]);
  assert.match(timelineOf(said), /now · 20s/);
});

test("a person's headline and list row say how long by the timeline under them, not by the phone's own", async () => {
  const { el, said } = await samsRooms([["Kitchen", 9000], ["Office", 3900]]);   // the phone's own says 2 h
  assert.match(said, /<b>Office<\/b> · for 1 h 5 min/);
  assert.match(rowOf(el), /Ground · for 1 h 5 min/);
  const all = await samsRooms([["Office", 86400]]);
  assert.match(all.said, /<b>Office<\/b> · for over 24 h|<b>Office<\/b> · for over 1 d/, "since before the record starts");
  const other = await samsRooms([["Office", 9000], ["Kitchen", 3900]]);
  assert.match(other.said, /<b>Office<\/b> · for 2 h/, "their room is another: the phone's own record knows");
});

test("with no history to read, a person's card has no timeline", async () => {
  for (const answer of [() => ({}), () => { throw new Error("no recorder"); }]) {
    const { said } = await samsRooms([], { answer });
    assert.equal(timelineOf(said), "");
    assert.match(said, /Where has Sam been\?/);
  }
});

test("a late answer for a person no longer selected is dropped", async () => {
  let release;
  const { el } = samsCard();
  el.hass = hass({ states: SAM, callWS: (m) => (m.type === "history/history_during_period" ? new Promise((done) => { release = done; }) : Promise.reject(new Error("no"))) });
  el._loadTimeline("phone");
  el._selected = "watch";
  release({ "sensor.sam_pitterpatter_person_room": [{ s: "Office", lu: agoS(100) }] });
  await new Promise((done) => setTimeout(done));
  assert.equal(el._whoRows, null);
});

test("a read that fails takes the person's timeline away rather than stretching the old one to now", async () => {
  let down = false;
  const { el } = await samsRooms([], { answer: () => {
    if (down) throw new Error("no recorder");
    return { "sensor.sam_pitterpatter_person_room": [{ s: "Office", lu: agoS(3900) }], "sensor.sam_pitterpatter_person_floor": [{ s: "Ground", lu: agoS(3900) }] };
  } });
  assert.deepEqual(placesOf(flat(el.render())), ["Office"]);
  down = true;
  await el._loadWhoRows("phone");
  assert.equal(timelineOf(flat(el.render())), "");
});

test("one read of a person's rooms at a time, and a slow one from before they were picked again is dropped", async () => {
  const { el } = samsCard(), waiting = [];
  const answer = (room) => ({ "sensor.sam_pitterpatter_person_room": [{ s: room, lu: agoS(100) }] });
  el.hass = hass({ states: SAM, callWS: (m) => (m.type === "history/history_during_period" ? new Promise((done) => { waiting.push(done); }) : Promise.reject(new Error("no"))) });
  const settle = () => new Promise((done) => setTimeout(done));
  el._loadWhoRows("phone"); el._loadWhoRows("phone");
  assert.equal(waiting.length, 1, "the first is still out");
  el._selected = "watch"; el._loadWhoRows("watch");
  el._selected = "phone"; el._loadWhoRows("phone");
  assert.equal(waiting.length, 2);
  waiting[1](answer("Kitchen")); await settle();
  waiting[0](answer("Office")); await settle();
  assert.equal(el._whoRows.room[0].s, "Kitchen");
  el._loadWhoRows("phone");
  assert.equal(waiting.length, 3, "the next read may go out");
});

test("a floor unchanged for a week does not stretch a person's day", async () => {
  const states = { "sensor.sam_pitterpatter_person_floor": { ...SAM["sensor.sam_pitterpatter_person_floor"], state: "Ground", last_changed: new Date((agoS(7 * 86400)) * 1000).toISOString() } };
  const room = [{ s: "Office", lu: agoS(9000) }];
  for (const floor of [[{ s: "Ground", lu: agoS(9000) }], []]) {
    const { el, said } = await samsRooms([], { states, answer: () => ({ "sensor.sam_pitterpatter_person_room": room, "sensor.sam_pitterpatter_person_floor": floor }) });
    assert.deepEqual(placesOf(said), ["Office"]);
    assert.ok(Date.now() / 1000 - el._whoStays({ id: el._whoRows.id })[0].start < 9100);
  }
});

test("one of their things, and a person without room sensors, keep the card's own timeline", () => {
  for (const { el, opened, said } of [samsCard({ selected: "watch" }), samsCard({ states: { "person.sam": SAM["person.sam"] } })]) {
    assert.match(said, /Where has (Watch|Phone) been\?/);
    assert.match(said, /<details class="timeline"/);
    const row = el.positions.positions.find((p) => p.ent === el._selected), label = said.match(/Where has (Watch|Phone) been\?/)[0];
    clickOf(el._renderQuick(row), label)({ currentTarget: {} });
    assert.deepEqual([opened, el._timelineAll], [[], true]);
  }
});

test("the heat map is its own button, and an administrator's only", () => {
  const { el } = samsCard({ admin: true }), asked = [];
  el._loadHeat = (ent, hours) => asked.push([ent, hours]);
  clickOf(el._renderQuick(el.positions.positions[0]), "Heat map and replay")({ currentTarget: {} });
  assert.deepEqual(asked, [["phone", 6]]);
  assert.doesNotMatch(samsCard().said, /Heat map/);
});

test("the household view leaves out what is for measuring; an administrator's Details and Advanced have it", () => {
  register("layers", { id: "beams", expert: true, draw() {}, toggle: { option: "access_points", label: "Beams", icon: "mdi:wifi" } }, { id: "plain", draw() {} }, { id: "odd", expert: "yes", draw() {} });
  const states = { "sensor.sam_pitterpatter_person_location": { entity_id: "sensor.sam_pitterpatter_person_location", state: "Office", attributes: { watches: { phone: true }, phones: { phone: "in use" } } } };
  const see = (admin, open) => {
    const el = live({ selected: "phone", states, admin, expert: open, row: { radii: [] }, layout: { thing_owners: { phone: "person.sam" } } });
    el._options = { ...el._options, grid: "m", links: true, circles: true, trails: false, access_points: true };
    el._marks = [{ floor: "Ground", at: 1 }];
    el._models = { ent: "phone", said: { published: { floor: "Ground" }, raw: { floor: "Ground" } }, at: { raw: { floor: "Ground", cords: [1, 2] } } };
    el._optionsOpen = true;
    const pinned = [];
    el._map = new Proxy({ setMarks: (m) => pinned.push(...m) }, { get: (t, k) => t[k] || (() => {}) });
    el._pushMarks();
    return { el, pinned, said: flat(el.render()), shown: el._shown(), layers: el._slot("layers").map((l) => l.id) };
  };
  const home = see(false, true), admin = see(true, true), shut = see(true, false);
  for (const re of [/Signal lines/, />Check location again</, /<summary>Advanced<\/summary>/]) assert.doesNotMatch(home.said, re);
  for (const re of [/Signal lines/, />Check location again</, /<summary>Advanced<\/summary>/]) assert.match(admin.said, re);
  assert.match(home.said, /<summary>Details .*<dt>Location from<\/dt>/, "the fold is everyone's");
  assert.match(home.said, /<dt>Watch<\/dt>/);
  assert.match(home.said, /class="headline"><b>Office<\/b>/);
  assert.deepEqual([home.shown.grid, home.shown.links, home.shown.circles, home.shown.trails], ["off", false, false, false]);
  assert.deepEqual([home.shown.access_points, admin.shown.access_points], [false, true], "the 2.5D view draws these by option");
  assert.equal(home.el._shown(), home.shown, "one object, so the 2.5D view does not redraw on every render");
  assert.equal(admin.shown, admin.el._options);
  assert.deepEqual([home.pinned.length, shut.pinned.length, admin.pinned.length], [0, 0, 1]);
  assert.deepEqual([home.layers, admin.layers], [["plain"], ["beams", "plain"]]);
  assert.deepEqual([home.el._modelMarks(), shut.el._modelMarks()], [[], []]);
  assert.equal(admin.el._modelMarks().length, 1);
});

test("a replay that answers late does not undo a later choice", async () => {
  const el = live({ selected: "phone", row: { radii: [] }, layout: {} });
  const answers = [];
  el.hass.callWS = () => new Promise((done) => answers.push(done));
  const reply = { t: [1], x_m: [1], y_m: [1], from: 0, to: 2 };
  const replay = el._loadHistory("phone");
  const heat = el._loadHeat("phone", 24);
  for (const done of answers) done(reply);
  await Promise.all([replay, heat]);
  assert.equal(el._history ?? null, null);
  assert.equal(el._heat.hours, 24);
});

test("losing administrator access disarms a half-placed pin", () => {
  const el = live({ admin: false, selected: "phone", row: { updated: Date.now() / 1000, radii: [] }, layout: {} });
  el._pin = { step: "where", ent: "phone" }; el._marks = [];
  el.willUpdate(new Map([["hass", null]]));
  assert.equal(el._pin, null);
});

test("No expert view in Edit takes the floor bias overlay with it", async () => {
  await import("../../custom_components/pitterpatter/frontend/pitterpatter-edit.js");
  const el = new (elements.get("pitterpatter-edit"))(), drawn = [];
  el._map = { setBiasMap: (m) => drawn.push(m) };
  el._biasView = { on: true }; el.expert = false;
  el.updated(new Map([["expert", true]]));
  assert.equal(el._biasView, null);
  assert.deepEqual(drawn, [null]);
});

test("Details says in plain words whose location a phone shows; tuning is an administrator's Troubleshooting", () => {
  const states = { "sensor.sam_pitterpatter_person_location": { entity_id: "sensor.sam_pitterpatter_person_location", state: "Office", attributes: { with: "watch", via: "phone", source: "ble", phones: { phone: false } } },
    "person.sam": { entity_id: "person.sam", state: "home", attributes: { friendly_name: "Sam" } } };
  const card = (admin) => flat(live({ selected: "phone", states, admin, row: { radii: [], radar: "Hall radar" }, layout: { thing_owners: { phone: "person.sam", watch: "person.sam" } } }).render());
  assert.match(card(true), /<dt>Tracking<\/dt><dd>This phone is showing where Sam is\. Their watch is with it\.<\/dd>/);
  assert.match(card(true), /<dt>Phone screen<\/dt><dd[^>]*>Locked/);
  assert.match(card(true), /exact spot from a radar<\/span><\/summary><span class="muted small">Hall radar/);
  assert.match(card(true), /<summary>Troubleshooting .*<dt>Estimator<\/dt>/);
  assert.doesNotMatch(card(false), /Troubleshooting|<dt>Estimator<\/dt>/);
});

// ---- A thing's card: how long here, which proxies hear it, and Find

const agoS = (secs) => Date.now() / 1000 - secs;

test("the headline, the list row and the timeline agree on how long it has been in the room", () => {
  const el = live({ selected: "phone", row: { since: agoS(10), zone: "Office" } });
  const stay = (room, from, to) => ({ room, floor: "Ground", start: agoS(from), end: agoS(to) });
  el._timeline = { ent: "phone", stays: [stay("Hall", 9000, 2100), stay("Office", 2100, 30), stay("Hall", 30, 10), stay("Office", 10, 0)] };
  assert.match(flat(el._renderHere(el.positions.positions[0])), /<b>Office<\/b> · for 35 min/);
  assert.match(rowOf(el), /Ground · for 35 min/);
  assert.match(flat(el._renderTimeline(el.positions.positions[0])), /now · 35m/);
});

test("a row's time is the spot's when it says so, else the room's", () => {
  assert.match(rowOf(live({ row: { since: agoS(7200), sub_zone: "Desk", spot_since: agoS(370) } })), />Ground · Desk for 6 min</);
  assert.match(rowOf(live({ row: { since: agoS(7200), sub_zone: "Desk" } })), />Ground · Desk · for 2 h</);
  assert.match(rowOf(live({ row: { since: agoS(7200) } })), />Ground · for 2 h</);
});

test("the proxies that hear a thing are asked for by name, and only while they are on show", async () => {
  const el = live({ selected: "phone", expert: false }), asked = [];
  const answer = { beacons: [{ device: "phone", receivers: [{ scanner: "hall", distance: 2, unit: "m" }] }] };
  el.hass = hass({ callWS: async (m) => { asked.push(m); return answer; } });
  el.data.layout = { floor: [{ name: "Ground", receivers: [{ entity_id: "hall" }] }] };
  el._refreshLinks();
  assert.deepEqual(asked, [], "Details is shut");
  el._detailsOpen = true;
  assert.match(flat(el._renderLinks("phone")), /Loading proxies/);
  await el._loadLinks();
  assert.deepEqual(asked, [{ type: "pitterpatter/beacon_links", device: "phone" }]);
  assert.match(flat(el._renderLinks("phone")), /Heard by 1 placed proxy/);
  el._refreshLinks();
  assert.equal(asked.length, 2, "and again while it stays open");
  assert.match(flat(el._renderLinks("wallet")), /Loading proxies/, "another thing's answer is not this one's");
  el._detailsToggled(true);
  assert.equal(asked.length, 2, "drawn open: picking it has asked already");
  el._detailsToggled(false);
  assert.equal(asked.length, 2);
  el._detailsToggled(true);
  assert.equal(asked.length, 3, "opened again, the old answer is not left standing");
});

test("a thing nothing hears says so once the answer is in, and is asked about again", async () => {
  const el = live({ selected: "phone", row: { away: true } }), asked = [];
  el.hass = hass({ callWS: async (m) => { asked.push(m); return { beacons: [] }; } });
  el._detailsOpen = true;
  await el._loadLinks();
  const said = flat(el._renderLinks("phone"));
  assert.match(said, /No proxy hears it now/);
  assert.doesNotMatch(said, /Loading/);
  el._refreshLinks();
  assert.equal(asked.length, 2);
});

test("Find lists the thing that matched, not its owner", () => {
  const el = live({ states: { "person.robin": { state: "home", attributes: { friendly_name: "Robin" } } },
    layout: { thing_owners: { phone: "person.robin", wallet: "person.robin" }, thing_classes: { phone: "phone" } } });
  const row = (ent, zone) => ({ ent, zone, floor: "Ground", updated: Date.now() / 1000 });
  el.data.names = { phone: "Phone", wallet: "Wallet" };
  el.positions = { positions: [row("phone", "Office"), row("wallet", "Study"), ...[..."abcdefgh"].map((c) => row(`tag_${c}`, "Hall"))] };
  const found = (q) => { el._find = q; return [...flat(el.render()).matchAll(/<span class="name">(.*?)<\/span><span class="where">(?:<ha-icon[^>]*><\/ha-icon>)?(.*?)<\/span>/g)].map((m) => `${m[1]} @ ${m[2]}`); };
  assert.deepEqual(found("wallet"), ["Wallet · Robin @ Study"]);
  assert.deepEqual(found("robin"), ["Robin @ Office"]);
  assert.deepEqual(found("study"), ["Wallet · Robin @ Study"]);
  assert.deepEqual(found("office"), ["Robin @ Office"]);
  assert.equal(found("hall").length, 8);
  assert.deepEqual(found("phone"), ["Phone · Robin @ Office"], "the thing they are read from too");
  assert.deepEqual(found("tag_a"), ["Tag A @ Hall"], "a thing nobody owns is its own row");
});

test("Back closes the open history before the card under it", () => {
  const { el } = samsCard();
  const sheet = { isConnected: true, close() { el._onSheet({ detail: false, composedPath: () => [sheet] }); } };
  el._select = () => { el._selected = null; };
  const before = el.depth;
  el._onSheet({ detail: true, composedPath: () => [sheet] });
  assert.equal(el.depth, before + 1);
  assert.equal(el.closeTop(), true);
  assert.deepEqual([el._selected, el.depth], ["phone", before]);
  el._onSheet({ detail: true, composedPath: () => [{ isConnected: false }] });
  assert.equal(el.depth, before, "a history that went with its page");
  el._onSheet({ detail: true, composedPath: () => [sheet] });
  el._onSheet({ detail: false, composedPath: () => [{}] });
  assert.equal(el.depth, before + 1, "another history, closed already, says so again");
});

test("another thing's timeline starts short", () => {
  const { el } = samsCard();
  el._timelineAll = true;
  el._loadTimeline = el._refreshLinks = el._loadModels = el._loadMarks = el._pushLayers = () => {};
  el._select("phone");
  assert.equal(el._timelineAll, true);
  el._select("watch");
  assert.equal(el._timelineAll, false);
});

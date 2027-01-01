// Household, the guided add, the thing dialog's options, and what it says of a section that is an add-on's.
// Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import * as settings from "../../custom_components/pitterpatter/frontend/pitterpatter-settings.js";
import "../../custom_components/pitterpatter/frontend/pitterpatter-option-battery.js";
import "../../custom_components/pitterpatter/frontend/pitterpatter-option-pressure.js";
import { slot } from "../../custom_components/pitterpatter/frontend/pitterpatter-addons.js";

const frontend = (file) => readFileSync(new URL(`../../custom_components/pitterpatter/frontend/${file}`, import.meta.url), "utf8");
const html = (strings, ...values) => ({ strings, values });
const toasts = [];
const ui = {
  uiSelect: (o) => o, uiField: (o) => o, uiSwitch: (o) => o, uiButton: (o) => o,
  callWS: (host, hass, message) => hass.callWS(message), toast: (host, message) => toasts.push(message), fmtNum: String, confirmAsync: async () => true,
};
const Page = runInNewContext(frontend("pitterpatter-devices.js").replace(/^import .*;$/gm, "") + "\nPitterPatterDevices;", {
  ...ui, ...settings, slot, lit: { html, nothing: "" }, ui, html, nothing: "", css: () => "",
  LitElement: class { connectedCallback() {} disconnectedCallback() {} }, customElements: { get: () => true, define() {} },
  window: { addEventListener() {}, removeEventListener() {} }, setInterval: () => 0, clearInterval() {}, setTimeout, clearTimeout,
  CustomEvent: class { constructor(type) { this.type = type; } },
  pickedStyle: "", sharedStyles: "", widgetStyles: "", thingColor: () => "", thingName: (data, slug) => slug, fmtAge: (s) => `${Math.round(s)}s`, classIcon: () => null, pronounKey: () => "it", lenUnit: () => "m",
  toDisplayLen: (v) => v ?? "", fromDisplayLen: Number, THING_CLASSES: [["", "No class"], ["person", "Person"], ["cat", "Cat"], ["tag", "Tag"]], PET_CLASSES: ["cat", "dog", "paw"],
});

/** Every string and every field label in what was rendered. */
const said = (t) => (Array.isArray(t) ? t.map(said).join(" ") : t?.strings ? t.strings.join(" ") + said(t.values) : typeof t === "string" ? t : t?.label ?? "");

test("a new thing opens, draws the option rows and Save sends the keys it always did", async () => {
  const page = Object.assign(new Page(), { expert: true, hass: { user: { is_admin: true }, states: {} }, data: { layout: {} }, requestUpdate() {} });
  let sent;
  page._track = async () => true;
  page._startTrack({ config_value: "AA", address: "AA", kind: "tile", name: "T" });
  assert.match(said(page._renderWizard()), /Battery sensor/);
  const wizard = page._wizard;
  await page._saveWizard();
  sent = page._pendingTrack.settings;
  assert.ok(wizard.new);
  assert.deepEqual(Object.keys(sent).sort().join(), "always_home,battery_entity,charging_entity,color,estimator,fit_model,height,home_entity,icon,locates_owner,name,owner,pressure_entity,pronouns,ref_offset_db,thing_class");
  assert.equal(sent.battery_entity, null);
});

test("the fit model is offered once the 3D model is on, or the thing is set to it, and Save sends it", async () => {
  const page = Object.assign(new Page(), { expert: true, hass: { user: { is_admin: true }, states: {} }, data: { layout: {} }, requestUpdate() {} });
  page._track = async () => true;
  const open = (layout) => { page.data = { layout }; page._startTrack({ config_value: "AA", address: "AA", kind: "tile", name: "T" }); };
  open({ tuning: {} });
  assert.doesNotMatch(said(page._renderWizard()), /Fit model/);
  page._wizard.fitModel = "3d";
  assert.match(said(page._renderWizard()), /Fit model/, "or it could not be taken off once the model is switched off");
  open({ tuning: { shadow_model: "3d" } });
  assert.match(said(page._renderWizard()), /Fit model/);
  page._wizard.fitModel = "3d";
  await page._saveWizard();
  assert.equal(page._pendingTrack.settings.fit_model, "3d");
});

test("a house with a vacuum and no PitterPatter: Vacuums is told what places it, where its section would be", () => {
  const page = (states, is_admin = true) => said(Object.assign(new Page(), { hass: { user: { is_admin }, states } })._vacuumsHint());
  const rocky = { "vacuum.rocky": { state: "docked" } };
  assert.match(page(rocky), /Robot vacuums are placed by the add-on .*PitterPatter: Vacuums/);
  assert.equal(page({ "light.den": {} }), "");
  assert.equal(page(rocky, false), "");
  globalThis.pitterpatterAddons = { interface: 1, thingsSections: [{ id: "robots", create: () => ({}) }] };
  assert.equal(page(rocky), "");
  delete globalThis.pitterpatterAddons;
});

test("Household says where choosing GPS trackers comes from while nothing registers it", () => {
  const page = Object.assign(new Page(), { hass: { user: { is_admin: true }, states: {} }, data: { layout: { thing_owners: { ph: "person.a", wa: "person.b" } } }, requestUpdate() {} });
  page._people = () => ["person.a", "person.b"];
  const card = () => said(page._renderHousehold());
  assert.equal(card().match(/comes with the PitterPatter: People add-on/g)?.length, 1, "once, not under each person");
  globalThis.pitterpatterAddons = { interface: 1, personSections: [{ id: "gps", order: 5, render: () => "the add-on's row" }] };
  try { assert.doesNotMatch(card(), /comes with the PitterPatter: People/); } finally { delete globalThis.pitterpatterAddons; }
});

const person = (id, name) => [id, { entity_id: id, state: "home", attributes: { friendly_name: name } }];
const house = Object.fromEntries([person("person.sam", "Sam"), person("person.olive", "Olive"), person("person.new", "Alex")]);
const layout = { thing_owners: { sams_phone: "person.sam", olive: "person.olive" }, thing_classes: { sams_phone: "phone", olive: "cat", rex: "dog", guest: "person", keys: "keys" } };
const household = (over) => Object.assign(new Page(), { hass: { user: { is_admin: true }, states: house }, data: { layout }, requestUpdate() {} }, over);

test("the simple view draws no battery or pressure row, and Save keeps what is stored", async () => {
  const page = household({ data: { layout: { thing_options: {} , thing_battery_entities: {} } } });
  page._track = async () => true;
  page._startTrack({ config_value: "AA", address: "AA", kind: "tile", name: "T" });
  page._wizard.extra.values.set(slot("thingOptions").find((o) => o.id === "battery"), "sensor.tag_battery");
  assert.doesNotMatch(said(page._renderWizard()), /Battery sensor|Height|Positioning/);
  await page._saveWizard();
  assert.equal(page._pendingTrack.settings.battery_entity, "sensor.tag_battery");
});

test("Household lists each thing once, under whose it is, else by what it is", () => {
  const tracked = Object.fromEntries(["sams_phone", "olive", "rex", "guest", "keys"].map((slug) => [`a_${slug}`, { slug }]));
  const drawn = [];
  const page = household({ _tracked: tracked, _loaded: true });
  page._renderThing = (address, d) => (drawn.push(d.slug), `[${d.slug}]`);
  page._renderPerson = (p, isPet, things) => `${p}:${isPet ? "pet" : "human"}:${things.map(([, d]) => d.slug)}`;
  const text = said(page._renderHousehold());
  assert.deepEqual(drawn.sort(), ["guest", "keys", "rex"], "the owned ones are drawn by their owner");
  assert.match(text, /person\.sam:human:sams_phone[\s\S]*\[guest\][\s\S]*person\.olive:pet:olive[\s\S]*\[rex\][\s\S]*\[keys\]/);
});

const heard = (address, rssi, more) => ({ address, config_value: address, name: address, best_rssi: rssi, last_seen_age: 3, ...more });

test("the guided add lists what is nearby strongest first, and leaves out the silent and the old", () => {
  const page = household({ _candidates: [heard("far", -90), heard("none", null), heard("near", -48), heard("old", -30, { last_seen_age: 600 })] });
  assert.equal(page._nearby().map((n) => n.c.address).join(), "near,far,none");
  assert.match(said(page._renderAddWizard.call(Object.assign(page, { _addWizard: { kind: "thing", who: "", name: "", cls: "", pick: "" } }))), /No signal reading/);
});

test("the guided add names, classes and owns what was picked", async () => {
  const page = household();
  const plan = (w) => page._addPlan({ who: "", name: "", cls: "", ...w });
  const is = (w, want) => assert.equal(JSON.stringify(plan(w)), JSON.stringify(want));
  is({ kind: "person", who: "person.sam" }, { label: "Sam", name: "Sam's phone", thing_class: "phone", owner: "person.sam" });
  is({ kind: "person", name: " Kim ", cls: "person" }, { label: "Kim", name: "Kim", thing_class: "person", owner: null });
  is({ kind: "pet", name: "olive", cls: "cat" }, { label: "olive", name: "olive", thing_class: "cat", owner: "person.olive" });
  is({ kind: "pet", name: "Sam", cls: "dog" }, { label: "Sam", name: "Sam", thing_class: "dog", owner: null });
  assert.equal(plan({ kind: "pet", name: "Rex" }).thing_class, "", "a pet's kind is asked, never assumed");
  is({ kind: "thing", name: "Keys" }, { label: "Keys", name: "Keys", thing_class: "tag", owner: null });
  const sent = [];
  page.hass.callWS = async (m) => (sent.push(m.type), { tracked: {} });
  page._track = async (add) => (sent.push(add.join()), true);
  page._candidates = [heard("AA", -50)];
  page._addWizard = { kind: "pet", who: "", name: "Rex", cls: "dog", pick: "AA" };
  await page._saveAdd();
  assert.equal(JSON.stringify(page._pendingTrack.settings), '{"name":"Rex","thing_class":"dog","owner":null}', "nobody is said, or an old owner would stay");
  assert.equal(sent.join(), "AA");
  assert.match(said(page._renderAddWizard()), /Adding Rex/);
  page._pendingTrack.since -= 100000;
  await page._openPendingTrack();
  assert.match(said(page._renderAddWizard()), /has not shown up yet/, "not dropped without a word");
});

test("a refused add leaves the dialog as it was", async () => {
  const page = household({ _candidates: [heard("AA", -50)], _addWizard: { kind: "thing", who: "", name: "Keys", cls: "", pick: "AA" } });
  page._track = async () => false;
  await page._saveAdd();
  assert.equal(page._pendingTrack, null);
  assert.equal(page._addWizard.adding, "");
});

test("a thing's dialog carries its Find My keys or its Tile", () => {
  const page = household({ _findmy: [{ address: "FM1", name: "Bag" }], _tiles: { bindings: { tile_ab: { name: "Keys", heard: true } } } });
  assert.match(said(page._renderKeys({ address: "fm1", slug: "bag" })), /Remove its keys/);
  const tiles = [];
  page._renderTiles = (only) => (tiles.push(only), "one tile");
  page._renderKeys({ address: "x", slug: "tile_ab" });
  assert.equal(tiles.join(), "tile_ab");
  assert.equal(page._renderKeys({ address: "x", slug: "rex" }), "");
});

test("the guided add waits for the one before it, and does not send a pick that is gone", async () => {
  const sent = [];
  const page = household({ _candidates: [heard("AA", -50)], _addWizard: { kind: "thing", who: "", name: "Keys", cls: "", pick: "BB" } });
  page._track = async (add) => (sent.push(add.join()), true);
  await page._saveAdd();
  assert.equal(sent.length, 0, "not heard any more");
  const first = { value: "CC", since: Date.now(), settings: { name: "Olive" } };
  Object.assign(page, { _pendingTrack: first, _addWizard: { ...page._addWizard, pick: "AA" } });
  await page._saveAdd();
  page._startTrack({ config_value: "AA", address: "AA", kind: "mac", name: "" });
  await page._saveWizard();
  assert.equal(page._pendingTrack, first, "the first one's settings are still to be applied");
  assert.equal(sent.length, 0);
  assert.match(said(page._renderAddWizard()), /Still adding Olive/);
});

test("a track still waiting is looked for with its dialog closed, until the settings are on", async () => {
  const calls = [];
  const page = household({ _addWizard: null, _pendingTrack: { value: "AA", since: Date.now(), file: null, settings: { name: "Keys" } } });
  page.hass.callWS = async (m) => (calls.push(m), m.type.endsWith("/tracked") ? { tracked: { AA: { slug: "keys_tag" } } } : {});
  page._refresh = async () => {};
  page.dispatchEvent = () => true;
  page._addTimer = 1;
  page.disconnectedCallback();
  assert.equal(page._addTimer, 1, "leaving the page does not drop it");
  await page._addTick();
  assert.equal(calls.find((m) => m.type === "pitterpatter/thing/tune")?.name, "Keys");
  assert.equal(page._addTimer, null);
});

test("adding a new person creates them in Home Assistant first, and a refusal adds nothing", async () => {
  const sent = [];
  const page = household({ _candidates: [heard("AA", -50)], _addWizard: { kind: "person", who: "", name: "Robin", cls: "phone", pick: "AA" } });
  page._track = async () => (sent.push("track"), true);
  page.hass.callWS = async (m) => (sent.push(m.type), m.type === "person/create" ? { id: "p1" } : [{ platform: "person", unique_id: "p1", entity_id: "person.robin" }]);
  await page._saveAdd();
  assert.deepEqual(sent, ["person/create", "config/entity_registry/list", "track"]);
  assert.equal(page._pendingTrack.settings.owner, "person.robin");
  Object.assign(page, { _pendingTrack: null, _addWizard: { kind: "person", who: "", name: "Pepper", cls: "phone", pick: "AA" } });
  page.hass.callWS = async () => null;   // what callWS gives for a refusal
  sent.length = 0;
  page._track = async () => (sent.push("track"), true);
  await page._saveAdd();
  assert.deepEqual(sent, []);
  assert.equal(page._addWizard.adding, "");
});

test("a new person is never an existing one by name, and one made is kept when tracking fails", async () => {
  const sent = [];
  const page = household({ _candidates: [heard("AA", -50)], _addWizard: { kind: "person", who: "", name: "olive", cls: "phone", pick: "AA" } });
  page._track = async () => (sent.push("track"), false);
  page.hass.callWS = async (m) => (sent.push(m.type), m.type === "person/create" ? { id: "p1" } : [{ platform: "person", unique_id: "p1", entity_id: "person.robin" }]);
  await page._saveAdd();   // a pet's name
  assert.deepEqual(sent, []);
  assert.match(said(page._renderAddWizard()), /already a pet here/);
  page._addWizard = { ...page._addWizard, name: "sam" };
  await page._saveAdd();
  assert.deepEqual(sent, []);
  assert.match(said(page._renderAddWizard()), /Choose them under Who\?/);
  page._addWizard = { ...page._addWizard, name: "Robin" };
  const first = page._saveAdd();
  assert.ok(page._waiting(), "held before the first wait, so no second add slips in");
  await first;
  assert.deepEqual([page._addWizard.who, page._addWizard.adding, page._pendingTrack], ["person.robin", "", null]);
});

test("Stop tracking is offered only for a thing Bermuda tracks, and takes the device the dialog is of", () => {
  const page = household({ _tracked: { AA: { slug: "rex" }, BB: { slug: "tag" }, CC: { slug: "tag" } } });
  assert.equal(page._trackedAddress({ slug: "rex", address: "AA" }), "AA");
  assert.equal(page._trackedAddress({ slug: "tag", address: "CC" }), "CC");
  assert.equal(page._trackedAddress({ slug: "rex", address: "11:22" }), "AA", "a Tile opened by its radio address");
  assert.equal(page._trackedAddress({ slug: "tag", address: "11:22" }), undefined, "never a guess between two");
  assert.equal(page._trackedAddress({ slug: "vacuum" }), undefined);
  const open = { slug: "tag", address: "BB" };
  page._trackedAddress(open);
  page._tracked = { CC: { slug: "tag" } };
  assert.equal(page._trackedAddress(open), "BB", "the list changed under the dialog: still the one it was opened for");
});

test("Household says where a thing was last, as Live does, before it says never heard", () => {
  const page = Object.assign(new Page(), { hass: { user: { is_admin: true }, states: {} }, positions: { positions: [] },
    data: { layout: {}, last_seen: { tag: { updated: Date.now() / 1000 - 90, zone: "Hall" }, old: { updated: Date.now() / 1000 - 90, zone: null } } } });
  const row = (slug, more = {}) => said(page._renderThing("AA", { slug, ...more }));
  assert.match(row("tag"), /away · last in Hall, 90s ago/);
  assert.match(row("old"), /away · last heard 90s ago/);
  assert.match(row("new"), /not heard yet/);
  assert.match(row("tag", { last_seen_age: 5 }), /no position, last in Hall, seen 5s ago/);
  assert.match(row("old", { last_seen_age: 5 }), /no position, seen 5s ago/);
  page.heard = { tag: { updated: Date.now() / 1000 - 20, zone: "Study" } };
  assert.match(row("tag"), /away · last in Study, 20s ago/, "what the stream said since the layout was read");
});

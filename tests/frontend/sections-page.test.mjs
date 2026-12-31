// The Things page with its thing options, and what it says of a section that is an add-on's.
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
  sharedStyles: "", widgetStyles: "", thingColor: () => "", classIcon: () => null, pronounKey: () => "it", lenUnit: () => "m",
  toDisplayLen: (v) => v ?? "", fromDisplayLen: Number, THING_CLASSES: [["tag", "Tag"]], PET_CLASSES: [],
});

/** Every string and every field label in what was rendered. */
const said = (t) => (Array.isArray(t) ? t.map(said).join(" ") : t?.strings ? t.strings.join(" ") + said(t.values) : typeof t === "string" ? t : t?.label ?? "");

test("a new thing opens, draws the option rows and Save sends the keys it always did", async () => {
  const page = Object.assign(new Page(), { hass: { user: { is_admin: true }, states: {} }, data: { layout: {} }, requestUpdate() {} });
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
  const page = Object.assign(new Page(), { hass: { user: { is_admin: true }, states: {} }, data: { layout: {} }, requestUpdate() {} });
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

test("the People card says where choosing GPS trackers comes from while nothing registers it", () => {
  const page = Object.assign(new Page(), { hass: { user: { is_admin: true }, states: {} }, data: { layout: { thing_owners: { ph: "person.a", wa: "person.b" } } }, requestUpdate() {} });
  page._people = () => ["person.a", "person.b"];
  const card = () => said(page._renderPeople());
  assert.equal(card().match(/comes with the PitterPatter: People add-on/g)?.length, 1, "once, not under each person");
  globalThis.pitterpatterAddons = { interface: 1, personSections: [{ id: "gps", order: 5, render: () => "the add-on's row" }] };
  try { assert.doesNotMatch(card(), /comes with the PitterPatter: People/); } finally { delete globalThis.pitterpatterAddons; }
});

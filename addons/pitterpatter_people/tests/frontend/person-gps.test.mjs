// A person's GPS trackers on the People card: their order, what is ignored now, and picking and removing.
// Run: node --test addons/pitterpatter_people/tests/frontend/person-gps.test.mjs
import "../../../../tests/frontend/fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

const core = new URL("../../../../custom_components/pitterpatter/frontend/", import.meta.url);
const { slot } = await import(new URL("pitterpatter-addons.js", core));
(globalThis.window ??= {}).dispatchEvent ??= () => {};
await import("../../../pitterpatter_wifi/custom_components/pitterpatter_wifi/frontend/pitterpatter-person-wifi.js");
await import("../../custom_components/pitterpatter_people/frontend/pitterpatter-people.js");

const html = (strings, ...values) => ({ strings, values });
const said = (t) => (Array.isArray(t) ? t.map(said).join(" ") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? said(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : t?.label ? `[${t.label}]` : "").replace(/\s+/g, " ");
const flat = (t) => (Array.isArray(t) ? t.flatMap(flat) : t?.strings ? t.values.flatMap(flat) : [t]);

const state = (entity_id, name, attributes = {}, at = "home") => ({ entity_id, state: at, attributes: { friendly_name: name, ...attributes } });
const STATES = [
  state("device_tracker.a", "App", { source_type: "gps" }), state("device_tracker.b", "Other", { latitude: 1 }, "not_home"),
  state("device_tracker.r", "Router", { source_type: "router" }), state("device_tracker.robin_pitterpatter", "Robin", { latitude: 1 }),
  state("sensor.robin_pitterpatter_person_location", "Robin", { gps_ignored: [{ entity: "device_tracker.a", reason: "stale" }] }),
  state("sensor.meg_pitterpatter_pet_location", "Meg", { gps_ignored: [{ entity: "device_tracker.b", reason: "no fix" }] })];

test("the row lists the trackers in their order, and picks, removes and tells", async () => {
  const sent = [], toasts = [];
  let changed = 0;
  const host = { data: { layout: { person_trackers: { "person.robin": ["device_tracker.a", "device_tracker.gone"] } } },
    hass: { states: Object.fromEntries(STATES.map((s) => [s.entity_id, s])) }, callWS: async (m) => { sent.push(m); return {}; }, layoutChanged: () => { changed++; } };
  const ui = { uiSelect: (o) => o, toast: (h, m) => toasts.push(m) };
  const reg = slot("personSections").find((r) => r.id === "gps");
  const row = (person) => reg.render({ lit: { html, nothing: "" }, ui, host, person, name: "A", pet: false, expert: false });
  assert.match(said(row("person.robin")), /GPS, first that works wins.*1\. App.*2\. device_tracker\.gone.*\[Add another\].*Ignored now: App \(stale\)/);
  const [first, , pick] = flat(row("person.robin")).filter((v) => typeof v === "function" || v?.options);
  assert.deepEqual(pick.options.map((o) => o.label), ["…", "Other · not_home"], "GPS trackers only, and not PitterPatter's own");
  await first();
  await pick.onChange("device_tracker.b");
  const set = { type: "pitterpatter/person/trackers/set", person: "person.robin" };
  assert.deepEqual(sent, [{ ...set, trackers: ["device_tracker.gone"] }, { ...set, trackers: ["device_tracker.a", "device_tracker.gone", "device_tracker.b"] }]);
  assert.deepEqual([changed, toasts.length], [2, 2]);
  assert.match(said(row("person.meg")), /\[Add a source\].*Ignored now: Other \(no fix\)/);
});

test("the People card draws it above Wi-Fi's", () => {
  assert.deepEqual(slot("personSections").map((r) => r.id), ["gps", "wifi"]);
});

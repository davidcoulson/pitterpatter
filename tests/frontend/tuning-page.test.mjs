// The Tuning page draws the settings the server sends (tuning_spec) and knows no setting itself.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

await import("../../custom_components/pitterpatter/frontend/pitterpatter-health.js");

const SPEC = {
  z_wait_s: { default: 5, type: "float", min: 0, max: 60, group: "Zebras", label: "Zebra wait (s)", help: "how long a zebra <b>waits</b>" },
  z_bare: { default: 2, type: "int", min: 0, max: 9, group: "Zebras" },
  a_on: { default: true, type: "bool", group: "Apes", label: "Apes on", help: "whether apes count" },
  a_kind: { default: "big", type: "str", choices: ["big", "small"], group: "Apes", label: "Ape kind", help: "which apes" },
  zone_switch_secs: { default: 20, type: "float", min: 0, max: 600, group: "Apes", label: "Server's own name", help: "from the server" },
  loose: { default: 1, type: "float", min: 0, max: 3 },
};
const OLD = Object.fromEntries(Object.entries(SPEC).map(([k, { group, label, help, ...s }]) => [k, s]));

function page(spec, over = {}) {
  const el = new (elements.get("pitterpatter-health"))();
  const sent = [];
  const hass = { states: {}, config: { unit_system: { length: "m" } }, callWS: async (m) => { sent.push(m); return { tuning: m.settings }; } };
  Object.assign(el, { performUpdate() {}, hass, data: { layout: {}, tuning_spec: spec }, _tuning: {}, _tfilter: "", ...over });
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => ({ appendChild() {}, children: [] }) } });   // the toasts
  return { el, sent };
}
const text = (t) => (Array.isArray(t) ? t.map(text).join(" ") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : "").replace(/\s+/g, " ");
/** [group, [[key, its text], ...]] for each group drawn. */
const groups = (el) => text(el._renderTuning()).split('<details class="tgroup"').slice(1).map((g) => [g.match(/<b>(.*?)<\/b>/)[1],
  g.split('<div class="tfield">').slice(1).map((f) => [f.match(/<code class="hint">(\w+)/)[1], f])]);
const keys = (el) => groups(el).map(([name, fields]) => [name, fields.map(([k]) => k)]);

test("groups come in the order sent, Other last, with the server's labels and help", () => {
  const { el } = page(SPEC);
  assert.deepEqual(keys(el), [["Zebras", ["z_wait_s", "z_bare"]], ["Apes", ["a_on", "a_kind", "zone_switch_secs"]], ["Other", ["loose"]]]);
  const field = Object.fromEntries(groups(el).flatMap(([, fields]) => fields));
  assert.match(field.z_wait_s, /Zebra wait \(s\)/);
  assert.match(field.z_wait_s, /how long a zebra <b>waits<\/b> Default 5\./);
  assert.match(field.zone_switch_secs, /Server's own name.*from the server Default 20\./);
});

test("a list of thing classes has a switch for each class, and is sent as a list only when it differs", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const spec = { kinds: { default: ["cat", "dog"], type: "list", label: "Runs for", help: "the classes" } };
  const drawn = (tuning) => groups(page(spec, { _tuning: tuning }).el)[0][1][0][1];
  assert.match(drawn({}), /Default cat, dog\./);
  assert.match(drawn({}), /Watch/);
  assert.doesNotMatch(drawn({ kinds: ["dog", "cat"] }), /changed/, "the order says nothing");
  assert.match(drawn({ kinds: [] }), /changed/);
  for (const [kinds, want] of [[["dog", "cat"], {}], [["cat"], { kinds: ["cat"] }], [[], { kinds: [] }]]) {
    const { el, sent } = page(spec, { _tuning: { kinds } });
    await el._saveTuning();
    assert.deepEqual(sent[0].settings, want);
  }
});

test("a sensor setting offers the pressure sensors, and the one chosen though Home Assistant has it not", () => {
  const spec = { house: { default: "", type: "sensor", label: "House", help: "which" } };
  const { el } = page(spec, { _tuning: { house: "sensor.gone" } });
  el.hass.states = { "sensor.robot": { state: "29.9", attributes: { device_class: "atmospheric_pressure", friendly_name: "Robot" } },
    "sensor.tyre": { state: "2", attributes: { device_class: "pressure" } }, "sensor.den": { state: "20", attributes: { device_class: "temperature" } } };
  const drawn = groups(el)[0][1][0][1];
  for (const id of ["sensor.robot", "sensor.tyre", "sensor.gone"]) assert.match(drawn, new RegExp(id));
  assert.doesNotMatch(drawn, /sensor\.den/);
  assert.match(drawn, /changed/);
  assert.match(drawn, /Default none\./);
});

test("a value a layout file has wrong does not take the page down", () => {
  const spec = { kinds: { default: ["cat"], type: "list", label: "Runs for", help: "the classes" }, house: { default: "", type: "sensor", label: "House", help: "which" } };
  assert.match(JSON.stringify(groups(page(spec, { _tuning: { kinds: 42, house: ["sensor.a"] } }).el)), /Runs for/);
});

test("a group may have any name", () => {
  assert.deepEqual(keys(page({ a: { ...SPEC.a_on, group: "constructor" }, b: { ...SPEC.a_on, group: "2" } }).el), [["constructor", ["a"]], ["2", ["b"]]]);
});

test("a setting with no label shows its key, and no help", () => {
  const field = Object.fromEntries(groups(page(SPEC).el).flatMap(([, fields]) => fields));
  for (const [key, def] of [["z_bare", 2], ["loose", 1]]) {
    assert.equal(field[key].split(key).length - 1, 2, "as the label and under the box");
    assert.match(field[key], new RegExp(`<span class="thelp">Default ${def}\\.`));
  }
});

test("the filter finds a key, a label and a help text, and leaves out a group with no match", () => {
  for (const [q, want] of [["Z_BARE", [["Zebras", ["z_bare"]]]], ["ape kind", [["Apes", ["a_kind"]]]], ["apes count", [["Apes", ["a_on"]]]], ["nothing like it", []]]) {
    assert.deepEqual(keys(page(SPEC, { _tfilter: q }).el), want, q);
  }
});

test("an older server's spec draws every setting under Other, and Apply sends the same", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });   // a toast takes itself away after a few seconds
  assert.deepEqual(keys(page(OLD).el), [["Other", Object.keys(SPEC)]]);
  const sends = async (spec) => {
    const { el, sent } = page(spec, { _tuning: { z_wait_s: 7, a_on: false, a_kind: "small", loose: 1 } });
    await el._saveTuning();
    return sent;
  };
  const sent = await sends(SPEC);
  assert.deepEqual(sent, [{ type: "pitterpatter/tuning/set", settings: { z_wait_s: 7, a_on: false, a_kind: "small" }, reset: true, keep_maps: true, shown: Object.keys(SPEC) }]);
  assert.deepEqual(await sends(OLD), sent);
});

test("Apply leaves out a stored setting the server does not declare, which keeps it: its add-on is not running", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { el, sent } = page(SPEC, { _tuning: { z_wait_s: 7, gone_kind: "auto", gone_map: { a: 1 }, gone_on: true } });
  await el._saveTuning();
  assert.deepEqual(sent[0].settings, { z_wait_s: 7 });
});

test("Restore defaults names the settings the page was drawn with, so that one that came since stays", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { el, sent } = page(SPEC, { _tuning: { z_wait_s: 7 } });
  const clicks = [];
  t.mock.method(document, "createElement", () => ({ style: {}, setAttribute() {}, append() {}, appendChild() {}, focus() {}, remove() {},
    addEventListener: (type, fn) => { if (type === "click") clicks.push(fn); } }));
  const asked = el._resetTuning();
  clicks[0]();   // "Restore defaults" in the dialog
  await asked;
  assert.deepEqual(sent, [{ type: "pitterpatter/tuning/set", reset: true, shown: Object.keys(SPEC) }]);
});

test("Tuning says what comes with PitterPatter: Wi-Fi, People and Apple Devices, until each has an entry", () => {
  const link = (repo, name) => `<a href="https://github.com/davidcoulson/pitterpatter-${repo}" target="_blank" rel="noopener">PitterPatter: ${name}</a>.`;
  const lines = {
    pitterpatter_wifi: `How much Wi-Fi counts in choosing a phone's floor comes with the add-on ${link("wifi", "Wi-Fi")}`,
    pitterpatter_people: `The GPS settings for people, and two more for their phones and watches, come with the add-on ${link("people", "People")}`,
    pitterpatter_people_apple: `The settings under People for a phone together with a watch do nothing without the add-on ${link("people-apple", "Apple Devices")}`,
  };
  const says = (addons) => { const { el } = page(SPEC); el.data.addons = addons; return text(el._renderTuning()); };
  for (const addon of Object.keys(lines)) {
    for (const [other, line] of Object.entries(lines)) {
      assert.equal(says([addon]).includes(line), other !== addon, `${other} with ${addon}`);
    }
  }
  assert.doesNotMatch(says(Object.keys(lines)), /Wi-Fi<|People<|Apple Devices</);
  assert.doesNotMatch(says(undefined), /Wi-Fi<|People<|Apple Devices</, "an older server does not say who is there");
});

test("Tuning says which settings come with PitterPatter: Pets, until its own are there", () => {
  const line = 'The settings for cats and dogs come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-pets" target="_blank" rel="noopener">PitterPatter: Pets</a>.';
  assert.ok(text(page(SPEC).el._renderTuning()).includes(line));
  assert.doesNotMatch(text(page({ ...SPEC, outside_faint_prox: { ...SPEC.loose, group: "Rooms" } }).el._renderTuning()), /PitterPatter: Pets/);
  const { el } = page(SPEC);
  el.data = null;
  assert.doesNotMatch(text(el._renderTuning()), /PitterPatter: Pets/, "nothing is known yet");
});

test("what is stored as changed is listed first, and what is only being typed stays where it is", () => {
  const { el } = page(SPEC, { _tuning: { z_wait_s: 7, loose: 2 } });
  el.data.layout = { tuning: { loose: 2, a_on: true } };   // a_on is stored at its default
  assert.deepEqual(keys(el)[0], ["Changed", ["loose"]]);
  assert.deepEqual(keys(el)[1], ["Zebras", ["z_wait_s", "z_bare"]]);
});

test("a map by class is shown, not edited", () => {
  const spec = { by_class: { default: {}, type: "map", min: 0, max: 9, label: "By class", help: "set by service" } };
  const drawn = (tuning) => groups(page(spec, { _tuning: tuning, data: { layout: { tuning }, tuning_spec: spec } }).el)[0];
  assert.equal(drawn({ by_class: {} })[0], "Other");
  assert.match(drawn({})[1][0][1], /none.*Default none\./);
  const [name, [[, field]]] = drawn({ by_class: { phone: 5 } });
  assert.equal(name, "Changed");
  assert.match(field, /phone: 5/);
  assert.doesNotMatch(field, /treset|<input|uiField/);
});

// The add-on's module registers the row PitterPatter's People card looks for.
import assert from "node:assert/strict";
import test from "node:test";

const addon = new URL("../../custom_components/pitterpatter_people/frontend/", import.meta.url);

const events = [];
globalThis.window = { dispatchEvent: (e) => events.push(e.type) };

test("the People section is registered once, under the id the card looks for", async () => {
  await import(new URL("pitterpatter-people.js", addon));
  assert.deepEqual(globalThis.pitterpatterAddons.personSections.map((r) => r.id), ["gps"]);
  assert.deepEqual(events, ["pitterpatter-addons"]);
});

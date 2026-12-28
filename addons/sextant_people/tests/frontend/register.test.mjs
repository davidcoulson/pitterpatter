// The add-on's module registers under the core's own id, so it takes the built-in's place.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const addon = new URL("../../custom_components/sextant_people/frontend/", import.meta.url);
const core = new URL("../../../../custom_components/sextant/frontend/", import.meta.url);

const events = [];
globalThis.window = { dispatchEvent: (e) => events.push(e.type) };

test("the core's People section is registered again, under the same id", async () => {
  await import(new URL("sextant-people.js", addon));
  const [, kind, id] = fs.readFileSync(new URL("sextant-person-gps.js", core), "utf8").match(/builtin\("(\w+)", \{\s*id: "(\w+)"/);
  assert.deepEqual(globalThis.sextantAddons[kind].map((r) => r.id), [id]);
  assert.deepEqual(events, ["sextant-addons"]);
});

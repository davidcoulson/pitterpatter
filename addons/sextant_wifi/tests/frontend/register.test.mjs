// The add-on's modules register under the core's own ids, so they take the built-ins' places.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const addon = new URL("../../custom_components/sextant_wifi/frontend/", import.meta.url);
const core = new URL("../../../../custom_components/sextant/frontend/", import.meta.url);
const KINDS = ["layers", "liveOverlays", "personSections", "proxySections", "tools"];

const events = [];
globalThis.window = { dispatchEvent: (e) => events.push(e.type) };

test("every part of the core's Wi-Fi is registered again, under the same id", async () => {
  await import(new URL("sextant-wifi.js", addon));
  const mine = KINDS.flatMap((kind) => globalThis.sextantAddons[kind].map((r) => `${kind} ${r.id}`)).sort();
  const theirs = fs.readdirSync(core).filter((f) => /^sextant-(layer|overlay|person|section|tool)-wifi\.js$/.test(f))
    .flatMap((f) => [...fs.readFileSync(new URL(f, core), "utf8").matchAll(/builtin\("(\w+)", \{\s*id: "(\w+)"/g)].map((m) => `${m[1]} ${m[2]}`)).sort();
  assert.deepEqual(mine, theirs);
  assert.equal(theirs.length, 6);
  assert.ok(events.every((type) => type === "sextant-addons"));
});

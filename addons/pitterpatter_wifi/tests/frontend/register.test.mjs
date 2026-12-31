// What the add-on puts into the panel's slots.
import assert from "node:assert/strict";
import test from "node:test";

const addon = new URL("../../custom_components/pitterpatter_wifi/frontend/", import.meta.url);
const KINDS = ["layers", "liveOverlays", "personSections", "proxySections", "tools"];

const events = [];
globalThis.window = { dispatchEvent: (e) => events.push(e.type) };

test("every part is registered under the id the panel knows it by", async () => {
  await import(new URL("pitterpatter-wifi.js", addon));
  const mine = KINDS.flatMap((kind) => globalThis.pitterpatterAddons[kind].map((r) => `${kind} ${r.id}`)).sort();
  assert.deepEqual(mine, ["layers access_points", "layers wifi_link", "liveOverlays wifi_heat", "personSections wifi", "proxySections wifi_rooms", "tools ap"]);
  assert.ok(events.every((type) => type === "pitterpatter-addons"));
});

test("they come among the core's own where the core's Wi-Fi was", async () => {
  const core = new URL("../../../../custom_components/pitterpatter/frontend/", import.meta.url);
  const { slot } = await import(new URL("pitterpatter-addons.js", core));
  const ids = (kind) => slot(kind).map((r) => r.id);
  assert.deepEqual(ids("layers"), ["wifi_link", "access_points"]);
  assert.deepEqual(ids("personSections"), ["wifi"]);
  assert.deepEqual(slot("tools").map((r) => [r.id, r.order]), [["ap", 90]]);
});

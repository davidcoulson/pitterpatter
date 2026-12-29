// The add-on's module puts the mmWave layers, tool and room rows in their places among Sextant's own.
// Run: node --test tests/frontend/register.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = new EventTarget();

const CORE = new URL("../../../../custom_components/sextant/frontend/", import.meta.url);
const addons = await import(new URL("sextant-addons.js", CORE));

const KINDS = ["layers", "tools", "roomOptions"];
const listed = () => Object.fromEntries(KINDS.map((k) => [k, addons.slot(k).map((r) => [r.id, r.order])]));

test("its registrations are in their places, once", async () => {
  let told = 0;
  window.addEventListener("sextant-addons", () => told++);
  await import("../../custom_components/sextant_radar/frontend/sextant-radar.js");
  assert.deepEqual(listed(), {
    layers: [["radars", 10], ["radar_targets", 30], ["radar_live", 31], ["radar_calib", 32]], tools: [["radar", 85]], roomOptions: [["mmwave", 100]],
  });
  const mine = globalThis.sextantAddons;
  assert.deepEqual(mine.layers.map((r) => r.id).sort(), ["radar_calib", "radar_live", "radar_targets", "radars"]);
  assert.deepEqual(mine.tools.map((r) => r.id), ["radar"]);
  assert.deepEqual(mine.roomOptions.map((r) => r.id), ["mmwave"]);
  assert.ok(told >= 6, "a panel already open draws again");
  // What the panel draws is what was registered last.
  const { register } = await import("../../custom_components/sextant_radar/frontend/sextant-register.js");
  const again = { ...mine.layers.find((r) => r.id === "radar_live"), label: "again" };
  register("layers", again);
  assert.equal(mine.layers.filter((r) => r.id === "radar_live").length, 1);
  assert.equal(addons.slot("layers").find((r) => r.id === "radar_live").label, "again");
});

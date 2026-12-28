// The add-on's module takes the mmWave layers, tool and room rows over from the core's, by their ids.
// Run: node --test tests/frontend/register.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = new EventTarget();

const CORE = new URL("../../../../custom_components/sextant/frontend/", import.meta.url);
const addons = await import(new URL("sextant-addons.js", CORE));
await import(new URL("sextant-layer-radars.js", CORE));
await import(new URL("sextant-tool-radar.js", CORE));
await import(new URL("sextant-room-mmwave.js", CORE));

const KINDS = ["layers", "tools", "roomOptions"];
const listed = () => Object.fromEntries(KINDS.map((k) => [k, addons.slot(k).map((r) => [r.id, r.order])]));

test("its registrations replace the core's in their places, once", async () => {
  const before = listed();
  let told = 0;
  window.addEventListener("sextant-addons", () => told++);
  await import("../../custom_components/sextant_radar/frontend/sextant-radar.js");
  assert.deepEqual(listed(), before);
  const mine = globalThis.sextantAddons;
  assert.deepEqual(mine.layers.map((r) => r.id).sort(), ["radar_calib", "radar_live", "radar_targets", "radars"]);
  assert.deepEqual(mine.tools.map((r) => r.id), ["radar"]);
  assert.deepEqual(mine.roomOptions.map((r) => r.id), ["mmwave"]);
  assert.ok(told >= 6, "a panel already open draws again");
  // What the panel draws is the add-on's now, not the core's.
  const { register } = await import("../../custom_components/sextant_radar/frontend/sextant-register.js");
  const again = { ...mine.layers.find((r) => r.id === "radar_live"), label: "again" };
  register("layers", again);
  assert.equal(mine.layers.filter((r) => r.id === "radar_live").length, 1);
  assert.equal(addons.slot("layers").find((r) => r.id === "radar_live").label, "again");
});

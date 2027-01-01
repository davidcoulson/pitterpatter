// The map's scale bar (pitterpatter-geo.js). Run: node --test tests/frontend
import { test } from "node:test";
import assert from "node:assert/strict";

test("the scale bar picks the longest round length that fits", async () => {
  const { scaleBar } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-geo.js");
  assert.deepEqual(scaleBar(40), { length: 2, unit: "m", label: "2 m", width: 80 });        // 5 m would be 200 px
  assert.equal(scaleBar(4).label, "20 m");
  // Zoomed far in: a smaller round length, never a bar wider than the limit.
  assert.equal(scaleBar(2000).label, "0.05 m");
  for (const ppm of [0.3, 3, 40, 333, 2000, 50000]) for (const imp of [false, true]) assert.ok(scaleBar(ppm, imp).width <= 120, `${ppm} ${imp}`);
  assert.equal(scaleBar(40, true).label, "5 ft");                                            // 12.2 px a foot
  assert.equal(scaleBar(0), null);
  assert.equal(scaleBar(NaN), null);
});

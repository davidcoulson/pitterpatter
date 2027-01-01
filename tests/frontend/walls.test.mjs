// Walls, windows and garage doors read from a plan drawing. Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { planWalls } from "../../custom_components/pitterpatter/frontend/pitterpatter-walls.js";

test("a plan gives walls, windows and a garage door, and leaves open sides open", () => {
  // 6 m by 4 m at 100 px a metre: a garage and a hall with no wall between them.
  const w = 600, h = 460, rgba = new Uint8Array(w * h * 4).fill(255);
  const black = (x0, y0, x1, y1) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) rgba.fill(0, 4 * (y * w + x), 4 * (y * w + x) + 3); };
  black(50, 50, 380, 64); black(480, 50, 550, 64);                        // top wall, with a window
  black(380, 50, 480, 52); black(380, 62, 480, 64);
  black(50, 50, 64, 90); black(50, 310, 64, 350);                         // left wall, with the garage door
  black(50, 90, 52, 310); black(62, 90, 64, 310);
  black(50, 336, 550, 350); black(536, 50, 550, 350);
  black(420, 200, 500, 202);                                              // a counter: a thin line
  black(100, 420, 300, 440);                                              // a garden wall, away from every room
  const room = (name, x0, x1) => ({ name, points: [[x0, 57], [x1, 57], [x1, 343], [x0, 343]] });
  const found = planWalls(rgba, w, h, 100, [room("Garage", 57, 300), room("Hall", 300, 543)]);
  const covers = (set, x, y) => set.reduce((n, ring) => n + ring.reduce((m, [ax, ay], i) => {
    const [bx, by] = ring[(i + 1) % ring.length];
    return m + ((ay > y) !== (by > y) && x < ((bx - ax) * (y - ay)) / (by - ay) + ax);
  }, 0), 0) % 2 === 1;
  assert.ok(covers(found.walls, 200, 57), "the top wall");
  assert.ok(covers(found.glass, 430, 57) && !covers(found.walls, 430, 57), "the window");
  assert.ok(covers(found.doors, 57, 200) && !covers(found.glass, 57, 200), "the garage door");
  for (const set of [found.walls, found.glass, found.doors]) {
    assert.ok(!covers(set, 300, 200), "nothing on the open side");
    assert.ok(!covers(set, 460, 201), "a thin line is no wall");
  }
  assert.equal(found.ink[201 * w + 460], 1, "but it is kept as linework");
  assert.ok(!covers(found.walls, 200, 430), "nothing stands where there is no floor");
});

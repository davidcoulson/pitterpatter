// The pick on the Live map: only a click or a tap changes it, never a pan, a pinch or the wheel. Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = globalThis.window || { devicePixelRatio: 1 };
const { PitterPatterMap } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-map.js");

const CAT = { kind: "thing", index: 0, ent: "cat" };
const PROXY = { kind: "receiver", index: 3 };

function live(hit) {
  const ctx = new Proxy({}, { get: () => () => ({ addColorStop() {} }), set: () => true });
  const canvas = { style: {}, width: 400, height: 400, getContext: () => ctx, addEventListener() {}, setPointerCapture() {},
                   getBoundingClientRect: () => ({ left: 0, top: 0, width: 400, height: 400 }) };
  const picks = [], map = new PitterPatterMap(canvas, { onSelect: (h) => picks.push(h) });
  map.floor = { name: "F", scale: 100, receivers: [], zones: [], subzones: [] };
  map.view = { k: 1, tx: 0, ty: 0 };
  map.invalidate = () => {};
  map.hitTest = () => hit;
  map.selection = CAT;
  return { map, picks };
}
const ev = (type, x, y, extra = {}) => ({ type, pointerId: 1, clientX: x, clientY: y, button: 0, pointerType: "mouse", preventDefault() {}, ...extra });

for (const [what, hit] of [["empty floor", null], ["another thing", { ...CAT, ent: "dog" }], ["a proxy", PROXY], ["a room", { kind: "zone", index: 0 }]]) {
  test(`a pan that starts on ${what} keeps the pick`, () => {
    const { map, picks } = live(hit);
    map._down(ev("pointerdown", 100, 100));
    map._move(ev("pointermove", 180, 140));
    map._up(ev("pointerup", 180, 140));
    assert.deepEqual([picks, map.selection, map.view.tx], [[], CAT, 80]);
  });
}

test("a pinch, the wheel, the zoom buttons and a gesture the browser takes away keep the pick", () => {
  const { map, picks } = live(null);
  map._down(ev("pointerdown", 100, 100, { pointerType: "touch" }));
  map._down(ev("pointerdown", 200, 100, { pointerType: "touch", pointerId: 2 }));
  map._up(ev("pointerup", 200, 100, { pointerId: 2 }));
  map._up(ev("pointerup", 100, 100));
  map._wheel(ev("wheel", 100, 100, { deltaY: -200 }));
  map.zoomBy(1.3);
  map._down(ev("pointerdown", 100, 100, { pointerType: "touch" }));
  map._up(ev("pointercancel", 100, 100));
  assert.deepEqual([picks, map.selection], [[], CAT]);
});

test("a click picks what is under it, and one on empty floor or in a room drops the pick", () => {
  for (const [hit, said, kept] of [[CAT, CAT, CAT], [PROXY, PROXY, null], [null, null, null], [{ kind: "zone", index: 0 }, null, null]]) {
    const { map, picks } = live(hit);
    map._down(ev("pointerdown", 100, 100, { pointerType: "touch" }));
    assert.deepEqual(picks, [], "not before the finger lifts");
    map._move(ev("pointermove", 104, 103));   // its wobble
    map._up(ev("pointerup", 104, 103));
    assert.deepEqual([picks, map.selection], [[said], kept]);
  }
});

test("a floor change, or the wheel, while the pointer is down takes its pick back", () => {
  for (const between of [(map) => map.setFloor({ name: "G", scale: 100, receivers: [], zones: [], subzones: [] }, null), (map) => map._wheel(ev("wheel", 100, 100, { deltaY: -200 }))]) {
    const { map, picks } = live(PROXY);
    map._down(ev("pointerdown", 100, 100));
    between(map);
    map._up(ev("pointerup", 100, 100));
    assert.deepEqual(picks, []);
  }
});

test("another mouse button changes nothing", () => {
  const { map, picks } = live(null);
  map._down(ev("pointerdown", 100, 100, { button: 2 }));
  map._up(ev("pointerup", 100, 100, { button: 2 }));
  assert.deepEqual([picks, map.selection], [[], CAT]);
});

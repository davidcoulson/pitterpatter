// The 3D view paints what is on the floor. Run: node --test tests/frontend/*.test.mjs
import "./fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.window = { devicePixelRatio: 1, addEventListener() {}, removeEventListener() {}, dispatchEvent() {} };
await import("../../custom_components/pitterpatter/frontend/pitterpatter-stack.js");

test("the 3D view paints its things, a small one as a grey dot", () => {
  const fills = [], ctx = new Proxy({ measureText: () => ({ width: 10 }), fill: () => fills.push(ctx.fillStyle) }, { get: (own, name) => own[name] ?? (() => {}) });
  const own = (value) => ({ value, writable: true });
  const view = Object.create(customElements.get("pitterpatter-stack").prototype, {
    _canvas: own({ width: 400, height: 400, getBoundingClientRect: () => ({ width: 400, height: 400 }), getContext: () => ctx }),
    _dark: own(true), _geo: own({ frames: { F: {} } }), _floors: own(() => [{ name: "F", proxies: [], access_points: [] }]),
    _z: own(() => 0), _house: own((_, x, y) => [x, y]), _project: own((x, y) => [x, y]), _view: own({ pitch: 45 }),
    _paintFloor: own(() => {}), _proxyHeights: own(() => new Map()), _stem: own(() => {}), _footprint: own(() => []),
    data: own({}), options: own({}), focus: own(null), staleAfter: own(0),
    positions: own({ positions: [{ ent: "a", label: "Sam", floor: "F", cords: [10, 10] }, { ent: "c", label: "Bag", floor: "F", cords: [90, 90], small: true }] }),
  });
  view._paint();
  assert.equal(view._hits.length, 2);
  assert.ok(fills.includes("#8a94a1"));
});

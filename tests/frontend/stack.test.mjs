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

test("a floor above covers what is below it: not tappable through it, except through a hole or when picked", () => {
  const ctx = new Proxy({ measureText: () => ({ width: 10 }) }, { get: (own, name) => own[name] ?? (() => {}) });
  const own = (value) => ({ value, writable: true });
  const square = [[0, 0], [100, 0], [100, 100], [0, 100]];
  const floors = [{ name: "Down", proxies: [], access_points: [] }, { name: "Up", proxies: [], access_points: [], no_go: [{ points: [[60, 60], [90, 60], [90, 90], [60, 90]] }] }];
  const view = Object.create(customElements.get("pitterpatter-stack").prototype, {
    _canvas: own({ width: 400, height: 400, getBoundingClientRect: () => ({ width: 400, height: 400 }), getContext: () => ctx }),
    _dark: own(true), _geo: own({ frames: { Down: {}, Up: {} } }), _floors: own(() => floors),
    _z: own(() => 0), _house: own((_, x, y) => [x, y]), _project: own((x, y) => [x, y]), _view: own({ pitch: 45 }),
    _paintFloor: own(() => {}), _proxyHeights: own(() => new Map()), _stem: own(() => {}), _footprint: own((f) => (f.name === "Up" ? [square] : [])),
    data: own({}), options: own({}), focus: own(null), staleAfter: own(0),
    positions: own({ positions: [{ ent: "under", label: "Sam", floor: "Down", cords: [20, 20] }, { ent: "seen", label: "Robin", floor: "Down", cords: [75, 75] },
      { ent: "up", label: "Alex", floor: "Up", cords: [40, 40] }] }),
  });
  view._paint();
  const at = (x, y) => view._hitAt({ x, y })?.ent;
  assert.deepEqual([at(20, 20), at(75, 75), at(40, 40)], [undefined, "seen", "up"]);
  view.focus = "under";
  view._paint();
  assert.equal(at(20, 20), "under");
});

test("with a floor standing, the others have nothing on them, and a tap finds the floor under it", () => {
  const ctx = new Proxy({ measureText: () => ({ width: 10 }) }, { get: (own, name) => own[name] ?? (() => {}) });
  const own = (value) => ({ value, writable: true });
  const square = [[0, 0], [100, 0], [100, 100], [0, 100]];
  const floors = ["Down", "Up"].map((name) => ({ name, proxies: [], access_points: [] }));
  const view = Object.create(customElements.get("pitterpatter-stack").prototype, {
    _canvas: own({ width: 400, height: 400, getBoundingClientRect: () => ({ width: 400, height: 400 }), getContext: () => ctx }),
    _dark: own(true), _geo: own({ frames: { Down: {}, Up: {} } }), _floors: own(() => floors),
    _z: own(() => 0), _house: own((_, x, y) => [x, y]), _project: own((x, y) => [x, y]), _view: own({ pitch: 45 }),
    _paintFloor: own(() => {}), _proxyHeights: own(() => new Map()), _stem: own(() => {}), _footprint: own(() => [square]),
    data: own({}), options: own({}), focus: own(null), lit: own("Down"), staleAfter: own(0),
    positions: own({ positions: [{ ent: "under", label: "Sam", floor: "Down", cords: [20, 20] }, { ent: "up", label: "Alex", floor: "Up", cords: [40, 40] }] }),
  });
  view._paint();
  assert.deepEqual(view._hits.map((h) => h.ent), ["under"], "nothing of Up, and its outline covers nothing");
  assert.equal(view._floorAt({ x: 50, y: 50 }), "Down");
  view.lit = null;
  assert.equal(view._floorAt({ x: 50, y: 50 }), "Up");
  assert.equal(view._floorAt({ x: 300, y: 300 }), null);
});

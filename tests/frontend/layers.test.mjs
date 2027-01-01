// The map draws, finds and drags access points through the layer list.
// Run: node --test tests/frontend/*.test.mjs
// fixtures/layer-calls.json holds the canvas calls of draw() from before that list existed
// (RECORD=1 writes it again).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = globalThis.window || { devicePixelRatio: 1 };
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
const round = (v) => (typeof v === "number" ? Math.round(v * 1000) / 1000 : v);
let log = [];
globalThis.Path2D = class {
  constructor() { this.ops = []; for (const n of ["moveTo", "lineTo", "arc", "closePath", "rect"]) this[n] = (...a) => this.ops.push([n, ...a.map(round)]); }
};
const { pointInPolygon, roomBox, fanThings, PitterPatterMap, placeLabels } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-map.js");
globalThis.window.dispatchEvent ||= () => {};
await import("../../addons/pitterpatter_wifi/custom_components/pitterpatter_wifi/frontend/pitterpatter-layer-wifi.js");   // PitterPatter: Wi-Fi's, in the places it has among the core's
const { slot } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-addons.js");

const FIXTURE = new URL("./fixtures/layer-calls.json", import.meta.url);
const WIFI = slot("layers").find((l) => l.id === "access_points");   // withLayers takes the add-on's out; put this one back
const plain = (v) => (v instanceof globalThis.Path2D ? v.ops : Array.isArray(v) ? v.map(plain) : typeof v === "object" && v ? "object" : round(v));

/** A 2D context that writes down every call and property set into `log`. */
function recorder() {
  const state = { globalAlpha: 1 }, own = {};
  return new Proxy(own, {
    get: (_, name) => own[name] ?? (name in state ? state[name] : (own[name] = (...args) => {
      log.push([name, ...args.map(plain)]);
      return { width: String(args[0]).length * 6, addColorStop() {} };
    })),
    set: (_, name, v) => {
      if (typeof v === "function") own[name] = v;
      else { state[name] = v; log.push(["=", name, plain(v)]); }
      return true;
    },
  });
}

function canvas(ctx = recorder()) {
  return {
    style: {}, width: 800, height: 800, getContext: () => ctx, addEventListener() {}, removeEventListener() {}, setPointerCapture() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 800 }),
  };
}
const ev = (type, x, y, extra = {}) => ({ type, pointerId: 1, clientX: x, clientY: y, button: 0, pointerType: "mouse", altKey: false, ...extra });
const rect = (x0, y0, x1, y1) => [{ x: x0, y: y0 }, { x: x1, y: y0 }, { x: x1, y: y1 }, { x: x0, y: y1 }];
const floorOf = () => ({
  name: "F", scale: 100,
  zones: [{ entity_id: "Office", zone_id: "z1", cords: rect(0, 0, 600, 600) }],
  subzones: [], receivers: [{ entity_id: "p1", cords: { x: 50, y: 50 } }],
  pins: [{ name: "pin", cords: { x: 500, y: 50 } }],
  remarks: [{ remark_id: "n1", text: "note", cords: { x: 400, y: 300 } }],
  radars: [
    { radar_id: "r0", device_id: "wall", heading: 90, height_m: 2, cords: { x: 100, y: 100 } },
    { radar_id: "r1", device_id: "ceil", mount: "ceiling", height_m: 3, cords: { x: 300, y: 100 } },
    { radar_id: "r2", heading: 0, room: "Office", cords: { x: 500, y: 100 } },
    { radar_id: "r3", device_id: "wall", room: "*", cords: { x: 500, y: 500 } },
    { radar_id: "r4" },
  ],
  access_points: [
    { mac: "aa", cords: { x: 100, y: 300 } }, { mac: "bb", cords: { x: 200, y: 300 } }, { mac: "cc", name: "Gone", cords: { x: 300, y: 300 } },
    { mac: "", cords: { x: 400, y: 400 } }, { mac: "dd", cords: { x: 500, y: 300 } }, { mac: "ee" },
  ],
});

function mapOf(mode, floor = floorOf(), ctx, host = {}) {
  const map = new PitterPatterMap(canvas(ctx), host);
  map.floor = floor;
  map.view = { k: 1, tx: 0, ty: 0 };
  map._fitted = true;
  map.invalidate = () => {};
  map.setMode(mode);
  return map;
}

function scene(mode) {
  const map = mapOf(mode);
  map.setOptions({ access_points: true, labels: true });
  map.setLayerData("access_points", { aa: { mac: "aa", name: "Hall AP", clients: 3, online: true }, bb: { mac: "bb", online: false }, dd: { mac: "dd", clients: 1 } });
  map.suggestions = [{ x: 300, y: 550, label: "add a proxy here" }];
  return map;
}

/** The calls of draw(), without the save/restore the layer wrapper puts round each layer. */
function record(map) {
  const wrapped = [];
  const inner = map._drawLayer;
  if (inner) map._drawLayer = (...args) => { const from = log.length; inner.apply(map, args); wrapped.push([from, log.length]); };
  log = [];
  map.draw();
  for (const [from, to] of wrapped.reverse()) {
    assert.deepEqual([log[from], log[to - 1]], [["save"], ["restore"]]);
    log.splice(to - 1, 1);
    log.splice(from, 1);
  }
  return log;
}

function drawings() {
  const out = {};
  for (const [name, mode, selection, hover] of [
    ["live", "view", { kind: "ap", index: 0 }, { kind: "ap", index: 1 }],
    ["edit, an access point selected", "edit", { kind: "ap", index: 2 }, { kind: "ap", index: 3 }],
  ]) {
    const map = scene(mode);
    map.selection = selection; map.hover = hover;
    out[name] = record(map);
  }
  return out;
}

test("the drawing calls match the recording", () => {
  const got = JSON.parse(JSON.stringify(drawings()));
  if (process.env.RECORD) writeFileSync(FIXTURE, `{\n${Object.entries(got).map(([k, v]) => `${JSON.stringify(k)}: [\n${v.map((c) => JSON.stringify(c)).join(",\n")}\n]`).join(",\n")}\n}\n`);
  assert.deepEqual(got, JSON.parse(readFileSync(FIXTURE, "utf8")));
});

test("hit order is unchanged where markers overlap", () => {
  const at = { x: 100, y: 100 };
  const floor = {
    ...floorOf(), access_points: [{ mac: "aa", cords: at }], remarks: [{ remark_id: "n1", cords: at }],
    pins: [{ name: "p", cords: at }], receivers: [{ entity_id: "p1", cords: at }],
  };
  const kinds = (map) => {
    const out = [];
    for (;;) {
      const hit = map.hitTest(at);
      if (!hit || hit.kind === "zone") return out;
      out.push(`${hit.kind}:${hit.id}`);
      if (hit.kind === "thing") map.things = [];
      else map.floor[{ ap: "access_points", remark: "remarks", pin: "pins", receiver: "receivers" }[hit.kind]].splice(hit.index, 1);
    }
  };
  assert.deepEqual(kinds(mapOf("edit", structuredClone(floor))), ["ap:aa", "remark:n1", "pin:p", "receiver:p1"]);
  const live = mapOf("view", structuredClone(floor));
  live.setOptions({ access_points: true });
  live.things = [{ ent: "t", cords: [100, 100] }];
  assert.deepEqual(kinds(live), ["thing:undefined", "ap:aa", "receiver:p1"]);
});

test("a layer's item drags, rounds to 3 decimals and reports its kind and index", () => {
  for (const [kind, list] of [["ap", "access_points"]]) {
    const changes = [];
    const map = mapOf("edit", floorOf(), undefined, { onChange: (k, i) => changes.push([k, i]) });
    const before = structuredClone(map.floor);
    const from = before[list][1].cords;
    map._down(ev("pointerdown", from.x, from.y));
    map._move(ev("pointermove", from.x + 20.12345, from.y + 10.98765));
    map._up(ev("pointerup", 0, 0));
    assert.deepEqual(map.floor[list][1].cords, { x: Math.round((from.x + 20.12345) * 1000) / 1000, y: Math.round((from.y + 10.98765) * 1000) / 1000 });
    before[list][1].cords = map.floor[list][1].cords;
    assert.deepEqual(map.floor, before);
    assert.deepEqual(changes, [[kind, 1]]);
    map._down(ev("pointerdown", from.x + 20, from.y + 11));
    map._move(ev("pointermove", 700, 700));
    map.cancelDrag();
    assert.deepEqual(map.floor, before, "Esc puts it back");
  }
});

test("a Shift room drag carries every layer's items and any unregistered point list", () => {
  const map = mapOf("edit");
  map.floor.beacons = [{ cords: { x: 20, y: 20 } }, { cords: { x: 900, y: 900 } }, { name: "nowhere" }];
  map.floor.walls = [{ cords: rect(0, 0, 10, 10) }];
  const carried = map._roomContents(0, true);
  assert.deepEqual([...new Set(carried.map((c) => c.list))].sort(), ["access_points", "beacons", "radars", "receivers", "remarks"]);
  assert.deepEqual(carried.filter((c) => c.list === "beacons").map((c) => c.index), [0]);
  assert.deepEqual(map._roomContents(0, false), []);
});

// Add-on layers. Each test takes its own out again.
function withLayers(layers, fn) {
  const addons = (globalThis.pitterpatterAddons ||= { interface: 1, pictures: [] });
  addons.layers = layers;
  const warn = console.warn, warnings = [];
  console.warn = (...a) => warnings.push(a);
  try { fn(warnings); } finally { addons.layers = []; console.warn = warn; }
}
const dots = (extra) => ({
  id: "dots", list: "dots", kind: "dot", radius: () => 10, itemId: (d) => d.id,
  draw: (ctx, m) => m.items.forEach((d, i) => ctx.fillText(`${d.id}${m.selected(i) ? " selected" : ""}`, d.cords.x, d.cords.y)), ...extra,
});

test("a layer that throws leaves the canvas state clean and the next one draws", () => {
  let depth = 0, alpha = 1;
  const stack = [];
  const calls = [];
  const ctx = new Proxy({
    save() { depth++; stack.push(alpha); }, restore() { depth--; alpha = stack.pop(); },
    fillText(text) { calls.push([text, depth, alpha]); }, measureText: () => ({ width: 1 }),
  }, {
    get: (own, name) => own[name] ?? (name === "globalAlpha" ? alpha : () => ({ addColorStop() {} })),
    set: (own, name, v) => { if (name === "globalAlpha") alpha = v; else own[name] = v; return true; },
  });
  const save = ctx.save, restore = ctx.restore;
  withLayers([
    { id: "bad", order: 1, draw: (c) => { c.save(); c.globalAlpha = 0.1; c.save(); c.globalAlpha = 0.2; throw new Error("no"); } },
    { id: "over", order: 2, draw: (c) => { c.restore(); c.restore(); c.globalAlpha = 0.3; } },
    { id: "good", order: 3, draw: (c) => c.fillText("good", 0, 0) },
  ], (warnings) => {
    const map = mapOf("view", floorOf(), ctx);
    map.draw();
    map.draw();
    assert.deepEqual(calls.filter(([t]) => t === "good"), [["good", 2, 1], ["good", 2, 1]]);
    assert.equal(depth, 0);
    assert.equal(warnings.length, 1);
    assert.equal(ctx.save, save);
    assert.equal(ctx.restore, restore);
  });
});

test("a layer not for this mode is neither drawn nor hit", () => {
  const floor = { ...floorOf(), dots: [{ id: "d0", cords: { x: 200, y: 200 } }] };
  withLayers([dots({ modes: ["edit"] })], () => {
    for (const [mode, seen] of [["view", false], ["edit", true]]) {
      const map = mapOf(mode, structuredClone(floor));
      log = [];
      map.draw();
      assert.equal(log.some((c) => c[0] === "fillText" && c[1] === "d0"), seen, mode);
      assert.equal(map.hitTest({ x: 200, y: 200 }).kind, seen ? "dot" : "zone", mode);
    }
  });
});

test("a layer with a Live switch is drawn and hit in Live only while it is on", () => {
  withLayers([dots({ toggle: { option: "dots", label: "Dots" } })], () => {
    const map = mapOf("view", { ...floorOf(), dots: [{ id: "d0", cords: { x: 200, y: 200 } }] });
    assert.equal(map.hitTest({ x: 200, y: 200 }).kind, "zone");
    map.setOptions({ dots: true });
    assert.equal(map.hitTest({ x: 200, y: 200 }).kind, "dot");
    const selected = [];
    map.host.onSelect = (hit) => selected.push(hit.kind);
    map._down(ev("pointerdown", 200, 200));
    assert.equal(map._drag.planClick, null);
    map._up(ev("pointerup", 200, 200));
    assert.equal(map.selection.kind, "dot", "a tap selects it, as an access point");
    assert.deepEqual(selected, ["dot"]);
    assert.equal(map._overlayBlocked({ kind: "dot" }), true);
  });
});

test("an admin's layer is for administrators", () => {
  withLayers([dots({ admin: true })], () => {
    const map = mapOf("view", { ...floorOf(), dots: [{ id: "d0", cords: { x: 200, y: 200 } }] });
    assert.equal(map.hitTest({ x: 200, y: 200 }).kind, "zone");
    map.isAdmin = true;
    assert.equal(map.hitTest({ x: 200, y: 200 }).kind, "dot");
  });
});

test("a radius or itemId that throws does not stop hit testing", () => {
  withLayers([
    dots({ id: "a", list: "dots", radius: () => { throw new Error("no"); } }),
    dots({ id: "b", list: "other", kind: "other", itemId: () => { throw new Error("no"); } }),
  ], () => {
    const map = mapOf("edit", { ...floorOf(), dots: [{ cords: { x: 200, y: 200 } }], other: [{ cords: { x: 200, y: 500 } }] });
    assert.equal(map.hitTest({ x: 200, y: 200 }).kind, "zone");
    assert.deepEqual(map.hitTest({ x: 200, y: 500 }), { kind: "other", index: 0, id: undefined });
  });
});

test("a selection, a hover or a drag whose layer is gone does not throw, and writes nothing elsewhere", () => {
  const floor = { ...floorOf(), dots: [{ id: "d0", cords: { x: 200, y: 200 } }], subzones: [{ entity_id: "Desk", cords: rect(10, 10, 20, 20) }] };
  const changes = [];
  let map;
  withLayers([dots()], () => {
    map = mapOf("edit", floor, undefined, { onChange: (k) => changes.push(k) });
    map._down(ev("pointerdown", 200, 200));
    map._move(ev("pointermove", 250, 250));
    map.hover = map.selection;
  });
  const before = structuredClone(map.floor);
  map.draw();
  map._move(ev("pointermove", 300, 300));
  map._up(ev("pointerup", 300, 300));
  map.draw();
  map.hitTest({ x: 250, y: 250 });
  assert.deepEqual(map.floor.subzones, before.subzones);
  map._down(ev("pointerdown", 700, 700));
});

test("a layer whose kind is taken, by the map or by another layer, is left out and warned about once", () => {
  const floor = { ...floorOf(), mine: [{ id: "m0", cords: { x: 200, y: 200 } }] };
  withLayers([
    WIFI, dots({ id: "mine", order: 25, kind: "ap", list: "mine" }), dots({ id: "core", kind: "pin", list: "mine" }),
    dots({ id: "late", order: 2, kind: "dot", list: "late" }), dots({ id: "early", order: 1, kind: "dot", list: "early" }),
  ], (warnings) => {
    const map = mapOf("edit", structuredClone(floor));
    map.draw();
    map.draw();
    assert.deepEqual(slot("layers").filter((l) => ["mine", "core", "late", "early"].includes(l.id)).map((l) => l.id), ["early"]);
    assert.equal(warnings.length, 3);
    const at = floor.access_points[0].cords;
    map._down(ev("pointerdown", at.x, at.y));
    map._move(ev("pointermove", at.x + 20, at.y));
    map._up(ev("pointerup", 0, 0));
    assert.equal(map.floor.access_points[0].cords.x, at.x + 20);
    assert.deepEqual(map.floor.mine, floor.mine);
  });
  withLayers([WIFI, dots({ id: "access_points", kind: "ap", list: "mine" })], (warnings) => {
    assert.equal(mapOf("edit", structuredClone(floor))._pointList("ap"), "mine", "the same id replaces it");
    assert.equal(warnings.length, 0);
  });
});

test("a drag whose list the floor no longer has does not throw", () => {
  withLayers([dots()], () => {
    const map = mapOf("edit", { ...floorOf(), dots: [{ id: "d0", cords: { x: 200, y: 200 } }] });
    map._down(ev("pointerdown", 200, 200));
    map._move(ev("pointermove", 250, 250));
    delete map.floor.dots;
    map._move(ev("pointermove", 300, 300));
    map._up(ev("pointerup", 300, 300));
    map._drag = { kind: "item", hit: { kind: "dot", index: 0 }, moved: true, origin: [{ x: 1, y: 1 }] };
    map.cancelDrag();
    assert.deepEqual(map._itemPoints({ kind: "dot", index: 0 }), []);
  });
});

test("a layer with a field of the wrong type is left out and warned about once", () => {
  const throwing = () => { throw new Error("no"); };
  const wrong = [
    { modes: "edit" }, { list: 3 }, { kind: {} }, { hit: true }, { place: 1 }, { radius: 10 }, { itemId: "id" },
    { toggle: "dots" }, { toggle: { option: "dots" } }, { toggle: { label: "Dots" } }, { toggle: { get option() { return throwing(); }, label: "Dots" } },
  ];
  withLayers(wrong.map((w, i) => dots({ id: `w${i}`, kind: `w${i}`, ...w })), (warnings) => {
    const map = mapOf("view");
    map.draw();
    map.draw();
    assert.deepEqual(slot("layers").filter((l) => /^w\d/.test(l.id)), []);
    assert.equal(warnings.length, wrong.length);
  });
  const getters = ["modes", "list", "kind", "hit", "toggle", "place"].map((key, i) =>
    Object.defineProperty(dots({ id: `g${i}`, kind: `g${i}` }), key, { get: throwing, enumerable: true }));
  withLayers(getters, () => {
    const map = mapOf("view");
    map.draw();
    map.hitTest({ x: 1, y: 1 });
  });
});

test("a floor without an image is sized to every layer's points", () => {
  withLayers([dots()], () => {
    const map = mapOf("view", {
      name: "F", dots: [{ cords: { x: 2000, y: 1000 } }, { cords: { x: Infinity, y: 5 } }, { cords: { x: 9999 } }, null],
    });
    assert.deepEqual(map._mapSize(), { w: 2100, h: 1050 });
  });
});

test("the map redraws when an add-on arrives, until it is destroyed", () => {
  const listeners = new Set();
  Object.assign(globalThis.window, { addEventListener: (t, f) => t === "pitterpatter-addons" && listeners.add(f), removeEventListener: (t, f) => listeners.delete(f) });
  const map = new PitterPatterMap(canvas(), {});
  let redraws = 0;
  map.invalidate = () => redraws++;
  listeners.forEach((f) => f());
  assert.equal(redraws, 1);
  map.destroy();
  assert.equal(listeners.size, 0);
});

/** An add-on layer on the list "cameras", on a floor with these items. */
function cameras(more, items = [{ id: "b", cords: { x: 200, y: 200 } }, { id: "a", cords: { x: 100, y: 200 } }]) {
  return (fn) => withLayers([{ id: "cams", list: "cameras", kind: "camera", radius: () => 10, itemId: (c) => c.id, draw() {}, ...more }],
    (warnings) => { const floor = { name: "F", scale: 100, zones: [], cameras: items }; fn(mapOf("edit", floor), floor, warnings); });
}

test("a layer that sorts or shortens its items does not reorder the draft", () => {
  cameras({ draw: (ctx, m) => { m.items.sort((a, b) => a.id.localeCompare(b.id)); m.items.shift(); } })((map, floor) => {
    map.draw();
    assert.deepEqual(floor.cameras.map((c) => c.id), ["b", "a"]);
  });
});

test("a radius that is no finite number finds nothing and stops nothing; a number as text counts", () => {
  const at = (radius, x) => { let hit; cameras({ radius })((map) => { hit = map.hitTest({ x, y: 200 }); }); return hit; };
  assert.equal(at(() => ({ valueOf() { throw new Error("boom"); } }), 200)?.kind, undefined);
  assert.equal(at(() => Infinity, 400)?.kind, undefined);
  assert.equal(at(() => "10", 205)?.kind, "camera");
});

test("a label with a wrong glyph or size is left out, and its text is made a string inside the guard", () => {
  const draw = (ctx, m) => {
    m.label("glyph", 1, 1, { glyph: "mdi:tag" });
    m.label("nowhere", Symbol(), 1);
    m.label("nowhere", 1, NaN);
    m.label("px", 1, 1, { px: "big" });
    m.label({ toString: () => "made" }, 1, 1);
    m.label("ok", 1, 1, { glyph: new globalThis.Path2D() });
    m.label({ toString() { throw new Error("boom"); } }, 1, 1);
  };
  cameras({ draw })((map, floor, warnings) => {
    const labels = [], inner = map._label.bind(map);
    map._label = (...a) => { labels.push(a[1]); inner(...a); };
    map.draw();
    assert.deepEqual(labels.filter((t) => ["glyph", "px", "made", "ok"].includes(t)), ["made", "ok"]);
    assert.equal(warnings.length, 1);
  });
});

test("the map has no setter that only a test calls", () => {
  for (const name of ["setRadarInfo", "setRadarLive", "setRadarCalib"]) assert.equal(mapOf("edit")[name], undefined, name);
});

test("a layer of the signal lines is drawn with them, for the selected thing only", () => {
  const seen = [];
  globalThis.pitterpatterAddons = { interface: 1, pictures: [], layers: [
    { id: "wire", place: "lines", draw: (ctx, m) => { seen.push(m.thing); m.label("wire", 1, 2); } },
    { id: "wire-off", place: "lines", toggle: { option: "wire_off", label: "Off" }, draw: () => seen.push("off") },
    { id: "wire-bad", place: "lines", draw: () => { throw new Error("no"); } },
  ] };
  const warn = console.warn;
  console.warn = () => {};
  try {
    const map = scene("live");
    map.setThings([{ ent: "phone", cords: [100, 100], radii: [[200, 200, 100, 1]] }, { ent: "tag", cords: [300, 300], radii: [[200, 200, 100, 1]] }]);
    map.draw();
    assert.deepEqual(seen, [], "nothing selected");
    map.setOptions({ focus: "phone" });
    map.draw();
    assert.deepEqual(seen, [{ ent: "phone", cords: [100, 100] }]);
    map.setOptions({ links: false });
    map.draw();
    assert.equal(seen.length, 1, "off with the lines");
  } finally { console.warn = warn; delete globalThis.pitterpatterAddons; }
});

test("overlays are drawn over the plan and told what the pointer is on, except in the editor", () => {
  const drawnBy = [], points = [], warn = console.warn;
  console.warn = () => {};
  try {
    const map = scene("live");
    const good = { draw: (ctx, m) => { drawnBy.push([m.mode, m.k, typeof m.clipRooms]); }, point: (p) => points.push(p) };
    map.setOverlays([{ reg: { id: "bad" }, made: { draw() { throw new Error("no"); }, point() { throw new Error("no"); } } }, { reg: { id: "none" }, made: {} }, { reg: { id: "good" }, made: good }]);
    map.draw();
    assert.deepEqual(drawnBy, [["live", 1, "function"]]);
    map._pointOverlays({ x: 1, y: 2 });
    assert.deepEqual(points, [{ x: 1, y: 2 }]);
    map.setMode("edit");
    map.draw();
    assert.equal(drawnBy.length, 1);
  } finally { console.warn = warn; }
});

test("the same overlays given again do not redraw the map", () => {
  const map = mapOf("view"), reg = { id: "o" }, made = {};
  let drawn = 0;
  map.invalidate = () => { drawn += 1; };
  map.setOverlays([{ reg, made }]);
  map.setOverlays([{ reg, made }]);
  assert.equal(drawn, 1, "Home Assistant changes many times a second");
  map.setOverlays([{ reg, made: {} }]);
  map.setOverlays([]);
  assert.equal(drawn, 3);
});

// The text a frame writes, with names as wide as 7 map units a letter.
function written(map) {
  const out = [];
  const ctx = new Proxy({ fillText: (t) => out.push(t), measureText: (t) => ({ width: t.length * 7 }) }, { get: (own, name) => own[name] ?? (name === "globalAlpha" ? 1 : () => ({ addColorStop() {} })) });
  map.canvas.getContext = () => ctx;
  map.ctx = ctx;
  map.draw();
  return out;
}
const box = (x, y, w, h) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }];
const rooms = () => ({ scale: 20, zones: [{ entity_id: "Dining Room", cords: box(0, 0, 60, 200) }, { entity_id: "Great Room", cords: box(100, 0, 300, 200) }], subzones: [{ entity_id: "Couch", cords: box(200, 60, 80, 60) }] });

test("a room's name wraps when it is wider than its room", () => {
  const out = written(mapOf("live", rooms()));
  assert.ok(out.includes("Dining") && out.includes("Room"), out.join("|"));
  assert.ok(out.includes("Great Room"));
});

test("a calm map: a small dot for a bag, no name under a picture, spot names only zoomed in", () => {
  const map = mapOf("live", rooms()), icon = { complete: true, naturalWidth: 10 };
  map.setThings([{ ent: "a", label: "Sam", cords: [150, 100], icon }, { ent: "b", label: "Alex", cords: [250, 150], initial: "A" }, { ent: "c", label: "Bag", cords: [350, 150], small: true }]);
  map.setOptions({ calm: true });
  let out = written(map);
  assert.deepEqual(["Sam", "Alex", "Bag", "Couch"].filter((t) => out.includes(t)), ["Alex"]);
  map.view = { k: 2, tx: 0, ty: 0 };
  assert.ok(written(map).includes("Couch"));
  map.view = { k: 1, tx: 0, ty: 0 };
  map.setOptions({ calm: false });
  out = written(map);
  assert.deepEqual(["Sam", "Alex", "Couch"].filter((t) => out.includes(t)), ["Sam", "Alex", "Couch"]);
  map.setOptions({ calm: true, focus: "c" });
  assert.ok(written(map).includes("Bag"), "picked: named");
});

test("a room's name moves off a face, and stays when there is nowhere else", () => {
  const face = { x0: 0, x1: 40, y0: 0, y1: 40 }, name = { x: 20, y: 20, w: 20, h: 10, prio: 1, order: 0, avoid: [face], soft: true };
  assert.equal(placeLabels([{ ...name, alt: { x: 100, y: 100 } }])[0].y, 60 - 10);
  assert.equal(placeLabels([{ ...name, within: (x, y) => y === 20 }])[0].y, 20);
  assert.equal(placeLabels([{ ...name, soft: false, within: (x, y) => y === 20 }]).length, 0);
});

test("a calm map zoomed out seats who is in each room, counts the bags and leaves an empty room unnamed", () => {
  const map = mapOf("live", rooms()), zone = "Great Room";   // 20 px a metre: the rooms view
  map.setThings([{ ent: "a", label: "Sam", cords: [390, 10], zone, initial: "S" }, { ent: "c", label: "Bag", cords: [350, 150], zone, small: true }]);
  map.setOptions({ calm: true });
  let out = written(map);
  assert.deepEqual(["GREAT ROOM", "+1 thing", "DINING", "Couch"].filter((t) => out.includes(t)), ["GREAT ROOM", "+1 thing"]);
  const seat = map._seats.get("a");
  assert.equal(map.hitTest({ x: seat[0], y: seat[1] })?.ent, "a", "picked where it is drawn");
  assert.notEqual(map.hitTest({ x: 350, y: 150 })?.kind, "thing", "a counted bag has no place");
  map.view = { k: 2, tx: 0, ty: 0 };   // 40 px a metre: exact places
  out = written(map);
  assert.deepEqual(["DINING", "+1 thing", "Couch"].filter((t) => out.includes(t)), ["DINING", "Couch"]);
  assert.equal(map.hitTest({ x: 780, y: 20 })?.ent, "a");
});

test("a crowded room keeps its people inside it, and one small dot does not take another's clicks", () => {
  const map = mapOf("live", rooms()), zone = "Great Room", icon = { complete: true, naturalWidth: 10 };   // 100..400 by 0..200
  map.setOptions({ calm: true });
  map.setThings(Array.from({ length: 30 }, (_, i) => ({ ent: `p${i}`, label: `P${i}`, cords: [200, 100], zone, icon })));
  written(map);
  for (const [x, y] of map._seats.values()) assert.ok(x >= 100 && x <= 400 && y >= 0 && y <= 200, `${x},${y}`);
  map.setThings([{ ent: "a", cords: [200, 100], small: true }, { ent: "b", cords: [212, 100], small: true }]);
  written(map);
  assert.equal(map.hitTest({ x: 200, y: 100 })?.ent, "a");
  assert.equal(map.hitTest({ x: 212, y: 100 })?.ent, "b");
});

test("a calm map glows in each person's colour in their room only, and an uncluttered one not at all", () => {
  const map = mapOf("live", rooms()), zone = "Great Room", stops = [];
  map.setThings([{ ent: "a", label: "Sam", cords: [200, 100], zone, initial: "S", color: "#123456" }, { ent: "c", label: "Bag", cords: [20, 20], zone: "Dining Room", small: true, color: "#654321" }]);
  const ctx = new Proxy({ createRadialGradient: () => ({ addColorStop: (at, c) => at === 0 && stops.push(c) }), measureText: (t) => ({ width: t.length * 7 }) }, { get: (own, name) => own[name] ?? (name === "globalAlpha" ? 1 : () => {}) });
  map.canvas.getContext = () => ctx;
  map.ctx = ctx;
  map.setOptions({ calm: true });
  map.draw();
  assert.deepEqual(stops, ["#123456"]);
  map.setOptions({ calm: false });
  map.draw();
  assert.deepEqual(stops, ["#123456"]);
});

test("a calm map inks the plan's lines, whether they are drawn dark on light or light on dark", () => {
  const map = mapOf("live", rooms()), was = globalThis.document;
  const inked = (line, sheet, paint = 255) => {
    const pixels = [line, sheet, sheet, sheet].flatMap((v, i) => [v, v, v, i ? paint : 255]);
    globalThis.document = { createElement: () => ({ getContext: () => ({ drawImage() {}, fillRect() {}, putImageData() {}, getImageData: () => ({ data: pixels }) }) }) };
    map.image = { naturalWidth: 4, naturalHeight: 1 };
    assert.ok(map._inkedPlan("#000000"));
    return pixels.filter((_, i) => i % 4 === 3);
  };
  try {
    assert.deepEqual(inked(0, 255), [255, 0, 0, 0]);
    assert.deepEqual(inked(255, 0), [255, 0, 0, 0]);
    assert.deepEqual(inked(0, 0, 0), [255, 0, 0, 0]);   // black lines on a clear sheet
    assert.deepEqual(inked(255, 0, 0), [255, 0, 0, 0]);   // white lines on a clear sheet
  } finally {
    globalThis.document = was;
  }
});

test("a calm map with no scale has no zoom levels: every name and icon", () => {
  const map = mapOf("live", { ...rooms(), scale: 0 });
  map.setOptions({ calm: true });
  map.setThings([{ ent: "a", label: "Sam", cords: [150, 100], icon: { complete: true, naturalWidth: 10 } }, { ent: "c", label: "Bag", cords: [350, 150], small: true }]);
  const out = written(map);
  assert.deepEqual(["Sam", "Bag", "Couch"].filter((t) => out.includes(t)), ["Sam", "Bag", "Couch"]);
});

test("with no scale a small thing is drawn full size and clicked that way; a wrapped name leaves room for its icon", () => {
  const map = mapOf("live", { ...rooms(), scale: 0 });
  map.setOptions({ calm: true });
  map.setThings([{ ent: "a", cords: [200, 100], small: true }, { ent: "b", cords: [215, 100], small: true }]);
  written(map);
  assert.equal(map.hitTest({ x: 206, y: 100 })?.ent, "b", "topmost of the two it is inside");
  const plates = [];
  map._labels = [{ text: "Dining Room", x: 30, y: 30, px: 10, alpha: 1, prio: 1, order: 0, room: 60, glyph: new globalThis.Path2D() }];
  map._flushLabels(new Proxy({ measureText: (t) => ({ width: t.length * 7 }), fillRect: (x, y, w) => plates.push(w) }, { get: (own, name) => own[name] ?? (() => {}) }));
  assert.equal(plates[0], 6 * 7 + 11.5 + 3 + 8);
});

test("a wrap-around room seats its people inside its outline, even when a long name spreads the row", () => {
  const l = [[0, 0], [100, 0], [100, 300], [400, 300], [400, 340], [0, 340]].map(([x, y]) => ({ x, y }));   // its outer box is mostly not the room
  const map = mapOf("live", { scale: 20, zones: [{ entity_id: "Foyer", cords: l }] });
  map.setOptions({ calm: true, labels: true });
  map.setThings(["a", "b", "c"].map((ent) => ({ ent, label: "Samantha's spare tag", cords: [50, 100], zone: "Foyer", initial: "S" })));
  written(map);
  for (const [x, y] of map._seats.values()) {
    for (const [dx, dy] of [[-15, 0], [15, 0], [0, -15], [0, 15]]) assert.ok(pointInPolygon({ x: x + dx, y: y + dy }, l), `${x},${y}`);
  }
});

test("zooming out stops at the fitted floor, centred; the editor can go further", () => {
  const map = mapOf("live", rooms());
  map.fit();
  const fit = { ...map.view };
  map.zoomBy(3);
  map._wheel({ preventDefault() {}, clientX: 10, clientY: 10, deltaY: 5000 });
  assert.deepEqual(map.view, fit);
  map.setMode("edit");
  map.zoomBy(0.5);
  assert.ok(map.view.k < fit.k);
});

test("a calm map zoomed in sets overlapping faces side by side instead of counting them", () => {
  const map = mapOf("live", rooms()), icon = { complete: true, naturalWidth: 10 };
  map.setThings(["a", "b"].map((ent, i) => ({ ent, label: ent, cords: [200 + i, 100], zone: "Great Room", icon })));
  map.view = { k: 2, tx: 0, ty: 0 };   // 40 px a metre: exact places
  assert.ok(written(map).includes("2"), "the full map counts them");
  map.setOptions({ calm: true });
  assert.ok(!written(map).includes("2"));
  const at = ["a", "b"].map((ent) => map._fan.get(ent));
  assert.ok((at[1][0] - at[0][0]) * map.view.k >= 30, "a face's width apart");
  at.forEach(([x, y], i) => assert.equal(map.hitTest(map.toScreen({ x, y }))?.ent, ["a", "b"][i], "picked where it is drawn"));
});

test("one thing picked out: only its room is named, unless the host uses the names", () => {
  let one = true;
  const map = mapOf("live", rooms(), undefined, { nameOneRoom: () => one });
  map.setThings([{ ent: "a", label: "Sam", cords: [250, 100], zone: "Great Room", initial: "S" }]);
  const names = () => written(map).filter((t) => ["Dining", "Great Room"].includes(t));
  assert.deepEqual(names(), ["Dining", "Great Room"], "nobody picked");
  map.setOptions({ focus: "a" });
  assert.deepEqual(names(), ["Great Room"]);
  one = false;
  assert.deepEqual(names(), ["Dining", "Great Room"]);
});

test("the seating rectangle stays inside a slanted room and runs the length of a tall one", () => {
  const shape = (p) => p.map(([x, y]) => ({ x, y }));
  const slant = shape([[0, 0], [160, 0], [15, 160], [0, 160]]), b = roomBox(slant);
  for (const x of [b.x0 + 0.5, b.x0 + b.wide - 0.5]) for (const y of [b.y0 + 0.5, b.y0 + b.tall - 0.5]) assert.ok(pointInPolygon({ x, y }, slant), JSON.stringify(b));
  assert.deepEqual(roomBox(box(0, 0, 32, 320)), { x0: 0, y0: 0, wide: 32, tall: 320 });
});

test("zooming out from past the fitted floor neither shrinks it nor zooms in", () => {
  const map = mapOf("live", rooms());
  map.fit();
  map.view = { k: map.view.k / 2, tx: 3, ty: 4 };
  map.zoomBy(0.8);
  assert.deepEqual([map.view.tx, map.view.ty], [3, 4]);
});

test("a row of faces takes in one it would cover, and keeps the order given", () => {
  const out = fanThings([["a", 100], ["b", 134], ["c", 130]].map(([ent, x]) => ({ ent, cords: [x, 100] })), 33);
  assert.deepEqual(["a", "b", "c"].map((e) => Math.round(out.get(e)[0])), [88, 121, 154]);
  assert.equal(fanThings([{ ent: "a", cords: [0, 0] }, { ent: "b", cords: [100, 0] }], 33).size, 0);
});

test("a thin slanted room still gets room for a face", () => {
  const sliver = [[0, 0], [80, 0], [1200, 1120], [1200, 1200]].map(([x, y]) => ({ x, y }));
  const b = mapOf("live")._roomBox(sliver);
  assert.ok(b.wide >= 30 && b.tall >= 30, JSON.stringify(b));
});

test("the picked thing wears the cards' confidence dial", () => {
  const map = mapOf("live", rooms());
  // The dial's arcs, from twelve o'clock: how much of the turn each covers.
  const dial = (thing) => {
    map.setThings([{ ent: "a", cords: [250, 100], initial: "A", ...thing }]);
    map.setOptions({ focus: "a" });
    log = [];
    map.draw();
    const sweeps = log.filter((c) => c[0] === "arc" && c[4] === -1.571).map((c) => Math.round(((c[5] - c[4]) / (2 * Math.PI)) * 100));
    return { sweeps, colours: new Set(log.filter((c) => c[0] === "=" && c[1] === "strokeStyle").map((c) => c[2])), glow: log.some((c) => c[1] === "shadowBlur" && c[2] === 12) };
  };
  const sure = dial({ conf: 0.75 });
  assert.deepEqual(sure.sweeps, [100, 75], "a track, filled over 30-90%");
  assert.ok(sure.colours.has("#4caf50") && sure.glow);
  assert.ok(dial({ conf: 0.5 }).colours.has("#ffc107"));
  assert.ok(dial({ conf: 0.35 }).colours.has("#f44336"));
  assert.deepEqual(dial({ conf: 0.35, sure: 0.9 }).sweeps, [100, 100], "what the card shows wins");
  assert.deepEqual(dial({ conf: 0.9, sure: null }).sweeps, [100], "none: an empty dial");
});

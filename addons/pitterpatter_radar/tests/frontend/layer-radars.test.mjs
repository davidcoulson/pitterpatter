// What the mmWave layers draw on PitterPatter's own map, which targets they take in Live, and which marker a click finds.
// Run: node --test tests/frontend/layer-radars.test.mjs
// fixtures/radar-calls.json holds the canvas calls of draw() from when these layers were PitterPatter's own (RECORD=1 writes it again).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";

globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.window = Object.assign(new EventTarget(), { devicePixelRatio: 1 });
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
const round = (v) => (typeof v === "number" ? Math.round(v * 1000) / 1000 : v);
let log = [];
globalThis.Path2D = class {
  constructor() { this.ops = []; for (const n of ["moveTo", "lineTo", "arc", "closePath", "rect"]) this[n] = (...a) => this.ops.push([n, ...a.map(round)]); }
};
const CORE = "../../../../custom_components/pitterpatter/frontend/";
const { PitterPatterMap } = await import(CORE + "pitterpatter-map.js");
const { slot } = await import(CORE + "pitterpatter-addons.js");
await import("../../custom_components/pitterpatter_radar/frontend/pitterpatter-layer-radars.js");

const FIXTURE = new URL("./fixtures/radar-calls.json", import.meta.url);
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
  name: "F", scale: 100, subzones: [],
  zones: [{ entity_id: "Office", zone_id: "z1", cords: rect(0, 0, 600, 600) }],
  receivers: [{ entity_id: "p1", cords: { x: 50, y: 50 } }],
  pins: [{ name: "pin", cords: { x: 500, y: 50 } }],
  remarks: [{ remark_id: "n1", text: "note", cords: { x: 400, y: 300 } }],
  radars: [
    { radar_id: "r0", device_id: "wall", heading: 90, height_m: 2, cords: { x: 100, y: 100 } },
    { radar_id: "r1", device_id: "ceil", mount: "ceiling", height_m: 3, cords: { x: 300, y: 100 } },
    { radar_id: "r2", heading: 0, room: "Office", cords: { x: 500, y: 100 } },
    { radar_id: "r3", device_id: "wall", room: "*", cords: { x: 500, y: 500 } },
    { radar_id: "r4" },
  ],
});

function mapOf(mode, floor = floorOf()) {
  const map = new PitterPatterMap(canvas(), {});
  map.floor = floor;
  map.view = { k: 1, tx: 0, ty: 0 };
  map._fitted = true;
  map.invalidate = () => {};
  map.setMode(mode);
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
  for (const [name, mode] of [["live", "view"], ["edit, a radar selected", "edit"]]) {
    const map = mapOf(mode);
    map.setOptions({ labels: true, radar_targets: true });
    map.setLayerData("radars", { wall: { name: "Wall one", range_m: 4, fov_deg: 100 }, ceil: { range_m: 5 } });
    map.setLayerData("radar_targets", [
      { cords: [150, 450], state: "new" }, { cords: [250, 450], state: "held" }, { cords: [350, 450] }, { cords: [450, 450], thing: "phone" },
    ]);
    map.setLayerData("radar_live", { radar_id: "r0", targets: [{ index: 1, cords: [120, 160] }, { index: 2, cords: [140, 180], outside: true, heightLabel: "1.2 m" }] });
    map.setLayerData("radar_calib", { from: [100, 100], frozen: [200, 200], at: [220, 180] });
    map.selection = { kind: "radar", index: 0 }; map.hover = { kind: "radar", index: 1 };
    out[name] = record(map);
  }
  return out;
}

test("the drawing calls match the recording", () => {
  const got = JSON.parse(JSON.stringify(drawings()));
  if (process.env.RECORD) writeFileSync(FIXTURE, `{\n${Object.entries(got).map(([k, v]) => `${JSON.stringify(k)}: [\n${v.map((c) => JSON.stringify(c)).join(",\n")}\n]`).join(",\n")}\n}\n`);
  assert.deepEqual(got, JSON.parse(readFileSync(FIXTURE, "utf8")));
});

test("where markers overlap a sensor is found after the notes and before the anchors, the last one first", () => {
  const at = { x: 100, y: 100 };
  const map = mapOf("edit", { ...floorOf(), remarks: [{ remark_id: "n1", cords: at }], radars: [{ radar_id: "r0", cords: at }, { radar_id: "r1", cords: at }],
    pins: [{ name: "p", cords: at }], receivers: [{ entity_id: "p1", cords: at }] });
  const found = [];
  for (let hit = map.hitTest(at); hit && hit.kind !== "zone"; hit = map.hitTest(at)) {
    found.push(`${hit.kind}:${hit.id}`);
    map.floor[{ remark: "remarks", radar: "radars", pin: "pins", receiver: "receivers" }[hit.kind]].splice(hit.index, 1);
  }
  assert.deepEqual(found, ["remark:n1", "radar:r1", "radar:r0", "pin:p", "receiver:p1"]);
});

test("Live gets the targets of the floor it shows", () => {
  const { live } = slot("layers").find((l) => l.id === "radar_targets");
  const here = { floor: "F", cords: [1, 2] };
  assert.deepEqual(live({ positions: { radar_targets: [here, { floor: "Up", cords: [3, 4] }] }, floor: "F" }), [here]);
  assert.deepEqual(live({ positions: null, floor: "F" }), []);
});

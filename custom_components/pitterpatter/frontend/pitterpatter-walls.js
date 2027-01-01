/**
 * A floor's walls, windows and garage doors, read from its plan image. The
 * layout has rooms but no walls, and a room's side may well be open (no wall
 * there at all), so the drawing is the only thing that knows:
 *
 *   - a wall is a thick dark stroke; thin lines (door swings, counters,
 *     stairs) are not;
 *   - a window is a gap in an outside wall that is drawn over with lines, or a
 *     short gap there with no door swing beside it;
 *   - a wide window of a garage is its garage door.
 *
 * Pixels and room polygons in, outlines out, so it runs in node too; in the
 * browser it runs in a worker (this same file), as a plan takes a moment.
 */

const DARK = 270, LINE = 420;   // r + g + b below which a pixel is wall ink / any line

/** Grow (a pixel is set if any within r is) or shrink (if all are) by a square of radius r. Both passes walk
 * memory in order: on a 2000 px plan, stepping down the columns is several times slower. */
function morph(src, w, h, r, shrink) {
  const rows = new Uint8Array(w * h), out = new Uint8Array(w * h), full = 2 * r + 1;
  for (let y = 0, i = 0; y < h; y++, i += w) {
    let sum = 0;
    for (let x = -r; x < w; x++) {
      if (x + r < w) sum += src[i + x + r];
      if (x - r - 1 >= 0) sum -= src[i + x - r - 1];
      if (x >= 0) rows[i + x] = shrink ? +(sum === full) : +(sum > 0);
    }
  }
  const sums = new Int32Array(w);   // each column's running sum
  for (let y = -r; y < h; y++) {
    if (y + r < h) for (let x = 0, i = (y + r) * w; x < w; x++, i++) sums[x] += rows[i];
    if (y - r - 1 >= 0) for (let x = 0, i = (y - r - 1) * w; x < w; x++, i++) sums[x] -= rows[i];
    if (y >= 0) for (let x = 0, i = y * w; x < w; x++, i++) out[i] = shrink ? +(sums[x] === full) : +(sums[x] > 0);
  }
  return out;
}
const grow = (a, w, h, r) => morph(a, w, h, r, false);
const shrink = (a, w, h, r) => morph(a, w, h, r, true);

/** Fill the gap between two set pixels of a row (or a column, ``down``) no more than 2r apart. */
function bridge(src, w, h, r, down) {
  const out = src.slice(), last = new Int32Array(down ? w : h).fill(-1), step = down ? w : 1;
  for (let y = 0, i = 0; y < h; y++) for (let x = 0; x < w; x++, i++) {
    if (!src[i]) continue;
    const line = down ? x : y, at = down ? y : x, from = last[line];
    if (from >= 0 && at - from <= 2 * r + 1) for (let k = 1; k < at - from; k++) out[i - k * step] = 1;
    last[line] = at;
  }
  return out;
}

/** The connected groups of set pixels, each with its cells and box. */
function blobs(mask, w, h) {
  const seen = new Uint8Array(w * h), found = [];
  for (let s = 0; s < mask.length; s++) {
    if (!mask[s] || seen[s]) continue;
    const cells = [s];
    let x0 = w, x1 = 0, y0 = h, y1 = 0;
    seen[s] = 1;
    for (let k = 0; k < cells.length; k++) {
      const i = cells[k], x = i % w, y = (i / w) | 0;
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      for (const j of [x ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w])
        if (j >= 0 && j < mask.length && mask[j] && !seen[j]) { seen[j] = 1; cells.push(j); }
    }
    found.push({ cells, x0, x1, y0, y1 });
  }
  return found;
}

/** Set the pixels inside a polygon. */
function fillPolygon(mask, w, h, pts) {
  const ys = pts.map((p) => p[1]);
  for (let y = Math.max(0, Math.floor(Math.min(...ys))); y <= Math.min(h - 1, Math.ceil(Math.max(...ys))); y++) {
    const cy = y + 0.5, xs = [];
    for (let i = 0; i < pts.length; i++) {
      const [x0, y0] = pts[i], [x1, y1] = pts[(i + 1) % pts.length];
      if ((y0 <= cy) !== (y1 <= cy)) xs.push(x0 + ((cy - y0) * (x1 - x0)) / (y1 - y0));
    }
    xs.sort((a, b) => a - b);
    for (let j = 0; j + 1 < xs.length; j += 2) {
      const from = Math.max(0, Math.round(xs[j])), to = Math.min(w, Math.round(xs[j + 1]));
      if (to > from) mask.fill(1, y * w + from, y * w + to);
    }
  }
}

function edgeDistance([px, py], pts) {
  let best = Infinity;
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[(i + 1) % pts.length], dx = bx - ax, dy = by - ay;
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)));
    best = Math.min(best, Math.hypot(px - ax - t * dx, py - ay - t * dy));
  }
  return best;
}

/** Drop the points of an open run that are within ``eps`` of the line past them (Douglas-Peucker). */
function straighten(pts, eps) {
  const keep = new Uint8Array(pts.length), todo = [[0, pts.length - 1]];
  keep[0] = keep[pts.length - 1] = 1;
  while (todo.length) {
    const [a, b] = todo.pop(), [ax, ay] = pts[a], dx = pts[b][0] - ax, dy = pts[b][1] - ay, len = Math.hypot(dx, dy) || 1;
    let far = 0, at = 0;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs((pts[i][0] - ax) * dy - (pts[i][1] - ay) * dx) / len;
      if (d > far) { far = d; at = i; }
    }
    if (far > eps) { keep[at] = 1; todo.push([a, at], [at, b]); }
  }
  return pts.filter((_, i) => keep[i]);
}

/** The outlines of a mask as closed rings of pixel corners, holes included
 * (fill with "evenodd"), straightened to within ``eps`` pixels. */
export function rings(mask, w, h, eps = 1.5) {
  const next = new Map(), W = w + 1;
  const edge = (x0, y0, x1, y1) => { const k = y0 * W + x0, to = next.get(k); if (to) to.push(y1 * W + x1); else next.set(k, [y1 * W + x1]); };
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x;
    if (!mask[i]) continue;
    if (!y || !mask[i - w]) edge(x, y, x + 1, y);
    if (x === w - 1 || !mask[i + 1]) edge(x + 1, y, x + 1, y + 1);
    if (y === h - 1 || !mask[i + w]) edge(x + 1, y + 1, x, y + 1);
    if (!x || !mask[i - 1]) edge(x, y + 1, x, y);
  }
  const out = [];
  for (const [start, first] of next) {
    while (first.length) {
      const ring = [];
      let v = start;
      do {
        ring.push([v % W, (v / W) | 0]);
        v = next.get(v).pop();
      } while (v !== start);
      // Closed: straighten each half between the first point and the one farthest from it.
      const [sx, sy] = ring[0];
      let far = 0, at = 0;
      ring.forEach(([x, y], i) => { const d = Math.hypot(x - sx, y - sy); if (d > far) { far = d; at = i; } });
      const simple = [...straighten(ring.slice(0, at + 1), eps).slice(0, -1), ...straighten([...ring.slice(at), ring[0]], eps).slice(0, -1)];
      if (simple.length > 2) out.push(simple);
    }
  }
  return out;
}

/** ``rgba`` is the plan on white, ``pxm`` its pixels per metre, ``rooms``
 * [{name, points}] in its pixels. Returns {walls, glass, doors} as rings and
 * ``ink``, the mask of the drawing's dark lines. */
export function planWalls(rgba, w, h, pxm, rooms) {
  const size = w * h, ink = new Uint8Array(size), light = new Uint8Array(size);
  for (let i = 0; i < size; i++) {
    const s = rgba[4 * i] + rgba[4 * i + 1] + rgba[4 * i + 2];
    ink[i] = +(s < DARK); light[i] = +(s < LINE);
  }
  const rad = Math.max(2, Math.round(0.035 * pxm)), win = Math.max(3, Math.round(0.055 * pxm));
  const walls = grow(shrink(ink, w, h, rad), w, h, rad);

  // Outdoors is what the image's edge reaches without crossing a line or a room, so a doorway cannot leak indoors.
  let indoors = new Uint8Array(size);
  for (const r of rooms) fillPolygon(indoors, w, h, r.points);
  indoors = grow(indoors, w, h, Math.round(0.125 * pxm));
  const shut = grow(light, w, h, win), out = new Uint8Array(size), todo = [];
  const visit = (i) => { if (!out[i] && !shut[i] && !indoors[i]) { out[i] = 1; todo.push(i); } };
  for (let x = 0; x < w; x++) { visit(x); visit((h - 1) * w + x); }
  for (let y = 0; y < h; y++) { visit(y * w); visit(y * w + w - 1); }
  while (todo.length) {
    const i = todo.pop(), x = i % w;
    if (x) visit(i - 1);
    if (x < w - 1) visit(i + 1);
    if (i >= w) visit(i - w);
    if (i < w * (h - 1)) visit(i + w);
  }
  const near = grow(out, w, h, win + Math.round(0.2 * pxm));

  // Windows drawn with lines: the lines closed into a slab, kept between two walls of an outside wall.
  const solid = grow(shrink(shrink(grow(light, w, h, win + 3), w, h, win + 3), w, h, rad), w, h, rad);
  const longX = bridge(walls, w, h, Math.round(3 * pxm), false), longY = bridge(walls, w, h, Math.round(3 * pxm), true);
  let glass = new Uint8Array(size);
  for (let i = 0; i < size; i++) glass[i] = +(!!(solid[i] && near[i] && !walls[i] && (longX[i] || longY[i])));

  // Openings with only their ends drawn: a short gap with no door swing on either side of it is a window.
  for (const down of [false, true]) {
    const gap = bridge(walls, w, h, Math.round(0.52 * pxm), down);
    for (let i = 0; i < size; i++) gap[i] = +(!!(gap[i] && !walls[i] && near[i] && !glass[i]));
    for (const { cells, x0, x1, y0, y1 } of blobs(gap, w, h)) {
      const long = down ? y1 - y0 + 1 : x1 - x0 + 1, thick = down ? x1 - x0 + 1 : y1 - y0 + 1;
      if (long < 0.35 * pxm || thick < 1.5 * rad || thick > 0.35 * pxm) continue;
      let swing = 0;
      for (const side of [-1, 1]) for (let q = rad * 2; q < long; q++) for (let p = 0; p < long; p++) {
        const x = down ? (side < 0 ? x0 - q : x1 + q) : x0 + p, y = down ? y0 + p : (side < 0 ? y0 - q : y1 + q);
        if (x >= 0 && y >= 0 && x < w && y < h && light[y * w + x] && !walls[y * w + x]) swing++;
      }
      if (swing < 0.8 * long) for (const i of cells) glass[i] = 1;
    }
  }
  glass = grow(shrink(glass, w, h, 2), w, h, 2);
  const doors = new Uint8Array(size), garages = rooms.filter((r) => /garage/i.test(r.name || ""));
  for (const { cells, x0, x1, y0, y1 } of blobs(glass, w, h)) {
    const long = Math.max(x1 - x0, y1 - y0);
    // shortcut: a garage is known by its room's name, and any window of it this wide is its door.
    const door = long > 1.8 * pxm && garages.some((g) => edgeDistance([(x0 + x1) / 2, (y0 + y1) / 2], g.points) < 0.7 * pxm);
    if (long < 0.35 * pxm || door) for (const i of cells) { glass[i] = 0; if (door) doors[i] = 1; }
  }
  // A drawing can go on past the house (a garden wall, a dimension line): keep only what joins up with a mapped
  // room, so the walls round an area nobody has mapped stay.
  if (rooms.length) {
    const within = grow(indoors, w, h, Math.round(0.375 * pxm)), all = new Uint8Array(size);
    for (let i = 0; i < size; i++) all[i] = walls[i] | glass[i] | doors[i];
    for (const { cells } of blobs(all, w, h)) if (!cells.some((i) => within[i])) for (const i of cells) walls[i] = glass[i] = doors[i] = 0;
  }
  return { walls: rings(walls, w, h), glass: rings(glass, w, h), doors: rings(doors, w, h), ink };
}

/** planWalls off the main thread, so the page stays live; on it where a worker cannot be had. */
export function readWalls(...args) {
  const here = () => planWalls(...args);
  if (!globalThis.Worker) return Promise.resolve().then(here);
  return new Promise((resolve, reject) => {
    const fallBack = () => { try { resolve(here()); } catch (err) { reject(err); } };
    let worker;
    try { worker = new Worker(import.meta.url, { type: "module" }); } catch { fallBack(); return; }
    worker.onmessage = ({ data }) => { worker.terminate(); resolve(data); };
    worker.onerror = () => { worker.terminate(); fallBack(); };
    worker.postMessage(args);
  });
}

if (globalThis.WorkerGlobalScope && globalThis instanceof globalThis.WorkerGlobalScope) {
  globalThis.onmessage = ({ data }) => globalThis.postMessage(planWalls(...data));
}

/**
 * The dollhouse on the Live page: the whole house as a stack of floors,
 * lowest first, or one floor, drawn with depth. Walls, windows and garage
 * doors are read from each floor's plan image (pitterpatter-walls.js), so an
 * open side of a room stays open; a floor with no walls drawn in its plan
 * stands its room outlines up instead. People, pets and things float above
 * their spot.
 *
 * It is driven by the Live page's own switches (``options``): which floor,
 * or all of them; the plan image, labels, proxies and access points on or
 * off, the walls, and how far apart the floors sit.
 *
 * The anchors (registration.py) already put every floor in one frame - the
 * house frame, in metres - and each floor has an elevation (set, or storeys
 * from its level). A parallel projection of that frame is affine on each
 * floor plane, so a floor's plan image goes down with one canvas transform
 * and keeps its detail; what must stay upright on the screen (dots, labels,
 * stems) is drawn in screen space at the projected point.
 *
 * Floors come through the geometry of property_view.py
 * (``pitterpatter/property``): rooms, proxies and access points in house metres,
 * and each floor's plan->house transform for live positions.
 */
import { LitElement, html, css, nothing } from "./lit.js";
import { MAP_FRAME_WIDTH, thingColor, thingRgba, staleness, drawDial, isPictured, mdiPath, pointInPolygon, LOOKS, SANS } from "./pitterpatter-map.js";
import { readWalls } from "./pitterpatter-walls.js";
import { sharedStyles, thingName, mapUrlFor } from "./pitterpatter-ui.js";

const DEG = Math.PI / 180;
const SLAB_M = 0.18;          // how thick a floor slab is drawn
const WALL_M = 0.45;          // how high the room outlines stand, where the plan has no walls
const CUT_M = 1.1;            // where the plan's walls are cut off, so the inside shows
const FACE_M = 2;             // a person or pet floats above the walls
// The light: from the upper left of the screen, whichever way the house is
// turned, so a wall's shadow falls down and right on the screen this many
// times the wall's height long.
const SHADOW_K = 0.8;
// Faces lit from the upper left of the screen: how bright a face is from the
// direction its edge runs on the screen.
const LIGHT = [-0.6, -0.8];
const WALK_M = 1.0;           // a thing with no height set stands at chest height
const ROBOT_M = 0.1;          // a robot vacuum with no height set runs along the floor
const PROXY_M = 1.6;          // a proxy with no mount height set
const MIN_K = 4, MAX_K = 400; // screen px per house metre
// A little perspective: the eye is this far (metres) from the middle of what
// is drawn, so the near side is a touch bigger than the far side. The plan
// image, which a canvas can only move affinely, is drawn in bands of this
// depth (metres) that each get their own affine fit, which is seamless at
// this strength.
const EYE_M = 70;
const BAND_M = 1.5;
const RETRY_MS = 30000;       // how long after a plan failed to load before it is asked for again
// Spread: how far apart the floors sit, as a multiple of their real elevation
// difference. Real is 1; apart is enough to see into the floor below.
const SPREADS = { real: 1, apart: 5.5, exploded: 8 };
// Each theme's floor, wall (hue, saturation, lightness of a side), wall top, garage door and window.
const SOLID = {
  dark: { floor: "#1b2133", wall: [224, 27, 40], top: "#c4cfec", door: [225, 10, 52], doorTop: "#b4b9c8", slat: "rgba(0,0,0,0.35)", glass: "rgba(120,215,255,0.16)", glassTop: "#78d7ff", ink: [128, 145, 190, 150] },
  light: { floor: "#fbf6ea", wall: [36, 24, 64], top: "#6b5a45", door: [30, 8, 55], doorTop: "#55504a", slat: "rgba(0,0,0,0.3)", glass: "rgba(70,160,205,0.22)", glassTop: "#4a9cc4", ink: [44, 31, 16, 110] },
};
const shade = ([h, s, l], lit) => `hsl(${h}, ${s}%, ${l - 6 + 12 * lit}%)`;
const READS = new Map(); // floor name -> {key, done, solid}: each plan is read once per page load
let reading = Promise.resolve();   // one plan at a time: each takes tens of megabytes while it is read
const PIECE_M = 0.6;   // walls are drawn in pieces this long at most, so a long one sorts rightly by depth

/** A ring with no edge longer than PIECE_M. */
const pieces = (ring) => ring.flatMap((a, i) => {
  const b = ring[(i + 1) % ring.length], n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / PIECE_M));
  return Array.from({ length: n }, (_, j) => [a[0] + ((b[0] - a[0]) * j) / n, a[1] + ((b[1] - a[1]) * j) / n]);
});

const OBJECT_URLS = new Map(); // authenticated image path -> object URL, per page load

// A plan's URL carries ?v=<map_sha>: a new revision frees the blob of the one it replaces.
const NEWEST = new Map(); // plan path -> the revision asked for last
function cacheObjectUrl(url, objectUrl) {
  const path = url.split("?")[0];
  if (OBJECT_URLS.has(url)) { URL.revokeObjectURL(objectUrl); return OBJECT_URLS.get(url); }   // a second fetch of one URL
  if (NEWEST.get(path) === url) for (const [k, v] of OBJECT_URLS) if (k.split("?")[0] === path) { URL.revokeObjectURL(v); OBJECT_URLS.delete(k); }
  OBJECT_URLS.set(url, objectUrl);   // a late old revision is kept, not allowed to evict the newest
  return objectUrl;
}

/** Twice a ring's signed area: its sign says which way round it is drawn. */
function signedArea(pts) {
  let a = 0;
  for (let i = 0; i < pts.length; i++) { const [x0, y0] = pts[i], [x1, y1] = pts[(i + 1) % pts.length]; a += x0 * y1 - x1 * y0; }
  return a;
}

/** A polygon's centroid (its area's, so a long L-shaped room is named in its mass). */
function centroid(pts) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[(i + 1) % pts.length], c = x0 * y1 - x1 * y0;
    a += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c;
  }
  if (Math.abs(a) < 1e-9) return [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
  return [cx / (3 * a), cy / (3 * a)];
}

/** The affine transform (as ctx.transform's six numbers) taking the first
 * three of ``from`` to the first three of ``to``, or null if they are in a line. */
function affine3(from, to) {
  const [[x0, y0], [x1, y1], [x2, y2]] = from, [[u0, v0], [u1, v1], [u2, v2]] = to;
  const det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
  if (Math.abs(det) < 1e-9) return null;
  const a = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det;
  const c = ((u2 - u0) * (x1 - x0) - (u1 - u0) * (x2 - x0)) / det;
  const b = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det;
  const d = ((v2 - v0) * (x1 - x0) - (v1 - v0) * (x2 - x0)) / det;
  return [a, b, c, d, u0 - a * x0 - c * y0, v0 - b * x0 - d * y0];
}

class PitterPatterStack extends LitElement {
  static properties = {
    hass: { attribute: false },
    data: { attribute: false },
    positions: { attribute: false },
    floor: { attribute: false },     // the floor to draw; every floor with options.all_floors
    lit: { attribute: false },       // of every floor, the one standing; the others are outlines
    options: { attribute: false },   // the Live page's switches: image, labels, calm, receivers, access_points, walls, house, spread
    focus: { attribute: false },     // the selected thing's entity, or null
    staleAfter: { attribute: false },  // seconds unheard before a thing is drawn as a ghost
    _geo: { state: true },
  };

  constructor() {
    super();
    this._geo = null;
    this.options = {};
    this.focus = null;
    // The camera: px per metre, where the house origin lands on the screen,
    // the turn about the vertical, and the tilt (0 is a plan, 90 a side view).
    this._view = { k: 40, ox: 0, oy: 0, yaw: 45, pitch: 55 };
    this._fitted = false;
    this._images = new Map();  // floor name -> Image (loaded or loading)
    this._pointers = new Map();
    this._hits = [];           // what was drawn where, for clicks: [{x, y, r, ent}]
  }

  connectedCallback() {
    super.connectedCallback();
    if (this._canvas && this._resize) this._resize.observe(this._canvas);
    this._load();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._resize?.disconnect();
    if (this._raf) { cancelAnimationFrame(this._raf); this._raf = 0; }
  }

  updated(changed) {
    if (changed.has("data") && changed.get("data") && changed.get("data") !== this.data) this._load();
    const dark = !!this.hass?.themes?.darkMode, themed = dark !== this._dark;
    this._dark = dark;
    // Another floor, or the stack instead of one floor, is another picture: fit it.
    const scene = `${this._all() ? "*" : this.floor}|${this._spread()}`;
    if (this._geo && scene !== this._scene) { this._scene = scene; this._fit(); }
    if (themed || ["positions", "data", "floor", "lit", "options", "focus", "staleAfter", "_geo"].some((k) => changed.has(k))) this._draw();
  }

  // --- the switches ----------------------------------------------------------------

  _all() { return this.options?.house !== false; }
  _plans() { return this.options?.image !== false; }
  _walls() { return this.options?.walls !== false; }
  _spread() { const s = this.options?.spread; return s in SPREADS ? s : "apart"; }

  /** The floors drawn: the one picked, or all of them. */
  _floors() {
    const floors = this._geo?.floors || [];
    return this._all() || !this.floor ? floors : floors.filter((f) => f.name === this.floor);
  }

  firstUpdated() {
    this._canvas = this.renderRoot.querySelector("canvas");
    // A stage that changes size (the details sheet opening) keeps its middle in the middle.
    this._resize = new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = this._canvas, [w0, h0] = this._size || [w, h];
      this._size = [w, h];
      if (!this._fitted) return this._fit();
      const moved = (v) => ({ ...v, ox: v.ox + (w - w0) / 2, oy: v.oy + (h - h0) / 2 });
      this._view = moved(this._view);
      if (this._drag) this._drag.view = moved(this._drag.view);   // a drag carries on from where the view is now
      this._draw();
    });
    this._resize.observe(this._canvas);
  }

  async _load() {
    const geo = await this.hass?.callWS({ type: "pitterpatter/property" }).catch(() => null);
    if (!geo) return;
    this._geo = geo;
    for (const f of geo.floors || []) this._image(f.name);
    this._scene = `${this._all() ? "*" : this.floor}|${this._spread()}`;
    if (!this._fitted) this._fit();
    this._draw();
  }

  /** The floor's plan image, fetched with the user's session once and kept. */
  _image(floorName) {
    const url = mapUrlFor(floorName, this.data?.maps, (this.data?.layout?.floor || []).find((f) => f.name === floorName)?.map_sha);
    if (!url) { this._images.delete(floorName); this._planCache?.delete(floorName); return null; }
    let img = this._images.get(floorName);
    // A fetch that failed is tried again, but not on every frame.
    if (img && img.url === url && !(img.failedAt && Date.now() - img.failedAt > RETRY_MS)) return img.complete && img.naturalWidth ? img : null;
    img = new Image();
    img.url = url;
    // A floor with no rooms is as big as its plan, so the plan's arrival
    // changes the middle and the fit (when nothing could be fitted yet, or
    // when this floor had no footprint to fit until now).
    img.onload = () => {
      this._planCache?.delete(floorName); this._mid = null;
      const f = (this._geo?.floors || []).find((x) => x.name === floorName);
      if (!this._fitted || (f && !f.rooms.length && this._floors().includes(f))) this._fit();
      this._draw();
    };
    this._images.set(floorName, img);
    NEWEST.set(url.split("?")[0], url);
    const cached = OBJECT_URLS.get(url);
    if (cached) { img.src = cached; return null; }
    const failed = () => { img.failedAt = Date.now(); this._draw(); };   // drawn again, with the room outlines
    img.onerror = failed;
    this.hass.fetchWithAuth(url).then(async (r) => {
      if (!r.ok) return failed();
      const o = URL.createObjectURL(await r.blob());
      img.src = cacheObjectUrl(url, o);
    }).catch(failed);   // no plan yet: the rooms still draw
    return null;
  }

  /** The plan inverted for a dark page (see PitterPatterMap._darkPlan). */
  _darkPlan(floorName, img) {
    this._planCache ??= new Map();
    const hit = this._planCache.get(floorName);
    if (hit?.image === img) return hit.canvas;
    const c = document.createElement("canvas");
    c.width = img.naturalWidth; c.height = img.naturalHeight;
    const cx = c.getContext("2d");
    cx.filter = "invert(1) hue-rotate(180deg) brightness(0.62)";
    cx.drawImage(img, 0, 0);
    this._planCache.set(floorName, { image: img, canvas: c });
    return c;
  }

  // --- the walls --------------------------------------------------------------------

  /** The floor's walls, windows and garage doors (rings in house metres) and its linework, read from the plan.
   * Null while they are being read; undefined for a floor with no plan, or no walls drawn in it. */
  _read(f, frame) {
    const img = this._image(f.name);
    if (!img) { const wanted = this._images.get(f.name); return wanted && !wanted.failedAt ? null : undefined; }
    const key = `${img.url}|${JSON.stringify(frame)}|${JSON.stringify(f.rooms.map((r) => [r.name, r.points]))}`;
    const hit = READS.get(f.name);
    if (hit?.key === key) return hit.done ? hit.solid : null;
    const entry = { key, done: false };
    READS.set(f.name, entry);
    reading = reading.then(() => this._readPlan(f, frame, img))
      .then((solid) => { entry.solid = solid; }, (err) => console.error("PitterPatter: could not read the walls of a plan", err))
      .then(() => { entry.done = true; this._draw(); });
    return null;
  }

  async _readPlan(f, frame, img) {
    const w = Math.min(img.naturalWidth, MAP_FRAME_WIDTH), h = Math.round(img.naturalHeight * w / img.naturalWidth), k = w / MAP_FRAME_WIDTH;
    const canvas = document.createElement("canvas");
    canvas.width = w; canvas.height = h;
    const cx = canvas.getContext("2d", { willReadFrequently: true });
    cx.fillStyle = "#fff"; cx.fillRect(0, 0, w, h); cx.drawImage(img, 0, 0, w, h);
    const rooms = f.rooms.map((r) => ({ name: r.name, points: r.points.map(([x, y]) => this._plan(frame, x, y).map((v) => v * k)) }));
    const found = await readWalls(cx.getImageData(0, 0, w, h).data, w, h, frame.scale * k, rooms);
    if (!found.walls.length) return undefined;
    const house = (set) => set.map((ring) => ring.map(([x, y]) => this._house(frame, x / k, y / k)));
    return { walls: house(found.walls).map(pieces), glass: house(found.glass), doors: house(found.doors).map(pieces), ink: found.ink, w, h };
  }

  /** The plan's dark lines alone (stairs, counters, doors), in the theme's ink, to lie flat on the floor. */
  _linework(solid, dark) {
    const name = dark ? "dark" : "light";
    if (solid[name]) return solid[name];
    const canvas = document.createElement("canvas");
    canvas.width = solid.w; canvas.height = solid.h;
    const cx = canvas.getContext("2d"), pixels = cx.createImageData(solid.w, solid.h);
    for (let i = 0; i < solid.ink.length; i++) if (solid.ink[i]) pixels.data.set(SOLID[name].ink, 4 * i);
    cx.putImageData(pixels, 0, 0);
    return (solid[name] = canvas);
  }

  // --- projection ------------------------------------------------------------------

  /** The floor's height in the picture: its elevation, spread out. */
  _z(floor) { return (floor.elevation || 0) * SPREADS[this._spread()]; }

  /** A house point (metres, y down the plan, z up) in view space: across
   * the screen, up the screen (already tilted) and towards the eye, all in
   * metres, before the perspective and the camera's zoom and pan. */
  _eye(hx, hy, z) {
    const v = this._view, a = v.yaw * DEG, ca = Math.cos(a), sa = Math.sin(a), cp = Math.cos(v.pitch * DEG), sp = Math.sin(v.pitch * DEG);
    const rx = hx * ca - hy * sa, ry = hx * sa + hy * ca;
    return [rx, ry * cp - z * sp, ry * sp + z * cp];
  }

  /** A house point on the screen. The middle of what is drawn stays where
   * the parallel projection put it; everything else is scaled about it by
   * how much nearer the eye it is. */
  _project(hx, hy, z = 0) {
    const v = this._view, [x, y, t] = this._eye(hx, hy, z), m = this._eyeMiddle();
    const s = EYE_M / Math.max(EYE_M * 0.2, EYE_M - (t - m[2]));
    return [v.ox + (m[0] + (x - m[0]) * s) * v.k, v.oy + (m[1] + (y - m[1]) * s) * v.k];
  }

  /** The middle in view space, kept while the view and the scene stand still. */
  _eyeMiddle() {
    const v = this._view, key = `${v.yaw}|${v.pitch}|${this._scene}|${this._geo === this._midGeo ? "" : "!"}`;
    if (this._mid?.key !== key) { this._midGeo = this._geo; this._mid = { key, at: this._eye(...this._middle()) }; }
    return this._mid.at;
  }

  /** Plan pixels of a floor to the house frame, through its registration. */
  _house(frame, px, py) {
    const lx = px / frame.scale, ly = py / frame.scale;
    return [frame.cos * lx - frame.sin * ly + frame.tx, frame.sin * lx + frame.cos * ly + frame.ty];
  }

  /** The house frame back to a floor's plan pixels. */
  _plan(frame, hx, hy) {
    const dx = hx - frame.tx, dy = hy - frame.ty;
    return [(frame.cos * dx + frame.sin * dy) * frame.scale, (-frame.sin * dx + frame.cos * dy) * frame.scale];
  }

  /** The footprint cut into bands across the view's depth, as quads in house
   * metres (the view's across-axis along, its depth-axis in BAND_M steps). */
  _bands(polys) {
    const a = this._view.yaw * DEG, ca = Math.cos(a), sa = Math.sin(a);
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const [hx, hy] of polys.flat()) {
      const rx = hx * ca - hy * sa, ry = hx * sa + hy * ca;
      x0 = Math.min(x0, rx); x1 = Math.max(x1, rx); y0 = Math.min(y0, ry); y1 = Math.max(y1, ry);
    }
    if (!(x1 > x0 && y1 > y0)) return [];
    const n = Math.min(60, Math.max(1, Math.ceil((y1 - y0) / BAND_M)));
    const house = (rx, ry) => [rx * ca + ry * sa, -rx * sa + ry * ca];
    // Each band reaches a pixel into the next: two antialiased clip edges
    // meeting exactly leave a hairline.
    const lap = 1 / this._view.k;
    const out = [];
    for (let i = 0; i < n; i++) {
      const r0 = y0 + ((y1 - y0) * i) / n - lap, r1 = y0 + ((y1 - y0) * (i + 1)) / n + lap;
      out.push([house(x0, r0), house(x1, r0), house(x1, r1), house(x0, r1)]);
    }
    return out;
  }

  /** The plan's frame in pixels (what the layout's coordinates are in): the
   * image scaled to MAP_FRAME_WIDTH wide, as the flat map draws it. */
  _planSize(floorName) {
    const img = this._images.get(floorName);
    if (img?.naturalWidth) return [MAP_FRAME_WIDTH, MAP_FRAME_WIDTH * img.naturalHeight / img.naturalWidth];
    return null;
  }

  /** The plan's edge in house metres, or null before the image has loaded. */
  _outline(f, frame) {
    const size = this._planSize(f.name);
    return size ? [[0, 0], [size[0], 0], size, [0, size[1]]].map(([x, y]) => this._house(frame, x, y)) : null;
  }

  // --- drawing ----------------------------------------------------------------------

  _draw() {
    if (!this._canvas || this._raf) return;
    this._raf = requestAnimationFrame(() => { this._raf = 0; this._paint(); });
  }

  _paint() {
    const cv = this._canvas, dpr = window.devicePixelRatio || 1, rect = cv.getBoundingClientRect();
    const W = rect.width, H = rect.height;
    if (!W || !H) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const dark = this._dark;
    ctx.fillStyle = LOOKS[dark ? "dark" : "light"].bg;
    ctx.fillRect(0, 0, W, H);
    this._hits = [];
    const geo = this._geo;
    if (!geo) return;
    const frames = geo.frames || {}, floors = this._floors();
    const line = dark ? "rgba(232,234,237," : "rgba(27,31,36,";
    const opt = this.options || {};
    const focus = this.focus || null;
    const lit = floors.some((f) => f.name === this.lit) ? this.lit : null;

    // Every thing with a fix on a floor that is drawn; far ones first, so a near one is drawn over them.
    const byName = new Map(floors.map((f) => [f.name, f]));
    const heights = this.data?.layout?.thing_heights || {}, classes = this.data?.layout?.thing_classes || {};
    const occupied = new Map();   // room -> the tint of who is in it
    const placed = (this.positions?.positions || []).filter((t) => frames[t.floor] && byName.has(t.floor) && Array.isArray(t.cords) && (!lit || t.floor === lit || t.ent === focus)).map((t) => {
      const f = byName.get(t.floor), z = this._z(f);
      const [hx, hy] = this._house(frames[t.floor], t.cords[0], t.cords[1]);
      const focused = !!focus && t.ent === focus, { ghost } = staleness(t, this.staleAfter ?? 120);
      const small = !!t.small && !focused, faint = !!t.faint && !focused, robot = classes[t.ent] === "robot";
      let h = Number.isFinite(heights[t.ent]) ? Math.max(0.1, heights[t.ent]) : robot ? ROBOT_M : WALK_M;
      if (!small && !faint && !robot) h = Math.max(h, focused ? FACE_M + 0.6 : FACE_M);
      const room = !small && !faint && !ghost && (!focus || focused) && f.rooms?.find((r) => pointInPolygon({ x: hx, y: hy }, r.points.map(([x, y]) => ({ x, y }))));
      if (room && (focused || !occupied.has(room))) occupied.set(room, thingRgba(t.key || t.ent, t.color || null, focused ? 0.42 : 0.28));
      const [sx, sy] = this._project(hx, hy, z + h);
      return { t, hx, hy, z, sx, sy, focused, ghost, small, faint };
    }).sort((a, b) => a.sy - b.sy);

    // A floor's things are drawn with it, so a floor above covers them. The
    // picked one goes over everything: it is the one being looked for.
    const dot = ({ t, hx, hy, z, sx, sy, focused, ghost, small, faint }, labels) => {
      ctx.save();
      if (focus && !focused) ctx.globalAlpha = 0.16;
      if (ghost || faint) ctx.globalAlpha *= 0.45;
      const hue = t.key || t.ent, own = t.color || null;
      const color = small ? "#8a94a1" : thingColor(hue, own);
      // The stem and the shadow on the floor say where on the plan it is;
      // the picture floats above.
      const [fx, fy] = this._project(hx, hy, z);
      ctx.beginPath(); ctx.ellipse(fx, fy, 8, 8 * Math.cos(this._view.pitch * DEG), 0, 0, Math.PI * 2);
      ctx.fillStyle = thingRgba(hue, own, 0.6); ctx.fill();
      ctx.beginPath(); ctx.moveTo(fx, fy); ctx.lineTo(sx, sy);
      ctx.strokeStyle = thingRgba(hue, own, 0.8); ctx.lineWidth = 2; ctx.stroke();
      const r = focused ? 19 : faint || small ? 4.5 : 13;
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      if (!ghost && !faint && !small) { ctx.save(); ctx.shadowColor = color; ctx.shadowBlur = 16 * dpr; ctx.fill(); ctx.restore(); }
      else ctx.fill();
      if (!small && !faint) this._face(ctx, t, sx, sy, r - 2);
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2);
      if (ghost) ctx.setLineDash([4, 3]);
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke();
      ctx.setLineDash([]);
      if (focused) drawDial(ctx, cv, sx, sy, r + 6, 4, ghost ? null : t.sure !== undefined ? t.sure : t.conf);
      ctx.restore();
      const name = t.label || thingName(this.data, t.ent);
      // Labels off still names the picked thing: it is the one being looked at. A picture says who it is.
      if (focused || (!focus && opt.labels !== false && !small && !(opt.calm && isPictured(t)))) labels.push([name, sx, sy - r - (focused ? 20 : 11), focused]);
      this._hits.push({ x: sx, y: sy, r: r + 4, ent: t.ent, under: [] });
    };
    const names = (labels) => {
      ctx.font = "600 11px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      const taken = [];
      for (const [text, x, y, focused] of labels) {
        const w = ctx.measureText(text).width + 8;
        const box = [x - w / 2, y - 8, x + w / 2, y + 8];
        if (!focused && taken.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
        taken.push(box);
        ctx.globalAlpha = focus && !focused ? 0.4 : 1;
        ctx.fillStyle = dark ? "rgba(20,24,30,0.8)" : "rgba(255,255,255,0.85)";
        ctx.fillRect(x - w / 2, y - 8, w, 16);
        ctx.fillStyle = dark ? "#e8eaed" : "#1b1f24"; ctx.fillText(text, x, y);
      }
    };
    for (const f of floors) {
      const frame = frames[f.name];
      if (!frame) continue;
      const z = this._z(f);
      if (lit && f.name !== lit) { this._outlineFloor(ctx, f, frame, z, line); continue; }
      this._paintFloor(ctx, f, frame, z, W, H, dpr, dark, line, floors.length === 1, occupied);
      // What was drawn before is behind this floor now, and can't be tapped through it.
      for (const h of this._hits) if (h.ent !== focus) h.under.push([f, frame, z]);
      // Proxies and access points stand on the floor, on a stem.
      const mounts = this._proxyHeights(f.name);
      for (const p of opt.receivers === false ? [] : f.proxies) {
        const h = mounts.get(p.slug) ?? PROXY_M;
        this._stem(ctx, p.x, p.y, z, h, line);
        const [sx, sy] = this._project(p.x, p.y, z + h);
        ctx.save(); ctx.translate(sx, sy); ctx.rotate(Math.PI / 4);
        ctx.fillStyle = p.outdoor ? "#1f7a8c" : "#2a9d8f"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.2;
        ctx.fillRect(-4, -4, 8, 8); ctx.strokeRect(-4, -4, 8, 8); ctx.restore();
      }
      for (const a of opt.access_points === false ? [] : f.access_points) {
        const [sx, sy] = this._project(a.x, a.y, z + 0.05);
        ctx.beginPath(); ctx.arc(sx, sy, 4, 0, Math.PI * 2);
        ctx.fillStyle = "#4f5bd5"; ctx.fill(); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1; ctx.stroke();
      }
      const here = [];
      for (const p of placed) if (p.t.floor === f.name && !p.focused) dot(p, here);
      names(here);
    }
    const picked = [];
    for (const p of placed) if (p.focused) dot(p, picked);
    names(picked);
    ctx.globalAlpha = 1;
  }

  /** A floor that is not being looked at: where its rooms are, and nothing on them. */
  _outlineFloor(ctx, f, frame, z, line) {
    ctx.strokeStyle = line + "0.3)"; ctx.lineWidth = 1;
    for (const ring of this._footprint(f, frame)) {
      ctx.beginPath();
      ring.forEach(([x, y], i) => { const [sx, sy] = this._project(x, y, z); i ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy); });
      ctx.closePath(); ctx.stroke();
    }
  }

  /** The floor under a tap: the one standing if it is there, else the topmost. */
  _floorAt(p) {
    const frames = this._geo?.frames || {};
    const at = this._floors().filter((f) => frames[f.name] && this._covered(f, frames[f.name], this._z(f), p));
    return (at.find((f) => f.name === this.lit) || at.at(-1))?.name ?? null;
  }

  /** Is this point of the screen behind this floor's slab (not seen through one of its holes)? */
  _covered(f, frame, z, point) {
    const inside = (ring) => pointInPolygon(point, ring.map(([x, y]) => { const [sx, sy] = this._project(x, y, z); return { x: sx, y: sy }; }));
    return this._footprint(f, frame).some(inside) && !(f.no_go || []).some((n) => inside(n.points));
  }

  /** Who a dot is: their picture, else the thing's icon, else their initial. */
  _face(ctx, t, x, y, r) {
    if (isPictured(t)) {
      ctx.save(); ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.clip();
      ctx.drawImage(t.icon, x - r, y - r, 2 * r, 2 * r); ctx.restore();
      return;
    }
    // A picture still on its way is drawn when it lands.
    if (t.icon && !t.icon.complete && !(this._waiting ??= new WeakSet()).has(t.icon)) { this._waiting.add(t.icon); t.icon.addEventListener("load", () => this._draw(), { once: true }); }
    const glyph = t.mdi ? mdiPath(t.mdi, () => this._draw()) : null;
    if (glyph) {
      ctx.save(); ctx.translate(x - r * 0.75, y - r * 0.75); ctx.scale((r * 1.5) / 24, (r * 1.5) / 24);
      ctx.fillStyle = "#fff"; ctx.fill(glyph); ctx.restore();
    } else {
      ctx.fillStyle = "#fff"; ctx.font = `600 ${Math.round(r)}px ${SANS}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(t.initial || (t.label || t.ent).slice(0, 2).toUpperCase(), x, y);
    }
  }

  /** One floor: its slab (the rooms' footprint, or the plan's edge when no
   * room is drawn), the rooms someone is in tinted, the plan (its linework
   * under the walls read from it, else the whole image) and the walls, with
   * the no-go areas punched out. Drawn on an
   * offscreen canvas so the punching takes nothing from the floors below. */
  _paintFloor(ctx, f, frame, z, W, H, dpr, dark, line, lone, occupied) {
    const polys = this._footprint(f, frame);
    if (!polys.length) return;
    const off = this._off ??= document.createElement("canvas");
    if (off.width !== Math.round(W * dpr) || off.height !== Math.round(H * dpr)) { off.width = Math.round(W * dpr); off.height = Math.round(H * dpr); }
    const o = off.getContext("2d");
    o.setTransform(dpr, 0, 0, dpr, 0, 0);
    o.clearRect(0, 0, W, H);
    const path = (pts) => { o.beginPath(); pts.forEach((p, i) => (i ? o.lineTo(p[0], p[1]) : o.moveTo(p[0], p[1]))); o.closePath(); };
    // One path of every ring, all wound the same way: two rooms drawn in
    // opposite directions would otherwise cancel where they overlap.
    const union = (polys, zz) => {
      o.beginPath();
      for (const poly of polys) {
        const ring = signedArea(poly) < 0 ? [...poly].reverse() : poly;
        ring.forEach(([x, y], i) => { const p = this._project(x, y, zz); i ? o.lineTo(p[0], p[1]) : o.moveTo(p[0], p[1]); });
        o.closePath();
      }
    };
    // ``paint`` gives a face's fill from how lit it is (0 dark .. 1 bright).
    const sides = (polys, z0, z1, paint, stroke) => {
      for (const poly of polys) for (let i = 0; i < poly.length; i++) {
        const a = poly[i], b = poly[(i + 1) % poly.length];
        const p = this._project(a[0], a[1], z0), q = this._project(b[0], b[1], z0);
        path([p, q, this._project(b[0], b[1], z1), this._project(a[0], a[1], z1)]);
        if (paint) { o.fillStyle = paint(this._lit(p, q)); }
        o.fill();
        if (stroke) { o.strokeStyle = stroke; o.stroke(); }
      }
    };
    // The slab: its sides, then its top over them (a side between two rooms
    // is under the nearer room's top, so only the outer edge shows).
    o.lineWidth = 0.8;
    sides(polys, z, z - SLAB_M, (lit) => (dark ? `hsl(215, 12%, ${22 + 16 * lit}%)` : `hsl(215, 10%, ${56 + 18 * lit}%)`), line + "0.3)");
    union(polys, z);
    const look = SOLID[dark ? "dark" : "light"];
    const solid = this._walls() ? this._read(f, frame) : undefined;
    o.fillStyle = look.floor; o.fill();
    for (const r of f.rooms) {
      if (!occupied.has(r)) continue;
      path(r.points.map(([x, y]) => this._project(x, y, z)));
      o.fillStyle = occupied.get(r); o.fill();
    }
    const img = this._plans() ? this._image(f.name) : null;
    const size = img ? this._planSize(f.name) : null;
    if (img && size) {
      // Plan px -> screen is affine on this floor but for the perspective,
      // so the plan goes down in bands across the depth, each fitted to its
      // own three corners and clipped to its own four.
      o.save();
      union(polys, z); o.clip();
      const plan = solid ? this._linework(solid, dark) : dark ? this._darkPlan(f.name, img) : img;
      const px = (plan.naturalWidth || plan.width) / size[0];   // image px per plan px
      // On a dark page the inverted plan is light lines on black: screened
      // onto the floor, the lines lighten it and the black leaves it be.
      if (!solid) { if (dark) { o.globalCompositeOperation = "screen"; o.globalAlpha = 0.8; } else { o.globalAlpha = 0.9; } }
      for (const band of this._bands(polys)) {
        // The band's corners in plan px, through the frame backwards.
        const corners = band.map(([hx, hy]) => this._plan(frame, hx, hy));
        const screen = band.map(([hx, hy]) => this._project(hx, hy, z));
        const m = affine3(corners, screen);
        if (!m) continue;
        // Only the part of the plan under this band, with a little round it.
        const xs = corners.map((c) => c[0]), ys = corners.map((c) => c[1]);
        const bx0 = Math.max(0, Math.min(...xs) - 2), by0 = Math.max(0, Math.min(...ys) - 2);
        const bx1 = Math.min(size[0], Math.max(...xs) + 2), by1 = Math.min(size[1], Math.max(...ys) + 2);
        if (!(bx1 > bx0 && by1 > by0)) continue;
        o.save();
        path(screen); o.clip();
        o.transform(...m);
        o.drawImage(plan, bx0 * px, by0 * px, (bx1 - bx0) * px, (by1 - by0) * px, bx0, by0, bx1 - bx0, by1 - by0);
        o.restore();
      }
      o.restore();
    }
    // Without walls from the plan, the room outlines stand in, with a sharp shadow along each.
    const outlines = this._walls() && solid === undefined;
    if (outlines) {
      const len = WALL_M * SHADOW_K, [ux, uy] = this._shadowDir(), dx = len * ux, dy = len * uy;
      o.save(); union(polys, z); o.clip();
      o.beginPath();
      for (const r of f.rooms) for (let i = 0; i < r.points.length; i++) {
        const a = r.points[i], b = r.points[(i + 1) % r.points.length];
        [this._project(a[0], a[1], z), this._project(b[0], b[1], z), this._project(b[0] + dx, b[1] + dy, z), this._project(a[0] + dx, a[1] + dy, z)]
          .forEach((p, j) => (j ? o.lineTo(p[0], p[1]) : o.moveTo(p[0], p[1])));
        o.closePath();
      }
      o.fillStyle = dark ? "rgba(0,0,0,0.42)" : "rgba(0,0,0,0.22)"; o.fill();
      o.restore();
    }
    union(polys, z); o.strokeStyle = line + (solid ? "0.15)" : "0.5)"); o.lineWidth = 1; o.stroke();
    for (const r of f.rooms) {
      path(r.points.map(([x, y]) => this._project(x, y, z)));
      if (!img && !solid) { o.fillStyle = "rgba(79, 91, 213, 0.14)"; o.fill(); }
      o.strokeStyle = solid ? line + "0.12)" : "rgba(79, 91, 213, 0.75)"; o.lineWidth = solid ? 1 : 1.2; o.stroke();
    }
    // The no-go areas (a void over the hall, a stairwell) are cut right
    // through the slab.
    const holes = (f.no_go || []).map((n) => n.points);
    const punch = () => {
      if (!holes.length) return;
      o.globalCompositeOperation = "destination-out";
      o.fillStyle = "#000";
      sides(holes, z, z - SLAB_M);
      union(holes, z); o.fill();
      o.globalCompositeOperation = "source-over";
      // The hole's edge, where it runs through the slab (a no-go drawn outside every room cuts nothing and shows nothing).
      o.save(); union(polys, z); o.clip();
      for (const h of holes) { path(h.map(([x, y]) => this._project(x, y, z))); o.strokeStyle = line + "0.3)"; o.lineWidth = 0.8; o.setLineDash([3, 3]); o.stroke(); o.setLineDash([]); }
      o.restore();
    };
    // Outlines follow the rooms, so a hole cuts them too; the plan's walls stand where they were drawn.
    if (solid) { punch(); this._extrude(o, solid, z, look); }
    else {
      if (outlines) {
        o.lineWidth = 0.7;
        sides(f.rooms.map((r) => r.points), z + WALL_M, z, (lit) => (dark ? `hsla(232, 18%, ${26 + 24 * lit}%, 0.75)` : `hsla(232, 25%, ${66 + 26 * lit}%, 0.8)`), "rgba(79, 91, 213, 0.45)");
      }
      punch();
    }
    if (this.options?.labels !== false) {
      // Room names at their middle, clear of the picture above it. Less clutter, or a picked thing, names only
      // the rooms someone is in.
      o.font = `600 10px ${SANS}`; o.textAlign = "center"; o.textBaseline = "middle";
      o.letterSpacing = "1.2px";
      for (const r of f.rooms) {
        if (!r.name || r.points.length < 3 || ((this.options.calm || this.focus) && !occupied.has(r))) continue;
        const [cx, cy] = centroid(r.points);
        const [sx, sy] = this._project(cx, cy, z);
        const text = r.name.toUpperCase(), w = o.measureText(text).width + 12;
        o.fillStyle = dark ? "rgba(8,10,16,0.72)" : "rgba(251,246,234,0.85)";
        o.fillRect(sx - w / 2, sy + 7, w, 17);
        o.fillStyle = dark ? "#dfe5f5" : "#2c1f10";
        o.fillText(text, sx, sy + 16);
      }
      o.letterSpacing = "0px";
    }
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(off, 0, 0); ctx.restore();
    // The floor's name on its near corner, when there is more than one
    // slab to tell apart: on its own, the floor is named in the toolbar.
    if (lone || this.options?.labels === false) return;
    const corner = polys.flat().map(([x, y]) => this._project(x, y, z)).reduce((a, b) => (b[1] > a[1] ? b : a));
    ctx.font = "600 12px system-ui, sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "top";
    ctx.fillStyle = line + "0.85)";
    ctx.fillText(f.name + (f.registered ? "" : " (not lined up)"), corner[0] + 6, corner[1] + 4);
  }

  /** The plan's walls, windows and garage doors, stood up to the cut: sides far to near, then the tops. */
  _extrude(o, solid, z, look) {
    const faces = [];
    for (const [kind, set] of [["wall", solid.walls], ["glass", solid.glass], ["door", solid.doors]])
      for (const ring of set) for (let i = 0; i < ring.length; i++) {
        const a = ring[i], b = ring[(i + 1) % ring.length];
        faces.push([this._eye((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, z)[2], kind, a, b]);
      }
    faces.sort((p, q) => p[0] - q[0]);
    const at = (pt, up) => this._project(pt[0], pt[1], z + up);
    const path = (pts) => pts.forEach(([x, y], i) => (i ? o.lineTo(x, y) : o.moveTo(x, y)));
    for (const [, kind, a, b] of faces) {
      const p = at(a, 0), q = at(b, 0);
      o.beginPath(); path([p, q, at(b, CUT_M), at(a, CUT_M)]); o.closePath();
      o.fillStyle = kind === "glass" ? look.glass : shade(kind === "door" ? look.door : look.wall, this._lit(p, q));
      o.fill();
      // A hairline of its own colour closes the seam to the next face.
      if (kind !== "glass") { o.strokeStyle = o.fillStyle; o.lineWidth = 0.6; o.stroke(); }
      if (kind === "door") for (const up of [CUT_M / 3, (2 * CUT_M) / 3]) {
        o.beginPath(); path([at(a, up), at(b, up)]); o.strokeStyle = look.slat; o.lineWidth = 1; o.stroke();
      }
    }
    for (const [set, fill] of [[solid.walls, look.top], [solid.glass, look.glassTop], [solid.doors, look.doorTop]]) {
      o.beginPath();
      for (const ring of set) { path(ring.map((p) => at(p, CUT_M))); o.closePath(); }
      o.fillStyle = fill; o.fill("evenodd");
    }
  }

  /** Which way, in house metres, a shadow falls on a floor: down and right
   * on the screen, so it swings round with the house as it is turned. */
  _shadowDir() {
    const a = this._view.yaw * DEG, ca = Math.cos(a), sa = Math.sin(a);
    return [(ca + sa) * Math.SQRT1_2, (ca - sa) * Math.SQRT1_2];
  }

  /** How lit a vertical face along the screen segment p-q is, 0..1: faces
   * square to the light are bright, those along it dark. */
  _lit(p, q) {
    const dx = q[0] - p[0], dy = q[1] - p[1], n = Math.hypot(dx, dy) || 1;
    return Math.abs((-dy / n) * LIGHT[0] + (dx / n) * LIGHT[1]);
  }

  /** The floor's footprint in house metres: its rooms, or, with none drawn,
   * the plan's edge. */
  _footprint(f, frame) {
    if (f.rooms.length) return f.rooms.map((r) => r.points);
    const outline = this._outline(f, frame);
    return outline ? [outline] : [];
  }

  _stem(ctx, x, y, z, h, line) {
    const [fx, fy] = this._project(x, y, z), [sx, sy] = this._project(x, y, z + h);
    ctx.beginPath(); ctx.moveTo(fx, fy); ctx.lineTo(sx, sy);
    ctx.strokeStyle = line + "0.35)"; ctx.lineWidth = 1; ctx.stroke();
  }

  /** Proxy mount heights by entity id, from the layout's receivers. */
  _proxyHeights(floorName) {
    const f = (this.data?.layout?.floor || []).find((x) => x.name === floorName);
    const out = new Map();
    for (const r of f?.receivers || []) if (Number.isFinite(r.height)) out.set(r.entity_id, r.height);
    return out;
  }

  // --- interaction --------------------------------------------------------------------

  _local(e) { const r = this._canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }

  _down(e) {
    try { this._canvas.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
    this._pointers.set(e.pointerId, this._local(e));
    this._startGesture();
  }

  _startGesture() {
    const pts = [...this._pointers.values()];
    if (!pts.length) { this._drag = null; return; }
    if (pts.length >= 2) {
      const [a, b] = pts;
      this._pinched = true;   // until every finger is up: lifting the last one is not a tap
      this._drag = { pinch: true, view: { ...this._view }, mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, dist: Math.hypot(a.x - b.x, a.y - b.y) };
      return;
    }
    this._drag = { start: pts[0], view: { ...this._view }, moved: !!this._pinched };
  }

  _move(e) {
    if (!this._pointers.has(e.pointerId) || !this._drag) return;
    const p = this._local(e), d = this._drag;
    this._pointers.set(e.pointerId, p);
    if (d.pinch) {
      const [a, b] = [...this._pointers.values()];
      if (!b) return;
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, dist = Math.hypot(a.x - b.x, a.y - b.y);
      const k = Math.max(MIN_K, Math.min(MAX_K, d.view.k * dist / Math.max(d.dist, 1))), s = k / d.view.k;
      this._view = { ...d.view, k, ox: mid.x - (d.mid.x - d.view.ox) * s, oy: mid.y - (d.mid.y - d.view.oy) * s };
      this._draw();
      return;
    }
    const dx = p.x - d.start.x, dy = p.y - d.start.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (e.shiftKey || e.buttons === 2) {
      // Shift-drag (or the right button) moves the picture.
      this._view = { ...this._view, ox: d.view.ox + dx, oy: d.view.oy + dy };
    } else {
      // A plain drag turns and tilts: dragging right swings the near side
      // to the right, as if pushed.
      this._view = this._about(d.view, { yaw: d.view.yaw - dx * 0.4, pitch: Math.max(10, Math.min(85, d.view.pitch - dy * 0.3)) });
    }
    this._draw();
  }

  _up(e, cancelled = false) {
    const d = this._drag;
    this._pointers.delete(e.pointerId);
    if (!cancelled && d && !d.pinch && !d.moved) this._click(this._local(e));
    if (!this._pointers.size) this._pinched = false;
    this._startGesture();
  }

  /** The dot under the pointer; the one on top was drawn last. A floor above hides the part of it that it covers. */
  _hitAt(p) {
    return [...this._hits].reverse().find((h) => Math.hypot(h.x - p.x, h.y - p.y) <= h.r && !h.under.some(([f, frame, z]) => this._covered(f, frame, z, p)));
  }

  _click(p) {
    const hit = this._hitAt(p);
    // A tap on no one, with no one picked, is a tap on a floor.
    if (!hit && !this.focus && this._all()) { this.dispatchEvent(new CustomEvent("floor-tapped", { detail: this._floorAt(p) })); return; }
    this.focus = hit && hit.ent !== this.focus ? hit.ent : null;
    this.dispatchEvent(new CustomEvent("thing-selected", { detail: this.focus }));
  }

  _wheel(e) {
    e.preventDefault();
    const p = this._local(e);
    this._zoomAt(p, this._view.k * Math.exp(-e.deltaY * 0.002));
  }

  _zoomAt(p, k) {
    const v = this._view, k2 = Math.max(MIN_K, Math.min(MAX_K, k)), s = k2 / v.k;
    this._view = { ...v, k: k2, ox: p.x - (p.x - v.ox) * s, oy: p.y - (p.y - v.oy) * s };
    this._draw();
  }

  _zoomBy(f) {
    const r = this._canvas.getBoundingClientRect();
    this._zoomAt({ x: r.width / 2, y: r.height / 2 }, this._view.k * f);
  }

  _turn(deg) { this._view = this._about(this._view, { yaw: this._view.yaw + deg }); this._draw(); }
  _tilt(deg) { this._view = this._about(this._view, { pitch: Math.max(10, Math.min(85, this._view.pitch + deg)) }); this._draw(); }

  /** ``view`` with ``change`` (a yaw and/or pitch) applied about the middle
   * of the house: the view turns, then moves so the middle stays where it was
   * on the screen, rather than swinging about the plan's corner. */
  _about(view, change) {
    const [mx, my, mz] = this._middle();
    const saved = this._view;
    this._view = view;
    const [bx, by] = this._project(mx, my, mz);
    this._view = { ...view, ...change };
    const [ax, ay] = this._project(mx, my, mz);
    const out = { ...this._view, ox: this._view.ox + bx - ax, oy: this._view.oy + by - ay };
    this._view = saved;
    return out;
  }

  /** The middle of what is drawn, in house metres, halfway up it. */
  _middle() {
    const frames = this._geo?.frames || {};
    const pts = [], zs = [];
    for (const f of this._floors()) {
      const frame = frames[f.name];
      if (!frame) continue;
      zs.push(this._z(f));
      for (const [x, y] of this._footprint(f, frame).flat()) pts.push([x, y]);
    }
    if (!pts.length) return [0, 0, 0];
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, (Math.min(...zs) + Math.max(...zs)) / 2];
  }

  /** The view that shows all that is drawn: the projected corners fill the page. */
  fit() { this._fit(); }
  _fit() {
    const geo = this._geo, rect = this._canvas?.getBoundingClientRect();
    // Nothing to fit yet (no geometry, a hidden stage, a roomless floor whose
    // plan is still loading): the next resize or plan tries again.
    this._fitted = false;
    if (!geo || !rect?.width) return;
    const frames = geo.frames || {};
    const pts = [];
    for (const f of this._floors()) {
      const frame = frames[f.name];
      if (!frame) continue;
      const z = this._z(f);
      for (const [x, y] of this._footprint(f, frame).flat()) pts.push([x, y, z - SLAB_M], [x, y, z + 2]);
    }
    if (!pts.length) return;
    const v = { ...this._view, k: 1, ox: 0, oy: 0 };
    const saved = this._view; this._view = v;
    const ss = pts.map(([x, y, z]) => this._project(x, y, z));
    this._view = saved;
    const xs = ss.map((s) => s[0]), ys = ss.map((s) => s[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const k = Math.max(MIN_K, Math.min(MAX_K, Math.min((rect.width * 0.86) / Math.max(x1 - x0, 1), (rect.height * 0.8) / Math.max(y1 - y0, 1))));
    this._view = { ...this._view, k, ox: rect.width / 2 - ((x0 + x1) / 2) * k, oy: rect.height / 2 - ((y0 + y1) / 2) * k };
    this._fitted = true;
    this._size = [this._canvas.clientWidth, this._canvas.clientHeight];   // fitted to this size: not to be moved for it again
    this._draw();
  }

  render() {
    const geo = this._geo, floors = this._floors();
    const unregistered = floors.filter((f) => !f.registered).map((f) => f.name);
    return html`
      <div class="stage">
        <canvas @pointerdown=${(e) => this._down(e)} @pointermove=${(e) => this._move(e)} @pointerup=${(e) => this._up(e)}
                @pointercancel=${(e) => this._up(e, true)} @wheel=${(e) => this._wheel(e)} @contextmenu=${(e) => e.preventDefault()}></canvas>
        ${!geo ? html`<div class="note">Loading…</div>`
          : !floors.length ? html`<div class="note">No floors yet: draw one in Edit.</div>`
          : unregistered.length && floors.length > 1 ? html`<div class="note">${unregistered.join(", ")} ${unregistered.length === 1 ? "is" : "are"} not lined up with the other floors (Edit → Anchor), so ${unregistered.length === 1 ? "it is" : "they are"} drawn on ${unregistered.length === 1 ? "its" : "their"} own frame.</div>`
          : nothing}
        <div class="hint">Drag to turn and tilt · shift-drag to move · wheel to zoom · click someone to pick them out</div>
        <div class="zoom">
          <button class="wide" title="Turn left: the near side swings to the left" aria-label="Turn left" @click=${() => this._turn(15)}><ha-icon icon="mdi:rotate-left"></ha-icon></button>
          <button class="wide" title="Turn right: the near side swings to the right" aria-label="Turn right" @click=${() => this._turn(-15)}><ha-icon icon="mdi:rotate-right"></ha-icon></button>
          <button class="wide" title="Tilt up (more plan)" aria-label="Tilt up" @click=${() => this._tilt(-10)}><ha-icon icon="mdi:angle-acute"></ha-icon></button>
          <button class="wide" title="Tilt down (more side)" aria-label="Tilt down" @click=${() => this._tilt(10)}><ha-icon icon="mdi:angle-obtuse"></ha-icon></button>
          <button title=${this._all() ? "Show the whole house" : "Fit the whole floor into view"} aria-label="Fit into view" @click=${() => this._fit()}><ha-icon icon="mdi:fit-to-screen-outline"></ha-icon></button>
          <button class="wide" title="Zoom in" aria-label="Zoom in" @click=${() => this._zoomBy(1.4)}><ha-icon icon="mdi:plus"></ha-icon></button>
          <button class="wide" title="Zoom out" aria-label="Zoom out" @click=${() => this._zoomBy(1 / 1.4)}><ha-icon icon="mdi:minus"></ha-icon></button>
        </div>
      </div>`;
  }

  static styles = [sharedStyles, css`
    /* The host sets where the buttons and the note go, clear of its own
     * toolbar and its floating list (--pitterpatter-stack-*). */
    :host { display: block; height: 100%; }
    .stage { position: relative; width: 100%; height: 100%; overflow: hidden; }
    canvas { position: absolute; inset: 0; width: 100%; height: 100%; touch-action: none; cursor: grab; }
    .note { position: absolute; left: 10px; top: var(--pitterpatter-stack-note-top, 10px); max-width: min(380px, calc(100% - 20px)); padding: 8px 10px; border-radius: 10px;
      background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0,0,0,0.25)); font-size: 13px; }
    .hint { position: absolute; left: 10px; bottom: 8px; font-size: 11px; color: var(--secondary-text-color); pointer-events: none; }
    .zoom { position: absolute; right: var(--pitterpatter-stack-zoom-right, 10px); bottom: var(--pitterpatter-stack-zoom-bottom, 10px); display: flex; gap: 2px; padding: 4px; border-radius: 12px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0,0,0,0.25)); }
    .zoom button { display: flex; align-items: center; justify-content: center; width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: var(--primary-text-color); cursor: pointer; }
    @media (max-width: 600px) { .hint { display: none; } }
    /* A phone turns, tilts and zooms with fingers: only Fit has no gesture. */
    @media (max-width: 720px) { .zoom button.wide { display: none; } }
  `];
}

if (!customElements.get("pitterpatter-stack")) customElements.define("pitterpatter-stack", PitterPatterStack);

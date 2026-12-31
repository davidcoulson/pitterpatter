/**
 * The "Footsteps" mark, a shoe print and a paw print. The header draws it, the sidebar takes it in one colour
 * (`pitterpatter:mark`), and tools/brand/brand.mjs makes the brand images from it.
 */
// An ellipse as path data, so a sidebar icon can be one path string.
const oval = (cx, cy, rx, ry, deg) => {
  const t = deg * Math.PI / 180, dx = -ry * Math.sin(t), dy = ry * Math.cos(t);
  const n = (v) => +v.toFixed(2);
  return `M${n(cx + dx)} ${n(cy + dy)}A${rx} ${ry} ${deg} 1 0 ${n(cx - dx)} ${n(cy - dy)}A${rx} ${ry} ${deg} 1 0 ${n(cx + dx)} ${n(cy + dy)}Z`;
};
const PAW = oval(-48, -16, 15, 20, -28) + oval(-17, -44, 16, 23, -8) + oval(19, -44, 16, 23, 8) + oval(50, -15, 15, 20, 28)
  + "M0-12c22 0 44 33 44 49 0 20-22 19-44 12-22 7-44 8-44-12 0-16 22-49 44-49z";
const SHOE = "M0-80c28 0 40 28 37 54-2 20-8 36-13 45-12 7-36 7-48 0-6-11-12-27-13-45-2-28 9-54 37-54z"
  + "M-23 34c13-6 33-6 46 0 2 26-6 44-23 44s-25-18-23-44z";

// Path data moved, turned and scaled: a sidebar icon is path data only, with no transform. It reads just the
// commands these shapes use: M and A absolute, c and s relative, z.
const place = (d, tx, ty, deg, k = 1) => {
  const t = deg * Math.PI / 180, cos = k * Math.cos(t), sin = k * Math.sin(t);
  const n = (v) => +v.toFixed(2);
  const turn = (x, y) => [x * cos - y * sin, x * sin + y * cos];
  const move = (x, y) => { const [a, b] = turn(x, y); return [n(a + tx), n(b + ty)]; };
  return d.replace(/([MAcs])([^MAcszZ]+)/g, (_, cmd, args) => {
    const v = args.match(/-?(\d+\.?\d*|\.\d+)/g).map(Number);
    if (cmd === "M") return `M${move(v[0], v[1]).join(" ")}`;
    if (cmd === "A") return `A${[n(v[0] * k), n(v[1] * k), n(v[2] + deg), v[3], v[4], ...move(v[5], v[6])].join(" ")}`;
    return cmd + v.flatMap((x, i) => (i % 2 ? [] : turn(x, v[i + 1]).map(n))).join(" ");
  });
};
const SHOE_AT = place(SHOE, 70, 172, -18);
const PAW_AT = place(PAW, 172, 88, 18, 1.02);

export const MARK_VIEWBOX = "16.5 16.25 231.25 231.25";
export const markShapes = (ink, paw = ink) => `<path fill="${ink}" d="${SHOE_AT}"/><path fill="${paw}" d="${PAW_AT}"/>`;
export const MARK_ICON = { path: SHOE_AT + PAW_AT, viewBox: MARK_VIEWBOX };

if (globalThis.window) {
  (window.customIcons ??= {}).pitterpatter = { getIcon: async () => MARK_ICON };
}

/**
 * The "Footsteps" mark, a shoe print and a paw print. The header draws it, the sidebar takes the paw alone
 * (`pitterpatter:paw`, the whole mark is soft at 24 px), and tools/brand/brand.mjs makes the brand images from it.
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

export const PAW_ICON = { path: PAW, viewBox: "-66 -72 133 133" };
export const MARK_VIEWBOX = "16.5 16.25 231.25 231.25";
export const markShapes = (ink, paw = ink) =>
  `<path fill="${ink}" transform="translate(70 172) rotate(-18)" d="${SHOE}"/><path fill="${paw}" transform="translate(172 88) rotate(18) scale(1.02)" d="${PAW}"/>`;

if (globalThis.window) {
  (window.customIcons ??= {}).pitterpatter = { getIcon: async () => PAW_ICON };
}

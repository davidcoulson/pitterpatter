// Every brand image, from the shapes the panel draws.  NODE_PATH=<dir with playwright> node tools/brand/brand.mjs
// Needs the network once, for Fredoka (the wordmark).
import { createRequire } from "node:module";
import { copyFileSync, readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const root = fileURLToPath(new URL("../../", import.meta.url));
const core = `${root}custom_components/pitterpatter/`;
const src = readFileSync(`${core}frontend/pitterpatter-icons.js`, "utf8");
const { markShapes, MARK_VIEWBOX } = await import(`data:text/javascript,${encodeURIComponent(src)}`);

const THEMES = {
  "": { ink: "#1f2a44", paw: "#e2604c", patter: "#c4432f" },
  dark_: { ink: "#e8ebf4", paw: "#ff7d68", patter: "#ff8d79" },
};
const mark = (t, size) => `<svg viewBox="${MARK_VIEWBOX}" width="${size}" height="${size}">${markShapes(t.ink, t.paw)}</svg>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 600 } });
await page.setContent(`<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fredoka:wght@600&display=swap">
  <style>html,body{margin:0;background:transparent}svg{display:block}
  .logo{display:inline-flex;align-items:center;font-family:Fredoka;font-weight:600;white-space:nowrap}</style><div id="box"></div>`, { waitUntil: "networkidle" });
if (!(await page.evaluate(async () => (await document.fonts.load("600 100px Fredoka")).length))) throw new Error("Fredoka did not load");

async function shot(html, path) {
  await page.evaluate((h) => { document.getElementById("box").innerHTML = h; }, html);
  await page.locator("#box > *").screenshot({ path, omitBackground: true });
}
for (const [prefix, t] of Object.entries(THEMES)) {
  for (const [x, k] of [["", 1], ["@2x", 2]]) {
    await shot(mark(t, 256 * k), `${core}brand/${prefix}icon${x}.png`);
    // Home Assistant wants a logo's shortest side 128 to 256, and 256 to 512 at @2x.
    const h = 128 * k;
    await shot(`<div class="logo" style="height:${h}px;font-size:${h * 0.54}px">${mark(t, h)}<b style="padding:0 ${h * 0.04}px 0 ${h * 0.1}px">` +
      `<span style="color:${t.ink}">Pitter</span><span style="color:${t.patter}">Patter</span></b></div>`, `${core}brand/${prefix}logo${x}.png`);
  }
}
await browser.close();

for (const name of ["icon.png", "icon@2x.png", "logo.png"]) copyFileSync(`${core}brand/${name}`, `${root}img/${name}`);
for (const addon of readdirSync(`${root}addons`)) {
  for (const name of readdirSync(`${core}brand`)) copyFileSync(`${core}brand/${name}`, `${root}addons/${addon}/custom_components/${addon}/brand/${name}`);
}

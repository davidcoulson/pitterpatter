import { test } from "node:test";
import assert from "node:assert/strict";

test("the sidebar's icon set gives the paw, and leaves other sets alone", async () => {
  globalThis.window = { customIcons: { other: 1 } };
  const { PAW_ICON } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-icons.js");
  assert.equal(window.customIcons.other, 1);
  assert.equal(await window.customIcons.pitterpatter.getIcon("paw"), PAW_ICON);
  assert.match(PAW_ICON.path, /^M[-\d. AMZCcaz]+$/i);
  delete globalThis.window;
});

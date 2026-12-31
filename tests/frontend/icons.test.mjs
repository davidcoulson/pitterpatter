import { test } from "node:test";
import assert from "node:assert/strict";

test("the sidebar's icon set gives the shoe and paw, and leaves other sets alone", async () => {
  globalThis.window = { customIcons: { other: 1 } };
  const { MARK_ICON } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-icons.js");
  assert.equal(window.customIcons.other, 1);
  assert.equal(await window.customIcons.pitterpatter.getIcon("mark"), MARK_ICON);
  assert.match(MARK_ICON.path, /^M[-\d. AMZCcsaz]+$/i);
  // the shoe's top point, moved and turned by hand: (0, -80) by -18 degrees, then to (70, 172)
  assert.ok(MARK_ICON.path.startsWith("M45.28 95.91c") || MARK_ICON.path.startsWith("M45.28 95.92c"));
  delete globalThis.window;
});

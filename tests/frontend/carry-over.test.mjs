// What the browser saved under the old name, Sextant, is read under the new one. Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { carryOverSaved, expertFrom } from "../../custom_components/pitterpatter/frontend/pitterpatter-saved.js";

const storage = (items) => ({
  items, get length() { return Object.keys(items).length; }, key: (i) => Object.keys(items)[i] ?? null,
  getItem: (k) => (k in items ? items[k] : null), setItem: (k, v) => { items[k] = String(v); }, removeItem: (k) => { delete items[k]; },
});

test("each saved choice is copied once, and never over a newer one", () => {
  const s = storage({ "sextant.mode": "live", "sextant.live.options": "{}", "pitterpatter.live.options": "{\"a\":1}", "other.key": "x", "sextantish": "y" });
  carryOverSaved(() => s);
  assert.deepEqual(s.items, { "sextant.mode": "live", "sextant.live.options": "{}", "pitterpatter.live.options": "{\"a\":1}", "other.key": "x",
    "sextantish": "y", "pitterpatter.mode": "live", "pitterpatter.carriedOver": "1" });
});

test("a choice reset afterwards does not come back at the next visit", () => {
  const s = storage({ "sextant.detail.height": "300" });
  carryOverSaved(() => s);
  s.removeItem("pitterpatter.detail.height");
  carryOverSaved(() => s);
  assert.equal(s.getItem("pitterpatter.detail.height"), null);
});

test("a browser that refuses storage is no error", () => {
  carryOverSaved(() => { throw new Error("SecurityError"); });      // some throw on the very access
  carryOverSaved(() => ({ get length() { throw new Error("blocked"); } }));
  carryOverSaved(() => undefined);
});

test("Expert is the old name's choice until one is made under the new", async () => {
  const hass = (saved) => ({ callWS: async ({ key }) => ({ value: saved[key] ?? null }) });
  assert.equal(await expertFrom(hass({ "sextant.expert": true })), true);
  assert.equal(await expertFrom(hass({ "sextant.expert": true, "pitterpatter.expert": false })), false);
  assert.equal(await expertFrom(hass({ "pitterpatter.expert": true })), true);
  assert.equal(await expertFrom(hass({})), false);
  assert.equal(await expertFrom({ callWS: async () => { throw new Error("no"); } }), false);
});

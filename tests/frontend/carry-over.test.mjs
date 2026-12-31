// What the browser saved under the old name, Sextant, is read under the new one. Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { carryOverSaved } from "../../custom_components/pitterpatter/frontend/pitterpatter-saved.js";

const storage = (items) => ({
  items, get length() { return Object.keys(items).length; }, key: (i) => Object.keys(items)[i] ?? null,
  getItem: (k) => (k in items ? items[k] : null), setItem: (k, v) => { items[k] = String(v); },
});

test("each saved choice is copied once, and never over a newer one", () => {
  const s = storage({ "sextant.mode": "live", "sextant.live.options": "{}", "pitterpatter.live.options": "{\"a\":1}", "other.key": "x", "sextantish": "y" });
  carryOverSaved(s);
  assert.deepEqual(s.items, { "sextant.mode": "live", "sextant.live.options": "{}", "pitterpatter.live.options": "{\"a\":1}", "other.key": "x",
    "sextantish": "y", "pitterpatter.mode": "live" });
});

test("a browser that refuses storage is no error", () => {
  carryOverSaved({ get length() { throw new Error("blocked"); } });
  carryOverSaved(undefined);
});

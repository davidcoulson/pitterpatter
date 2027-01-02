// What can be thrown by a websocket call, as text; and the history sheet's one more try. node --test
import { test, mock } from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
const defined = {};
globalThis.HTMLElement = class { attachShadow() { return { appendChild() {} }; } dispatchEvent() {} };
globalThis.customElements = { get: (n) => defined[n], define: (n, c) => { defined[n] = c; }, whenDefined: () => new Promise(() => {}) };
globalThis.window = Object.assign(globalThis.window ?? {}, { customCards: [], addEventListener() {}, removeEventListener() {} });
globalThis.document = { createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub, addEventListener() {}, removeEventListener() {}, head: stub, body: stub };
const { said, connectionLost } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-addons.js");
await import("../../custom_components/pitterpatter/frontend/pitterpatter-history.js");

const dropped = { type: "result", success: false, error: { code: 3, message: "Connection lost" } };

test("said() reads every shape Home Assistant throws", () => {
  assert.equal(said(dropped), "Connection lost");
  assert.equal(said(3), "the connection to Home Assistant was lost");
  assert.equal(said({ code: "unknown_error", message: "boom" }), "boom");
  assert.equal(said({ code: "timeout" }), "timeout");
  assert.equal(said({ error: "Response error: 500", body: { message: "no" } }), "no");
  assert.equal(said(new Error("x")), "x");
  for (const text of ["y", "3", "constructor"]) assert.equal(said(text), text);
  for (const odd of [{}, null, undefined]) assert.equal(said(odd), "an unknown error");
  assert.ok(connectionLost(3) && connectionLost(dropped));
  assert.ok(!connectionLost({ code: "unknown_error" }) && !connectionLost(new Error("x")));
});

const hass = (fail) => {
  let asked = 0;
  return { asked: () => asked, states: {}, async callWS(msg) {
    if (msg.type !== "history/history_during_period") return {};
    if (asked++ < fail) throw dropped;
    return {};
  } };
};

test("the history sheet asks once more when the connection dropped, and only once", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    for (const [fail, error] of [[1, undefined], [2, "Connection lost"]]) {
      const el = new (defined["pitterpatter-history"])();
      el.hass = { ...hass(fail) };
      el.hass.states = { "sensor.kitchen": {} };
      el.layout = { floor: [{ name: "G", zones: [{ entity_id: "Kitchen", mode_entity: "input_select.m" }] }] };
      const done = el.open({ kind: "room", room: "Kitchen", floor: "G" });
      for (let i = 0; i < 20; i++) { await null; mock.timers.tick(5000); }
      await done;
      assert.equal(el._hist.error, error);
    }
  } finally { mock.timers.reset(); }
});

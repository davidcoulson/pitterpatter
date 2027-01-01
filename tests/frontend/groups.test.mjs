// Who the Live page shows (pitterpatter-groups.js beings). Run: node --test tests/frontend
import { test } from "node:test";
import assert from "node:assert/strict";
import { beings, face, mayLocate } from "../../custom_components/pitterpatter/frontend/pitterpatter-groups.js";

const row = (ent, zone, extra = {}) => ({ ent, floor: "Ground", zone, ...extra });
const layout = {
  thing_owners: { alex_phone: "person.alex", alex_watch: "person.alex", alex_tablet: "person.alex", olive_tag: "person.olive" },
  thing_classes: { alex_phone: "phone", alex_watch: "watch", olive_tag: "cat" }, thing_colors: { alex_watch: "#112233" }, thing_locates_owner: { alex_bag: false },
};
const rows = [row("alex_phone", "Kitchen"), row("alex_watch", "Kitchen"), row("alex_tablet", "Study"), row("olive_tag", "Hall"), row("wallet", "Hall")];
const ents = (b) => b.list.map((p) => p.ent);

test("one entry per person or pet, and one per thing nobody owns", () => {
  const got = beings(rows, layout, undefined);
  assert.deepEqual(got.map((b) => [b.person, ents(b)]), [["person.alex", ["alex_phone", "alex_watch", "alex_tablet"]], ["person.olive", ["olive_tag"]], [null, ["wallet"]]]);
  assert.equal(got[0].lead.ent, "alex_watch", "without a location sensor: the watch");
  assert.deepEqual([...got[0].apart], ["alex_tablet"], "only the thing in another room");
});

test("the location sensor's own thing leads; an away or quiet one does not", () => {
  const hass = { states: { "sensor.alex_pitterpatter_person_location": { attributes: { via: "alex_tablet" } } } };
  const tablet = { ...layout, thing_locates_owner: { alex_tablet: true } };
  const [alex] = beings(rows, tablet, hass);
  assert.equal(alex.lead.ent, "alex_tablet");
  assert.equal(beings(rows, layout, hass)[0].lead.ent, "alex_watch", "a via that may not locate its owner does not lead");
  assert.equal(beings(rows, tablet, hass, (p) => p.ent === "alex_tablet")[0].lead.ent, "alex_watch", "nor a quiet one");
  assert.deepEqual([...alex.apart], ["alex_phone", "alex_watch"]);
  const quiet = beings(rows, layout, undefined, (p) => p.ent === "alex_watch");
  assert.equal(quiet[0].lead.ent, "alex_phone");
  const away = beings([row("alex_watch", "Hall", { away: true }), row("alex_phone", "Kitchen")], layout, undefined);
  assert.equal(away[0].lead.ent, "alex_phone");
  assert.equal(away[0].apart.size, 0, "an away thing has no marker");
});

test("a locked watch, a charging phone and a bag do not say where their owner is", () => {
  const own = { ...layout, thing_owners: { alex_phone: "person.alex", alex_watch: "person.alex", alex_bag: "person.alex" },
    thing_charging_entity: { alex_phone: "sensor.charge" } };
  const mine = [row("alex_bag", "Hall"), row("alex_phone", "Bedroom"), row("alex_watch", "Study")];
  const states = (watches, charge) => ({ states: { "sensor.alex_pitterpatter_person_location": { attributes: { watches, via: "alex_watch" } }, "sensor.charge": { state: charge } } });
  assert.equal(beings(mine, own, states({ alex_watch: false }, "off"))[0].lead.ent, "alex_phone");
  assert.equal(beings(mine, own, states({ alex_watch: true }, "Charging"))[0].lead.ent, "alex_watch");
  const none = beings(mine, own, states({ alex_watch: false }, "Charging"));
  assert.deepEqual(none.map((b) => [b.person, b.of, b.lead.ent]), [[null, "person.alex", "alex_bag"], [null, "person.alex", "alex_phone"], [null, "person.alex", "alex_watch"]]);
});

test("a screen in use does not lift a laptop or tablet off its charger, as a phone's use does", () => {
  const own = { thing_owners: { alex_tablet: "person.alex", alex_phone: "person.alex" }, thing_classes: { alex_tablet: "tablet", alex_phone: "phone" },
    thing_locates_owner: { alex_tablet: true }, thing_charging_entity: { alex_tablet: "sensor.a", alex_phone: "sensor.b" } };
  const h = { states: { "sensor.a": { state: "charging" }, "sensor.b": { state: "charging" },
    "sensor.alex_pitterpatter_person_location": { attributes: { screens: { alex_tablet: true }, phones: { alex_phone: true } } } } };
  assert.equal(mayLocate("alex_tablet", "person.alex", own, h), false);
  assert.equal(mayLocate("alex_phone", "person.alex", own, h), true);
});

test("a face: the person's name, any colour picked for their things, and whether a pet", () => {
  const [alex, olive] = beings(rows, layout, undefined);
  assert.deepEqual(face(alex, layout, { states: { "person.alex": { attributes: { friendly_name: "Alex" } } } }), { name: "Alex", picture: null, pet: false, color: "#112233" });
  assert.equal(face(olive, layout, undefined).pet, true);
});

test("a pet's battery badge: icon by the nearest ten, tone by band", async () => {
  const { petBattery } = await import("../../custom_components/pitterpatter/frontend/pitterpatter-groups.js");
  assert.deepEqual(petBattery(null), { icon: "mdi:battery-unknown", tone: "none" });
  assert.deepEqual(petBattery(100), { icon: "mdi:battery", tone: "ok" });
  assert.deepEqual(petBattery(51), { icon: "mdi:battery-50", tone: "ok" });
  assert.deepEqual(petBattery(50), { icon: "mdi:battery-50", tone: "mid" });
  assert.deepEqual(petBattery(31), { icon: "mdi:battery-30", tone: "mid" });
  assert.deepEqual(petBattery(30), { icon: "mdi:battery-30", tone: "low" });
  assert.deepEqual(petBattery(16), { icon: "mdi:battery-20", tone: "low" });
  assert.deepEqual(petBattery(15), { icon: "mdi:battery-20", tone: "crit" });
  assert.deepEqual(petBattery(3), { icon: "mdi:battery-outline", tone: "crit" });
});

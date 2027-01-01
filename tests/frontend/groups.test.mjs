// Who the Live page shows (pitterpatter-groups.js beings). Run: node --test tests/frontend
import { test } from "node:test";
import assert from "node:assert/strict";
import { beings, face } from "../../custom_components/pitterpatter/frontend/pitterpatter-groups.js";

const row = (ent, zone, extra = {}) => ({ ent, floor: "Ground", zone, ...extra });
const layout = {
  thing_owners: { alex_phone: "person.alex", alex_watch: "person.alex", alex_tablet: "person.alex", olive_tag: "person.olive" },
  thing_classes: { alex_phone: "phone", alex_watch: "watch", olive_tag: "cat" }, thing_colors: { alex_watch: "#112233" },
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
  const [alex] = beings(rows, layout, hass);
  assert.equal(alex.lead.ent, "alex_tablet");
  assert.deepEqual([...alex.apart], ["alex_phone", "alex_watch"]);
  const quiet = beings(rows, layout, undefined, (p) => p.ent === "alex_watch");
  assert.equal(quiet[0].lead.ent, "alex_phone");
  const away = beings([row("alex_watch", "Hall", { away: true }), row("alex_phone", "Kitchen")], layout, undefined);
  assert.equal(away[0].lead.ent, "alex_phone");
  assert.equal(away[0].apart.size, 0, "an away thing has no marker");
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

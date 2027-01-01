/** Who the Live page shows: one entry per person or pet (thing_owners) and one
 * per thing nobody owns. Pure. */
export const PET_CLASSES = ["cat", "dog", "paw"];
const LEAD_CLASSES = ["watch", "phone"];
// Mirrors persons.LOCATES_BY_DEFAULT: classes whose place is their owner's place.
export const LOCATES_BY_DEFAULT = new Set(["watch", "phone", "person", "man", "woman", "child", "cat", "dog", "paw"]);

/** The person's or pet's location sensor (People and Pets add-ons), if any. */
export const locationOf = (hass, person) => {
  const slug = person.slice(7);
  return hass?.states?.[`sensor.${slug}_pitterpatter_person_location`] || hass?.states?.[`sensor.${slug}_pitterpatter_pet_location`];
};

/** Whether a thing may say where its owner is, by the backend's rules (persons.locates_owner and pick): its own
 * setting or its class, not a locked watch, and not on its charger unless worn, or a phone in use.
 * A laptop's or tablet's screen in use is shown only (a.screens), so it is no reason here. */
export function mayLocate(ent, person, layout, hass) {
  const own = layout?.thing_locates_owner?.[ent];
  if (!(typeof own === "boolean" ? own : LOCATES_BY_DEFAULT.has(layout?.thing_classes?.[ent]))) return false;
  const a = locationOf(hass, person)?.attributes;
  if (a?.watches?.[ent] === false) return false;
  const said = a?.considered?.find((c) => c.thing === ent);
  if (a?.watches?.[ent] || a?.phones?.[ent] || said?.worn || said?.in_use) return true;
  const charger = hass?.states?.[layout?.thing_charging_entity?.[ent]]?.state;
  return !said?.on_charger && !["charging", "on"].includes(String(charger).trim().toLowerCase());
}

/** rows: {ent, floor, zone, away, updated}. Returns [{person, list, lead, apart}]:
 * ``lead`` is the thing they are shown as (one that may locate them: heard before quiet before away, then the one
 * their location is read from, watch and phone first), ``apart`` the things heard in another room than that.
 * ``person`` is null for a thing nobody owns, and for each thing of an owner none of whose things may locate
 * them: ``of`` then names the owner. */
export function beings(rows, layout, hass, quiet = () => false) {
  const owners = layout?.thing_owners || {}, classes = layout?.thing_classes || {};
  const groups = new Map();
  for (const p of rows) {
    const owner = owners[p.ent];
    const person = typeof owner === "string" && owner.startsWith("person.") ? owner : null;
    const key = person || p.ent;
    if (!groups.has(key)) groups.set(key, { person, list: [] });
    groups.get(key).list.push(p);
  }
  const rank = (p) => { const i = LEAD_CLASSES.indexOf(classes[p.ent]); return i < 0 ? LEAD_CLASSES.length : i; };
  const alone = (p, of) => ({ person: null, of, list: [p], lead: p, apart: new Set() });
  return [...groups.values()].flatMap((b) => {
    if (!b.person) return [alone(b.list[0], null)];
    const via = locationOf(hass, b.person)?.attributes?.via;
    const lead = b.list.filter((p) => mayLocate(p.ent, b.person, layout, hass)).sort((x, y) => !!x.away - !!y.away
      || (x.away ? (y.updated || 0) - (x.updated || 0) : 0) || quiet(x) - quiet(y) || (y.ent === via) - (x.ent === via)
      || rank(x) - rank(y) || x.ent.localeCompare(y.ent))[0];
    if (!lead) return b.list.map((p) => alone(p, b.person));
    const apart = new Set(b.list.filter((p) => p !== lead && !p.away && (p.floor !== lead.floor || p.zone !== lead.zone)).map((p) => p.ent));
    return [{ ...b, lead, apart }];
  });
}

/** How a person or pet looks: their name, picture, and the colour picked for any of their things. */
export function face(b, layout, hass) {
  const st = hass?.states?.[b.person];
  return {
    name: st?.attributes?.friendly_name || b.person.slice(7),
    picture: st?.attributes?.entity_picture || null,
    pet: b.list.every((p) => PET_CLASSES.includes(layout?.thing_classes?.[p.ent])),
    color: b.list.map((p) => p.ent).sort().map((e) => layout?.thing_colors?.[e]).find(Boolean) || null,
  };
}

/** A pet's battery badge: the battery icon nearest its level and a tone -
 * ok over 50%, mid over 30, low over 15, crit below; none without a reading. */
export function petBattery(level) {
  if (level === null || level === undefined || !Number.isFinite(level)) return { icon: "mdi:battery-unknown", tone: "none" };
  const tens = Math.round(level / 10) * 10;
  const icon = tens >= 100 ? "mdi:battery" : tens <= 0 ? "mdi:battery-outline" : `mdi:battery-${tens}`;
  return { icon, tone: level > 50 ? "ok" : level > 30 ? "mid" : level > 15 ? "low" : "crit" };
}

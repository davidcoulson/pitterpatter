/** Who the Live page shows: one entry per person or pet (thing_owners) and one
 * per thing nobody owns. Pure. */
export const PET_CLASSES = ["cat", "dog", "paw"];
const LEAD_CLASSES = ["watch", "phone"];

/** The person's or pet's location sensor (People and Pets add-ons), if any. */
export const locationOf = (hass, person) => {
  const slug = person.slice(7);
  return hass?.states?.[`sensor.${slug}_pitterpatter_person_location`] || hass?.states?.[`sensor.${slug}_pitterpatter_pet_location`];
};

/** rows: {ent, floor, zone, away, updated}. Returns [{person, list, lead, apart}]:
 * ``lead`` is the thing they are shown as (the one their location is read from,
 * else the heard one, watch and phone first), ``apart`` the things heard in
 * another room than that. ``person`` is null for a thing nobody owns. */
export function beings(rows, layout, hass, quiet = () => false) {
  const owners = layout?.thing_owners || {}, classes = layout?.thing_classes || {};
  const out = new Map();
  for (const p of rows) {
    const owner = owners[p.ent];
    const person = typeof owner === "string" && owner.startsWith("person.") ? owner : null;
    const key = person || p.ent;
    if (!out.has(key)) out.set(key, { person, list: [] });
    out.get(key).list.push(p);
  }
  const rank = (p) => { const i = LEAD_CLASSES.indexOf(classes[p.ent]); return i < 0 ? LEAD_CLASSES.length : i; };
  for (const b of out.values()) {
    const via = b.person ? locationOf(hass, b.person)?.attributes?.via : null;
    b.lead = b.list.find((p) => p.ent === via && !p.away) || [...b.list].sort((x, y) => !!x.away - !!y.away
      || (x.away ? (y.updated || 0) - (x.updated || 0) : 0) || quiet(x) - quiet(y) || rank(x) - rank(y) || x.ent.localeCompare(y.ent))[0];
    b.apart = new Set(b.list.filter((p) => p !== b.lead && !p.away && (p.floor !== b.lead.floor || p.zone !== b.lead.zone)).map((p) => p.ent));
  }
  return [...out.values()];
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

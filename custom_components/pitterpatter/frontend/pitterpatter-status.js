// "Is it working?" and the header's warning chip: what needs somebody, worked out from what the panel already has. A quiet
// proxy shows here at once; its repair waits an hour (__init__.py _update_receiver_issues).
import { thingName, proxyName } from "./pitterpatter-ui.js";
import { batteryLevel, BATTERY_LOW } from "./pitterpatter-live-battery.js";
import { PET_CLASSES } from "./pitterpatter-groups.js";

const DEAD_AFTER_S = 86400, DEAD_BATTERY_PCT = 10;   // as __init__.py's dead-thing repair
// Charged every day or so by whoever has them: their own battery sensor is no news. As __init__.py's CHARGED_OFTEN.
export const CHARGED_OFTEN = ["person", "man", "woman", "child", "phone", "watch", "headphones", "tablet", "laptop", "robot", "car"];
const CHARGER_STATES = ["charging", "charged", "full", "on"];   // as persons.py

/** "20 min" / "3 h" / "2 days": coarse, so the page does not tick. */
export function ago(secs) {
  if (secs >= 172800) return `${Math.floor(secs / 86400)} days`;
  if (secs >= 3600) return `${Math.floor(secs / 3600)} h`;
  return `${Math.max(1, Math.floor(secs / 60))} min`;
}

function proxies({ data, positions, loadedAt, now }) {
  const layout = data.layout || {};
  const ignored = new Set((layout.ignored_scanners || []).map((a) => String(a).toLowerCase()));
  const offline = new Set((positions?.stamp ? positions.offline_receivers : data.offline_receivers) || []);
  const placed = [], addresses = new Set(), slugs = new Set();
  for (const floor of layout.floor || []) {
    for (const rx of floor.receivers || []) {
      if (!rx.entity_id) continue;
      const address = String(rx.address || "").toLowerCase();
      slugs.add(rx.entity_id);
      if (address) addresses.add(address);
      if (!ignored.has(address)) placed.push({ slug: rx.entity_id, address, floor: floor.name });
    }
  }
  const quiet = placed.filter((p) => offline.has(p.slug)).map((p) => {
    // Its age when the layout was read and the time since: only if it was quiet already then.
    const then = data.offline_receivers?.includes(p.slug) ? data.scanners?.[p.address]?.last_seen_age : null;
    return { ...p, name: proxyName(data, p.address || p.slug), age: typeof then === "number" ? then + Math.max(0, now - (loadedAt || now)) : null };
  });
  // As ws.py's _unplaced_scanners: heard in the last hour, on no floor and not ignored.
  const unplaced = Object.entries(data.scanners || {}).filter(([a, s]) => !addresses.has(a) && !slugs.has(s.slug) && !ignored.has(a) && !(s.last_seen_age > 3600)).length;
  return { placed: placed.length, quiet, unplaced };
}

/** Every thing that has been heard at some time, with when that was last and where. */
function things({ data, positions, heard }) {
  const rows = new Map((positions?.positions || []).map((p) => [p.ent, p]));
  const tracked = data.entities?.length && !data.entities_partial ? new Set(data.entities) : null;
  const out = [];
  for (const ent of new Set([...rows.keys(), ...Object.keys(data.last_seen || {}), ...Object.keys(heard || {})])) {
    if (tracked && !tracked.has(ent)) continue;
    // The newest sighting of the three, so its time and its place belong together.
    const best = [rows.get(ent), heard?.[ent], data.last_seen?.[ent]].filter((s) => s?.updated > 0).sort((a, b) => b.updated - a.updated)[0];
    if (best) out.push({ ent, updated: best.updated, zone: best.zone, floor: best.floor });
  }
  return out;
}

/** The header chip's few words for what needs somebody. */
export function chipText(faults) {
  const kind = faults.every((f) => f.kind === faults[0].kind) ? faults[0].kind : null, n = faults.length;
  if (kind === "proxy") return `${n} ${n === 1 ? "proxy" : "proxies"} quiet`;
  if (kind === "battery") return `${n} ${n === 1 ? "battery" : "batteries"} low`;
  if (kind === "thing") return `${n} not heard`;
  return ({ error: "Updates stopped", setup: "Setup needed", restart: "Restart needed", reload: "Reload needed" })[kind] || `${n} things need you`;
}

/** What the status page and the header chip show. `faults` is what needs somebody, the worst first. */
export function statusOf(input) {
  const { data, hass, now, error, version } = input;
  const layout = data.layout || {};
  const faults = [];
  if (error) faults.push({ kind: "error", title: "Live updates stopped", detail: error });
  if (!(layout.floor || []).length) faults.push({ kind: "setup", title: "There is no floor plan yet", detail: "PitterPatter needs one to place anything." });
  if (data.restart_needed) faults.push({ kind: "restart", title: "An update is waiting for a restart", detail: `PitterPatter ${data.app_version || ""} is installed. Restart Home Assistant to finish it.` });
  else if (version && data.app_version && data.app_version !== version) {
    faults.push({ kind: "reload", title: "This page is out of date", detail: `PitterPatter ${data.app_version} is installed; this page is still ${version}.` });
  }

  const px = proxies(input);
  if ((layout.floor || []).length && !px.placed) faults.push({ kind: "setup", title: "No proxies are on the plan yet", detail: "Nothing is placed until they are." });
  for (const p of px.quiet) {
    faults.push({ key: `proxy:${p.address || p.slug}`, kind: "proxy", title: `${p.name} went quiet`, show: { proxy: { slug: p.slug, floor: p.floor }, floor: p.floor },
      detail: `${p.age === null ? p.floor : `Nothing heard from it for ${ago(p.age)}`}. Is it plugged in, and on Wi-Fi?` });
  }

  const tuned = (key, or) => layout.tuning?.[key] ?? data.tuning_spec?.[key]?.default ?? or;
  const homeAfter = tuned("away_after_secs", 900);
  // Away as __init__.py's _presence_of has it: past both, whichever is longer.
  const awayAfter = Math.max(homeAfter, tuned("stale_after_secs", 120));
  const classes = layout.thing_classes || {};
  const all = things(input);
  const dead = new Set(), batteries = [];
  let here = 0;
  for (const t of all) {
    const age = now - t.updated, cls = classes[t.ent];
    if (age <= awayAfter) { here++; continue; }
    // The dead-thing repair's rule: away, and flat, or GPS says it is home, or a thing that never leaves for a day.
    const level = batteryLevel(data, hass, t.ent);
    const tracker = hass?.states?.[layout.thing_home_entity?.[t.ent]];
    const home = tracker?.state === "home" && now - Date.parse(tracker.last_changed) / 1000 >= homeAfter;
    const always = layout.thing_always_home?.[t.ent] ?? layout.class_always_home?.[cls] ?? PET_CLASSES.includes(cls);
    if (!(level !== null && level <= DEAD_BATTERY_PCT) && !home && !(age >= DEAD_AFTER_S && always)) continue;
    dead.add(t.ent);
    const where = [t.zone, t.floor].filter((v) => v && v !== "unknown").join(", ");
    faults.push({ key: `thing:${t.ent}`, kind: "thing", title: `${thingName(data, t.ent)} has not been heard for ${ago(age)}`, show: { thing: t.ent, floor: t.floor },
      detail: `Last in ${where || "an unknown room"}.${level === null ? "" : ` Battery last read ${Math.round(level)}%.`}${home ? " It should be home." : ""}` });
  }

  let lowBatteries = 0;
  for (const t of all) {
    const level = batteryLevel(data, hass, t.ent);
    if (level === null || level > BATTERY_LOW) continue;
    if (dead.has(t.ent)) { lowBatteries++; continue; }   // its own card says the level
    // Its own sensor, not the one read from a tag's adverts, on something that is charged all the time anyway.
    const chosen = parseFloat(hass?.states?.[layout.thing_battery_entity?.[t.ent]]?.state);
    if (Number.isFinite(chosen) && CHARGED_OFTEN.includes(classes[t.ent])) continue;
    const charger = hass?.states?.[layout.thing_charging_entity?.[t.ent]]?.state;
    if (CHARGER_STATES.includes(String(charger || "").trim().toLowerCase())) continue;
    lowBatteries++;
    batteries.push({ key: `battery:${t.ent}`, kind: "battery", title: `${thingName(data, t.ent)}'s battery is low`, show: { thing: t.ent, floor: t.floor },
      detail: `${Math.round(level)}%. Charge it or change the battery.` });
  }
  faults.push(...batteries);

  // What somebody said to stop warning about: off the list, and named on its own so it can be brought back.
  const muted = new Set(Array.isArray(layout.ignored_warnings) ? layout.ignored_warnings : []);
  const ignored = [...muted].sort().map((key) => {
    const live = faults.find((f) => f.key === key);
    if (live) return { key, title: live.title, detail: live.detail };
    const kind = key.slice(0, key.indexOf(":")), id = key.slice(kind.length + 1);
    const name = kind === "proxy" ? proxyName(data, id) : thingName(data, id);
    return { key, title: `${name}: ${({ proxy: "quiet proxy", battery: "low battery", thing: "not heard" })[kind]}`, detail: "Nothing to report just now." };
  });

  return { faults: faults.filter((f) => !muted.has(f.key)), ignored, proxies: px, things: { total: all.length, heard: here }, lowBatteries };
}

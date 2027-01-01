// The battery badge on a thing's picture in Live (pitterpatter-addons.js, liveBadges). No imports of the panel: it imports this.
import { builtin } from "./pitterpatter-addons.js";
import { nothing } from "./lit.js";

export const BATTERY_LOW = 20;       // percent: the list badge and the amber Battery row
export const BATTERY_CRITICAL = 10;  // percent: red - replace it now

/** The thing's battery level (0-100) from its Battery sensor, else from the one
 * PitterPatter reads from its adverts; null when neither has anything to say. */
export function batteryLevel(data, hass, ent) {
  for (const id of [data?.layout?.thing_battery_entity?.[ent], `sensor.${ent}_pitterpatter_battery`]) {
    const v = id ? parseFloat(hass?.states?.[id]?.state) : NaN;
    if (Number.isFinite(v)) return Math.max(0, Math.min(100, v));
  }
  return null;
}

/** Only a low battery gets a badge: amber from BATTERY_LOW, red from BATTERY_CRITICAL. No reading, no badge. */
function render({ lit: { html }, thing, hass, data }) {
  const level = batteryLevel(data, hass, thing.ent);
  if (level === null || level > BATTERY_LOW) return nothing;
  const crit = level <= BATTERY_CRITICAL;
  return html`<ha-icon class="batterybadge ${crit ? "crit" : ""}" icon=${crit ? "mdi:battery-alert-variant-outline" : "mdi:battery-low"}
      title=${`Battery ${Math.round(level)}%${crit ? " - replace it soon; a dead tag reads exactly like one that has left" : ""}`}></ha-icon>`;
}

builtin("liveBadges", { id: "battery", render });

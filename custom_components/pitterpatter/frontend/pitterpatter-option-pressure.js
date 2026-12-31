// A thing's air pressure sensor, as a thing option (pitterpatter-addons.js).
import { builtin } from "./pitterpatter-addons.js";

/** The choices of an air pressure sensor, a thing's own first; the current one always included. */
export function pressureSensors(hass, current, slug) {
  const states = hass?.states || {};
  const ids = Object.keys(states).filter((e) => e.startsWith("sensor.") && ["pressure", "atmospheric_pressure"].includes(states[e]?.attributes?.device_class));
  if (current && typeof current === "string" && !ids.includes(current)) ids.push(current);
  const mine = (e) => (slug && e.includes(slug) ? 0 : 1);
  return [{ value: "", label: "None" }, ...ids.sort((a, b) => mine(a) - mine(b) || a.localeCompare(b)).map((e) => ({ value: e,
    label: `${states[e]?.attributes?.friendly_name || e} (${states[e]?.state ?? "?"} ${states[e]?.attributes?.unit_of_measurement ?? ""})` }))];
}

builtin("thingOptions", {
  id: "pressure",
  expert: true,
  read: (settings) => settings.pressure_entity || "",
  write: (value) => ({ pressure_entity: value || null }),
  render: ({ lit: { html }, ui, value, set, thing, hass }) => html`<div class="row">
          ${ui.uiSelect({ label: "Pressure sensor", value: value || "", options: pressureSensors(hass, value, thing.slug), onChange: set, style: "width: 320px" })}
          <span class="small muted">A phone's barometer. With the house's own under Tuning, Floors, it gets a sensor with the floor the air pressure says.</span>
        </div>`,
});

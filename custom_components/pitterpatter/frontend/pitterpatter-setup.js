// First run: what is left before somebody can show on the map. Pure, so node can test it.
const DOCS = "https://github.com/davidcoulson/pitterpatter/blob/main/docs/";

/** `mapped`: a floor can place somebody (no rooms needed), so an installation with that was already set up and
 * is not sent back here. `someone`: there is a person or thing to place. */
export function setupSteps(data, hass, positions = []) {
  const floors = data?.layout?.floor || [];
  const scaled = (f) => f?.scale > 0;
  const roomed = (f) => !!(f?.zones || []).some((z) => !z.no_go && z.cords?.length >= 3);
  const placed = (f) => !!(f?.receivers || []).some((r) => Number.isFinite(r.cords?.x) && Number.isFinite(r.cords?.y));
  // Scale, rooms and proxies are one floor's: the one furthest along.
  const score = (f) => scaled(f) + roomed(f) + placed(f);
  const floor = [...floors].sort((a, b) => score(b) - score(a))[0];
  // last_seen is kept across restarts: Bermuda being slow to start does not empty it.
  const someone = !!data?.entities?.length || !!Object.keys(data?.last_seen || {}).length || !!positions?.length;
  // A null age is a proxy that has never been heard.
  const heard = Object.values(data?.scanners || {}).filter((s) => Number.isFinite(s.last_seen_age) && s.last_seen_age <= 3600).length;
  const loaded = hass?.config?.components;
  const bermudaMissing = !!loaded && !loaded.includes("bermuda");
  const edit = (tool) => (floor ? { mode: "edit", tool, floor: floor.name } : null);
  const steps = [
    { id: "bluetooth", done: !bermudaMissing && (heard > 0 || floors.some(placed)), title: "Bluetooth is listening",
      hint: bermudaMissing ? "PitterPatter hears the proxies through Bermuda, which is not installed"
        : heard ? `${heard} ${heard === 1 ? "proxy" : "proxies"} heard` : "No proxy heard yet",
      link: bermudaMissing ? ["Install Bermuda", "https://github.com/davidcoulson/bermuda"] : heard ? null : ["Set up a proxy", `${DOCS}proxies.md`] },
    { id: "floor", done: floors.length > 0, title: "Add your floor plan", hint: "A photo or a builder's drawing is fine", go: { mode: "edit" } },
    { id: "scale", done: scaled(floor), title: "Set the scale", hint: "Click two points a known distance apart", go: edit("measure") },
    { id: "rooms", done: roomed(floor), title: "Draw your rooms", hint: "Tap the corners", go: edit("zone") },
    { id: "proxies", done: placed(floor), title: "Place your proxies", hint: "Where each one is plugged in", go: edit("receiver") },
    { id: "someone", done: someone, title: "Add someone", hint: "A person, pet or thing", go: floor ? { mode: "things", add: true } : null },
  ];
  return { mapped: floors.some((f) => scaled(f) && placed(f)), someone, steps };
}

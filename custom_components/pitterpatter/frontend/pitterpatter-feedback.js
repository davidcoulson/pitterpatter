/** What the feedback card and the Live page make of the models' answers. No Lit, so it loads in node tests. */
import { pointInPolygon } from "./pitterpatter-geo.js";

// In the order of the buttons: the name of each, and what it is in the counts. A barometer knows a floor and never a room.
const NAMES = [["standard", "standard"], ["3D fit", "tie_breaker"], ["raw 3D", "raw"], ["barometer", "barometer"]];
const OUTSIDE = "Outside";
// Why a thing set to the 3D model was not fitted by it (shadow.fit).
const WHY = { off: "the 3D model is switched off", class: "the 3D model does not run for this class", building: "the 3D model is not built yet",
  error: "the 3D model failed on this thing, and is tried again after a restart", no_spot: "the 3D model had no spot on this floor just now" };

const FIT_3D = "Placed by the 3D fit model, not the standard one";
// What gave the spot in place of the model's own fix (the server's fit_spot).
const FIT_SPOT = { proxy: "The spot comes from the proxy right beside it.", radar: "The spot comes from a radar.", faint: "Outside comes from its faint signal." };
/** What the popup's fit chip means, from chipDetail's ``d``; null for a thing on the standard model. */
export function fitSays({ fit, fitWhy, fitSpot }) {
  const spot = FIT_SPOT[fitSpot];
  if (!fit) return null;
  if (fit === "3d") return spot ? `The 3D fit model chose the floor. ${spot}` : FIT_3D;
  return `Set to the 3D fit model, but placed by the standard one: ${whyNot3d(fitWhy)}${spot ? `. ${spot}` : ""}`;
}
const whyNot3d = (why) => WHY[why] || "the 3D model gave no answer";

/** [[what `said` has it under, its name]] in that order: of the first two one is published, the 3D fit when `model` is "3d". */
function models(model) {
  const keys = [...(model === "3d" ? ["shadow", "published"] : ["published", "shadow"]), "raw", "barometer"];
  return NAMES.map(([name], i) => [keys[i], keys[i] === "published" ? `${name} (published)` : name]);
}

const capital = (name) => name[0].toUpperCase() + name.slice(1);

/** Which model is published for a row of pitterpatter/feedback/get, and why it is not the 3D one the thing is set to; "" with nothing to tell apart. */
export function fittedBy({ said, model, why }) {
  if (!why && !otherModels(said, model).length) return "";
  const name = capital(models(model).find(([key]) => key === "published")[1]);
  return why ? `${name}: ${whyNot3d(why)}` : name;
}

/** The distinct answers in `said` {model: {floor, room}}: [{place, label, models}], each with the models that give it; the published `model` is
 *  "3d" or the standard one. */
export function answers(said, by) {
  const out = [];
  const add = (place, name) => {
    const same = out.find((a) => a.place.floor === place.floor && a.place.room === place.room);
    if (same) same.names.push(name); else out.push({ place, names: [name] });
  };
  for (const [model, name] of models(by)) {
    const place = said?.[model];
    if (!place) continue;
    const onFloor = model === "barometer" ? out.filter((a) => a.place.floor === place.floor) : [];
    if (onFloor.length) onFloor.forEach((a) => a.names.push(name)); else add(place, name);
  }
  const floors = new Set(out.map((a) => a.place.floor)).size > 1;
  return out.map(({ place, names }) => ({ place, models: names.join(", "), label: floors && place.room ? `${place.room}, ${place.floor}` : place.room || place.floor }));
}

/** " (held), position in X" for a room whose rules keep the thing there though its position is in X; "" when it is in that room, in none or in a
 *  no-go zone, and for a room the layout no longer has (renamed since the answer). */
function held({ floor, room }, at, layout) {
  if (at?.floor !== floor) return "";
  const pt = { x: at.cords[0], y: at.cords[1] }, zones = layout?.floor?.find((f) => f.name === floor)?.zones || [];
  const under = zones.filter((z) => pointInPolygon(pt, z.cords || []));
  return under.length && !under.some((z) => z.no_go || z.entity_id === room) && zones.some((z) => z.entity_id === room) ? ` (held), position in ${under[0].entity_id}` : "";
}

/** What the other models (`by`: the published one, as above) say beside the published answer, for the Live page: [{model, label, text, differs}], none for a model with nothing to
 *  say. One that knows the floor and no room differs by the floor alone. With where each has it (`at`) and the layout, a room that its position has left says so. */
export function otherModels(said, by, at, layout) {
  return models(by).filter(([model]) => model !== "published" && said?.[model]).map(([model, name]) => {
    const { floor, room } = said[model], published = said.published;
    return { model, label: capital(name), text: room ? `${floor} \u00b7 ${room}${held(said[model], at?.[model], layout)}` : floor,
             differs: !!published && (floor !== published.floor || (!!room && room !== published.room)) };
  });
}

/** What a person's thing is called under their name: "Watch" for "David's Watch". */
export function deviceName({ name, via }) {
  const own = [name, name.split(" ")[0]].find((n) => ["'s ", "\u2019s "].some((s) => via.toLowerCase().startsWith(n.toLowerCase() + s)));
  return own ? via.slice(own.length + 3) : via;
}

/** Whose answer it is, in words. */
export function who(row) { return row.via ? `${row.name}, ${deviceName(row)}` : row.name; }

/** The rows to draw, [{key, lines}]: a person's things are the lines of one. With a search, those with it in the name or in that of
 *  one of the lines; with `disagreeing`, those where the models give one line more than one distinct answer. A row is kept whole: where
 *  the watch is helps to judge the phone. The one with the thing `picking`, whose place is being chosen, stays whatever the filters say. */
export function shownGroups(rows, { search, disagreeing, picking }) {
  const text = search.trim().toLowerCase(), groups = new Map();
  for (const row of rows) {
    const key = row.person || row.thing;
    if (groups.has(key)) groups.get(key).push(row); else groups.set(key, [row]);
  }
  return [...groups].map(([key, lines]) => ({ key, lines })).filter(({ lines }) => picking != null && lines.some((r) => r.thing === picking)
    || lines.some((r) => [r.name, r.via].some((n) => (n || "").toLowerCase().includes(text))) && (!disagreeing || lines.some((r) => answers(r.said).length > 1)));
}

/** Why the filters leave no row. */
export function emptyText(search, disagreeing) {
  const text = search.trim();
  if (!disagreeing) return `Nothing here matches \u201c${text}\u201d.`;
  return text ? `Nothing that matches \u201c${text}\u201d disagrees right now.` : "Nothing here disagrees right now.";
}

/** The answer to `row` as it was drawn: the models may say something else by the time of the tap. */
export function answerMessage(row, truth, none = false) {
  return { type: "pitterpatter/feedback/answer", thing: row.thing, t: row.t, said: row.said, truth, none, ...(row.model === undefined ? {} : { model: row.model }) };
}

/** None of the answers was right; the floor and the room are what was chosen, "" for not known. */
export function noneMessage(row, floor, room) { return answerMessage(row, { floor: floor || null, room: (floor && floor !== OUTSIDE && room) || null }, true); }

export function placeText(place) { return place.room || place.floor || "none of them, place unknown"; }

/** One line of the counts, for the models that have been judged at all. */
export function tallyLine(tally) {
  if (!tally?.answers) return "";
  const of = (n, kind) => { const all = n[`${kind}_right`] + n[`${kind}_wrong`]; return all ? `${n[`${kind}_right`]} of ${all} ${kind}s` : ""; };
  const each = NAMES.map(([name, model]) => [name, ["room", "floor"].map((kind) => of(tally[model] || {}, kind)).filter(Boolean).join(", ")]).filter(([, t]) => t);
  return `${tally.answers} answer${tally.answers === 1 ? "" : "s"}${each.length ? `. Right so far: ${each.map((e) => e.join(" ")).join("; ")}` : ""}`;
}

export function ago(secs) {
  if (secs == null) return "";
  return secs < 60 ? `${Math.round(secs)} s` : secs < 5400 ? `${Math.round(secs / 60)} min` : `${Math.round(secs / 3600)} h`;
}

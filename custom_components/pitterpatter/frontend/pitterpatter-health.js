/**
 * Proxies and Tuning modes (one element). Calibration and Advice are pages of the add-ons PitterPatter: Calibration
 * and PitterPatter: Lab.
 *
 * section="proxies":     every placed proxy grouped by floor and room, with
 *                        a health count per group.
 * section="tuning":      live tuning, and forgetting history.
 * section="advice":      one line saying which add-on has it.
 */
import { LitElement, html, css, nothing } from "./lit.js";
import * as lit from "./lit.js";
import * as ui from "./pitterpatter-ui.js";
import { Sections } from "./pitterpatter-settings.js";
import { pointInPolygon } from "./pitterpatter-map.js";
import { debugInfo, reportUrl, copyText } from "./pitterpatter-debug.js";
import { absent, slot, tabs } from "./pitterpatter-addons.js";
import { sharedStyles, widgetStyles, fmtAge, fmtNum, toast, callWS, confirmAsync, uiField, uiSelect, uiSwitch, uiButton, sortFloors, thingName, proxyName, fmtLen, isImperial, THING_CLASSES } from "./pitterpatter-ui.js";
import { pressureSensors } from "./pitterpatter-option-pressure.js";

const QUIET_SECS = 120;   // online, but nothing heard for this long: "quiet"

/** Whether a tuning key matches the filter text (key name, label or help, case-insensitive). */
function tuningMatches(key, label, help, q) {
  const needle = String(q || "").trim().toLowerCase();
  return !needle || `${key} ${label} ${help}`.toLowerCase().includes(needle);
}
/** True when a tuning value differs from its default (an unset value is the default). */
function tuningChanged(value, def) {
  if (value === "" || value == null) return false;
  if (def?.constructor === Object) return Object.keys(value).length > 0;
  if (Array.isArray(def)) return !Array.isArray(value) || [...value].sort().join() !== [...def].sort().join();
  return typeof def === "number" ? Number(value) !== def : value !== def;
}
/** A setting's label and help as the server sends them; without a label it goes by its key. */
const tuningText = (key, s) => [s?.label || key, s?.help || ""];
/** Help line for a tuning key: the meaning, an imperial equivalent for metre keys, then the default. */
function tuningHelpLine(key, help, def, imperial) {
  const ft = (m) => `${Math.round(m * 3.28084 * 10) / 10} ft`;
  const metric = key.endsWith("_m") && typeof def === "number";
  const d = metric && imperial ? `${def} m (${ft(def)})` : Array.isArray(def) ? def.join(", ") || "none" : def?.constructor === Object ? "none" : String(def) || "none";
  return `${help ? help + " " : ""}Default ${d}.`;
}

class PitterPatterHealth extends LitElement {
  static properties = {
    expert: { type: Boolean },
    hass: { attribute: false },
    data: { attribute: false },
    positions: { attribute: false },
    floor: { type: String },
    section: { type: String },
    _receivers: { state: true },
    _tfilter: { state: true },
    _logUse: { state: true },
    _linking: { state: true },
    _busy: { state: true },
    _tuning: { state: true },
    _open: { state: true },
  };

  constructor() {
    super();
    this.section = "proxies";
    this._receivers = null;
    this._linking = null;
    this._busy = null;
    this._tuning = {};
    this._tfilter = "";
    this._open = new Set();   // expanded floor/room groups
    this._sections = new Sections(() => this._sectionContext(), "proxySections");
    this._onAddons = () => this.requestUpdate();   // an add-on can arrive after the page is open
  }

  /** What a proxySections registration is made with. */
  _sectionContext() {
    const page = this;
    return { lit, ui, host: {
      get hass() { return page.hass; },
      get data() { return page.data; },
      get renderRoot() { return page.renderRoot; },   // where ui.toast(host, ...) puts its message
      callWS: (message) => callWS(page, page.hass, message),
      refresh: () => page.requestUpdate(),
      busy: (v) => { page._busy = v; },
      layoutChanged: () => page.dispatchEvent(new CustomEvent("layout-changed", { bubbles: true, composed: true })),
    } };
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("pitterpatter-addons", this._onAddons);
    this._sections.attach();
    this._refresh();
    this._timer = setInterval(() => { if (document.visibilityState === "visible") this._poll(); }, 10000);
    this._onVisible = () => { if (document.visibilityState === "visible") this._poll(); };
    document.addEventListener("visibilitychange", this._onVisible);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("pitterpatter-addons", this._onAddons);
    this._sections.stop();
    clearInterval(this._timer);
    document.removeEventListener("visibilitychange", this._onVisible);
  }

  willUpdate(changed) {
    // A user who loses admin while the page is open loses the administrators'
    // sections, and what they had loaded, too.
    if (changed.has("hass") && !this._isAdmin()) this._sections.sync(false);
  }

  updated(changed) {
    if (changed.has("data") && this.data) this._tuning = { ...(this.data.layout?.tuning || {}) };
    if (this.section === "tuning" && this._logUse === undefined && this.hass && this._isAdmin()) {
      this._logUse = null;
      this.hass.callWS({ type: "pitterpatter/election_log/usage" }).then((r) => { this._logUse = r; }).catch(() => {});
    }
  }

  async _refresh() {
    if (!this.hass) return;
    this._receivers = await this.hass.callWS({ type: "pitterpatter/receivers" }).catch(() => null);
    this._sections.load(this._isAdmin());
  }

  async _poll() {
    if (!this.hass) return;
    const rx = await this.hass.callWS({ type: "pitterpatter/receivers" }).catch(() => null);
    if (rx) this._receivers = rx;
  }

  async _loadLinking() {
    const r = await callWS(this, this.hass, { type: "pitterpatter/scanner_linking" });
    if (r) this._linking = r;
  }

  async _saveTuning() {
    const spec = this.data?.tuning_spec || {};
    const settings = {};
    for (const [k, v] of Object.entries(this._tuning)) {
      const s = spec[k];
      if (!s) continue;   // an add-on's that is not running: the server keeps it
      if (s?.type === "map") continue;   // set by service only; the server keeps it on a save
      if (!tuningChanged(v, s?.default)) continue;   // defaults are not stored as overrides
      settings[k] = s?.type === "bool" ? !!v : ["str", "sensor"].includes(s?.type) ? String(v) : s?.type === "list" ? v : Number(v);
    }
    const r = await callWS(this, this.hass, { type: "pitterpatter/tuning/set", settings, reset: true, keep_maps: true, shown: Object.keys(spec) });
    if (r) { toast(this, "Tuning applied live"); this._tuning = { ...r.tuning }; this.dispatchEvent(new CustomEvent("layout-changed")); }
  }

  async _resetTuning() {
    if (!(await confirmAsync("Restore every tuning value to its default?", { ok: "Restore defaults", danger: true }))) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/tuning/set", reset: true, shown: Object.keys(this.data?.tuning_spec || {}) });
    if (r) { toast(this, "Defaults restored"); this._tuning = {}; this.dispatchEvent(new CustomEvent("layout-changed")); }
  }

  render() {
    const withLab = (what) => tabs().some((t) => t.id === "lab") ? nothing
      : html`<p class="small muted">${what} come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-lab" target="_blank" rel="noopener">PitterPatter: Lab</a>.</p>`;
    switch (this.section) {
      case "tuning":
        return html`<div class="page">${withLab("The stability figures, accuracy and trying a setting")}<div class="cols">${this._renderTuning()}
          <details class="fold"><summary>History</summary><div class="cols">${this._renderHistory()}</div></details></div></div>`;
      case "advice":   // PitterPatter: Lab's tab takes this page's place
        return html`<div class="page"><div class="cols"><section class="card wide">
          <h3>Advice</h3>
          <p class="small muted">Where a proxy would help, the stability figures, trying a room setting, checking the pins, and the proxy self-test and report come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-lab" target="_blank" rel="noopener">PitterPatter: Lab</a>.</p>
        </section></div></div>`;
      default: {
        const lab = tabs().some((t) => t.id === "lab"), more = slot("proxySections");
        return html`<div class="page"><div class="cols">${this._renderReceivers()}${this._renderProblem()}
          <details class="fold" ?hidden=${!this.expert || (lab && !more.length)}><summary>Diagnostics${more.some((r) => r.id === "wifi_rooms") ? ": Wi-Fi signal by room" : ""}</summary>${withLab("The proxy self-test and the report on proxies against real fixes")}<div class="cols">${this._sections.render(this._isAdmin())}</div></details></div></div>`;
      }
    }
  }

  // --- Proxies -------------------------------------------------------------------

  /** A proxy's status: "offline", "unmatched", "quiet", "behind" or "ok". */
  _status(r) {
    if (!r.matched) return "unmatched";
    if (!r.online) return "offline";
    const age = r.last_seen_age ?? r.age;
    if (age != null && age > QUIET_SECS) return "quiet";
    if (r.firmware_behind) return "behind";
    return "ok";
  }

  /** The room (non-no-go zone) a proxy's placement falls in, from the layout. */
  _roomOf(r) {
    const floor = (this.data?.layout?.floor || []).find((f) => f.name === r.floor);
    const placed = (floor?.receivers || []).find((x) => x.entity_id === r.slug || (r.address && x.address === r.address));
    if (!floor || !placed?.cords) return null;
    const hit = (floor.zones || []).find((z) => !z.no_go && (z.cords || []).length >= 3 && pointInPolygon({ x: placed.cords.x, y: placed.cords.y }, z.cords));
    return hit?.entity_id || null;
  }

  _toggle(key) {
    const s = new Set(this._open);
    s.has(key) ? s.delete(key) : s.add(key);
    this._open = s;
  }

  _counts(rows) {
    const c = { ok: 0, quiet: 0, offline: 0, unmatched: 0, behind: 0 };
    for (const r of rows) c[this._status(r)]++;
    return c;
  }

  _countPills(c) {
    return html`<span class="counts">
      ${c.ok ? html`<span class="pill ok" title="online and heard recently">${c.ok}</span>` : nothing}
      ${c.quiet ? html`<span class="pill quiet" title="online but nothing heard for ${QUIET_SECS} s">${c.quiet}</span>` : nothing}
      ${c.offline ? html`<span class="pill bad" title="offline">${c.offline}</span>` : nothing}
      ${c.unmatched ? html`<span class="pill warn" title="placed but Bermuda has no scanner by that name">${c.unmatched}</span>` : nothing}
      ${c.behind ? html`<span class="pill warn" title="older firmware than most proxies: an update failed or never ran">${c.behind} behind</span>` : nothing}
    </span>`;
  }

  _renderReceivers() {
    const rx = this._receivers;
    const placed = rx?.placed || [];
    const diag = this.data?.scanner_diagnostics || {};
    const floors = sortFloors(this.data?.layout?.floor || []).map((f) => f.name);
    for (const name of new Set(placed.map((r) => r.floor).filter(Boolean))) if (!floors.includes(name)) floors.push(name);
    const total = this._counts(placed);
    const attention = placed.filter((r) => this._status(r) !== "ok");
    const showCorr = placed.some((r) => r.correction != null);  // nothing applied yet: no empty column
    return html`<section class="card receivers">
      <h3>Proxies <span class="muted">${placed.length} placed</span></h3>
      <div class="row">
        ${this._countPills(total)}
        <span class="muted small">green online · yellow quiet (${fmtAge(QUIET_SECS)} without a reading) · red offline · orange unmatched, or behind (older firmware than most proxies: an update failed or never ran)</span>
        <span class="pill">${(rx?.unplaced || []).length} heard but unplaced</span>
        <span class="grow"></span>
        ${uiButton({ label: "Refresh", kind: "text", icon: "mdi:refresh", onClick: () => this._refresh() })}
      </div>
      ${attention.length ? html`<div class="attention">
        <b>Needs a look:</b> ${attention.map((r) => html`<span class="pill ${this._status(r) === "offline" ? "bad" : this._status(r) === "quiet" ? "quiet" : "warn"}" title=${r.firmware_behind && this._status(r) === "behind" ? `firmware behind: ${r.firmware_behind}` : this._status(r)}>${proxyName(this.data, r.address || r.slug)} · ${r.floor || "?"}${this._status(r) === "behind" ? " · firmware behind" : ""}</span>`)}
      </div>` : html`<div class="muted small">Every placed proxy is online and reporting.</div>`}
      ${floors.map((floor) => {
        const rows = placed.filter((r) => r.floor === floor);
        if (!rows.length) return nothing;
        const key = `floor:${floor}`;
        const rooms = new Map();
        for (const r of rows) { const room = this._roomOf(r) || "outside any room"; if (!rooms.has(room)) rooms.set(room, []); rooms.get(room).push(r); }
        const roomNames = [...rooms.keys()].sort((a, b) => (a === "outside any room") - (b === "outside any room") || a.localeCompare(b));
        return html`<div class="group">
          <button class="grouphead" @click=${() => this._toggle(key)}>
            <ha-icon icon=${this._open.has(key) ? "mdi:chevron-down" : "mdi:chevron-right"}></ha-icon>
            <b>${floor}</b> <span class="muted small">${rows.length} proxies · ${rooms.size} rooms</span>
            <span class="grow"></span>${this._countPills(this._counts(rows))}
          </button>
          ${this._open.has(key) ? roomNames.map((room) => {
            const rr = rooms.get(room), rkey = `room:${floor}:${room}`;
            return html`<div class="room">
              <button class="grouphead sub" @click=${() => this._toggle(rkey)}>
                <ha-icon icon=${this._open.has(rkey) ? "mdi:chevron-down" : "mdi:chevron-right"}></ha-icon>
                ${room} <span class="muted small">${rr.length}</span>
                <span class="grow"></span>${this._countPills(this._counts(rr))}
              </button>
              ${this._open.has(rkey) ? html`<div class="wrap"><table>
                <tr><th>Proxy</th><th>Status</th><th class="num">Last heard</th>${showCorr ? html`<th class="num" title="calibration correction factor">Corr.</th>` : nothing}<th class="num">Height</th></tr>
                ${rr.slice().sort((a, b) => (this._status(a) === "ok") - (this._status(b) === "ok") || a.slug.localeCompare(b.slug)).map((r) => {
                  const st = this._status(r);
                  return html`<tr>
                    <td><b>${proxyName(this.data, r.address || r.slug)}</b><br><span class="muted small">${r.slug}${r.address ? ` · ${r.address}` : ""}${r.firmware ? html`<br>${r.firmware}` : nothing}</span></td>
                    <td><span class="pill ${st === "ok" ? "ok" : st === "quiet" ? "quiet" : st === "offline" ? "bad" : "warn"}" title=${r.firmware_behind || st}>${st}</span></td>
                    <td class="num">${r.last_seen_age != null ? fmtAge(r.last_seen_age) : r.age != null ? fmtAge(r.age) : "—"}</td>
                    ${showCorr ? html`<td class="num">${r.correction != null ? fmtNum(r.correction, 3) : "—"}</td>` : nothing}
                    <td class="num">${r.height != null ? fmtLen(r.height, this.hass) : "—"}</td>
                  </tr>`;
                })}
              </table></div>` : nothing}
            </div>`;
          }) : nothing}
        </div>`;
      })}
      ${(rx?.unplaced || []).length ? html`<details><summary>Heard but not placed (${rx.unplaced.length})</summary>
        <ul class="plain">${rx.unplaced.map((u) => html`<li><b>${u.name || u.slug}</b> <span class="muted small">${u.address}${u.area ? ` · ${u.area}` : ""} · ${fmtAge(u.last_seen_age)} ago</span></li>`)}</ul></details>` : nothing}
      ${(diag.unmatched_receivers || []).length ? html`<details open><summary>Naming mismatches (${diag.unmatched_receivers.length})</summary>
        <ul class="plain">${diag.unmatched_receivers.map((u) => html`<li><b>${u.entity_id}</b> on ${u.floor}${u.suggested ? html` → suggested <code>${u.suggested}</code>` : nothing}</li>`)}</ul></details>` : nothing}
      <details @toggle=${(e) => { if (e.target.open && !this._linking) this._loadLinking(); }}><summary>What each proxy hears right now</summary>
        <p class="small muted">One row per placed proxy: which things it currently reports a distance for, and how far. <b>live</b> = it heard a tracked device in the last minute; <b>silent</b> = it is fine but nothing tracked is in its range right now (normal for a proxy in an empty room; worth a look only if it stays silent while people walk past it); <b>unmatched</b> = no Bermuda proxy has that name, so fix the placement on the Edit page. Unplaced proxies are not shown because their readings are never used.</p>
        ${this._linking ? html`<div class="wrap"><table>
          <tr><th>Proxy</th><th>Status</th><th class="num">Reporting</th><th>Things heard</th></tr>
          ${(this._linking.placed || []).map((p) => {
            const rows = (p.sensors || p.readings || []).filter((d) => d.state != null && d.state !== "unknown" && d.state !== "unavailable");
            return html`<tr>
              <td>${proxyName(this.data, p.address || p.entity_id || p.receiver || p.slug)}<br><span class="muted small">${p.floor || ""}</span></td>
              <td><span class="pill ${p.status === "live" ? "ok" : "warn"}">${p.status}</span></td>
              <td class="num">${p.reporting_count ?? rows.length} / ${p.sensor_count ?? (p.sensors || []).length}</td>
              <td class="small">${rows.length ? rows.map((d) => `${thingName(this.data, d.device || d.entity)} ${fmtLen(Number(d.state ?? d.distance), this.hass)}`).join(" · ") : html`<span class="muted">nothing tracked in range</span>`}</td>
            </tr>`;
          })}
        </table></div>` : html`<div class="muted small">Loading…</div>`}
      </details>
    </section>`;
  }

  _isAdmin() { return this.hass?.user?.is_admin !== false; }

  // --- Reporting a problem --------------------------------------------------------

  _renderProblem() {
    return html`<section class="card">
      <h3>Something wrong?</h3>
      <div class="muted small">A report needs this browser's details, which HA's diagnostics file does not have, and that file too: Settings → Devices &amp; services → PitterPatter → ⋮ → Download diagnostics. It has counts and timings only, no names, addresses or plan.</div>
      <div class="row">
        ${uiButton({ label: "Report a problem", kind: "outline", icon: "mdi:github", onClick: () => window.open(reportUrl(debugInfo(this.hass, this.data)), "_blank", "noopener") })}
        ${uiButton({ label: "Copy debug info", kind: "text", icon: "mdi:content-copy", onClick: async () => toast(this, (await copyText(debugInfo(this.hass, this.data))) ? "Debug info copied" : "Could not copy: use Report a problem") })}
      </div>
    </section>`;
  }

  // --- Tuning --------------------------------------------------------------------

  _renderTuning() {
    const spec = this.data?.tuning_spec || {};
    // What is stored as changed comes first. By the stored values, so a field does not jump while it is being typed in.
    const saved = this.data?.layout?.tuning || {};
    const groups = new Map([["Changed", []]]);
    for (const [key, s] of Object.entries(spec)) {
      const name = tuningChanged(saved[key], s.default) ? "Changed" : s.group || "Other";
      groups.set(name, [...(groups.get(name) || []), key]);
    }
    const field = (key) => {
      const s = spec[key];
      if (!s) return nothing;
      const v = this._tuning[key];
      const set = (value) => { this._tuning = { ...this._tuning, [key]: value }; };
      const [label, help] = tuningText(key, s);
      if (!tuningMatches(key, label, help, this._tfilter)) return nothing;
      const changed = tuningChanged(v, s.default);
      let control;
      if (s.type === "map") control = html`<span class="chips"><b>${label}</b> <span class="muted">${Object.entries(v || {}).map((e) => e.join(": ")).join(", ") || "none"}</span></span>`;   // set by service only
      else if (s.type === "bool") control = html`<span class="chips">${uiSwitch({ label, checked: v == null ? !!s.default : !!v, onChange: set })}</span>`;
      else if (s.type === "list") {   // of thing classes
        const on = Array.isArray(v) ? v : s.default;
        control = html`<span class="chips"><b>${label}</b>${THING_CLASSES.filter(([cls]) => cls).map(([cls, name]) => uiSwitch({ label: name, checked: on.includes(cls), onChange: (yes) => set(yes ? [...on, cls] : on.filter((c) => c !== cls)) }))}</span>`;
      }
      else if (s.type === "sensor") control = uiSelect({ label, value: v ?? s.default, options: pressureSensors(this.hass, v), onChange: set, style: "min-width: 220px" });
      else if (s.type === "str") control = uiSelect({ label, value: v ?? s.default, options: s.choices.map((c) => ({ value: c, label: c })), onChange: set, style: "min-width: 220px" });
      else control = uiField({ label, type: "number", step: s.type === "int" ? 1 : "any", min: s.min, max: s.max, placeholder: String(s.default), value: v == null ? "" : v, onChange: (val) => set(val === "" ? null : Number(val)), style: "width: 220px" });
      const reset = () => { const t = { ...this._tuning }; delete t[key]; this._tuning = t; };
      return html`<div class="tfield">${control}
        <code class="hint">${key}${changed ? html` <span class="chg">changed</span>${s.type === "map" ? nothing : html` <a class="treset" href="#" @click=${(e) => { e.preventDefault(); reset(); }}>reset</a>`}` : nothing}</code>
        <span class="thelp">${tuningHelpLine(key, help, s.default, isImperial(this.hass))}${key === "election_log_hours" && this._logUse?.files ? ` On disk now: ${fmtNum(this._logUse.bytes / 1048576, 0)} MB in ${this._logUse.files} files.` : ""}</span></div>`;
    };
    const shown = (keys) => keys.filter((k) => spec[k] && tuningMatches(k, ...tuningText(k, spec[k]), this._tfilter));
    return html`<section class="card wide">
      <h3>Tuning <span class="muted small">applies live, no restart · distances here are metres, the solver's own unit</span></h3>
      <div class="row"><input class="tfilter" type="search" placeholder="Filter by key, label or help" aria-label="Filter tuning keys" .value=${this._tfilter} @input=${(e) => { this._tfilter = e.target.value; }}></div>
      ${!this.data || spec.outside_faint_prox ? nothing : html`<p class="small muted">The settings for cats and dogs come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-pets" target="_blank" rel="noopener">PitterPatter: Pets</a>.</p>`}
      ${absent(this.data, "pitterpatter_wifi") ? html`<p class="small muted">How much Wi-Fi counts in choosing a phone's floor comes with the add-on <a href="https://github.com/davidcoulson/pitterpatter-wifi" target="_blank" rel="noopener">PitterPatter: Wi-Fi</a>.</p>` : nothing}
      ${absent(this.data, "pitterpatter_people") || absent(this.data, "pitterpatter_people_apple") ? html`<p class="small muted">${absent(this.data, "pitterpatter_people")
        ? html`The GPS settings for people, and two more for their phones and watches, come with the add-on <a href="https://github.com/davidcoulson/pitterpatter-people" target="_blank" rel="noopener">PitterPatter: People</a>. ` : nothing}${absent(this.data, "pitterpatter_people_apple")
        ? html`The settings under People for a phone together with a watch do nothing without the add-on <a href="https://github.com/davidcoulson/pitterpatter-people-apple" target="_blank" rel="noopener">PitterPatter: Apple Devices</a>.` : nothing}</p>` : nothing}
      ${[...groups].map(([name, keys]) => {
        const vis = shown(keys);
        if (!vis.length) return nothing;
        const chg = vis.filter((k) => tuningChanged(this._tuning[k], spec[k].default)).length;
        // Closed until asked for: eighty-odd knobs at once hid the few anyone changes. A filter opens what it matches.
        return html`<details class="tgroup" ?open=${!!this._tfilter || name === "Changed"}><summary><b>${name}</b> <span class="muted small">${vis.length} setting${vis.length === 1 ? "" : "s"}${chg ? html` · <span class="chg">${chg} changed</span>` : nothing}</span></summary><div class="row">${keys.map(field)}</div></details>`;
      })}
      <div class="row">${uiButton({ label: "Apply", kind: "primary", onClick: () => this._saveTuning() })}${uiButton({ label: "Restore defaults", kind: "text", onClick: () => this._resetTuning() })}</div>
    </section>`;
  }

  async _clearHistory(entity) {
    if (!(await confirmAsync(entity ? `Forget the recorded positions of ${thingName(this.data, entity)}?` : "Forget every thing's recorded positions?", { ok: "Forget", danger: true }))) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/history/clear", ...(entity ? { entity } : {}) });
    if (r) toast(this, `History cleared (${r.removed} file${r.removed === 1 ? "" : "s"} rewritten)`);
  }

  _renderHistory() {
    const ents = this.data?.entities || [];
    return html`<section class="card">
      <h3>Position history</h3>
      <p class="small muted">The scrubber on the Live page replays these; this is only where they can be forgotten.</p>
      <div class="row">
        ${uiSelect({ label: "Thing", value: this._histEnt || "", options: [{ value: "", label: "every thing" }, ...ents.map((e) => ({ value: e, label: thingName(this.data, e) }))], onChange: (v) => { this._histEnt = v; }, style: "min-width: 220px" })}
        ${uiButton({ label: "Clear history", kind: "danger", onClick: () => this._clearHistory(this._histEnt || null) })}
      </div>
    </section>`;
  }

  static styles = [sharedStyles, widgetStyles, css`
    :host { display: block; overflow: auto; }
    .cols { grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); }
    .card.wide, details.fold { grid-column: 1 / -1; }
    details.fold > summary, details.tgroup > summary { cursor: pointer; padding: 8px 4px; }
    details.fold > .cols { margin-top: 8px; }
    section.receivers { grid-column: 1 / -1; }
    .attention { margin: 8px 0; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .group { border-top: 1px solid var(--divider-color); margin-top: 6px; }
    .grouphead { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; background: transparent; border: 0; padding: 8px 4px; font: inherit; color: inherit; cursor: pointer; border-radius: 6px; }
    .grouphead:hover { background: var(--secondary-background-color); }
    .grouphead.sub { padding-left: 28px; font-size: 13px; }
    .grouphead ha-icon { --mdc-icon-size: 20px; color: var(--secondary-text-color); }
    .room .wrap { padding-left: 28px; margin-bottom: 8px; }
    .counts { display: inline-flex; gap: 4px; }
    ul.plain { list-style: none; padding: 0; margin: 6px 0; }
    ul.plain li { padding: 3px 0; }
    details { margin-top: 8px; }
    summary { cursor: pointer; }
    .tfield { display: inline-flex; flex-direction: column; gap: 2px; }
    .tfield .hint { font-size: 11px; color: var(--secondary-text-color); padding-left: 2px; }
    .tfilter { box-sizing: border-box; width: 280px; max-width: 100%; padding: 8px 10px; border: 1px solid var(--divider-color); border-radius: 6px; background: var(--card-background-color); color: var(--primary-text-color); font: inherit; }
    .tfield { max-width: 260px; }
    .tfield .thelp { font-size: 11px; color: var(--secondary-text-color); padding-left: 2px; overflow-wrap: anywhere; }
    .chg { color: var(--warning-color, #f59e0b); font-weight: 600; }
    .tfield .treset { color: var(--primary-color); }
    @media (pointer: coarse) { .tfield .treset { display: inline-block; padding: 8px 6px; } }
    .ponly { display: none; }
    @media (max-width: 720px) { .ponly { display: inline; } .p-5 tr > :nth-child(5) { display: none; } .tfield { max-width: none; } .cols { grid-template-columns: 1fr; } .tfield, .tfield > * { width: 100%; } }
  `];
}

if (!customElements.get("pitterpatter-health")) customElements.define("pitterpatter-health", PitterPatterHealth);

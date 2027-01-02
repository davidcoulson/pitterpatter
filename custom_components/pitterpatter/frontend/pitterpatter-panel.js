/**
 * PitterPatter panel: a native Home Assistant custom panel (no iframe).
 *
 * One websocket subscription (pitterpatter/subscribe) feeds every mode; the
 * request/response commands in ws.py do the rest. One screen, the map (live),
 * with every other page opened from it and a way back:
 *   live         the floor plan with things, trails, a history scrubber and who
 *                is where, listed by thing or by room (pitterpatter-occupancy)
 *   status       "Is it working?", under Settings and from the header's warning chip (pitterpatter-status)
 *   settings     the way to the pages below
 *   things       the household: people, pets and things, and the guided add
 *   edit         the floor-plan editor
 *   proxies      proxy health, grouped by floor and room (under Advanced in Settings)
 *   bermuda      what is heard but not tracked, Find My and Tiles, and Bermuda's global options
 *   privacy      forgetting history
 *   extras       the add-ons: what each adds and whether it is installed
 *   tools        the setup pages not named under Advanced
 *   tuning       live tuning
 * An add-on can add a mode, or take the place of one (pitterpatter-addons.js).
 */
import * as lit from "./lit.js";
import * as ui from "./pitterpatter-ui.js";
import { LitElement, html, css, nothing } from "./lit.js";
import { distanceColour, PitterPatterMap, thingColor, thingHue, staleness, shortAge, longAge, heatCells, pointInPolygon, polygonCentroid } from "./pitterpatter-map.js";
import * as map from "./pitterpatter-map.js";   // whole, for the add-ons' tabs
import { pickedStyle, sharedStyles, widgetStyles, timelineStyles, fmtAge, fmtNum, toast, confirmAsync, ensureHaComponents, uiSelect, uiSwitch, uiButton, callWS, sortFloors, thingName, proxyName, fmtLen, fmtSpeed, classIcon, pronounsFor, uiIconButton, uiSegmented, isImperial, mapOverlayStyles, renderScaleBar, signalLegend, mapUrlFor, retryWait, loadLayout, subscribePositions } from "./pitterpatter-ui.js";
import { markShapes, MARK_VIEWBOX } from "./pitterpatter-icons.js";
import { shownConf } from "./pitterpatter-where.js";
import { beings, face, locationOf, petBattery, PET_CLASSES } from "./pitterpatter-groups.js";
import { batteryLevel, BATTERY_LOW, BATTERY_CRITICAL } from "./pitterpatter-live-battery.js";
import "./pitterpatter-history.js";
import { spotInRoom, askStrimmer, firstName, trackedPeople, HISTORY_HOURS, historyRequest, staysFromHistory, longStays, roomSince, SHORT_VISIT_SECS } from "./pitterpatter-occupancy-data.js";
import { panelTabs, allowed, shown, tabTag, said, slot, guarded, answered, drawn } from "./pitterpatter-addons.js";
import { otherModels, fittedBy } from "./pitterpatter-feedback.js";
import "./pitterpatter-addon-box.js";
import { statusOf, chipText } from "./pitterpatter-status.js";
import { setupSteps } from "./pitterpatter-setup.js";
import { debugInfo, reportUrl, copyText } from "./pitterpatter-debug.js";

// What this page is running: the version of the files it was loaded from
// (pitterpatter-version.js), not the one in its URL - see that file.
import { VERSION as PANEL_VERSION } from "./pitterpatter-version.js";
import "./pitterpatter-devices.js";
import "./pitterpatter-health.js";
import "./pitterpatter-occupancy.js";
import "./pitterpatter-edit.js";
import "./pitterpatter-stack.js";
import { carryOverSaved } from "./pitterpatter-saved.js";

carryOverSaved();   // before anything here reads a saved choice

// No advised spots: one array for every render, so the editor does not see a
// new value (and repaint) each time the clock ticks.
const NO_SPOTS = Object.freeze([]);

const MODES = [
  ["live", "Live", "mdi:map-marker-radius"],
  ["status", "Is it working?", "mdi:heart-pulse"],
  ["settings", "Settings", "mdi:cog-outline"],
  ["things", "Household", "mdi:account-group-outline"],
  ["edit", "Edit floor plan", "mdi:vector-polygon"],
  ["proxies", "Proxies", "mdi:access-point-network"],
  ["bermuda", "Find My and Tiles", "mdi:tag-multiple"],
  ["privacy", "Privacy and data", "mdi:shield-lock-outline"],
  ["extras", "Extras", "mdi:puzzle-outline"],
  ["tools", "More tools", "mdi:wrench-outline"],
  ["tuning", "Tuning", "mdi:chart-timeline-variant"],
];
const CORE_MODES = new Set(MODES.map(([id]) => id));
// The core's setup pages; add-ons' tabs with setup: true join them.
const SETUP_MODES = ["proxies", "bermuda", "tuning"];
// Listed by name under Advanced in Settings; the rest of the setup pages are under "More tools".
const ADVANCED_MODES = ["proxies", "tuning"];
const TOOL_HINTS = { proxies: "Where they are and how they are doing", bermuda: "Everything the proxies hear, Find My keys, Tiles and global settings", tuning: "The positioning settings" };
// The add-ons, for the Extras page: [domain, repository, name, what it adds].
const EXTRAS = [
  ["pitterpatter_people", "pitterpatter-people", "People", "Arrivals and departures, GPS for someone the house has lost, and a Slept In sensor for each person"],
  ["pitterpatter_people_apple", "pitterpatter-people-apple", "Apple Devices", "Whether a watch is worn and a phone, iPad or Mac is in use (needs People)"],
  ["pitterpatter_pets", "pitterpatter-pets", "Pets", "Rules for cats and dogs, activity from motion collars, and a Slept In sensor for each pet"],
  ["pitterpatter_pets_toybox", "pitterpatter-pets-toybox", "Pets Toybox", "A cat board card, and holiday and away pictures"],
  ["pitterpatter_vacuums", "pitterpatter-vacuums", "Vacuums", "Robot vacuums on the plan"],
  ["pitterpatter_radar", "pitterpatter-radar", "Radar", "mmWave presence sensors on the plan"],
  ["pitterpatter_wifi", "pitterpatter-wifi", "Wi-Fi", "With UniFi: home by Wi-Fi, a floor hint and a signal map"],
  ["pitterpatter_calibration", "pitterpatter-calibration", "Calibration", "Measures and corrects how far each proxy reads long or short"],
  ["pitterpatter_lab", "pitterpatter-lab", "Lab", "Accuracy figures, trying a setting, and where one more proxy would help"],
];
const FLOOR_MODES = new Set(["live", "edit"]);
// Pages with no form to lose: they reload themselves into a new version (Edit too, with no draft).
const AUTO_RELOAD_MODES = new Set(["live", "status", "settings", "tools", "extras"]);
const EDIT_RELOAD_MS = 15000;   // how long after the tab comes back Edit may still reload itself

/** Reload into the installed version. Home Assistant's service worker answers
 *  same-site files from its cache and refreshes that copy behind the scenes, so a
 *  plain reload brings the old panel back once more: drop PitterPatter's files first. */
async function reloadFresh(stillWanted = () => true) {
  const mine = (req) => { const u = new URL(req.url); return u.origin === location.origin && u.pathname.startsWith("/pitterpatter/"); };
  const drop = (async () => {
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      await Promise.allSettled((await cache.keys()).filter(mine).map((req) => cache.delete(req)));
    }
  })().catch(() => { /* no Cache Storage (plain http): nothing cached there to drop */ });
  // A cache that never answers must not hold the reload back.
  await Promise.race([drop, new Promise((r) => setTimeout(r, 3000))]);
  if (stillWanted()) window.location.reload();
}
// Pages that change the layout, the things or Bermuda, or expose every
// address the house hears: administrators only (the backend refuses the
// commands too; this just keeps the tabs out of a non-admin's way).
const ADMIN_MODES = new Set(["edit", "things", "bermuda", "proxies", "tuning", "privacy", "extras"]);
// Modes from older versions still stored in the browser.
const MODE_ALIASES = { devices: "things", health: "proxies", trackers: "things", occupancy: "live" };
const REPO_URL = "https://github.com/davidcoulson/pitterpatter";

/** Seconds as "40 min" / "2.5 h". */
function shortSpan(secs) {
  if (!(secs > 0)) return "0 min";
  if (secs < 3600) return `${Math.max(1, Math.round(secs / 60))} min`;
  return `${(secs / 3600).toFixed(secs < 36000 ? 1 : 0)} h`;
}


/** Seconds unheard before a thing is shown as a ghost (tuning stale_after_secs). */
const staleAfterOf = (data) => {
  const own = data?.layout?.tuning?.stale_after_secs, dflt = data?.tuning_spec?.stale_after_secs?.default;
  return typeof own === "number" ? own : typeof dflt === "number" ? dflt : 120;
};

/** Who is shown and as which thing: the one choice for the map, the list and the floor counts. */
const leadsOf = (rows, data, hass) => beings(rows, data?.layout, hass, (p) => staleness(p, staleAfterOf(data)).ghost);

class PitterPatterPanel extends LitElement {
  static properties = {
    _spots: { state: true },
    hass: { attribute: false },
    narrow: { type: Boolean },
    panel: { attribute: false },
    route: { attribute: false },
    _mode: { state: true },
    _data: { state: true },
    _positions: { state: true },
    _now: { state: true },        // ticks every second, for the countdown
    _intervalMenu: { state: true }, // the countdown's refresh menu is open
    _floor: { state: true },
    _show: { state: true },       // what Live is to show (the status page's "Show it on the map", or a view), until it has taken it
    _error: { state: true },
    _skipSetup: { state: true },   // "Show the map" on the first-run checklist, until the page is left
    _rooms: { state: true },       // Live shows the rooms instead of the map: that tab is the picked one
  };

  constructor() {
    super();
    this._mode = (() => {
      try {
        const m = localStorage.getItem("pitterpatter.mode") || "live";
        // The Occupancy page is now the list grouped by room.
        if (m === "occupancy") { this._show = { view: "rooms" }; localStorage.setItem("pitterpatter.live.group", "rooms"); localStorage.setItem("pitterpatter.mode", "live"); }
        return MODE_ALIASES[m] || m;
      } catch { return "live"; }
    })();
    this._trail = [];   // the pages gone through from the map, for Back
    // The remembered page may be an add-on's that has not registered yet: Live until it does (_onAddons).
    if (!this._modes().some(([id]) => id === this._mode)) { this._awaited = this._mode; this._mode = shown("live", this._modes()); }
    this._data = null;
    this._positions = { positions: [], offline_receivers: [], stamp: 0 };
    this._now = Date.now() / 1000;
    this._floor = null;
    this._unsub = null;
    this._subError = null;
    this._heard = {};   // when each thing was last in a cycle's rows: newer than the layout's last_seen
    this._error = null;
  }

  connectedCallback() {
    super.connectedCallback();
    // HA's form elements are loaded by HA itself; make sure they exist before
    // the first render so the modes pick them instead of the plain fallbacks.
    ensureHaComponents().then(() => this.requestUpdate());
    // "Add a pet" on a dashboard card links here (?add=pet).
    const add = typeof location !== "undefined" && new URLSearchParams(location.search).get("add");
    if (add === "pet") {
      this._mode = "things";
      this._openAdd = add;
      history.replaceState(history.state, "", location.pathname);
    }
    this._load();
    this._subscribe();
    this._clock = setInterval(() => { this._now = Date.now() / 1000; }, 1000);
    // Back in view: fetch the layout again, which carries the installed version.
    // Edit too, even with a draft: new data never replaces a draft (pitterpatter-edit _syncDraft).
    this._onVisible = () => {
      if (document.visibilityState !== "visible" || !(AUTO_RELOAD_MODES.has(this._mode) || this._mode === "edit")) return;
      this._shownAt = Date.now();
      this._load();
    };
    document.addEventListener("visibilitychange", this._onVisible);
    window.addEventListener("pitterpatter-addons", this._onAddons);
    window.addEventListener("popstate", this._onPop);
    window.addEventListener("keydown", this._onEscape);
    this._path = typeof location !== "undefined" ? location.pathname : "";
    this._popping = this._backing = false;
    this._depthWas = null;
    this._onAddons();   // one may have registered while the panel was not listening
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._clock);
    document.removeEventListener("visibilitychange", this._onVisible);
    window.removeEventListener("pitterpatter-addons", this._onAddons);
    window.removeEventListener("popstate", this._onPop);
    window.removeEventListener("keydown", this._onEscape);
    if (this._unsub) { this._unsub.then((u) => u()).catch(() => {}); this._unsub = null; }
  }

  willUpdate(changed) {
    // Here, not connectedCallback: hass can arrive later, and with a new connection after a re-login.
    if (changed.has("hass")) askStrimmer(this.hass?.connection);
    // A page remembered in this browser may be one this user cannot open (an
    // admin used it last): Live instead, as the tabs offer. At every render, not only when hass changes: an
    // add-on's tab for administrators can take the place of the open page, or of Live itself, at any time.
    if (this.hass?.user) this._mode = shown(this._mode, this._modes());
  }

  updated(changed) {
    const now = Date.now();
    if (changed.has("hass") && this.hass && (!this._data || this._loadFailedAt) && !this._loading && !retryWait(this._loadFailedAt, now)) this._load();
    if (changed.has("hass") && this.hass && !this._unsub && !retryWait(this._subFailedAt, now)) this._subscribe();
    this._autoReload();
    // Only when the depth changes: a dialog of Home Assistant's has its own entry on top of ours.
    const depth = this._depth();
    if (depth !== this._depthWas) { this._depthWas = depth; this._syncHistory(); }
  }

  /** A page with no form, or Edit at rest (pitterpatter-edit atRest) just after the tab came back
   * into view: nobody is mid-drag or mid-word on a page they were not looking at. */
  _nothingToLose() {
    if (AUTO_RELOAD_MODES.has(this._mode)) return true;
    return this._mode === "edit" && Date.now() - (this._shownAt || 0) < EDIT_RELOAD_MS
      && !!this.renderRoot?.querySelector("pitterpatter-edit")?.atRest;
  }

  /** A newer version is installed: reload into it while the tab is in view on
   * a page with nothing to lose (_nothingToLose; any other page may hold a
   * draft and keeps the banner's button). Once per version per tab, so a browser that
   * serves the old files again cannot loop. */
  _autoReload() {
    const installed = this._data?.app_version;
    if (!installed || !PANEL_VERSION || installed === PANEL_VERSION || this._data?.restart_needed) return;
    if (!this.isConnected || document.visibilityState !== "visible" || !this._nothingToLose()) return;
    try {
      if (sessionStorage.getItem("pitterpatter.autoReloaded") === installed) return;
      sessionStorage.setItem("pitterpatter.autoReloaded", installed);
    } catch { return; }
    // Moved to a page with a draft while the cache was cleared: stay, and try again on the way back.
    reloadFresh(() => {
      if (this.isConnected && document.visibilityState === "visible" && this._nothingToLose()) return true;
      try { sessionStorage.removeItem("pitterpatter.autoReloaded"); } catch { /* reload offered by the banner */ }
      return false;
    });
  }

  async _load() {
    if (!this.hass) return;
    const data = await loadLayout(this);
    if (!data) return;
    this._data = data;
    this._loadedAt = Date.now() / 1000;
    this._heard = {};   // the layout's last_seen is as new, and has dropped what was forgotten
    if (this._positions.stamp) this._positions = { ...this._positions, offline_receivers: data.offline_receivers || [] };
    const floors = data.layout?.floor || [];
    if (!this._floor || !floors.some((f) => f.name === this._floor)) this._floor = floors[0]?.name || null;
    this._error = null;
  }

  _subscribe() {
    subscribePositions(
      this,
      (payload) => {
        this._positions = payload;
        this._subError = null;
        for (const p of payload.positions || []) if (p.updated > 0) this._heard[p.ent] = { updated: p.updated, zone: p.zone, floor: p.floor };
        // Heard with too little to place: the time is newer, the place is the last one.
        for (const [ent, updated] of Object.entries(payload.seen || {})) this._heard[ent] = { ...(this._heard[ent] || this._data?.last_seen?.[ent]), updated };
        this._now = Date.now() / 1000;
        // Changed somewhere else (a warning ignored on a phone, say): read it again, but not under an editor's unsaved work.
        if (["live", "status"].includes(this._mode) && payload.layout_version != null && this._data?.version != null && payload.layout_version !== this._data.version
          && !this._loading && !retryWait(this._loadFailedAt, Date.now())) this._load();
      },
      (e) => { this._subError = said(e); this._error = `live updates: ${this._subError}`; },
    );
  }

  _isAdmin() { return this.hass?.user?.is_admin !== false; }

  /** The tables of the tabs, with the add-ons' in them. */
  /** The Advice page's "Show on plan": the spots it proposes, marked in the editor. */
  _onShowSpots = ({ detail: { spots, floor } }) => { this._floor = floor; this._setMode("edit"); this._spots = spots; };

  _tabs() { return panelTabs({ modes: MODES, setup: SETUP_MODES, floors: FLOOR_MODES, admin: ADMIN_MODES }); }

  _modes() {
    return allowed(this._tabs(), this._isAdmin());
  }

  /** An add-on registered: draw its tab, and open it if it is the remembered page and nobody has picked another. */
  _onAddons = () => {
    if (this._awaited && this._modes().some(([id]) => id === this._awaited)) {
      this._mode = this._awaited;
      this._awaited = null;
    }
    this.requestUpdate();
  };

  /** Switch pages. `target` is a mode id, or {mode, thing} to open that
   * thing's dialog once the destination page has loaded - which is how the
   * Live card's edit button reaches the thing settings without a second
   * copy of the dialog living here. {add} opens the guided add there, and
   * {look} the map's options. */
  /** The editor holds an unsaved draft in the page: ask before anything that
   * would replace it (another floor, another page). True to go ahead. */
  async _mayLeaveEdit(what) {
    const editor = this.renderRoot?.querySelector("pitterpatter-edit");
    return !editor?.unsaved || await editor.confirmLeave(what);
  }

  async _setMode(target) {
    const { mode: wanted, thing, add, look, show, tool, floor } = typeof target === "string" ? { mode: target } : (target || {});
    const mode = shown(wanted, this._modes());
    if (this._mode === "edit" && mode !== "edit" && !(await this._mayLeaveEdit(`Leave the floor plan`))) return false;
    this._awaited = null;
    if (mode !== this._mode) {
      const at = this._trail.indexOf(mode);
      // A page that went (an add-on removed, access lost) is not one to go back to.
      const from = this._modes().some(([id]) => id === this._mode) ? [this._mode] : [];
      this._trail = mode === "live" ? [] : at >= 0 ? this._trail.slice(0, at) : [...this._trail, ...from];
    }
    this._keepLive(mode);
    this._mode = mode;
    this._openThing = mode === "things" ? thing || null : null;
    this._openAdd = mode === "things" && !!add;
    this._openLook = mode === "live" && !!look;
    this._show = mode === "live" ? show || (!look && this._kept) || null : null;
    if (look || show) this._skipSetup = true;
    this._editTool = mode === "edit" ? tool || null : null;
    if (mode === "edit" && floor) this._floor = floor;
    if (this._show?.floor && (this._data?.layout?.floor || []).some((f) => f.name === this._show.floor)) this._floor = this._show.floor;
    if (mode === "status") this._load();   // how long a proxy has been quiet is as of the last read
    if (mode !== "edit") this._spots = NO_SPOTS;
    try { localStorage.setItem("pitterpatter.mode", mode); } catch { /* private mode */ }
  }

  _onLayoutChanged() { this._load(); }

  /** One page back: the one this was opened from, else (a remembered page) the one that lists it. */
  /** Leaving Live: another page takes its element with it, so note the view and the pick to give the next one. */
  _keepLive(next) {
    if (this._mode !== "live" || next === "live") return;
    const live = this.renderRoot?.querySelector?.("pitterpatter-live");
    this._kept = live ? { thing: live._selected, view: live._group } : null;
  }

  _trailOf() {
    if (this._trail.length) return this._trail;
    if (["settings", "status"].includes(this._mode)) return ["live"];
    return this._tabs().setup.includes(this._mode) && !ADVANCED_MODES.includes(this._mode) ? ["live", "settings", "tools"] : ["live", "settings"];
  }

  _back() {
    this._trail = this._trailOf();
    return this._setMode(this._trail.at(-1));
  }

  // --- Back and Escape ------------------------------------------------------
  // The browser's history is kept as deep as the app is: one entry of ours for each thing Back would close (the card
  // over the map, each page gone through), so that Back closes those before it leaves the app.

  _live() { return this.renderRoot?.querySelector?.("pitterpatter-live"); }

  _depth() {
    if (this._mode !== "live") {
      const trail = this._trailOf();
      return this._mode ? trail.length + (this._kept?.thing && trail.includes("live") ? 1 : 0) : 0;
    }
    const live = this._live();
    return Math.max(live?.depth || 0, this._show?.thing ? 1 : 0);
  }

  _syncHistory() {
    if (!this.isConnected || this._popping || this._backing || typeof history === "undefined") return;
    const want = this._depth(), have = history.state?.pitterpatter || 0;
    for (let n = have + 1; n <= want; n++) history.pushState({ pitterpatter: n }, "");
    if (want < have) { this._popping = true; history.go(want - have); }
  }

  /** Back was pressed. An entry of Home Assistant's own (a dialog over the panel) leaves ours where it was: nothing to do. */
  _onPop = async () => {
    if (this._popping) { this._popping = false; this._syncHistory(); return; }
    if (location.pathname !== this._path) return;   // another panel's history
    const have = history.state?.pitterpatter || 0, depth = this._depth();
    if (have > depth) return;   // Forward: nothing to reopen, and not to be undone
    // Unsaved floor plan: the entry goes back before the question, and again after each further Back,
    // so that none of them can leave the panel while it waits for its answer.
    if (this.renderRoot.querySelector?.("pitterpatter-edit")?.unsaved) {
      for (let n = have + 1; n <= depth; n++) history.pushState({ pitterpatter: n }, "");
    }
    if (this._backing) return;
    this._backing = true;
    try {
      for (let n = depth - have; n > 0; n--) {
        if (await this._backOne() === false) break;   // Leave was declined, or nothing to close
      }
    } finally { this._backing = false; }
    this._depthWas = this._depth();
    this._syncHistory();
  };

  _backOne() {
    if (this._mode === "live") return this._live()?.closeTop();
    if (this.renderRoot.querySelector("pitterpatter-devices")?.closeTop()) return undefined;
    return this._back();
  }

  _onEscape = (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || this._mode !== "live") return;
    // A field or a dialog (ours, or Home Assistant's over the panel) has its own Escape.
    if (e.composedPath().some((el) => /^(input|select|textarea)$|dialog/.test(el.localName || "") || el.getAttribute?.("role")?.includes("dialog"))) return;
    this._live()?.closeTop();
  };

  _navRow(icon, label, hint, onClick) {
    return html`<button class="navrow" @click=${onClick}><ha-icon icon=${icon}></ha-icon>
      <span class="navtext"><span>${label}</span>${hint ? html`<span class="muted small">${hint}</span>` : nothing}</span>
      <ha-icon class="go" icon="mdi:chevron-right"></ha-icon></button>`;
  }

  /** The setup rows, and the add-ons' other tabs, which Settings lists itself. */
  _listed() {
    const { setup, addon } = this._tabs(), ids = new Set(setup), open = this._modes();
    // "other": the ones with no row of their own in Settings (the core's setup pages are under Advanced).
    return { tools: open.filter(([id]) => ids.has(id)), other: open.filter(([id]) => addon.has(id) && !ids.has(id) && (!CORE_MODES.has(id) || SETUP_MODES.includes(id))) };
  }

  _renderSettings() {
    const open = new Map(this._modes().map((m) => [m[0], m])), { addon } = this._tabs(), { tools, other } = this._listed();
    const admin = this._isAdmin(), listed = new Set(tools.map(([id]) => id));
    const has = (id) => open.has(id) && !listed.has(id);
    const page = (id, hint) => (has(id) ? this._navRow(open.get(id)[2], open.get(id)[1], addon.has(id) ? "" : hint, () => this._setMode(id)) : nothing);
    const installed = this._data?.addons;
    return html`<div class="page menu">
      ${has("status") ? html`<div class="card">${page("status", "What needs a look, and reporting a problem")}</div>` : nothing}
      ${has("things") ? html`<div class="card">${page("things", "People, pets and things")}</div>` : nothing}
      ${has("edit") ? html`<div class="card"><h3>Home</h3>${page("edit", "Floors, rooms and spots")}</div>` : nothing}
      <div class="card">
        ${this._navRow("mdi:layers-outline", "Map look", "Labels, proxies, trails: what the map draws", () => this._setMode({ mode: "live", look: true }))}
        ${page("privacy", "Clear recorded positions")}
        ${other.map(([id]) => page(id, ""))}
        ${page("extras", installed ? `${EXTRAS.filter(([d]) => installed.includes(d)).length} of ${EXTRAS.length} installed` : "Add-ons")}
        <a class="navrow" href=${REPO_URL} target="_blank" rel="noopener"><ha-icon icon="mdi:github"></ha-icon>
          <span class="navtext"><span>About</span><span class="muted small">PitterPatter ${this._data?.app_version || ""} on GitHub</span></span><ha-icon class="go" icon="mdi:open-in-new"></ha-icon></a>
      </div>
      ${admin || tools.length ? html`<div class="card advanced"><h3>Advanced</h3>
        ${tools.filter(([id]) => ADVANCED_MODES.includes(id)).map(([id, label, icon]) => this._navRow(icon, label, TOOL_HINTS[id], () => this._setMode(id)))}
        ${tools.some(([id]) => !ADVANCED_MODES.includes(id)) ? this._navRow("mdi:wrench-outline", "More tools", tools.filter(([id]) => !ADVANCED_MODES.includes(id)).map(([, label]) => label).join(", "), () => this._setMode("tools")) : nothing}
        ${admin && this._positions?.interval ? html`<div class="navrow"><ha-icon icon="mdi:timer-sand"></ha-icon><span class="navtext"><span>Next update</span></span>${this._renderStamp()}</div>` : nothing}
      </div>` : nothing}
    </div>`;
  }

  _renderTools() {
    const tools = this._listed().tools.filter(([id]) => !ADVANCED_MODES.includes(id));
    return html`<div class="page menu"><div class="card">
      ${tools.length ? tools.map(([id, label, icon]) => this._navRow(icon, label, this._tabs().addon.has(id) ? "" : TOOL_HINTS[id] || "", () => this._setMode(id)))
        : html`<div class="muted">Nothing here.</div>`}
    </div></div>`;
  }

  _status() {
    return statusOf({ data: this._data, positions: this._positions, hass: this.hass, heard: this._heard,
      now: this._now, loadedAt: this._loadedAt, error: this._subError, version: PANEL_VERSION });
  }

  /** A worded warning in the header when something needs somebody; nothing when all is well (the status page is
   * still under Settings). */
  _renderChip() {
    const faults = this._data ? this._status().faults : [{ kind: "error" }];
    if (!faults.length) return nothing;
    const text = chipText(faults);
    return html`<button class="warnchip" title=${`Is it working? ${faults[0].title || text}`} @click=${() => this._setMode("status")}><ha-icon icon="mdi:alert"></ha-icon>${text}</button>`;
  }

  /** The button that puts one fault right, when there is one for this user. */
  _faultButton(fault) {
    const button = (label, icon, onClick) => uiButton({ label, icon, kind: "outline", onClick });
    if (fault.kind === "reload") return button("Reload", "mdi:reload", () => reloadFresh());
    if (fault.kind === "restart") return this.hass?.user?.is_admin ? button("Restart", "mdi:restart", () => this._restartHa()) : nothing;
    if (fault.kind === "setup") return this._isAdmin() ? button("Edit floor plan", "mdi:vector-polygon", () => this._setMode("edit")) : html`<span class="muted small">Ask an administrator.</span>`;
    // A thing never placed on a floor is in the list all the same, so it can be shown.
    return fault.show ? button("Show it on the map", "mdi:map-marker-radius", () => this._setMode({ mode: "live", show: fault.show })) : nothing;
  }

  async _ignoreWarning(key, ignored) {
    if (await callWS(this, this.hass, { type: "pitterpatter/warning/ignore", key, ignored })) this._onLayoutChanged();
  }

  _renderStatus() {
    if (!this._data) return html`<div class="page menu"><div class="card"><h3 class="warntext">PitterPatter did not load</h3><div class="muted small">${this._error}</div></div>${this._renderReport()}</div>`;
    const { faults, ignored, proxies, things, lowBatteries } = this._status();
    const admin = this._isAdmin();
    const ignore = (key, on, label) => (admin ? uiButton({ label, kind: "text", onClick: () => this._ignoreWarning(key, on) }) : nothing);
    const open = new Set(this._modes().map(([id]) => id)), n = faults.length;
    const row = (warn, label, hint, action = nothing) => html`<div class="statusrow"><span class="statusdot ${warn ? "warn" : ""}" aria-hidden="true"></span>
      <span class="navtext"><span>${label}</span>${hint ? html`<span class="muted small">${hint}</span>` : nothing}</span>${action}</div>`;
    const go = (mode, label) => (open.has(mode) ? uiButton({ label, kind: "text", onClick: () => this._setMode(mode) }) : nothing);
    return html`<div class="page menu">
      <div class="card">
        <h3 class=${n ? "warntext" : ""}>${n ? `${n} ${n === 1 ? "thing needs" : "things need"} you` : "All is well"}</h3>
        ${faults.map((f) => html`<div class="fault">${row(true, f.title, f.detail)}<div class="faultact">${this._faultButton(f)}${f.key ? ignore(f.key, true, "Ignore") : nothing}</div></div>`)}
        ${ignored.length ? html`<details class="more"><summary>Ignored (${ignored.length})</summary>${ignored.map((i) => html`<div class="fault">
          <div class="statusrow"><span class="navtext"><span>${i.title}</span><span class="muted small">${i.detail}</span></span></div>
          <div class="faultact">${ignore(i.key, false, "Stop ignoring")}</div></div>`)}</details>` : nothing}
      </div>
      <div class="card">
        ${proxies.placed ? row(faults.some((f) => f.kind === "proxy"), `${proxies.placed - proxies.quiet.length} of ${proxies.placed} proxies working`,
          proxies.unplaced ? `${proxies.unplaced} more heard, not on the plan` : "", go("proxies", "All proxies")) : nothing}
        ${things.total ? row(false, `${things.heard} of ${things.total} things heard lately`, things.heard < things.total ? "The others are away or switched off." : "") : nothing}
        ${lowBatteries || !things.total ? nothing : row(false, "No battery at 20% or below", "")}
        ${this._data?.addons?.includes("pitterpatter_calibration") && open.has("calibration") ? row(false, "Room accuracy", "Measure and correct the proxies", go("calibration", "Improve accuracy")) : nothing}
      </div>
      ${this._renderReport()}
    </div>`;
  }

  _renderReport() {
    return html`<div class="card">
        <h3>Something wrong?</h3>
        <div class="muted small">Send this browser's details and Home Assistant's diagnostics file with a report.</div>
        <details class="more"><summary>Learn more</summary><p class="muted small">The diagnostics file does not have the browser's details. Download it from Settings → Devices &amp; services → PitterPatter → ⋮ → Download diagnostics. It has counts and timings only, no names, addresses or plan.</p></details>
        <div class="row">
          ${uiButton({ label: "Report a problem", kind: "outline", icon: "mdi:github", onClick: () => window.open(reportUrl(debugInfo(this.hass, this._data)), "_blank", "noopener") })}
          ${uiButton({ label: "Copy debug info", kind: "text", icon: "mdi:content-copy", onClick: async () => toast(this, (await copyText(debugInfo(this.hass, this._data))) ? "Debug info copied" : "Could not copy: use Report a problem") })}
        </div>
      </div>`;
  }

  _renderExtras() {
    const installed = this._data?.addons || [];
    return html`<div class="page menu"><div class="card">
      ${EXTRAS.map(([domain, repo, name, what]) => html`<a class="navrow" href=${`https://github.com/davidcoulson/${repo}`} target="_blank" rel="noopener">
        <ha-icon icon=${installed.includes(domain) ? "mdi:check-circle-outline" : "mdi:puzzle-outline"}></ha-icon>
        <span class="navtext"><span>${name}</span><span class="muted small">${what}</span></span>
        ${installed.includes(domain) ? html`<span class="pill ok">installed</span>` : html`<ha-icon class="go" icon="mdi:open-in-new"></ha-icon>`}</a>`)}
    </div></div>`;
  }

  render() {
    const floors = this._data?.layout?.floor || [];
    const mode = this._mode, home = mode === "live" || !mode;
    return html`
      <div class="topbar">
        <ha-menu-button .hass=${this.hass} .narrow=${this.narrow}></ha-menu-button>
        ${home ? html`<span class="brand"><svg class="mark" viewBox=${MARK_VIEWBOX} aria-hidden="true">${lit.unsafeSVG(markShapes("currentColor"))}</svg><span class="brand-name">PitterPatter</span></span>`
          : html`<button class="headbtn" title="Back" aria-label="Back" @click=${() => this._back()}><ha-icon icon="mdi:arrow-left"></ha-icon></button>
            <h1 class="title">${this._modes().find(([id]) => id === mode)?.[1]}</h1>`}
        <div class="spacer"></div>
        <div class="wide-only floorstamp">${this._renderFloorAndStamp(floors)}</div>
        ${home && mode && (this._data || this._error) ? this._renderChip() : nothing}
        ${!mode ? nothing : home
          ? html`<button class="headbtn" title="Settings" aria-label="Settings" @click=${() => this._setMode("settings")}><ha-icon icon="mdi:cog-outline"></ha-icon></button>`
          : html`<button class="headbtn" title="Back to the map" aria-label="Back to the map" @click=${() => this._setMode("live")}><ha-icon icon="mdi:close"></ha-icon></button>`}
      </div>
      ${this._error ? html`<div class="banner error">${this._error} <button @click=${() => this._load()}>Retry</button></div>` : nothing}
      ${this._renderVersionBanner()}
      ${this._renderFloorBar(mode, floors)}
      <div class="body">${this._renderMode()}</div>
    `;
  }

  /**
   * After an update HACS has swapped the files on disk. The frontend is
   * served from disk, so a reload is all a page needs; Home Assistant only
   * has to restart when the Python code changed too (restart_needed compares
   * the code on disk with what was loaded).
   */
  _renderVersionBanner() {
    const installed = this._data?.app_version;
    if (this._data?.restart_needed) {
      return html`<div class="banner update">PitterPatter ${installed || ""} is installed, and its backend changed. Restart Home Assistant to finish the update.
        ${this.hass?.user?.is_admin ? html`<button @click=${() => this._restartHa()}>Restart</button>` : nothing}</div>`;
    }
    if (installed && PANEL_VERSION && installed !== PANEL_VERSION) {
      return html`<div class="banner update">PitterPatter ${installed} is installed; this page is still ${PANEL_VERSION}. <button @click=${() => reloadFresh()}>Reload</button></div>`;
    }
    return nothing;
  }

  async _restartHa() {
    if (!(await confirmAsync("Restart Home Assistant now? Everything is unavailable for a minute or two.", { ok: "Restart" }))) return;
    await this.hass.callService("homeassistant", "restart");
  }

  /** The phone's bar under the header. Over Live's map it is slotted into pitterpatter-live. */
  _renderFloorBar(mode, floors, slotted = false) {
    if (!this._tabs().floors.has(mode) || slotted !== this._liveMap()) return nothing;
    return html`<div slot=${slotted ? "floorbar" : nothing} class="floorbar narrow-only">${this._renderFloorAndStamp(floors)}</div>`;
  }

  /** Is the page Live's own map, which holds the floor bar itself? */
  _liveMap() {
    return this._mode === "live" && !this._tabs().addon.has("live") && !!this._data && !this._setup();
  }

  /** The floor picker (when the mode has floors) and the cycle-age stamp.
   * On a wide screen these sit in the topbar; on a phone the topbar has no
   * room to spare for them, so they move to a slim bar under it (CSS picks
   * which copy renders - see .wide-only/.narrow-only). */
  _renderFloorAndStamp(floors) {
    return html`
      ${floors.length && this._tabs().floors.has(this._mode) && !this._setup() ? html`
        <div class="floor-tabs" role="tablist" aria-label="Floor">
          ${sortFloors(floors, true).map((f) => {
            const live = this._mode === "live" ? this.renderRoot?.querySelector("pitterpatter-live") : null;
            const on = f.name === (live?._wholeHouse?.() ? live._lit : this._floor) && !(this._mode === "live" && this._rooms);
            const n = this._mode === "live" ? this._thingsOn(f.name) : null;
            const short = f.name.replace(/\s+floor$/i, ""), label = floors.some((o) => o.name === short) ? f.name : short;
            return html`<button role="tab" class=${on ? "active" : ""} aria-selected=${on}
              title=${n === null ? f.name : `${f.name}: ${n} here now`}
              @click=${() => this._pickFloor(f.name)}>${label}${n ? html`<span class="n">${n}</span>` : nothing}</button>`;
          })}
          ${this._liveMap() ? html`<button role="tab" class=${this._rooms ? "active" : ""} aria-selected=${!!this._rooms} title="Rooms: who is where, without the map" @click=${() => this._pickRooms()}>Rooms</button>` : nothing}
        </div>` : nothing}
    `;
  }

  /** One click to another floor. It goes through the same unsaved-draft guard
   * the dropdown did: in Edit a floor switch is an unsaved plan being left. */
  async _pickFloor(name) {
    const live = this._mode === "live" ? this.renderRoot?.querySelector("pitterpatter-live") : null;
    // Coming back from Rooms to the floor already standing must not drop it.
    if (!(this._rooms && live?._lit === name)) live?._lightFloor?.(name);
    live?._setGroup("who");
    if (name === this._floor) return;
    if (!(await this._mayLeaveEdit(`Switch to ${name}`))) return;
    this._floor = name;
  }

  /** The list by room, in the map's place: whatever is holding the map open is put away first. */
  _pickRooms() {
    const live = this.renderRoot?.querySelector("pitterpatter-live");
    if (!live) return;
    live._select(null);
    live._loadHistory(null);
    live._proxy = null;
    live._optionsOpen = false;
    live._setGroup("rooms");
  }

  /** How many things are on a floor right now, for the Live tabs: where
   * everyone is, without switching to look. */
  _thingsOn(floorName) {
    return leadsOf(this._positions?.positions || [], this._data, this.hass).filter((b) => b.lead.floor === floorName).length;
  }

  /** Seconds until the next positioning cycle; the age of the last one while
   * a cycle is overdue (a proxy went quiet, the house is asleep). The backend
   * says what the interval is (until the first push arrives there is none, and
   * no countdown). For an admin the countdown is also a menu that
   * sets a faster (or slower) refresh for a quarter of an hour. */
  _renderStamp() {
    const info = this._positions?.interval;
    const at = info?.last_cycle_at ?? this._positions.stamp;
    const age = at ? this._now - at : null;
    const every = info?.secs;
    const left = every && age != null ? Math.ceil(every - age) : null;
    const counting = left != null && left >= 0;
    const override = !!info?.until;
    const content = html`<ha-icon icon=${counting ? "mdi:timer-sand" : "mdi:update"}></ha-icon>${age == null ? "—" : counting ? `${left}s` : fmtAge(age)}`;
    if (!info || !this._isAdmin()) {
      return html`<span class="stamp" title=${counting ? "Seconds until the next positioning cycle" : "Time since the last positioning cycle"}>${content}</span>`;
    }
    const title = override
      ? `Refreshing every ${every} s until ${this._clockTime(info.until)}, then every ${info.configured} s. Click to change`
      : `Refreshing every ${every} s. Click to refresh faster for a while`;
    return html`<span class="stampwrap" @keydown=${(e) => { if (e.key === "Escape") this._intervalMenu = false; }}>
      <button class="stamp stampbtn ${override ? "override" : ""}" aria-haspopup="menu" aria-expanded=${this._intervalMenu ? "true" : "false"}
              title=${title} @click=${() => { this._intervalMenu = !this._intervalMenu; }}>
        ${content}${override ? html`<span class="every">every ${every}s</span>` : nothing}<ha-icon class="caret" icon="mdi:menu-down"></ha-icon>
      </button>
      ${this._intervalMenu ? this._renderIntervalMenu(info) : nothing}
    </span>`;
  }

  _clockTime(epoch) {
    return new Date(epoch * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  _renderIntervalMenu(info) {
    return html`<div class="imenu-backdrop" @click=${() => { this._intervalMenu = false; }}></div>
      <div class="imenu" role="menu" aria-label="Refresh every">
        <div class="imenu-head">Refresh every</div>
        ${info.choices.map((secs) => {
          const on = secs === info.secs;
          const normal = secs === info.configured;
          return html`<button role="menuitemradio" aria-checked=${on ? "true" : "false"} class=${on ? "on" : ""}
                              @click=${() => this._setInterval(normal ? null : secs)}>
            <span class="tick">${on ? html`<ha-icon icon="mdi:check"></ha-icon>` : nothing}</span>
            <span>${secs} s</span>${normal ? html`<span class="dim">normal</span>` : nothing}
          </button>`;
        })}
        <div class="imenu-foot">
          ${info.until ? `Back to ${info.configured} s at ${this._clockTime(info.until)}.` : `Anything but normal lasts 15 minutes.`}
          ${info.last_cycle_ms != null ? html`<br>The last cycle took ${info.last_cycle_ms} ms.` : nothing}
        </div>
      </div>`;
  }

  async _setInterval(secs) {
    this._intervalMenu = false;
    const info = await callWS(this, this.hass, { type: "pitterpatter/interval/set", secs });
    if (info) {
      this._positions = { ...this._positions, interval: info };
      toast(this, secs == null ? `Back to every ${info.configured} s` : `Refreshing every ${secs} s until ${this._clockTime(info.until)}`);
    }
  }

  /** The first-run checklist, when it takes the map's place: nothing can show on the map yet. */
  _setup() {
    // Not over an add-on's Live tab; and skipping to the map only holds while there is a map.
    if ((this._mode && this._mode !== "live") || !this._data || (this._skipSetup && this._data.layout?.floor?.length) || this._tabs().addon.has("live")) return null;
    const setup = setupSteps(this._data, this.hass, this._positions?.positions);
    // A set-up installation goes to its map. One that was set up during this visit still has someone to add.
    if (setup.mapped && (setup.someone || !this._inSetup)) return null;
    this._inSetup = true;
    return setup;
  }

  _renderFirstRun({ steps }) {
    const admin = this._isAdmin(), next = admin && steps.find((s) => !s.done && s.go);
    const mapped = !!this._data.layout?.floor?.length;
    return html`<div class="page menu firstrun">
      <div class="card"><h3>Let's find your household</h3>
        <div class="muted">${steps.length} steps. Stop any time and carry on later.</div></div>
      <div class="card">${steps.map((s, i) => {
        const body = html`<span class="num ${s.done ? "done" : s === next ? "now" : ""}" role="img" aria-label=${s.done ? "Done" : `Step ${i + 1}`}>${s.done ? "✓" : i + 1}</span>
          <span class="navtext"><span>${s.title}</span><span class="muted small">${s.hint}${s.link ? html` · <a href=${s.link[1]} target="_blank" rel="noopener">${s.link[0]}</a>` : nothing}</span></span>`;
        return admin && s.go
          ? html`<button class="navrow" @click=${() => this._setMode(s.go)}>${body}<ha-icon class="go" icon="mdi:chevron-right"></ha-icon></button>`
          : html`<div class="navrow">${body}</div>`;
      })}</div>
      <div class="card">
        <div class="row">
          ${next ? uiButton({ label: next.title, kind: "primary", onClick: () => this._setMode(next.go) }) : nothing}
          ${mapped ? uiButton({ label: "Show the map", kind: "text", onClick: () => { this._skipSetup = true; } }) : nothing}
          ${admin ? nothing : html`<span class="muted small">Ask an administrator to set it up.</span>`}
        </div>
        <div class="row small">
          <a href="https://github.com/davidcoulson/pitterpatter/blob/main/docs/getting-started.md" target="_blank" rel="noopener">Getting started</a>
          <a href="https://github.com/davidcoulson/pitterpatter/blob/main/docs/positioning.md" target="_blank" rel="noopener">How positioning works</a>
        </div>
      </div>
    </div>`;
  }

  _renderMode() {
    if (!this._data && !this._error) return html`<div class="empty">Loading…</div>`;
    // Every page this user had is now an add-on's tab for administrators.
    if (!this._mode) return html`<div class="empty">No page of PitterPatter is open to you. Ask an administrator.</div>`;
    const tab = this._tabs().addon.get(this._mode);
    if (tab) {
      return html`<pitterpatter-addon-tab .tab=${tab} .expert=${this._isAdmin()} .hass=${this.hass} .data=${this._data} .floor=${this._floor} .narrow=${this.narrow}
                                     @layout-changed=${() => this._onLayoutChanged()} @show-spots=${this._onShowSpots}></pitterpatter-addon-tab>`;
    }
    switch (this._mode) {
      case "status":
        return this._renderStatus();
      case "settings":
        return this._renderSettings();
      case "tools":
        return this._renderTools();
      case "extras":
        return this._renderExtras();
      case "edit":
        return html`<pitterpatter-edit .expert=${this._isAdmin()} .hass=${this.hass} .data=${this._data} .floor=${this._floor} .narrow=${this.narrow} .spots=${this._spots || NO_SPOTS} .start=${this._editTool}
                                  @layout-changed=${() => this._onLayoutChanged()} @floor-changed=${(e) => { this._floor = e.detail; }}></pitterpatter-edit>`;
      case "things":
      case "bermuda":
        return html`<pitterpatter-devices .expert=${this._isAdmin()} .hass=${this.hass} .data=${this._data} .heard=${this._heard} .positions=${this._positions} .section=${this._mode}
                                     .openThing=${this._openThing} .openAdd=${this._openAdd}
                                     @layout-changed=${() => this._onLayoutChanged()}
                                     @thing-opened=${() => { this._openThing = null; }}
                                     @quick-nav=${(e) => this._setMode(e.detail)}></pitterpatter-devices>`;
      case "proxies":
      case "tuning":
      case "privacy":
        return html`<pitterpatter-health .expert=${this._isAdmin()} .hass=${this.hass} .data=${this._data} .positions=${this._positions} .floor=${this._floor} .section=${this._mode === "privacy" ? "history" : this._mode}
                                    @layout-changed=${() => this._onLayoutChanged()}></pitterpatter-health>`;
      default:
        if (!this._data) return nothing;   // the error banner says why
        const setup = this._setup();
        if (setup) return this._renderFirstRun(setup);
        return html`<pitterpatter-live @depth-changed=${(e) => { if (e.detail) this._floor = e.detail; this.requestUpdate(); }} .look=${this._openLook} @look-opened=${() => { this._openLook = false; }} .show=${this._show} @map-shown=${() => { this._show = null; }} .hass=${this.hass} .data=${this._data} .positions=${this._positions} .floor=${this._floor}
                                  @layout-changed=${() => this._onLayoutChanged()} @floor-changed=${(e) => { this._floor = e.detail; }}
                                  @rooms-view=${(e) => { this._rooms = e.detail; }}
                                  @quick-nav=${(e) => this._setMode(e.detail)}>${this._renderFloorBar("live", this._data.layout?.floor || [], true)}</pitterpatter-live>`;
    }
  }

  static styles = [sharedStyles, css`
    :host { display: flex; flex-direction: column; height: 100vh; height: 100dvh; background: var(--primary-background-color); color: var(--primary-text-color); }
    .topbar { display: flex; align-items: center; gap: 10px; padding: 0 12px; height: 56px; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); flex: none; }
    /* A name that does not fit beside the mark wraps under it, out of sight: never half of it. */
    .brand { display: flex; flex-wrap: wrap; align-content: flex-start; align-items: center; gap: 8px; height: 28px; overflow: hidden; min-width: 0; }
    .brand .mark { width: 28px; height: 28px; flex: none; }
    .brand-name { font-weight: 600; font-size: 18px; }
    .title { margin: 0; font-size: 18px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
    .headbtn { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 40px; height: 40px; padding: 0; border: 0; border-radius: 50%; background: transparent; color: inherit; cursor: pointer; }
    .headbtn:hover { background: color-mix(in srgb, currentColor 12%, transparent); }
    .headbtn:focus-visible { outline: 2px solid currentColor; outline-offset: -2px; }
    .menu { display: block; }
    .menu .card { max-width: 560px; margin: 0 auto 12px; }
    .menu h3 { margin: 0 0 4px; }
    .firstrun .num { display: grid; place-items: center; flex: none; box-sizing: border-box; width: 24px; height: 24px; border: 2px solid var(--divider-color); border-radius: 50%; font-size: 12px; }
    .firstrun .num.now { border-color: var(--primary-color); color: var(--primary-color); font-weight: 700; }
    .firstrun .num.done { border-color: var(--success-color, #43a047); background: var(--success-color, #43a047); color: #000; }
    .firstrun a { color: var(--primary-color); }
    .navrow { display: flex; align-items: center; gap: 12px; width: 100%; box-sizing: border-box; min-height: 52px; padding: 8px 4px; border: 0; border-top: 1px solid var(--divider-color); background: transparent; color: inherit; font: inherit; text-align: start; text-decoration: none; cursor: pointer; }
    .navrow:first-child, h3 + .navrow { border-top: 0; }
    div.navrow { cursor: default; }
    button.navrow:hover, a.navrow:hover { background: var(--secondary-background-color, rgba(0,0,0,0.06)); }
    .navrow > ha-icon { flex: none; color: var(--secondary-text-color); }
    .navrow .navtext { display: flex; flex-direction: column; flex: 1; min-width: 0; }
    .spacer { flex: 1; }
    /* The status dot: its colour, and a count so that colour is not all that says it. */
    .statusdot { display: inline-flex; align-items: center; justify-content: center; flex: none; box-sizing: border-box; width: 12px; height: 12px; border-radius: 50%; background: var(--success-color, #43a047); color: #000; font-size: 11px; font-weight: 700; line-height: 1; }
    .warnchip { display: inline-flex; align-items: center; gap: 6px; flex: none; min-height: 36px; padding: 4px 12px; border-radius: 999px; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
      border: 1px solid var(--warning-color, #ffa600); background: linear-gradient(rgba(255,166,0,0.18), rgba(255,166,0,0.18)), var(--card-background-color, #fff); color: var(--primary-text-color); white-space: nowrap; }
    .warnchip ha-icon { --mdc-icon-size: 18px; color: var(--warning-color, #ffa600); }
    .statusdot.warn { background: var(--warning-color, #ffa600); }
    .statusrow { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 6px 4px; }
    .statusrow .navtext { display: flex; flex-direction: column; flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .fault { border-top: 1px solid var(--divider-color); padding-bottom: 8px; }
    .faultact { padding-left: 28px; }
    .warntext { color: var(--warning-color, #c77800); }
    /* Floors as one-click tabs rather than a dropdown: every floor is on
       screen, and switching is one click instead of two. A segmented control,
       so it reads as "which floor" and not as another page like the modes. */
    .floorstamp { display: flex; align-items: center; gap: 10px; min-width: 0; }
    /* Many floors scroll; the countdown beside them must not be in the scroller, or its menu is clipped. */
    .floorstamp .floor-tabs { flex: 0 1 auto; min-width: 0; overflow-x: auto; scrollbar-width: thin; }
    /* The tabs sit in the header, whose colours are the theme's: a dark bar
     * with light text, or in a light theme a white bar with dark text. Every
     * colour here is a tint of the header's TEXT colour, and the picked tab
     * is that colour inverted - so it is a white pill on a dark header and a
     * dark pill on a white one. Hard-coded white pills vanished on a white
     * header, taking the floor you were on with them. */
    .floor-tabs { --ink: var(--app-header-text-color, var(--primary-text-color, #212121)); --paper: var(--app-header-background-color, var(--card-background-color, #fff));
      display: flex; gap: 2px; padding: 3px; border-radius: 9px; background: color-mix(in srgb, var(--ink) 12%, transparent); flex: none; }
    .floor-tabs button { display: flex; align-items: center; gap: 6px; background: transparent; border: 0; color: inherit; font: inherit; font-size: 13px; padding: 5px 12px; border-radius: 7px; cursor: pointer; opacity: 0.85; white-space: nowrap; }
    .floor-tabs button:hover { opacity: 1; background: color-mix(in srgb, var(--ink) 10%, transparent); }
    .floor-tabs button.active { opacity: 1; font-weight: 600; ${pickedStyle} }
    .floor-tabs button:focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
    .floor-tabs .n { font-size: 11px; font-weight: 600; min-width: 16px; padding: 0 4px; border-radius: 8px; background: color-mix(in srgb, var(--ink) 18%, transparent); text-align: center; }
    .floor-tabs button.active .n { background: rgba(127,127,127,0.18); color: inherit; }
    .floorbar .floor-tabs { background: var(--secondary-background-color, rgba(0,0,0,0.05)); }
    .floorbar .floor-tabs button:hover { background: rgba(0,0,0,0.05); }
    .floorbar .floor-tabs button.active { ${pickedStyle} }
    .floorbar .floor-tabs .n { background: rgba(0,0,0,0.08); }
    .stamp { display: inline-flex; align-items: center; gap: 3px; font-variant-numeric: tabular-nums; opacity: 0.8; font-size: 12px; min-width: 40px; justify-content: flex-end; }
    .stamp ha-icon { --mdc-icon-size: 16px; }
    /* The countdown as a menu button (admins): it keeps the stamp's look, and
       says so when a temporary interval is on. */
    .stampwrap { position: relative; display: inline-flex; }
    .stampbtn { background: transparent; border: 0; color: inherit; font: inherit; font-size: 12px; cursor: pointer; padding: 4px 4px 4px 6px; border-radius: 6px; }
    .stampbtn:hover, .stampbtn[aria-expanded="true"] { opacity: 1; background: color-mix(in srgb, currentColor 12%, transparent); }
    .stampbtn:focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
    .stampbtn.override { opacity: 1; font-weight: 600; }
    .stampbtn .every { font-weight: 400; opacity: 0.8; margin-left: 4px; }
    .stampbtn .caret { --mdc-icon-size: 16px; margin-left: -1px; opacity: 0.8; }
    .imenu-backdrop { position: fixed; inset: 0; z-index: 9; }
    .imenu { position: absolute; right: 0; top: calc(100% + 6px); z-index: 10; min-width: 190px; padding: 6px 0; border-radius: 10px;
      background: var(--card-background-color, #fff); color: var(--primary-text-color); box-shadow: 0 6px 24px rgba(0,0,0,0.28); font-size: 14px; font-weight: 400; }
    .imenu-head { padding: 6px 14px 4px; font-size: 11px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--secondary-text-color); }
    .imenu button { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 14px; background: transparent; border: 0; color: inherit; font: inherit; text-align: left; cursor: pointer; font-variant-numeric: tabular-nums; }
    .imenu button:hover, .imenu button:focus-visible { background: var(--secondary-background-color, rgba(0,0,0,0.06)); outline: none; }
    .imenu button.on { font-weight: 600; }
    .imenu .tick { width: 18px; display: inline-flex; color: var(--primary-color); }
    .imenu .tick ha-icon { --mdc-icon-size: 18px; }
    .imenu .dim { margin-left: auto; font-size: 12px; font-weight: 400; color: var(--secondary-text-color); }
    .imenu-foot { padding: 8px 14px 4px; margin-top: 4px; border-top: 1px solid var(--divider-color); font-size: 12px; line-height: 1.45; color: var(--secondary-text-color); }
    ha-menu-button { --mdc-icon-button-size: 40px; }
    .body { flex: 1; min-height: 0; display: flex; }
    .body > * { flex: 1; min-width: 0; }
    .banner.error { background: var(--error-color, #b00020); color: #fff; padding: 8px 12px; }
    .banner.update { background: var(--warning-color, #c77800); color: #fff; padding: 8px 12px; }
    .banner button { margin-left: 8px; }
    .narrow-only { display: none; }
    .floorbar { align-items: center; justify-content: space-between; gap: 10px; padding: 6px 10px; background: var(--card-background-color); border-bottom: 1px solid var(--divider-color); flex: none; }
    .floorbar .stamp { color: var(--secondary-text-color); margin-left: auto; }
    .advanced .stamp { color: var(--secondary-text-color); }
    .floorbar .stampwrap { margin-left: auto; }
    .floorbar .stampwrap .stamp { margin-left: 0; }
    @media (max-width: 720px) {
      .topbar { gap: 4px; padding: 0 6px; }
      .wide-only { display: none; }
      .narrow-only { display: flex; }
      /* The floor picker scrolls inside the bar: wider than the bar, it ran
         off the left edge and took the first floors out of reach. */
      .floorbar .floor-tabs { flex: 0 1 auto; min-width: 0; overflow-x: auto; scrollbar-width: none; }
      .floorbar .floor-tabs button { flex: none; padding: 8px 12px; }
      .floorbar .stampbtn { padding: 8px 6px; }
    }
  `];
}

// --- Live mode ------------------------------------------------------------------

/** What an ownPlaces registration has to say (pitterpatter-addons.js). */
const OWN_WORDS = ["icon", "label", "tip", "prompt", "title", "marking", "where", "ring", "place"];
/** The map's measuring switches, and what they are in the simple view whatever is saved. */
const EXPERT_OFF = { grid: "off", links: false, all_links: false, circles: false, fingerprint: false };

class PitterPatterLive extends LitElement {
  static properties = {
    _detailsOpen: { state: true },
    hass: { attribute: false },
    data: { attribute: false },
    positions: { attribute: false },
    floor: { type: String },
    _selected: { state: true },
    _options: { state: true },
    _history: { state: true },
    _scrub: { state: true },
    _links: { state: true },
    _proxy: { state: true },       // the proxy card, opened by clicking one on the map
    _heat: { state: true },
    _lit: { state: true },     // the floor standing in the whole-house picture; none = all
    _heatHours: { state: true },   // the range picked opens the selector before the answer is in
    _truth: { state: true },
    _marks: { state: true },
    _blend: { state: true },
    _optionsOpen: { state: true },
    _find: { state: true },
    _group: { state: true },       // the list: "who" (by thing) or "rooms"
    look: { type: Boolean },       // Settings' "Map look": open the map's options
    show: { attribute: false },    // {thing} or {proxy: {slug, floor}} to show on the map
    _spotlight: { state: true },   // the proxy shown: {slug, floor}, until something else is picked
    _timeline: { state: true },
    _timelineAll: { state: true },
    _whoRows: { state: true },
    _sheet: { state: true },   // the history that is open, over the map or the rooms
    _models: { state: true },
    _pin: { state: true },
  };

  constructor() {
    super();
    this._selected = null;
    // "That's wrong" on a phone: null, or {step, ent, result}. "where" is the
    // full-screen map with the ring, "done" the pin's evaluation. See _startPin.
    this._pin = null;
    this._spotlight = null;
    this._links = null;
    this._heatHours = 0;    // Activity window picked for the selected thing (0 = off)
    this._heat = null;      // {ent, hours, byFloor} from heatCells
    this._truth = null;     // the last mark's evaluation {mark, rows, current_weight}
    this._marks = [];       // the selected thing's marks
    this._blend = null;     // slider value while it is being dragged (0..100)
    this._options = { circles: false, fingerprint: false, trails: true, grid: "off", labels: true, subzones: true, receivers: false, access_points: false, links: false, all_links: false, image: true, calm: true,
                      view: "2d", walls: true, house: true, spread: "apart" };
    try { Object.assign(this._options, JSON.parse(localStorage.getItem("pitterpatter.live.options") || "{}")); } catch { /* ignore */ }
    // Proxies, access points and signal lines used to be on by default, so a saved "on" from
    // before then is the old default rather than a choice: switch them off once.
    if (!this._options.quiet) {
      Object.assign(this._options, { receivers: false, access_points: false, links: false, quiet: 1 });
      try { localStorage.setItem("pitterpatter.live.options", JSON.stringify(this._options)); } catch { /* ignore */ }
    }
    this._history = null; // {ent, from, to, points:[{t,x,y,f}] }
    this._timeline = null; // {ent, at, stays:[{start,end,floor,room,spot,unheard?,partial?}], last_heard}
    this._timelineAll = false;
    this._whoRows = null;  // {id, room, floor}: the recorder's rows of the room and floor sensors of the person or pet the card is for
    this._models = null;   // {ent, said, at}: what each floor model says of the selected thing, and where the 3D fit has it
    this._scrub = null;   // seconds, absolute
    this._icons = new Map();
    this._optionsOpen = false; // the map-options sheet, phone-width only
    this._group = this._narrow() ? "rooms" : "who";   // a phone opens on the list, until a floor is picked
    try { this._group = localStorage.getItem("pitterpatter.live.group") || this._group; } catch { /* private mode */ }
  }

  /** Whether this hass user may reach an admin-only page - mirrors the
   * panel's own check, used here only to decide which quick-action
   * shortcuts to offer (the destination page enforces the real gate). */
  _isAdmin() { return this.hass?.user?.is_admin !== false; }

  /** Ask the panel to switch pages, for a quick-action shortcut. */
  _goto(mode) { this.dispatchEvent(new CustomEvent("quick-nav", { detail: mode, bubbles: true, composed: true })); }

  firstUpdated() { this._setup(); }

  _onAddons = () => { this._pushLayers(); this._syncOverlays(); this.requestUpdate(); };

  _overlays = new Map();   // liveOverlays registration -> what its create answered, while its switch is on

  /** Built again when Home Assistant attaches this same element a second
   * time: firstUpdated runs once, disconnectedCallback every time. */
  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("pitterpatter-addons", this._onAddons);
    if (this.hasUpdated && this._tornDown) {
      this._tornDown = false;
      this._setup();
      // A rebuilt map starts blank: replay what updated() only pushes on a
      // change - areas, the selection's marks and heatmap, and the overlays -
      // or at its next update, as the other models' marks.
      this._map.setOptions({ ...this._shown(), focus: this._selected });
      this._map.setAreas(this.hass?.areas);
      this._pushMarks();
      this._map.setModelMarks(this._modelMarks());
      this._pushHeat();
      this._syncOverlays();
      this._pushFocusRoom();
    }
  }

  _setup() {
    this._restoreDetailHeight();
    // The room for the card changes with the screen and with the map: a
    // height saved on a tall phone is cut to fit a short one.
    if (typeof ResizeObserver !== "undefined") { this._hostResize = new ResizeObserver(() => this._restoreDetailHeight()); this._hostResize.observe(this); }
    this._map = new PitterPatterMap(this.renderRoot.querySelector("canvas"), {
      fetch: (url) => this.hass.fetchWithAuth(url),
      onSelect: (hit) => {
        if (hit?.kind === "receiver") return this._openProxy(hit.index);
        if (hit && hit.kind !== "thing") return;   // a layer's item: named on the map; the focused thing and the proxy card stay
        this._proxy = null;
        this._select(hit?.kind === "thing" ? hit.ent : null);
      },
      onView: () => { this._pinViewChanged(); this._scaleViewChanged(); this._aspectChanged(); },
      // Marking where something really is, reading its history or its activity needs every room's name.
      nameOneRoom: () => !this._pin && !this._history && !this._heat,
      onFloorReady: () => { if (this._pin?.step === "where") requestAnimationFrame(() => this._pinZoom()); },
    });
    this._map.isAdmin = this._isAdmin();
    this._map.expert = this._isAdmin();
    this._linksTimer = setInterval(() => this._refreshLinks(), 10000);
    this._pushFloor();
    this._pushThings();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("pitterpatter-addons", this._onAddons);
    clearTimeout(this._hassTimer); this._hassTimer = null;
    this._tornDown = true;
    this._syncOverlays();   // stops them all, before the map: taking them off asks it for a frame
    this._map?.destroy();   // kept, not nulled: a late reply may still call it
    clearInterval(this._linksTimer);
    this._hostResize?.disconnect();
  }

  /** Which list is under (or beside) the map; "map" names none. */
  _setView(view) {
    if (view !== "map") this._group = view;   // not kept: a way back or a link, not a choice made here
  }

  /** A name tapped in the rooms list: on a phone it opens the map on them, elsewhere their history (the default). */
  _onThingPicked(e) {
    const { ent, floor } = e.detail, row = this._allRows().find((p) => p.ent === ent);
    if (!this._narrow() || !row) return;   // nothing to show on the map: the history, as before
    e.preventDefault();
    this._select(ent);
    const on = row.floor || floor;
    if (on && on !== this.floor) this.dispatchEvent(new CustomEvent("floor-changed", { detail: on }));
  }

  /** The status page's "Show it on the map", or the view to open on. */
  _showOnMap({ thing, proxy, view }) {
    if (view && !thing) return this._setView(view);
    this._select(thing || null);
    this._spotlight = thing ? null : proxy;
    if (view) this._setView(view);   // a pick kept over another page, made before going back to a list
  }

  /** Zoom to the proxy shown, draw and name it; or take that back. */
  _pushSpotlight() {
    const s = this._spotlight, f = this._floorObj();
    const index = s && f?.name === s.floor ? (f.receivers || []).findIndex((r) => r.entity_id === s.slug) : -1;
    const c = f?.receivers?.[index]?.cords;
    if (s && !c) { this._spotlight = null; return; }   // another floor, or the proxy is gone: cleared at the next update
    this._map.setOptions(this._shown());
    if (!s) {
      this._map.setSelection(null);
      this._map.setFocusZone(null);
      this._pushFocusRoom();
      return;
    }
    const r = 3 * (f.scale > 0 ? f.scale : 50);   // about three metres round it
    this._map.setSelection({ kind: "receiver", index });
    this._map.setFocusZone(null, 0.15, [{ x: c.x - r, y: c.y - r }, { x: c.x + r, y: c.y + r }]);
  }

  _select(ent) {
    this._spotlight = null;
    if (ent !== this._selected) {
      this._truth = null; this._blend = null; this._heat = null; this._models = null; this._timelineAll = false;
      if (this._history || this._scrub != null) this._loadHistory(null);   // a replay is of one thing
    }
    this._selected = ent;
    this._pushLayers();
    // The card opens at the top of the list's column.
    if (ent) this.updateComplete.then(() => this.renderRoot.querySelector(".side")?.scrollTo({ top: 0 }));
    this._map?.setOptions({ focus: ent });
    if (ent) { this._refreshLinks(); this._loadModels(ent); this._loadMarks(ent); this._loadTimeline(ent); if (this._heatHours) this._loadHeat(ent, this._heatHours); } else { this._links = null; this._marks = []; this._map?.setMarks([]); this._timeline = null; }
  }

  /** Seconds unheard before a thing is shown as a ghost (tuning stale_after_secs). */
  _staleAfter() {
    return staleAfterOf(this.data);
  }

  /** Levels Back and Escape close, one at a time. */
  get depth() { return [this._selected, this._pin, this._optionsOpen, this._proxy, this._history, this._sheet?.isConnected].filter(Boolean).length; }

  /** A history opened over the map or the rooms, or closed. */
  _onSheet(e) {
    const sheet = e.composedPath()[0];
    if (e.detail) this._sheet = sheet;
    else if (this._sheet === sheet) this._sheet = null;
  }

  /** Close what is on top of the map: false when nothing is. */
  closeTop() {
    if (this._sheet?.isConnected) this._sheet.close();
    else if (this._optionsOpen) this._optionsOpen = false;
    else if (this._pin) this._endPin();
    else if (this._proxy) this._proxy = null;
    else if (this._history) this._loadHistory(null);
    else if (this._selected) this._select(null);
    else return false;
    return true;
  }

  /** The one piece of the record every signed-in user may read: this thing's rooms over the last day. */
  async _loadTimeline(ent) {
    this._loadWhoRows(ent);
    try {
      const r = await this.hass.callWS({ type: "pitterpatter/history/timeline", entity: ent, hours: 24 });
      if (this._selected !== ent) return;   // selection changed while in flight
      this._timeline = { ent, at: Date.now(), ...r };
    } catch (_e) {
      // Older backend: the card just leaves the timeline out. Marked failed
      // rather than cleared so the once-a-minute throttle holds off retries.
      if (this._selected === ent) this._timeline = { ent, at: Date.now(), failed: true };
    }
  }

  /** Where the person or pet shown as this thing has been, from the record their history sheet reads, so the two agree. */
  async _loadWhoRows(ent) {
    const who = this._historyOf(ent), p = who && trackedPeople(this.hass.states).find((o) => o.id === who.id);
    if (this._whoAsk?.ent === ent) return;   // still out
    const ask = this._whoAsk = { ent };      // another selection's read, if one is out, no longer counts
    if (!p) return void (this._whoAsk = null);
    // No recorder: no timeline, as the last one would grow to now. The button's sheet says why.
    const r = await this.hass.callWS(historyRequest([p.room, p.floor])).catch(() => null);
    if (this._whoAsk !== ask) return;
    this._whoAsk = null;
    if (this._selected === ent) this._whoRows = r && { id: p.id, room: r[p.room] || [], floor: r[p.floor] || [] };
  }

  /** Their stays from those rows and what the two sensors read now, so a move shows before the next read. Null when
   * nothing was recorded. */
  _whoStays(who) {
    const r = this._whoRows, states = this.hass?.states || {};
    if (r?.id !== who.id || !r.room.length) return null;
    const p = trackedPeople(states).find((o) => o.id === who.id);
    // A state older than the rows is in them already, or began before the day they cover.
    const withNow = (rows, s) => {
      const lu = Math.max(Date.parse(s?.last_changed) / 1000, r.room[0].lu);
      return lu > (rows.at(-1)?.lu ?? 0) ? [...rows, { s: s.state, lu }] : rows;
    };
    return staysFromHistory(withNow(r.room, states[p?.room]), withNow(r.floor, states[p?.floor]), Date.now() / 1000);
  }

  /** What the other floor models say of the thing, as the feedback card reads them. */
  async _loadModels(ent) {
    const asked = this._modelsAsked = (this._modelsAsked || 0) + 1;
    let row = null;   // none, rather than old ones, when it cannot be read
    try { row = (await this.hass.callWS({ type: "pitterpatter/feedback/get", things: [ent] })).rows[0]; } catch (_e) { /* the rows are left out */ }
    if (this._selected === ent && asked === this._modelsAsked) this._models = row?.fresh ? { ent, said: row.said, at: row.at, model: row.model, why: row.why } : null;
  }

  async _loadMarks(ent) {
    if (!this._isAdmin()) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/truth/list", entity: ent });
    if (r && ent === this._selected && this._isAdmin()) { this._marks = r.marks || []; this._pushMarks(); }
  }

  /** The selected thing's questions: where it has been (everyone) and that it is not where PitterPatter says (administrators). */
  _renderQuick(sel, who = this._historyOf(sel.ent)) {
    const ent = sel.ent, name = this._label(ent), pn = this._pn(ent), st = this._state(sel), admin = this._isAdmin();
    const heat = this._history?.ent === ent || this._heatHours > 0;
    const own = this._ownPlace(ent);
    const btn = (icon, label, title, on, onClick) => html`<button class="qa ${on ? "on" : ""}" title=${title} aria-pressed=${on ?? nothing} @click=${onClick}>
      <ha-icon icon=${icon}></ha-icon><span>${label}</span></button>`;
    return html`<div class="quick">
      ${btn("mdi:history", `Where has ${who?.label || name} been?`, `The rooms ${who?.label || name} has been in over the last day`, who ? null : this._timelineAll,
        (e) => (who ? this.renderRoot.querySelector("pitterpatter-history")?.open(who, e.currentTarget) : this._showTimeline()))}
      ${!admin ? nothing : btn("mdi:map-clock-outline", "Heat map and replay", `Where ${name} has spent ${pn.poss} time, on the plan, and a replay of it`, heat,
        () => {
          if (this._history) this._loadHistory(null);
          this._loadHeat(ent, heat ? 0 : (this._lastHeatHours || 6));
        })}
      ${!admin ? nothing : own
        ? btn(own.words.icon, own.words.label, own.words.title, false, () => this._startPin(ent))
        : btn("mdi:map-marker-check", "That's wrong", st.ghost ? `Tap where ${name} really is. Not heard for ${fmtAge(st.age)}: there is nothing recent to re-solve` : `Tap where ${name} really is`, false, () => this._startPin(ent))}
      ${!admin || own ? nothing : btn("mdi:refresh", "Check location again", `Stop holding ${pn.obj} in this room or floor (a room lock, or a door PitterPatter never saw open) and find ${pn.obj} afresh`, false, () => this._release(ent))}
      ${admin && st.away && !own ? btn("mdi:delete-outline", "Forget", `Forget ${name}: remove ${pn.poss} last sighting, history and - if nothing tracks ${pn.obj} any more - settings`, false, () => this._forget(ent)) : nothing}
    </div>
    ${admin && heat ? this._renderHeat(sel) : nothing}`;
  }

  /** The person or pet shown as this thing, as the history Rooms opens takes them. Null for one of their other things
   * and for whoever has no room sensors: their card's timeline is the thing's own. */
  _historyOf(ent, beings = this._beings(this._allRows())) {
    const b = beings.find((o) => o.person && o.lead.ent === ent);
    const p = b && trackedPeople(this.hass?.states).find((o) => o.id === b.person);
    return p ? { kind: "person", id: p.id, name: p.name, label: p.pet ? p.name : firstName(p.name), pet: p.pet } : null;
  }

  /** Open the card's timeline in full, and bring it into view. */
  _showTimeline() {
    this._timelineAll = !this._timelineAll;
    if (this._timelineAll && !this._stays({ ent: this._selected })?.length) toast(this, "Nothing recorded yet");
    this.updateComplete.then(() => {
      const t = this.renderRoot.querySelector("details.timeline");
      if (t && this._timelineAll) { t.open = true; t.scrollIntoView?.({ block: "nearest" }); }
    });
  }

  // --- "That's wrong" --------------------------------------------------------
  //
  // The plan is dragged under a fixed ring on a full-screen map and one button is pressed.

  /** The stacked-layout breakpoint (see the media query in the styles). */
  _narrow() { return typeof window !== "undefined" && !!window.matchMedia?.("(max-width: 720px)").matches; }

  /** Where this user is right now, from their person's PitterPatter sensors: {room, floor} or null. */
  _myPlace() {
    const uid = this.hass?.user?.id, states = this.hass?.states || {};
    const person = uid ? Object.values(states).find((s) => s.entity_id.startsWith("person.") && s.attributes?.user_id === uid) : null;
    if (!person) return null;
    const slug = person.entity_id.slice(7);
    const loc = (states[`sensor.${slug}_pitterpatter_person_location`] || states[`sensor.${slug}_pitterpatter_pet_location`]);
    const room = loc?.attributes?.room, floor = loc?.attributes?.floor;
    if (!room || room === "unknown") return null;
    return { room, floor: floor && floor !== "unknown" ? floor : null };
  }

  /** Open the full-screen map for `ent`. */
  _startPin(ent) {
    if (!this._isAdmin()) return;
    this._proxy = null;
    this._select(ent);
    this._pin = { step: "where", ent };
    const p = this._allRows().find((r) => r.ent === ent), me = this._myPlace();
    // The thing's floor when it has one, else yours; zoomed to your room when
    // you are on that floor, else to where PitterPatter has the thing.
    const floor = p?.floor || me?.floor || this.floor;
    if (floor !== this.floor) this.dispatchEvent(new CustomEvent("floor-changed", { detail: floor, bubbles: true, composed: true }));
    const room = (me?.floor === floor && me.room) || (p?.floor === floor && p?.zone) || null;
    this._pinFocus = room ? { room } : {};
    // The stage has just gone full-screen (and maybe changed floor): let it
    // lay out and the canvas resize before zooming into it.
    this.updateComplete.then(() => requestAnimationFrame(() => requestAnimationFrame(() => this._pinZoom())));
  }

  _pinToFloor(floor) {
    this.dispatchEvent(new CustomEvent("floor-changed", { detail: floor, bubbles: true, composed: true }));
    this._pinFocus = {};
    this.updateComplete.then(() => requestAnimationFrame(() => requestAnimationFrame(() => this._pinZoom())));
  }

  _endPin() { this._pin = null; this._pinFocus = null; this._pinAt = null; this._pinViewKey = null; }

  // --- The details card's height (phones) ------------------------------------
  //
  // Under 720px the selected thing's card sits under the map and takes
  // what it needs, which on a long timeline is most of the screen. The grip
  // on its top edge drags its height; the choice is kept per browser, and a
  // double tap on the grip goes back to letting the content decide.

  _detailHeightKey = "pitterpatter.live.detailHeight";
  static DETAIL_MIN = 120;   // the card never shrinks below this
  static MAP_MIN = 160;      // ...and always leaves the map at least this

  /** The tallest the card may be here: what is left after a usable strip of map. */
  _detailMax() {
    const host = this.getBoundingClientRect().height || window.innerHeight;
    const h = (el) => el?.getBoundingClientRect().height || 0;
    const bars = h(this.querySelector?.(".floorbar"));
    return Math.max(80, Math.floor(host - bars - PitterPatterLive.MAP_MIN - 18));   // 18: the card's margins
  }

  _clampDetail(px) { return Math.round(Math.min(Math.max(px, PitterPatterLive.DETAIL_MIN), Math.max(this._detailMax(), 80))); }

  /** A height saved on a taller screen is cut to fit this one; re-run whenever the room changes (resize, map open). */
  _restoreDetailHeight() {
    let saved = null;
    try { saved = Number(localStorage.getItem(this._detailHeightKey)) || null; } catch { /* ignore */ }
    if (saved) this.style.setProperty("--pitterpatter-detail-h", `${this._clampDetail(saved)}px`);
  }

  _detailHeight() { const v = parseFloat(this.style.getPropertyValue("--pitterpatter-detail-h")); return Number.isFinite(v) ? v : null; }

  _setDetailHeight(px) {
    if (px == null) { this.style.removeProperty("--pitterpatter-detail-h"); try { localStorage.removeItem(this._detailHeightKey); } catch { /* ignore */ } return; }
    const h = this._clampDetail(px);
    this.style.setProperty("--pitterpatter-detail-h", `${h}px`);
    try { localStorage.setItem(this._detailHeightKey, String(h)); } catch { /* ignore */ }
  }

  /** Arrows resize from the keyboard; Backspace, Delete or Escape go back to the content's own height. */
  _gripKey(e) {
    const step = e.shiftKey ? 80 : 24;
    const card = e.currentTarget.closest(".detail");
    const cur = this._detailHeight() ?? card?.getBoundingClientRect().height ?? PitterPatterLive.DETAIL_MIN;
    if (e.key === "ArrowUp") this._setDetailHeight(cur + step);
    else if (e.key === "ArrowDown") this._setDetailHeight(cur - step);
    else if (e.key === "Backspace" || e.key === "Delete" || e.key === "Escape") this._setDetailHeight(null);
    else return;
    e.preventDefault();
  }

  _gripDown(e) {
    const card = e.currentTarget.closest(".detail");
    if (!card) return;
    this._grip = { y: e.clientY, h: card.getBoundingClientRect().height };
    e.currentTarget.setPointerCapture(e.pointerId);
    e.preventDefault();
  }

  _gripMove(e) {
    if (!this._grip) return;
    this._setDetailHeight(this._grip.h + (this._grip.y - e.clientY));   // dragging up grows the card
  }

  _gripUp(e) {
    if (!this._grip) return;
    this._grip = null;
    try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* already released */ }
  }

  _pinZoom() {
    if (this._pin?.step !== "where") return;
    const f = this._floorObj(), focus = this._pinFocus || {};
    if (focus.spot) { const s = (f?.subzones || []).find((z) => z.entity_id === focus.spot && !z.off); if (s?.cords?.length >= 3) return this._map?.zoomTo(s.cords, 0.55); }
    if (focus.room) { const z = (f?.zones || []).find((z) => z.entity_id === focus.room); if (z?.cords?.length >= 3) return this._map?.zoomTo(z.cords, 0.1); }
    this._map?.fit();
  }

  /** The map point under the ring, with the room and spot it falls in. */
  _pinUnderRing() {
    const c = this._map?.canvas;
    if (!c) return null;
    const rect = c.getBoundingClientRect();
    if (!rect.width) return null;
    const m = this._map.toMap({ x: rect.width / 2, y: rect.height / 2 });
    const f = this._floorObj();
    const inside = (list) => (list || []).find((z) => !z.no_go && (z.cords || []).length >= 3 && pointInPolygon(m, z.cords));
    return { m, room: inside(f?.zones)?.entity_id || null, spot: inside((f?.subzones || []).filter((s) => !s.off))?.entity_id || null };
  }

  /** The map redrew (a pan, a pinch): refresh the ring's caption without a re-render per frame. */
  _pinViewChanged() {
    if (this._pin?.step !== "where") return;
    // Every position update redraws too; only a moved view or a new floor
    // can change what is under the ring.
    const v = this._map?.view, f = this._floorObj();
    const key = v ? `${f?.name}|${v.k}|${v.tx}|${v.ty}` : null;
    if (key === this._pinViewKey && f === this._pinViewFloor) return;
    this._pinViewKey = key; this._pinViewFloor = f;
    const at = this._pinUnderRing();
    if (!at) return;
    this._pinAt = at;
    const el = this.renderRoot.querySelector(".pinunder");
    if (el) el.textContent = at.spot ? `${at.spot} · ${at.room || this.floor}` : (at.room || `Off the rooms · ${this.floor}`);
  }

  async _pinPlace() {
    const pin = this._pin;
    if (pin?.step !== "where" || !pin.ent) return;
    const at = this._pinUnderRing();
    if (!at) return;
    const ent = pin.ent, own = this._ownPlace(ent);
    // The busy state is this operation's identity: Back, another thing or
    // Done while the call is in flight replace it, and the answer then
    // changes the store but not the wizard.
    const busy = { ...pin, busy: true };
    this._pin = busy;
    const mine = () => this._pin === busy;
    if (own) {
      const marked = await this._markOwn(own, at.m);
      if (mine()) marked ? this._endPin() : (this._pin = pin);
      return;
    }
    const r = await callWS(this, this.hass, { type: "pitterpatter/truth/mark", entity: ent, floor: this.floor, x: at.m.x, y: at.m.y });
    if (!r) { if (mine()) this._pin = pin; return; }
    this._loadMarks(ent);
    this.dispatchEvent(new CustomEvent("layout-changed"));
    if (!mine()) return;
    this._truth = r;
    this._pin = { step: "done", ent, result: r, room: at.room, spot: at.spot };
  }

  /** Undo from the done step: forget the pin just placed and go back to the map. */
  async _pinUndo() {
    const pin = this._pin, id = pin?.result?.mark?.id;
    // No "are you sure?": the tap on Undo is the confirmation, and a blocking
    // confirm() under a full-screen sheet is easy to lose on a phone.
    if (id != null) {
      const r = await callWS(this, this.hass, { type: "pitterpatter/truth/delete", mark_id: id });
      if (!r) return;
      if (this._truth?.mark?.id === id) this._truth = null;
      this._loadMarks(this._selected);
      this.dispatchEvent(new CustomEvent("layout-changed"));
      toast(this, `Pin ${id} forgotten`);
    }
    if (this._pin === pin) this._startPin(pin.ent);   // unless the wizard moved on meanwhile
  }

  /** The chips and the ring over the full-screen stage. */
  _renderPinWhere() {
    const pin = this._pin, ent = pin.ent, name = this._label(ent), pn = this._pn(ent);
    const f = this._floorObj(), focus = this._pinFocus || {};
    const me = this._myPlace(), p = this._allRows().find((r) => r.ent === ent);
    const own = this._ownPlace(ent)?.words;
    const floors = this.data?.layout?.floor || [];   // the reported floor may be the wrong part
    // Your room, then the thing's, then the rest of the floor's rooms by name.
    const first = [me?.floor === this.floor ? me.room : null, p?.floor === this.floor ? p.zone : null].filter(Boolean);
    const rooms = [...new Set([...first, ...(f?.zones || []).filter((z) => !z.no_go && (z.cords || []).length >= 3).map((z) => z.entity_id).sort((a, b) => a.localeCompare(b))])]
      .filter((r) => (f?.zones || []).some((z) => z.entity_id === r));
    // The spots of the room in view first - that is where the finger is going.
    const roomPoly = (f?.zones || []).find((z) => z.entity_id === focus.room)?.cords;
    const inRoom = (sz) => roomPoly?.length >= 3 && pointInPolygon(polygonCentroid(sz.cords), roomPoly) ? 0 : 1;
    const spots = (f?.subzones || []).filter((s) => (s.cords || []).length >= 3 && !s.off)
      .sort((a, b) => inRoom(a) - inRoom(b) || String(a.entity_id).localeCompare(String(b.entity_id))).map((s) => s.entity_id);
    const chip = (label, on, onClick, cls = "") => html`<button class="pinchip ${cls} ${on ? "on" : ""}" aria-pressed=${on} @click=${onClick}>${label}</button>`;
    const go = (next) => () => { this._pinFocus = next; this._pinZoom(); this.requestUpdate(); };
    const at = this._pinAt;
    const under = at ? (at.spot ? `${at.spot} · ${at.room || this.floor}` : (at.room || `Off the rooms · ${this.floor}`)) : this.floor;
    return html`
      <div class="pintop">
        <div class="pinbar top">
          <button class="iconbtn round" title="Cancel" aria-label="Cancel" @click=${() => this._endPin()}><ha-icon icon="mdi:arrow-left"></ha-icon></button>
          <div class="grow"><div class="muted small">That's wrong · ${this.floor}</div><h3>${own ? own.where : `Where is ${name} really?`}</h3></div>
        </div>
        <div class="pinchips">${floors.length > 1 ? html`${sortFloors(floors, true).map((x) => chip(x.name, x.name === this.floor, () => this._pinToFloor(x.name), "floor"))}<span class="pinsep" role="separator"></span>` : nothing}
          ${rooms.map((r) => chip(r, !focus.spot && focus.room === r, go({ room: r })))}${chip("Whole floor", !focus.spot && !focus.room, go({}))}
          ${spots.map((s) => chip(s, focus.spot === s, go({ spot: s, room: focus.room }), "spot"))}</div>
      </div>
      <div class="pinring" aria-hidden="true"><span class="n"></span><span class="s"></span><span class="w"></span><span class="e"></span><span class="dot"></span></div>
      <div class="pinhint">Drag the plan until the ring is on ${own ? own.ring : pn.obj}</div>
      <div class="pinunder" .textContent=${under}></div>   <!-- _pinViewChanged writes it while the plan is dragged -->
      <div class="pinbar bottom">
        <button class="pinplace" ?disabled=${!!pin.busy} @click=${() => this._pinPlace()}><ha-icon icon=${own ? own.icon : "mdi:map-marker-check"}></ha-icon>${own ? own.place : `Pin ${name} here`}</button>
      </div>`;
  }

  _renderPinDone() {
    const pin = this._pin, ent = pin.ent, name = this._label(ent), pn = this._pn(ent), t = pin.result;
    const rows = (t?.rows || []).filter((r) => !r.cross).slice(0, 6), best = rows[0];
    const where = pin.spot ? `${pin.spot} · ${pin.room || this.floor}` : (pin.room || this.floor);
    // Its own Escape: the panel's leaves a dialog's alone.
    return html`<div class="pinsheet" role="dialog" aria-label="Quick pin: done" @keydown=${(e) => { if (e.key === "Escape") { e.preventDefault(); this._endPin(); } }}>
      <div class="pinhead">
        <span class="pincheck"><ha-icon icon="mdi:check"></ha-icon></span>
        <div><div class="muted small">Pin ${t.mark.id} · from ${t.mark.samples} cycle${t.mark.samples === 1 ? "" : "s"}${t.mark.span_secs != null ? ` (${t.mark.span_secs} s)` : ""}</div><h3>${name} · ${where}</h3></div>
      </div>
      <div class="pinbody">
        <p class="muted small pad">Recorded, thank you.</p>
        <details class="more"><summary class="pad">Details</summary>
        ${rows.length ? html`
          <p class="muted small pad">The last few minutes re-solved under each setting. Error is the mean distance from the pin; Room is how often the fix landed in the pin's room.</p>
          <table class="small pintable"><tr><th>Estimator</th><th class="num">Gain</th><th class="num">Error</th><th class="num">Room</th></tr>
            ${rows.map((r, i) => html`<tr class=${i === 0 ? "best" : ""}><td>${r.estimator}${r.estimator === "fused" ? ` ${Math.round(r.weight * 100)}%` : ""}</td><td class="num">×${fmtNum(r.gain, 1)}</td><td class="num">${fmtLen(r.mean_m, this.hass)}</td><td class="num">${Math.round(r.room_ok * 100)}%</td></tr>`)}
          </table>
          <p class="muted small pad">Top row: the fit that puts ${pn.obj} closest to your pin. One pin can overfit: pin ${pn.obj} in another room too.</p>`
        : html`<p class="muted small pad">Nothing could be re-solved for this pin: ${name} ${pn.has} not been heard from in the last few minutes. The pin is kept as a fingerprint reference.</p>`}
        ${best ? html`<div class="pad">${uiButton({ label: `Apply best fit to ${name}`, kind: "outline", icon: "mdi:check-all", onClick: async () => { await this._applyRow(ent, best); this._endPin(); } })}</div>` : nothing}
        </details>
      </div>
      <div class="pinbar bottom stack">
        <div class="pinpair">
          <button class="pinsecondary" @click=${() => this._pinUndo()}>Undo pin</button>
          <button class="pinsecondary" @click=${() => this._endPin()}>Done</button>
        </div>
      </div>
    </div>`;
  }

  /** Where the selected thing spent the last `hours`, binned per floor (see heatCells). */
  async _loadHeat(ent, hours) {
    this._historySeq = (this._historySeq || 0) + 1;   // a replay still on its way is no longer wanted
    this._heatHours = hours;
    if (hours) this._lastHeatHours = hours;
    if (!ent || !hours || !this._isAdmin()) { this._heat = null; return; }
    try {
      const now = Date.now() / 1000;
      const r = await this.hass.callWS({ type: "pitterpatter/history/get", entity: ent, from: now - hours * 3600, max_points: 20000 });
      if (this._selected !== ent || this._heatHours !== hours || !this._isAdmin()) return;
      const points = (r.t || []).map((t, i) => ({
        t, x: r.x_m[i], y: r.y_m[i], gap: r.gap?.[i] || 0,
        f: typeof r.f?.[i] === "number" ? r.floors?.[r.f[i]] : r.f?.[i],
      }));
      this._heat = { ent, hours, keptSecs: r.config?.max_age || null, byFloor: heatCells(points, Math.min(now, r.to || now)) };
    } catch (e) {
      this._heat = null;
      toast(this, `history: ${said(e)}`);
    }
  }

  _pushHeat() {
    const f = this._floorObj(), h = this._heat;
    const mine = h && h.ent === this._selected ? h.byFloor[this.floor] : null;
    if (!mine || !f?.scale) { this._map?.setHeat(null); return; }
    this._map?.setHeat({ size: mine.cellM * f.scale, max: mine.max, cells: mine.cells.map((c) => ({ x: c.x * f.scale, y: c.y * f.scale, secs: c.secs })) });
  }

  _renderHeat(sel) {
    const ent = sel.ent, replay = this._history?.ent === ent;
    const h = this._heat?.ent === ent ? this._heat : null;
    const here = h?.byFloor[this.floor];
    const elsewhere = h ? Object.entries(h.byFloor).filter(([f]) => f !== this.floor).map(([f, v]) => `${f} ${shortSpan(v.total)}`) : [];
    const pick = async (v) => {
      if (v !== "replay") { if (this._history) this._loadHistory(null); this._loadHeat(ent, Number(v)); return; }
      await this._loadHistory(ent);
      if (this._history?.ent === ent) this._loadHeat(ent, 0);
    };
    return html`<div class="row heat">
      ${uiSegmented({ label: "Show", value: replay ? "replay" : this._heatHours, options: [{ value: 6, label: "6h", title: "Where it has been in the last 6 hours" }, { value: 24, label: "24h", title: "The last 24 hours" }, { value: 168, label: "7d", title: "The last 7 days" }, { value: "replay", label: "Replay", title: "Drag through the history and watch it move on the plan" }], onChange: pick })}
      ${h ? html`<span class="muted small">${here ? html`${shortSpan(here.total)} on this floor, longest ${shortSpan(here.max)} in one place (red)` : "Not on this floor"}${elsewhere.length ? html` · ${elsewhere.join(", ")}` : nothing}${h.keptSecs && h.hours * 3600 > h.keptSecs + 60 ? html` · history only goes back ${shortSpan(h.keptSecs)}` : nothing}</span>` : nothing}
    </div>`;
  }

  /** A selected thing brings its room up close. Set when it is picked (or the
   * floor changes), not as it moves, so the map never jumps under a pan. */
  _pushFocusRoom() {
    if (!this._map) return;
    // The pin wizard zooms itself; leaving it zooms back to the room.
    if (this._pin) { this._map.focusZone = null; return; }
    const p = this._selected ? this._allRows().find((r) => r.ent === this._selected) : null;
    const z = p?.floor === this.floor && p.zone ? (this._floorObj()?.zones || []).find((q) => q.entity_id === p.zone) : null;
    const zone = z ? z.zone_id || z.entity_id : null;
    if (zone !== this._map.focusZone) this._map.setFocusZone(zone);
  }

  _pushMarks() {
    const mine = this._detailsOpen && this._isAdmin() && this._selected ? this._marks.filter((m) => m.floor === this.floor) : [];
    this._map?.setMarks(mine.map((m) => ({ x: m.x, y: m.y, label: this._options.links ? `mark ${m.id}` : "" })));
  }

  async _keepMark(id, keep) {
    const r = await callWS(this, this.hass, { type: "pitterpatter/truth/keep", mark_id: id, keep });
    if (r) this._loadMarks(this._selected);
  }

  async _deleteMark(id) {
    if (!(await confirmAsync(`Forget pin ${id}?`, { ok: "Forget", danger: true }))) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/truth/delete", mark_id: id });
    if (r) { if (this._truth?.mark?.id === id) this._truth = null; this._loadMarks(this._selected); }
  }

  async _applyRow(ent, row) {
    const r = await callWS(this, this.hass, { type: "pitterpatter/truth/apply", entity: ent, weight: row.weight, gain: row.gain });
    if (r) { toast(this, `${this._label(ent)}: ${r.estimator}${r.estimator === "fused" ? ` at ${Math.round(r.fp_weight * 100)}% fingerprint` : ""}, gain ×${fmtNum(r.thing_gain, 2)}`); this._blend = null; this.dispatchEvent(new CustomEvent("layout-changed")); }
  }

  /** The blend in force for a thing, 0..1: its own weight, else what the tuning means. */
  _blendOf(ent) {
    const own = this.data?.layout?.thing_fp_weights?.[ent];
    if (typeof own === "number") return own;
    const est = this.data?.layout?.thing_estimators?.[ent] || this.data?.layout?.tuning?.position_estimator || "geometric";
    return est === "geometric" ? 0 : est === "fingerprint" ? 1 : (this.data?.layout?.tuning?.fingerprint_weight ?? 0.5);
  }

  async _setBlend(ent, value) {
    const r = await callWS(this, this.hass, { type: "pitterpatter/thing/tune", entity: ent, fp_weight: value });
    if (r) { this._blend = null; this.dispatchEvent(new CustomEvent("layout-changed")); }
  }

  /** The proxies that hear the picked thing are under Details: asked for only while that is open. */
  _refreshLinks() { if (this._selected && this._detailsOpen) this._loadLinks(); }

  /** Also fires when the card is drawn with Details already open, where _select has asked. */
  _detailsToggled(open) {
    const was = this._detailsOpen;
    this._detailsOpen = open;
    if (!was) this._refreshLinks();
  }

  async _loadLinks() {
    const ent = this._selected;
    const r = await callWS(this, this.hass, { type: "pitterpatter/beacon_links", device: ent });
    if (r && ent === this._selected) this._links = { ent, receivers: (r.beacons || []).find((b) => b.device === ent)?.receivers || [] };
  }

  /** HA replaces `hass` on every state change, many times a second, and Live
   * draws almost none of it. When `hass` is the only thing that changed, skip
   * the render unless: the areas moved (room icons), the user's admin flag or
   * the unit system changed, or a thing is selected (its card shows battery and
   * robot state from hass.states), and then at most once a second. */
  shouldUpdate(changed) {
    if (changed.size !== 1 || !changed.has("hass")) return true;
    const old = changed.get("hass"), cur = this.hass;
    if (!old || !cur) return true;
    if (old.areas !== cur.areas) return true;
    if (old.user?.is_admin !== cur.user?.is_admin || old.config?.unit_system?.length !== cur.config?.unit_system?.length) return true;
    if (this._ownerMoved(changed)) return true;   // the marker may be another thing now
    if (!this._selected && this._group !== "rooms") return false;   // the rooms are read from hass
    const now = Date.now(), wait = 1000 - (now - (this._hassRenderAt || 0));
    if (wait <= 0) { this._hassRenderAt = now; return true; }
    // Too soon: render once the second is up, so the last change is not lost.
    if (!this._hassTimer) this._hassTimer = setTimeout(() => { this._hassTimer = null; this._hassRenderAt = Date.now(); this.requestUpdate(); }, wait);
    return false;
  }

  willUpdate(changed) {
    if (changed.has("look") && this.look) { this._optionsOpen = true; this.dispatchEvent(new CustomEvent("look-opened")); }
    // Where people have been is for administrators. If this user is not one
    // (or stops being one while the page is open), drop anything already
    // loaded; the loaders below also discard answers that arrive afterwards.
    if (changed.has("hass") && !this._isAdmin() &&
        (this._marks.length || this._truth || this._history || this._heat || this._scrub != null || this._pin)) {
      this._marks = []; this._truth = null;
      this._history = null; this._scrub = null; this._heat = null; this._heatHours = 0;
      this._pin = null;
      this._map?.clearTrails();
    }
    if (changed.has("data") && this._models) this._models = { ...this._models, at: null };   // on the old plan, for all we know; read again in updated()
    // The map step takes the whole screen: the stage goes fixed and the
    // rest of the page hides under it (see :host(.pinning) in the styles).
    if (changed.has("_pin")) this.classList.toggle("pinning", this._pin?.step === "where");
  }

  updated(changed) {
    const rooms = this._roomsView();
    if (rooms !== this._toldRooms) { this._toldRooms = rooms; this.dispatchEvent(new CustomEvent("rooms-view", { detail: rooms })); }
    if (changed.has("_optionsOpen")) {
      if (this._optionsOpen) { this._sheetOpener = this.renderRoot?.activeElement; this.renderRoot?.querySelector(".opts-sheet")?.focus?.(); }
      else if (changed.get("_optionsOpen")) this._sheetOpener?.focus?.();
    }
    if (["_selected", "_pin", "_optionsOpen", "_proxy", "_history", "_sheet", "_options", "_lit", "_spotlight", "_heat"].some((k) => changed.has(k))) this.dispatchEvent(new CustomEvent("depth-changed"));
    if (!this._map) return;
    if (changed.has("_selected")) this._restoreDetailHeight();
    if (changed.has("data") || changed.has("floor")) this._pushFloor();
    if (changed.has("positions") || changed.has("floor") || changed.has("data") || changed.has("_scrub") || changed.has("_history")
      || changed.has("_selected") || changed.has("_options") || this._ownerMoved(changed)) this._pushThings();
    this._map.setModelMarks(this._modelMarks());   // each time, as the rows: they go when the thing is not heard any more, which no property tells
    if (changed.has("hass") && changed.get("hass")?.areas !== this.hass?.areas) this._map.setAreas(this.hass?.areas);
    if (changed.has("hass") && this._map.isAdmin !== this._isAdmin()) { this._map.isAdmin = this._map.expert = this._isAdmin(); this._map.setOptions?.(this._shown()); this._pushLayers(); this._map.invalidate(); }
    if (["floor", "_marks", "_options", "_detailsOpen"].some((k) => changed.has(k))) this._pushMarks();
    if (["_selected", "floor", "_pin"].some((k) => changed.has(k))) this._pushFocusRoom();
    if (changed.has("show") && this.show) { this._showOnMap(this.show); this.dispatchEvent(new CustomEvent("map-shown")); }
    if (changed.get("_spotlight") || (this._spotlight && ["_spotlight", "floor", "_selected", "data"].some((k) => changed.has(k)))) this._pushSpotlight();   // new data clears the map's selection
    if (changed.has("floor") || changed.has("_heat") || changed.has("data")) this._pushHeat();
    if (changed.has("_options")) this._map.setOptions(this._shown());
    if (changed.has("data")) this._map.setOptions({ staleAfter: this._staleAfter() });
    if (["_options", "floor", "data", "hass"].some((k) => changed.has(k))) this._syncOverlays();
    // A radar's push between two cycles carries the last cycle's rows: nothing new to read.
    if (this._selected && (changed.has("data") || (changed.has("positions") && changed.get("positions")?.positions !== this.positions?.positions))) this._loadModels(this._selected);
    // A stay grows every cycle; re-read the timeline once a minute while a thing is focused.
    if (changed.has("positions") && this._selected && (!this._timeline || Date.now() - this._timeline.at > 60000)) this._loadTimeline(this._selected);
  }

  /** Whether an owner's location sensor or a charger changed with this hass: they decide which thing the marker is. */
  _ownerMoved(changed) {
    const was = changed.get("hass"), layout = this.data?.layout;
    return !!was && (Object.values(layout?.thing_owners || {}).some((o) => typeof o === "string" && locationOf(was, o) !== locationOf(this.hass, o))
      // The picked thing's own sensor too: its confidence is on the dial.
      || [`sensor.${this._selected}_pitterpatter_location`, ...Object.values(layout?.thing_charging_entity || {})]
        .some((id) => was.states?.[id] !== this.hass?.states?.[id]));
  }

  _floorObj() { return (this.data?.layout?.floor || []).find((f) => f.name === this.floor) || null; }

  _pushFloor() {
    const f = this._floorObj();
    if (f) for (const r of f.receivers || []) r.label = proxyName(this.data, r.address || r.entity_id);
    this._map.setFloor(f, mapUrlFor(this.floor, this.data?.maps, f?.map_sha));
    this._map.setOffline(this.positions?.offline_receivers || this.data?.offline_receivers || []);
    this._map.setOptions({ ...this._shown(), focus: this._selected });
  }

  _icon(ent) {
    const src = this.data?.layout?.thing_icons?.[ent];
    return src ? this._image(src) : null;
  }

  _image(src) {
    let img = this._icons.get(src);
    if (!img) { img = new Image(); img.src = src.startsWith("/") ? src : `/pitterpatter/${src}`; img.onload = () => this._map?.invalidate(); this._icons.set(src, img); }
    return img;
  }

  /** The live positions as the map draws them: one marker per person or pet, worn
   * as that person, and a faint one for a thing of theirs in another room. A
   * picked thing in the same room takes its owner's marker. With Less clutter on, what is neither a person
   * nor a pet is `small`: a grey dot until picked. */
  _markers() {
    const colors = this.data?.layout?.thing_colors || {};
    const calm = !!this._options.calm;
    // The confidence their card shows; without a sensor the map keeps the position's own.
    const sure = (st) => (!st ? undefined : st.state === "unavailable" ? null : shownConf(st.attributes));
    const own = (ent) => sure(this.hass?.states?.[`sensor.${ent}_pitterpatter_location`]);
    const nameOf = (person) => this.hass?.states?.[person]?.attributes?.friendly_name || person.slice(7);
    // Everyone who owns a thing, home or not: a label does not change as the other Sam comes and goes.
    const everyone = [...new Set(Object.values(this.data?.layout?.thing_owners || {}))].filter((o) => typeof o === "string" && o.startsWith("person.") && this.hass?.states?.[o]);   // not one deleted since
    const short = (person, name) => (everyone.some((o) => o !== person && firstName(nameOf(o)).toLowerCase() === firstName(name).toLowerCase()) ? name : firstName(name));
    return leadsOf(this.positions?.positions || [], this.data, this.hass).flatMap((b) => {
      if (!b.person) return [{ ...b.lead, sure: own(b.lead.ent), color: colors[b.lead.ent] || null, label: this._label(b.lead.ent), small: calm && this._kind(b) === "Other" }];
      const f = face(b, this.data?.layout, this.hass);
      // Not the one being replayed: its marker is taken off, and its owner's would go with it.
      const shown = b.list.find((p) => p.ent === this._selected && !b.apart.has(p.ent) && !(this._scrub != null && this._history?.ent === p.ent)) || b.lead;
      return [{ ...shown, sure: sure(locationOf(this.hass, b.person)), key: b.person, color: f.color, label: f.pet ? f.name : short(b.person, f.name), picture: f.picture, initial: f.pet || f.picture ? null : f.name.slice(0, 1).toUpperCase() },
        ...b.list.filter((p) => b.apart.has(p.ent)).map((p) => ({ ...p, sure: own(p.ent), key: b.person, color: f.color, label: this._label(p.ent), faint: true, small: calm }))];
    });
  }

  /** Where the 3D fit (or the standard model, for a thing on the 3D one) and the raw 3D model have the open thing, each while its floor is the one shown and the map shows now. */
  _modelMarks() {
    const m = this._models, sel = this.positions?.positions?.find((p) => p.ent === this._selected);
    if (!this._detailsOpen || !this._isAdmin() || !m?.at || !sel || m.ent !== sel.ent || this._state(sel).ghost || (this._history && this._scrub != null)) return [];
    return otherModels(m.said, m.model).filter(({ model }) => m.at[model]?.floor === this.floor)
      .map(({ model, label }) => ({ model, ent: sel.ent, cords: m.at[model].cords, color: this.data?.layout?.thing_colors?.[sel.ent] || null, label }));
  }

  /** Markers with their picture or icon, as the map and the dollhouse draw them. */
  _dressed(markers) {
    const classes = this.data?.layout?.thing_classes || {};
    return markers.map((p) => ({ ...p, icon: p.picture ? this._image(p.picture) : p.initial ? null : this._icon(p.ent), mdi: p.initial ? null : classIcon(classes[p.ent]) }));
  }

  _pushThings() {
    const classes = this.data?.layout?.thing_classes || {};
    const colors = this.data?.layout?.thing_colors || {};
    let things = this._dressed(this._markers().filter((p) => p.floor === this.floor));
    // Scrubbing: replace the live dot of the scrubbed thing with the past one.
    const h = this._history;
    if (h && this._scrub != null && h.ent) {
      const f = this._floorObj();
      const at = this._pointAt(h, this._scrub);
      things = things.filter((t) => t.ent !== h.ent);   // its own marker only: the owner's, worn as another thing, stays
      if (at && at.f === this.floor && f?.scale) {
        things.push({ ent: h.ent, cords: [at.x * f.scale, at.y * f.scale], zone: at.z, conf: 1, sure: null, label: `${this._label(h.ent)} · ${new Date(this._scrub * 1000).toLocaleTimeString()}`, icon: this._icon(h.ent), mdi: classIcon(classes[h.ent]), color: colors[h.ent] || null });
      }
      this._map.clearTrails();
      if (f?.scale) {
        const pts = h.points.filter((q) => q.f === this.floor && q.t <= this._scrub).map((q) => [q.x * f.scale, q.y * f.scale]);
        this._map.setTrail(h.ent, pts);
      }
    }
    this._map.setThings(things);
    this._map.setOffline(this.positions?.offline_receivers || []);
    this._pushLayers();
  }

  /** What each layer that asks for it shows of the last positions (its live). */
  _pushLayers() {
    if (!this._map) return;
    const about = { positions: this.positions, data: this.data, floor: this.floor, selected: this._selected,
      scrubbed: this._scrub != null && this._history?.ent === this._selected };
    for (const l of this._slot("layers")) if (l.live) this._map.setLayerData(l.id, answered(l, "live", () => l.live(about), null));
  }

  _label(ent) { return thingName(this.data, ent); }

  /** The map's switches as they apply now: the measuring ones only for administrators. */
  _shown() {
    // A proxy being shown is drawn and named whatever the switches say.
    if (this._spotlight) return { ...this._simpleOptions(), receivers: true, labels: true };
    return this._simpleOptions();
  }

  _simpleOptions() {
    if (this._isAdmin()) return this._options;
    // The 2.5D view draws access points itself: an add-on's expert switch is off for it too.
    const off = slot("layers").filter((r) => r.expert && r.toggle).map((r) => r.toggle.option);
    const key = off.join();
    if (this._simple?.of !== this._options || this._simple.key !== key) this._simple = { of: this._options, key, shown: { ...this._options, ...EXPERT_OFF, ...Object.fromEntries(off.map((o) => [o, false])) } };   // one object, so the 2.5D view does not redraw for nothing
    return this._simple.shown;
  }

  /** The overlays whose switch is on, for this user. */
  _overlayRegs() { return this._slot("liveOverlays").filter((r) => this._options[r.toggle.option]); }

  /** Make the overlays that were switched on, stop those that were switched off (or lost their add-on, their admin or
   * the page), tell the others what is shown, and give the map the ones there are. */
  _syncOverlays() {
    if (!this._map) return;
    const wanted = this._tornDown ? [] : this._overlayRegs();
    for (const [r, made] of this._overlays) {
      if (wanted.includes(r)) continue;
      this._overlays.delete(r);
      answered(r, "stop", () => made?.stop?.());
    }
    const fresh = wanted.filter((r) => !this._overlays.has(r));
    for (const r of fresh) this._overlays.set(r, answered(r, "create", () => r.create(this._overlayContext()), null));
    for (const r of wanted) answered(r, "update", () => this._overlays.get(r)?.update?.({ data: this.data, name: this.floor, floor: this._floorObj(), options: this._shown() }));
    this._map.setOverlays(wanted.map((reg) => ({ reg, made: this._overlays.get(reg) })).filter((o) => o.made));
    if (fresh.length) this.requestUpdate();   // the legends were drawn before these were made
  }

  _overlayContext() {
    const page = this;
    return { lit, ui, host: {
      get hass() { return page.hass; },
      get options() { return page._shown(); },
      setOption: (key, value) => page._setOption(key, value),
      callWS: (message) => callWS(page, page.hass, message),
      refresh: () => page.requestUpdate(),
      redraw: () => page._map?.invalidate(),
    } };
  }

  /** The legends of the overlays that have one to show. */
  _renderOverlays() {
    const legends = this._overlayRegs().map((r) => [r, answered(r, "render", () => this._overlays.get(r)?.render?.())])
      .filter(([, t]) => t != null && t !== nothing && t !== "");
    if (!legends.length) return nothing;
    return html`<div class="maplegends ${this._history ? "lifted" : ""}">${legends.map(([r, t]) => html`<div class="maplegend">${drawn(r, "render", t)}</div>`)}</div>`;
  }

  /**
   * The list, grouped by whose things they are: each Home Assistant person
   * gets a header (their picture, their name, and under it where their own
   * location sensor puts them) that folds the group away; the rest follow.
   * One thing is enough for a section - a person is tracked as a person -
   * except a pet whose one thing is its own tag (Meg over Meg says nothing).
   */
  /** Click a proxy on the map: what it is and what it is doing. */
  async _openProxy(index) {
    const f = (this.data?.layout?.floor || []).find((x) => x.name === this.floor);
    const rx = (f?.receivers || [])[index];
    if (!rx?.entity_id) return;
    this._proxy = { slug: rx.entity_id, loading: true };
    try {
      // Straight to hass: the helper turns a failure into null, which would
      // read as a proxy that publishes nothing rather than as an error.
      const info = await this.hass.callWS({ type: "pitterpatter/proxy/info", proxy: rx.entity_id });
      if (this._proxy?.slug === rx.entity_id) this._proxy = { ...info, slug: rx.entity_id };
    } catch (e) {
      if (this._proxy?.slug === rx.entity_id) this._proxy = { slug: rx.entity_id, error: said(e) };
    }
  }

  /** The proxy card: what it is, how it is, and what it is filtering out. */
  _renderProxyCard() {
    const p = this._proxy;
    if (!p) return nothing;
    const f = p.facts || {};
    // Numbers as a person would write them, and firmware without the build
    // stamp ESPHome appends.
    const val = (key, unit) => {
      const v = f[key];
      if (!v || ["unknown", "unavailable"].includes(v.state)) return null;
      const n = Number(v.state);
      // Whole numbers throughout: a proxy at 77.7 % says nothing 78 does not,
      // and a drop rate to the tenth of a percent is noise.
      const text = Number.isFinite(n) && v.state.trim() !== ""
        ? fmtNum(n, 0)
        : v.state.split(" (")[0];
      return unit === false ? text : `${text}${v.unit ? ` ${v.unit}` : ""}`;
    };
    const d = p.device || {};
    // No Wi-Fi signal to report means it is wired.
    const wired = !f.wifi_signal;
    // The proxies report the percentage ESPHome makes from dBm:
    // pct = clamp(2 * (dBm + 100)), so 80 % is -60 dBm and 66 % is -67, the
    // usual line between reliable and not. Wired is always good.
    const pct = Number(f.wifi_signal?.state);
    const dbm = Number.isFinite(pct) ? pct / 2 - 100 : null;
    const grade = wired ? "good" : !Number.isFinite(pct) ? "" : pct >= 80 ? "good" : pct >= 66 ? "fair" : "poor";
    // What the link is, in as few words as carry information: the band when
    // it is the interesting part (5 GHz is the rare one), else the 802.11
    // generation the proxy negotiated, else just Wi-Fi.
    // 2.4 GHz is channels 1-14 and 5 GHz starts at 32, so the channel says
    // which band it is; no proxy needs a sensor for that.
    const channel = Number(f.channel?.state);
    const band = Number.isFinite(channel) && channel > 0 ? (channel > 14 ? "5GHz" : "2.4GHz") : null;
    const generation = (val("generation", false) || "").split(" (")[0];
    const linkText = wired ? "Ethernet"
      : band && band.startsWith("5") ? `Wi-Fi ${band}`
      : generation || "Wi-Fi";
    const linkTitle = wired ? "Wired to the network"
      : [dbm == null ? "On Wi-Fi" : `Wi-Fi ${fmtNum(pct, 0)} % (${fmtNum(dbm, 0)} dBm)`,
         band, val("generation", false), val("channel") ? `channel ${val("channel")}` : null].filter(Boolean).join(" · ");
    const rows = [
      ["ESPHome release", val("esphome_version", false)],
      // The board name is ESPHome's project name, so it belongs with the version.
      // The version joins its parts with +; a space lets the ble half wrap.
      ["Project", [val("project_name", false) || d.board, (val("project_version", false) || "").replace(/\+/g, " ")].filter(Boolean).join(" ") || null],
      ["Uptime", val("uptime", false)],
      ["Hearing", p.heard == null ? null : `${p.heard} thing${p.heard === 1 ? "" : "s"}`],
      ["Adverts forwarded", val("adverts_forwarded")],
      ["Adverts ignored", [val("adverts_dropped"), val("drop_rate") ? `(${val("drop_rate")})` : null].filter(Boolean).join(" ") || null],
      ["IRKs installed", val("irks_loaded")],
      ["Probes heard /min", val("probes_forwarded")],
      ["Unclaimed forwarded /min", val("other_forwarded")],
      ["Wi-Fi", [val("wifi_signal"), val("ssid", false), val("channel") ? `ch ${val("channel")}` : null].filter(Boolean).join(" · ") || null],
      ["Chip", [d.chip, val("temperature")].filter(Boolean).join(" · ") || null],
      // What HA records for the node is whichever link it is on: a proxy that
      // reports a Wi-Fi signal is on Wi-Fi, one that does not is wired.
      ["Bluetooth MAC", p.address || null],
      [val("wifi_signal") ? "Wi-Fi MAC" : "Ethernet MAC", d.wifi_mac || null],
      ["Chip MAC", val("chip_mac", false)],
    ].filter(([, v]) => v);
    return html`<div class="proxycard" @click=${(e) => e.stopPropagation()}>
      <h4>${proxyName(this.data, p.slug)}${p.loading || p.error ? nothing : html`<span class="link ${grade}" title=${linkTitle}>
        <ha-icon icon=${wired ? "mdi:ethernet" : "mdi:wifi"}></ha-icon>${linkText}</span>`}</h4>
      ${p.loading ? html`<div class="muted small">Asking…</div>`
        : p.error ? html`<div class="warn small">${p.error}</div>`
        : rows.length ? html`<dl>${rows.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl>`
        : html`<div class="muted small">This proxy publishes nothing about itself.</div>`}
    </div>`;
  }

  /** How long a thing has been where it is, from its own location sensor
   * (which changes when its room or spot does), as (short, exact) or null.
   * In the room, the picked one's timeline is asked first: its card says the same. */
  _hereFor(p) {
    const stay = p.sub_zone && p.sub_zone !== "unknown" ? null : this._roomSince(p);
    if (stay) return [longAge(Math.max(0, Date.now() / 1000 - stay.since)), this._since(stay.since)];
    // PitterPatter's own answer first: it survives a restart, where the sensor's
    // last_changed is the restart itself. The spot when it is in one.
    const own = p.sub_zone && p.sub_zone !== "unknown" ? (p.spot_since ?? p.since) : p.since;
    let at = typeof own === "number" ? own : null;
    if (at == null) {
      const st = this.hass?.states?.[`sensor.${p.ent}_pitterpatter_location`];
      if (!st || ["unknown", "unavailable"].includes(st.state)) return null;
      at = Date.parse(st.last_changed) / 1000;
    }
    if (!at) return null;
    return [longAge(Math.max(0, Date.now() / 1000 - at)), this._since(at)];
  }

  /** When a thing was last heard, written as a point in time: the clock for
   * today, the date for longer ago, the year only past one. */
  _since(at) {
    if (!at) return null;
    const d = new Date(at * 1000), ago = Date.now() / 1000 - at;
    if (ago < 86400) return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    if (ago < 365 * 86400) return d.toLocaleDateString(undefined, { month: "numeric", day: "numeric" });
    return d.toLocaleDateString(undefined, { month: "numeric", day: "numeric", year: "2-digit" });
  }

  /** How long before a thing not heard from is called away rather than late. */
  _awayAfter() {
    const own = this.data?.layout?.tuning?.away_after_secs;
    const dflt = this.data?.tuning_spec?.away_after_secs?.default;
    return typeof own === "number" ? own : typeof dflt === "number" ? dflt : 900;
  }

  /** Every thing PitterPatter knows, not only the ones heard this cycle: a phone
   * that left the house still belongs in the list, shown where it was last
   * seen. The missing ones come from their own sensors. A thing Bermuda no
   * longer tracks (a slug it has left: a rename, an IRK swap) is not that -
   * it is a ghost with no device behind it, so it stays off the list; the
   * backend forgets it after an hour of that (sweep_untracked_things). While
   * the backend holds that sweep (entities_partial), nothing is hidden. */
  _allRows() {
    const live = (this.positions?.positions || []).slice();
    const seen = new Set(live.map((p) => p.ent));
    // An empty list is Bermuda not answering yet, not "nothing is tracked".
    // Nor is a list Bermuda may not have finished (a FindMy accessory not heard yet).
    const tracked = this.data?.entities?.length && !this.data.entities_partial ? new Set(this.data.entities) : null;
    const known = new Set(Object.keys(this.data?.layout?.thing_classes || {}));
    if (this._selected && this.data?.last_seen?.[this._selected]) known.add(this._selected);   // picked on the status page, class or none
    for (const ent of known) {
      if (seen.has(ent) || (tracked && !tracked.has(ent))) continue;
      const loc = this.hass?.states?.[`sensor.${ent}_pitterpatter_location`];
      const floor = this.hass?.states?.[`sensor.${ent}_pitterpatter_floor`];
      const known_where = loc && !["unknown", "unavailable"].includes(loc.state);
      // PitterPatter remembers the last sighting across restarts, which the
      // sensors cannot: after one they read unknown, and their timestamp is
      // the restart, not a sighting. So that is the first answer, and the
      // sensors fill in for anything it has never heard.
      const last = this.data?.last_seen?.[ent];
      live.push({
        ent,
        away: true,
        updated: last?.updated ?? (known_where ? Date.parse(loc.last_changed) / 1000 : null),
        zone: last?.zone ?? (known_where ? (loc.attributes?.room || loc.state) : null),
        sub_zone: last?.spot ?? (known_where ? loc.attributes?.spot : null),
        floor: last?.floor ?? (floor && !["unknown", "unavailable"].includes(floor.state) ? floor.state : null),
      });
    }
    return live.sort((a, b) => this._label(a.ent).localeCompare(this._label(b.ent)));
  }

  /** live, waiting (heard, but not lately) or away (long gone, or not heard at all). */
  /** The ownPlaces registration of a thing that places itself, with its words: { reg, thing, words }, else null. */
  _ownPlace(ent) {
    const p = (this.positions?.positions || []).find((r) => r.ent === ent);
    if (!p) return null;
    const thing = this._frozen(p);
    for (const reg of this._slot("ownPlaces")) {
      if (!answered(reg, "applies", () => reg.applies(thing), false)) continue;
      const words = answered(reg, "words", () => {
        const got = reg.words({ name: this._label(ent), floor: this.floor });
        if (typeof got?.then === "function") return got;
        const texts = Object.fromEntries(OWN_WORDS.map((k) => [k, got[k]]));
        const missing = OWN_WORDS.filter((k) => typeof texts[k] !== "string");
        if (missing.length) throw new Error(`no ${missing.join(", ")}`);
        return texts;
      }, null);
      if (words) return { reg, thing, words };
    }
    return null;
  }

  /** Mark a self-placed thing's own spot on this floor; whether it worked. */
  async _markOwn({ reg, thing }, { x, y }) {
    let done = null;
    try {
      done = await reg.mark({ thing, floor: this.floor, x, y, call: (message) => callWS(this, this.hass, message) });
      if (done && typeof done !== "string") throw new Error("mark answers a text");
    } catch (err) { done = null; guarded(reg, "mark", () => { throw err; }); }
    if (!done) return false;
    toast(this, done);
    this.dispatchEvent(new CustomEvent("layout-changed"));
    return true;
  }

  _state(p) {
    const st = staleness(p, this._staleAfter());
    if (p.away || (this._awayAfter() > 0 && st.age > this._awayAfter())) return { ...st, away: true, ghost: true };
    return { ...st, away: false };
  }

  /** Everyone, and every thing nobody owns, each once, by name. */
  _beings(rows) {
    const name = (b) => (b.person ? face(b, this.data?.layout, this.hass).name : this._label(b.lead.ent));
    return leadsOf(rows, this.data, this.hass)
      .map((b) => ({ ...b, name: name(b) })).sort((a, b) => a.name.localeCompare(b.name));
  }

  /** Those of _beings that Find's text names, or that are in the room it names; else which of their things do, each as a row of its own. */
  _found(everyone, find) {
    const has = (...words) => words.join(" ").toLowerCase().includes(find);
    return everyone.flatMap((b) => has(b.name, b.lead.zone || "") ? [b]
      : b.list.filter((p) => has(this._label(p.ent), p.ent, p.zone || ""))
        .map((p) => (!b.person ? b : { person: null, list: [p], lead: p, name: `${this._label(p.ent)} · ${b.name}` })));
  }

  /** "People", "Pets" or "Other" (a robot, a bag, a loose tag), for one of _beings. */
  _kind(b) {
    const layout = this.data?.layout;
    if (b.person) return face(b, layout, this.hass).pet ? "Pets" : "People";
    const cls = layout?.thing_classes?.[b.lead.ent];
    return PET_CLASSES.includes(cls) ? "Pets" : ["person", "man", "woman", "child"].includes(cls) ? "People" : "Other";
  }

  /** The Who list's rows as [title, rows]: people, then pets, then everything else (robots, bags, loose tags). */
  _groupedRows(shown, nobody) {
    const layout = this.data?.layout;
    const kind = (b) => this._kind(b);
    // An owner none of whose things locate them is still a person or a pet.
    const owner = (o) => (face(o, layout, this.hass).pet ? "Pets" : "People");
    return ["People", "Pets", "Other"].map((title) => [title, [
      ...shown.filter((b) => kind(b) === title).map((b) => this._renderRow(b.lead, b)),
      ...nobody.filter((o) => owner(o) === title).map((o) => this._renderNobody(o)),
    ]]).filter(([, items]) => items.length);
  }

  _renderRow(p, b = null) {
    const st = this._state(p);
    const name = this._label(p.ent), pn = this._pn(p.ent);
    const lastSeen = st.age ? `Not heard for ${fmtAge(st.age)}: this is where ${name} ${pn.was} last placed` : `${name} has not been heard from`;
    const mine = b ? b.list.some((x) => x.ent === this._selected) : p.ent === this._selected;
    return html`
            <li class="${mine ? "selected" : ""} ${st.ghost ? "ghost" : ""} ${st.away ? "away" : ""}" title=${st.ghost ? lastSeen : ""}><button aria-pressed=${mine ? "true" : "false"} @click=${() => { this._select(mine && !this._narrow() ? null : p.ent); if (p.floor && p.floor !== this.floor) this.dispatchEvent(new CustomEvent("floor-changed", { detail: p.floor })); }}>
              ${(() => {
                // A locked watch places nobody, even while a held place still names it as via.
                const locked = this._watchLocked(p.ent);
                // Four states, one badge: away (long gone), waiting (heard,
                // but not lately), a watch that says it is locked (off a wrist,
                // so it places nobody), or the thing its owner is read from. A
                // thing not being heard cannot be any owner's source.
                const badge = st.away ? html`<ha-icon class="viabadge ghostbadge" icon="mdi:ghost-outline"></ha-icon>`
                  : st.ghost ? html`<ha-icon class="viabadge waitbadge" icon="mdi:timer-sand"></ha-icon>`
                  : locked ? html`<ha-icon class="viabadge lockbadge" icon="mdi:lock"></ha-icon>` : nothing;
                // A low battery gets its own corner: it is a separate question
                // from the status above, and both can be true at once - a tag
                // going quiet BECAUSE its battery is dying is the whole point.
                // A low battery on any of their things shows on their one row.
                const more = this._liveBadges([p, ...(b?.list || []).filter((x) => x !== p)]);
                if (badge === nothing && more.every((m) => m === nothing)) return this._avatar(p.ent, b);
                const why = badge === nothing ? "" : st.away ? lastSeen : st.ghost ? `Last heard ${fmtAge(st.age)} ago`
                  : "Locked: not on a wrist, so it places nobody";
                return html`<span class="avslot" title=${why}>${this._avatar(p.ent, b)}${badge}${more}</span>`;
              })()}
              <span class="name">${b?.name || name}</span>
              <span class="where">${p.zone ? html`${this._roomIcon(p.floor, p.zone) ? html`<ha-icon class="roomicon" icon=${this._roomIcon(p.floor, p.zone)}></ha-icon>` : nothing}${p.zone}` : html`<span class="muted">away</span>`}</span>
              ${(() => {
                const here = st.away || st.ghost ? null : this._hereFor(p);
                const spot = p.sub_zone && p.sub_zone !== "unknown" ? p.sub_zone : null;
                const atSpot = spot && here && typeof p.spot_since === "number";   // else the time is the room's
                const parts = [
                  st.away && this._since(p.updated) ? `since ${this._since(p.updated)}` : st.ghost && st.age ? `seen ${shortAge(st.age)} ago` : null,
                  p.floor, atSpot ? `${spot} for ${here[0]}` : spot, here && !atSpot ? `for ${here[0]}` : null,
                ].filter(Boolean);
                return html`<span class="muted small floorline" title=${here ? `Here since ${here[1]}` : ""}>${parts.join(" · ")}</span>`;
              })()}
            </button></li>`;
  }

  /** The person this thing is speaking for right now, or null: the owner's
   * location sensor names the thing it read (via). */
  _speaksFor(ent) {
    const owners = this.data?.layout?.thing_owners || {};
    const person = owners[ent];
    // Only where there is a choice to report: a pet owns its own tag, so its
    // person sensor only ever reads that tag back.
    if (!person || Object.values(owners).filter((o) => o === person).length < 2) return null;
    const st = this.hass?.states?.[`sensor.${person.split(".")[1]}_pitterpatter_person_location`] || this.hass?.states?.[`sensor.${person.split(".")[1]}_pitterpatter_pet_location`];
    if (st?.attributes?.via !== ent) return null;
    return this.hass?.states?.[person]?.attributes?.friendly_name || person.split(".")[1];
  }

  /** "places" for the phone its owner is read from while beside their worn watch,
   * "proves" for that watch (the owner's `with`), else null. Not for a held place. */
  _pair(ent) {
    const slug = (this.data?.layout?.thing_owners || {})[ent]?.split(".")[1];
    const a = slug && this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`]?.attributes;
    if (!a?.with || a.source !== "ble") return null;
    return a.via === ent ? "places" : a.with === ent ? "proves" : null;
  }

  /** True when this watch's own advert says, this cycle, that it is locked (its owner's `watches`). */
  _watchLocked(ent) {
    const person = (this.data?.layout?.thing_owners || {})[ent];
    const slug = person?.split(".")[1];
    return !!slug && this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`]?.attributes?.watches?.[ent] === false;
  }

  /** Whether this thing is the one its owner's location reads from (via), whoever else they own. */
  _isVia(ent) {
    const slug = (this.data?.layout?.thing_owners || {})[ent]?.split(".")[1];
    return !!slug && this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`]?.attributes?.via === ent;
  }

  /** This iPhone's, iPad's or Mac's own advert this cycle: true in use, false locked, null unknown (its owner's `phones` or `screens`). */
  _phoneInUse(ent) {
    const slug = (this.data?.layout?.thing_owners || {})[ent]?.split(".")[1];
    const a = slug ? this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`]?.attributes : null, v = a?.phones?.[ent] ?? a?.screens?.[ent];
    return typeof v === "boolean" ? v : null;
  }

  /** "Worn since 8:27 AM" / "Locked since 8:27 AM" from the owner's `watches` and `watches_since`; nothing when unknown. */
  _renderWorn(ent) {
    const slug = (this.data?.layout?.thing_owners || {})[ent]?.split(".")[1];
    const attrs = slug && this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`]?.attributes;
    const worn = attrs?.watches?.[ent], use = attrs?.phones?.[ent];
    if (typeof attrs?.screens?.[ent] === "boolean") return html`<dt>Screen</dt><dd title="By the device's own advert">${attrs.screens[ent] ? "In use" : "Locked"}</dd>`;
    if (typeof use === "boolean") return html`<dt>Phone screen</dt><dd title="By the iPhone's own advert">${use ? "In use" : "Locked"}</dd>`;
    if (typeof worn !== "boolean") return nothing;
    const [since, partial] = attrs?.watches_since?.[ent] || [];
    const d = typeof since === "number" ? new Date(since * 1000) : null;
    // A watch can sit locked for days: name the day when it is not today.
    const at = !d ? null : d.toDateString() === new Date().toDateString()
      ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
      : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    return html`<dt>Watch</dt><dd title=${worn ? "On a wrist and unlocked, by the watch's own advert" : "Locked: off a wrist, on a table or its charger"}>${worn ? "Worn" : "Locked"}${at ? html` <span class="muted small">since ${at}${partial ? " or earlier" : ""}</span>` : nothing}</dd>`;
  }

  /** The icon of the Home Assistant area a room is linked to, or null. */
  _roomIcon(floorName, roomName) {
    const f = (this.data?.layout?.floor || []).find((x) => x.name === floorName);
    const areaId = (f?.zones || []).find((z) => z.entity_id === roomName)?.area_id;
    return (areaId && this.hass?.areas?.[areaId]?.icon) || null;
  }

  /** He, she, they or it for a thing (its setting, else its class; people and pets are never "it"). */
  _pn(ent) { return pronounsFor(this.data?.layout, ent); }

  /** An owner none of whose things may locate them: their own state; their things are rows of their own. */
  _renderNobody({ person, list }) {
    const b = { person, list }, name = face(b, this.data?.layout, this.hass).name;
    const state = (locationOf(this.hass, person) || this.hass?.states?.[person])?.state;
    const said = !state || state === "unknown" || state === "unavailable" ? "unknown" : state === "not_home" ? "away" : state;
    return html`<li><button title=${`Nothing of ${name}'s is locating them now`} @click=${() => this._select(list[0].ent)}>
      ${this._avatar(list[0].ent, b)}<span class="name">${name}</span><span class="where">${said}</span>
      <span class="muted small floorline">not located by their things</span></button></li>`;
  }

  /** The same disc the map draws: the thing's hue, with its custom icon, its class icon, or initials. */
  _avatar(ent, b = null) {
    const f = b?.person ? face(b, this.data?.layout, this.hass) : null;
    const color = f ? thingColor(b.person, f.color) : thingColor(ent, this.data?.layout?.thing_colors?.[ent]);
    const src = f?.picture || (f && !f.pet ? null : this.data?.layout?.thing_icons?.[ent]);
    const mdi = f && !f.pet ? null : classIcon(this.data?.layout?.thing_classes?.[ent]);
    return html`<span class="avatar" style="background: ${color}">
      ${src ? html`<img src=${src.startsWith("/") ? src : `/pitterpatter/${src}`} alt="">` : mdi ? html`<ha-icon icon=${mdi}></ha-icon>` : html`<span class="initials">${f ? f.name.slice(0, 1).toUpperCase() : this._label(ent).slice(0, 2).toUpperCase()}</span>`}
    </span>`;
  }

  _pointAt(h, t) {
    const pts = h.points;
    if (!pts.length) return null;
    let lo = 0, hi = pts.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (pts[mid].t <= t) lo = mid; else hi = mid - 1; }
    return pts[lo].t <= t ? pts[lo] : null;
  }

  /** The phone's map is as tall as the plan is shaped: tell the styles the shape. */
  _aspectChanged() {
    const a = this._map?.aspect?.();
    if (a && a !== this._aspect) { this._aspect = a; this.style.setProperty("--pitterpatter-plan-aspect", a.toFixed(3)); }
  }

  /** The scale bar follows the zoom: re-render when the screen size of a
   * metre changes (onView fires every frame; most frames move nothing). */
  _scaleViewChanged() {
    const k = this._map?.view?.k, scale = this._floorObj()?.scale;
    const key = `${k}|${scale}|${this._map?.isFit()}`; // the Fit button greys out at the fitted view
    if (key !== this._scaleKey) { this._scaleKey = key; this.requestUpdate(); }
  }

  /** The proxies the solver used for the selected thing, nearest pull first:
   * what the signal lines draw, as a list (name, distance, share of the
   * weight, and the line's own colour). "Heard by", further down, is every
   * placed proxy that hears it; this is the ones the position came from. */
  _renderHeardBy(sel) {
    const f = (this.data?.layout?.floor || []).find((x) => x.name === sel.floor);
    const radii = Array.isArray(sel.radii) ? sel.radii : [];
    if (!f?.scale || !radii.length) return nothing;
    const total = radii.reduce((a, r) => a + (Number(r[3]) || 0), 0);
    const rows = radii.map((r) => {
      const rx = (f.receivers || []).find((q) => q.cords && Math.abs(q.cords.x - r[0]) < 1 && Math.abs(q.cords.y - r[1]) < 1);
      const metres = r[2] / f.scale;
      return { name: rx ? proxyName(this.data, rx.address || rx.entity_id) : "a proxy", metres,
               share: total > 0 ? (Number(r[3]) || 0) / total : null,
               colour: distanceColour(metres) };
    }).sort((a, b) => (b.share ?? 0) - (a.share ?? 0) || a.metres - b.metres);
    return html`<details class="telemetry heardby">
      <summary>Which proxies <span class="muted small">${rows.length} used, strongest influence first</span></summary>
      <ul class="plain heard">${rows.map((r) => html`<li><i class="dot" style=${`background:${r.colour}`}></i><span class="grow">${r.name}</span>
        <span class="muted small">${fmtLen(r.metres, this.hass)}${r.share != null ? html` · ${Math.round(r.share * 100)}%` : nothing}</span></li>`)}</ul>
    </details>`;
  }


  /** The 3D button: into the dollhouse (the whole house) or back to the flat map. */
  _toggleDeep() {
    const on = this._options.view !== "3d";
    this._lit = null;
    if (on) this._setOption("house", true);
    this._setOption("view", on ? "3d" : "2d");
  }

  /** The 2.5D picture takes the place of the flat map. Placing a pin, marking
   * where a thing really is, and a thing's history (scrubbed or as a heatmap)
   * are done on the flat map (the picture shows live positions). */
  _isDeep() { return this._options.view === "3d" && !this._spotlight && this._pin?.step !== "where" && !this._history && !this._heat; }

  _wholeHouse() { return this._isDeep() && this._shown().house !== false; }

  /** A floor tapped while the whole house shows: it stands and the others go to
   * outlines with nothing on them. Tapped again, or beside the house, all stand. */
  _lightFloor(name) {
    if (!this._wholeHouse()) { this._lit = null; return; }   // a floor picked elsewhere: none is standing any more
    this._lit = name && name !== this._lit ? name : null;
    const sel = (this.positions?.positions || []).find((p) => p.ent === this._selected);
    if (this._lit && sel && sel.floor !== this._lit) this._select(null);
  }

  _setOption(key, value) {
    this._options = { ...this._options, [key]: value };
    try { localStorage.setItem("pitterpatter.live.options", JSON.stringify(this._options)); } catch { /* ignore */ }
  }

  async _loadHistory(ent) {
    const seq = (this._historySeq = (this._historySeq || 0) + 1);
    if (!ent || !this._isAdmin()) { this._history = null; this._scrub = null; this._map?.clearTrails(); return; }
    try {
      const r = await this.hass.callWS({ type: "pitterpatter/history/get", entity: ent, max_points: 3000 });
      if (!this._isAdmin() || seq !== this._historySeq || ent !== this._selected) return;   // access or the choice changed while this was in flight
      // f and z index into r.floors / r.zones (the record is a table of small ints).
      const points = (r.t || []).map((t, i) => ({
        t, x: r.x_m[i], y: r.y_m[i],
        f: typeof r.f?.[i] === "number" ? r.floors?.[r.f[i]] : r.f?.[i],
        z: typeof r.z?.[i] === "number" ? r.zones?.[r.z[i]] : r.z?.[i],
      }));
      this._history = { ent, from: r.from, to: r.to, points };
      this._scrub = r.to;
    } catch (e) {
      toast(this, `history: ${said(e)}`);
    }
  }

  render() {
    this._badgeRegs = this._slot("liveBadges");   // once for all the rows
    const rows = this._allRows(), everyone = this._beings(rows);
    const find = everyone.length > 8 ? (this._find || "").trim().toLowerCase() : "";   // no box, no filter
    const shown = find ? this._found(everyone, find) : everyone;
    // Owners none of whose things may locate them still get a row, with their own state.
    const owners = [...new Set(everyone.map((b) => b.of).filter(Boolean))];
    const nobody = owners.map((person) => ({ person, list: everyone.filter((b) => b.of === person).map((b) => b.lead) }))
      .filter((o) => !find || face(o, this.data?.layout, this.hass).name.toLowerCase().includes(find));
    const sel = rows.find((p) => p.ent === this._selected);
    const selBeing = sel && everyone.find((b) => b.list.includes(sel));
    const title = sel && (selBeing.person && selBeing.lead === sel ? selBeing.name : this._label(sel.ent));
    const own = sel && this._ownPlace(sel.ent), who = sel && this._historyOf(sel.ent, [selBeing]);
    const shownOptions = this._shown();
    const h = this._history;
    const pinning = this._pin?.step === "where";
    // The 2.5D picture (pitterpatter-stack) keeps the switches it can honour and adds its own.
    const deep = this._isDeep();
    const switches = [
      ["image", "Map image", "Show or hide the floor-plan drawing behind the rooms", "mdi:floor-plan"],
      ["labels", "Labels", "Room and thing names", "mdi:label-outline"],
      ["calm", "Less clutter", "People and pets first: zoomed out, who is in each room; zoom in for where they are, then for every name", "mdi:broom"],
      ...(deep ? [
        ["walls", "Walls", "Stand up the walls and windows drawn in the floor plan", "mdi:wall"],
        ["house", "Whole house", "Every floor in one picture, one above the other, instead of this floor alone", "mdi:home-floor-a"],
      ] : [
        ...(this._isAdmin() ? [["trails", "Trails", "Each thing's recent path", "mdi:shoe-print"]] : []),
        ["subzones", "Spots", "Draw the spots (a couch, a desk, a bedside table)", "mdi:sofa-outline"],
      ]),
      ["receivers", "Proxies", "Draw the proxies. Whichever one you point at is named; Labels names the rooms and things", "mdi:access-point"],
      ...this._slot("layers").filter((l) => l.toggle && (!Array.isArray(l.modes) || l.modes.includes("live")))
        .map(({ toggle: t }) => [t.option, t.label, t.tip, t.icon]),
      ...(deep ? [] : [
        ...this._slot("liveOverlays").map(({ toggle: t }) => [t.option, t.label, t.tip, t.icon]),
        ["links", "Signal lines", "With a thing selected: a line to each proxy that heard it, green when close and red by ten metres, thicker for the ones that count most, and with the add-on PitterPatter: Wi-Fi a dashed line from a phone or watch to its access point. Also numbers the pins where you said it really was", "mdi:transit-connection-variant"],
        ["all_links", "All lines", "A line from every thing on the floor to the proxy that heard it best, without selecting one: which proxy is carrying what, at a glance", "mdi:vector-polyline"],
        ["circles", "Range circles", "The distance each proxy measured, as a circle: the fix is where they meet", "mdi:radar"],
        ["fingerprint", "Fingerprint fix", "Where the fingerprint estimator alone would put each thing (dashed), next to the published fix", "mdi:fingerprint"],
      ]),
    ].filter(([k]) => this._isAdmin() || !(k in EXPERT_OFF));
    // The measuring switches, the add-ons' expert ones among them, fold away under Advanced.
    const expertOnly = new Set([...Object.keys(EXPERT_OFF), ...["layers", "liveOverlays"].flatMap((k) => this._slot(k).filter((r) => r.expert && r.toggle).map((r) => r.toggle.option))]);
    // Everything about how the map looks is in one sheet; the toolbar has the
    // way there, and flat or with depth.
    const optBtn = ([k, label, tip, icon]) => html`<button class="qa opt ${this._options[k] ? "on" : ""}" title=${`${label}: ${tip}`}
      aria-label=${label} aria-pressed=${!!this._options[k]} @click=${() => this._setOption(k, !this._options[k])}>
      <ha-icon icon=${icon}></ha-icon><span>${label}</span></button>`;
    const deepBtn = html`<button class="qa opt ${this._options.view === "3d" ? "on" : ""}" aria-pressed=${this._options.view === "3d"}
      title=${this._options.view === "3d" ? "Dollhouse: the house in 3D, its walls and windows from your floor plans. Drag to turn and tilt, shift-drag to move. Click for the flat map" : "Dollhouse: the whole house in 3D, with everyone where they are. Click for it"}
      aria-label="3D" @click=${() => this._toggleDeep()}><b>3D</b></button>`;
    // With every floor shown, how far apart they sit: one button that steps
    // Apart -> Exploded -> Real.
    const SPREADS = [["apart", "Apart", "apart, so you can see into each"], ["exploded", "Exploded", "well apart"], ["real", "Real", "at their real elevations"]];
    const si = Math.max(0, SPREADS.findIndex(([v]) => v === this._options.spread));
    const [, spreadName] = SPREADS[si], [nextSpread, nextSpreadName, nextSpreadTip] = SPREADS[(si + 1) % SPREADS.length];
    const spreadBtn = deep && this._options.house ? html`<button class="qa opt" title=${`Floors: ${spreadName}. Click for ${nextSpreadName}: the floors ${nextSpreadTip}`} aria-label=${`Floors: ${spreadName}`}
      @click=${() => this._setOption("spread", nextSpread)}><ha-icon icon="mdi:arrow-expand-vertical"></ha-icon><span>${spreadName}</span></button>` : nothing;
    const gridPicker = uiSelect({ label: "Grid", value: this._options.grid, options: [{ value: "off", label: "No grid" }, { value: "m", label: "Metres" }, { value: "ft", label: "Feet" }], onChange: (v) => this._setOption("grid", v), style: "min-width: 120px" });
    // Fit, in and out, as their own small cluster in the bottom corner - out of
    // the way of the switches, and where every map puts them.
    const zoom = html`<div class="zoom ${this._history ? "lifted" : ""}" role="group" aria-label="Zoom">
      <button title="Fit the whole floor into view" aria-label="Fit the whole floor" ?disabled=${!!this._map?.isFit()} @click=${() => this._map.fit()}><ha-icon icon="mdi:fit-to-screen-outline"></ha-icon></button>
      <button title="Zoom in" aria-label="Zoom in" @click=${() => this._map.zoomBy(1.3)}><ha-icon icon="mdi:plus"></ha-icon></button>
      <button title="Zoom out" aria-label="Zoom out" @click=${() => this._map.zoomBy(1 / 1.3)}><ha-icon icon="mdi:minus"></ha-icon></button>
    </div>`;
    const rooms = this._roomsView(), finder = !rooms && everyone.length > 8;
    return html`
      <slot name="floorbar"></slot>
      <div class="stage ${sel || pinning ? "full" : ""}" ?hidden=${rooms}><canvas class=${deep ? "hidden" : ""}></canvas>
        ${deep ? html`<pitterpatter-stack .hass=${this.hass} .data=${this.data} .positions=${{ ...this.positions, positions: this._dressed(this._markers()) }} .floor=${this.floor} .lit=${this._lit} @floor-tapped=${(e) => { this._lightFloor(e.detail); if (this._lit) this.dispatchEvent(new CustomEvent("depth-changed", { detail: this._lit })); }} .options=${shownOptions} .focus=${this._selected} .staleAfter=${this._staleAfter()}
                                     @thing-selected=${(e) => { this._proxy = null; this._select(e.detail); }}></pitterpatter-stack>` : nothing}
        ${pinning ? this._renderPinWhere() : this._renderProxyCard()}
        <div class="tools ${this._history ? "lifted" : ""}"><div class="overlay" role="toolbar" aria-label="Map">
          ${deepBtn}
          <button class="qa opt" title="Map look: what the map shows" aria-label="Map look" aria-haspopup="dialog" aria-expanded=${this._optionsOpen}
            @click=${() => { this._optionsOpen = !this._optionsOpen; }}><ha-icon icon="mdi:tune-variant"></ha-icon></button>
        </div>
        ${deep ? nothing : zoom}</div>
        ${pinning || deep ? nothing : this._renderOverlays()}
        ${pinning || deep ? nothing : html`<div class="mapcorner ${this._history ? "lifted" : ""}">
          ${(sel && shownOptions.links !== false && sel.radii?.length && sel.floor === this.floor) || shownOptions.all_links ? signalLegend(isImperial(this.hass), this._slot("layers").some((l) => l.id === "wifi_link")) : nothing}
          ${this._isAdmin() && (!(this._floorObj()?.scale > 0) || Object.entries(EXPERT_OFF).some(([k, v]) => this._options[k] && this._options[k] !== v)) ? renderScaleBar(this._floorObj()?.scale, this._map?.view?.k, isImperial(this.hass),
            this._isAdmin() ? () => this._goto("edit") : null, "No scale on this floor. Set it in Edit with the Scale tool") : nothing}
        </div>`}
        ${this._optionsOpen ? html`
          <div class="opts-backdrop" @click=${() => { this._optionsOpen = false; }}></div>
          <div class="opts-sheet" role="dialog" aria-label="Map look" tabindex="-1"
            @keydown=${(e) => { if (e.key === "Escape") { e.stopPropagation(); this._optionsOpen = false; } }}>
            <h3>Map look</h3>
            <div class="chips optgrid">${switches.filter(([k]) => !expertOnly.has(k)).map(optBtn)}${spreadBtn}</div>
            ${!this._isAdmin() ? nothing : html`<details class="advancedlook"><summary>Advanced</summary>
              <div class="chips optgrid">${switches.filter(([k]) => expertOnly.has(k)).map(optBtn)}</div>
              ${deep ? nothing : gridPicker}</details>`}
            ${uiButton({ label: "Done", kind: "primary", onClick: () => { this._optionsOpen = false; } })}
          </div>` : nothing}
        ${h ? html`
          <div class="scrub">
            <span>${new Date(h.from * 1000).toLocaleTimeString()}</span>
            <input type="range" min=${h.from} max=${h.to} step="1" .value=${String(this._scrub ?? h.to)}
                   @input=${(e) => { this._scrub = Number(e.target.value); }}>
            <span>${new Date(h.to * 1000).toLocaleTimeString()}</span>
            ${uiButton({ label: "Back to live", kind: "text", onClick: () => this._loadHistory(null) })}
          </div>` : nothing}
      </div>
      <aside class="side ${sel ? "picked" : ""} ${rooms ? "rooms" : ""}">
        ${finder ? html`<div class="searchrow"><input class="tsearch" type="search" placeholder="Find" aria-label=${`Find a person, pet or thing, ${everyone.length} listed`} .value=${this._find || ""} @input=${(e) => { this._find = e.target.value; }}></div>`
          : nothing}
        ${sel ? html`
          <div class="card detail">
            <div class="grip narrow-only" role="separator" tabindex="0" aria-orientation="horizontal"
                 aria-label="Resize the details: drag, or arrow keys; Backspace resets"
                 aria-valuemin=${PitterPatterLive.DETAIL_MIN} aria-valuemax=${this._detailMax()} aria-valuenow=${this._detailHeight() ?? nothing}
                 @pointerdown=${(e) => this._gripDown(e)} @pointermove=${(e) => this._gripMove(e)} @pointerup=${(e) => this._gripUp(e)} @pointercancel=${(e) => this._gripUp(e)}
                 @keydown=${(e) => this._gripKey(e)} @dblclick=${() => this._setDetailHeight(null)}><span></span></div>
            <h4>${title}<span class="grow"></span>
              <span class="iconbar">
                ${this._isAdmin() ? uiIconButton({ icon: "mdi:pencil-outline", title: `Edit ${this._label(sel.ent)}: name, class, icon, owner`, onClick: () => this._goto({ mode: "things", thing: sel.ent }) }) : nothing}
                <button class="iconbtn" title="Close" aria-label="Close" @click=${() => this._select(null)}><ha-icon icon="mdi:close"></ha-icon></button>
              </span></h4>
            ${this._renderHere(sel)}
            ${this._renderQuick(sel, who)}
            ${this._renderDevices(selBeing)}
            ${this._liveDetails(sel).every((r) => r === nothing) ? nothing : html`<dl>${this._liveDetails(sel)}</dl>`}
            ${this._renderTimeline(sel, who)}
            ${this._renderMore(sel, own)}
          </div>` : nothing}
        ${rooms ? html`<pitterpatter-occupancy compact @sheet-changed=${this._onSheet} .hass=${this.hass} .data=${this.data} @thing-picked=${(e) => this._onThingPicked(e)}></pitterpatter-occupancy>` : html`<ul class="list">
          ${this._groupedRows(shown, nobody).map(([title, items], i, all) => html`${all.length > 1 ? html`<li class="grouphead"><h3>${title}</h3></li>` : nothing}${items}`)}
          ${rows.length ? (shown.length || nobody.length ? nothing : html`<li class="muted">Nothing matches "${this._find}".</li>`) : html`<li class="muted">No positions yet.${this._isAdmin() ? uiButton({ label: "Add", icon: "mdi:plus", onClick: () => this._goto({ mode: "things", add: true }) }) : nothing}</li>`}
        </ul>`}
      </aside>
        ${this._pin?.step === "done" ? this._renderPinDone() : nothing}
        <pitterpatter-history @sheet-changed=${this._onSheet} .hass=${this.hass} .layout=${this.data?.layout}></pitterpatter-history>
    `;
  }

  /** A person's or pet's things, each with where it is; picking one opens it. */
  _renderDevices(b) {
    if (!b?.person || b.list.length < 2) return nothing;
    const worn = locationOf(this.hass, b.person)?.attributes?.watches || {};
    return html`<ul class="devices" aria-label=${`${b.name}'s things`}>${b.list.map((p) => html`<li><button aria-pressed=${p.ent === this._selected}
      @click=${() => { this._select(p.ent); if (p.floor && p.floor !== this.floor) this.dispatchEvent(new CustomEvent("floor-changed", { detail: p.floor })); }}>
      <span>${this._label(p.ent)}</span><span class="muted small">${this._state(p).away ? "away" : p.zone || "away"}${worn[p.ent] === true ? " · worn" : ""}</span></button></li>`)}</ul>`;
  }

  /** The Rooms tab: rooms and no map. Anything that needs the map (a pick, a proxy shown, a replay, the pin
   * steps, Map look) brings it back until that is closed. */
  _roomsView() {
    return this._group === "rooms" && !this._selected && !this._spotlight && !this._pin && !this._optionsOpen && !this._history;
  }

  _setGroup(group) {
    if (group === this._group) return;   // back from another page: nothing was chosen, nothing to keep
    this._group = group;
    try { localStorage.setItem("pitterpatter.live.group", group); } catch { /* private mode */ }
  }

  /** The stays from the timeline, with the current one reaching to now while it is still heard. */
  _stays(sel) {
    const tl = this._timeline;
    if (!tl || tl.failed || tl.ent !== sel.ent) return null;
    const stays = (tl.stays || []).map((s) => ({ ...s }));
    const last = stays[stays.length - 1];
    const heard = !staleness(sel, this._staleAfter()).ghost;
    if (last && !last.unheard && heard) last.end = Math.max(last.end, Date.now() / 1000);
    return stays;
  }

  /** Since when the selected thing has been in its room: by the record of the person or pet it is shown for, as their
   * timeline has it, else by its own. */
  _roomSince(p) {
    const who = this._selected === p.ent && this._historyOf(p.ent), now = Date.now() / 1000;
    const theirs = who && roomSince(this._whoStays(who) || [], p.zone, p.floor);
    return theirs ? { ...theirs, over: now - theirs.since >= HISTORY_HOURS * 3600 - 5 } : roomSince(this._stays(p) || [], p.zone, p.floor);
  }

  _battery(ent) { return batteryLevel(this.data, this.hass, ent); }

  /** The Battery row's text colour: amber from BATTERY_LOW, red from BATTERY_CRITICAL.
   * A pet's text stays plain; its band is the coloured icon (_batteryIcon), as
   * yellow or orange text would not read on a light card. */
  _batteryTone(ent) {
    const level = this._battery(ent);
    if (PET_CLASSES.includes(this.data?.layout?.thing_classes?.[ent])) return "";
    return level === null ? "" : level <= BATTERY_CRITICAL ? "crit" : level <= BATTERY_LOW ? "warn" : "";
  }

  /** A pet's Battery row leads with the list badge's icon and colour (petBattery). */
  _batteryIcon(ent) {
    if (!PET_CLASSES.includes(this.data?.layout?.thing_classes?.[ent])) return nothing;
    const { icon, tone } = petBattery(this._battery(ent));
    return html`<ha-icon class="batteryicon ${tone}" icon=${icon}></ha-icon>`;
  }

  /** The add-on slot's registrations this user gets (pitterpatter-addons.js). */
  _slot(kind) { return slot(kind).filter((r) => (!r.admin || this._isAdmin()) && (!r.expert || this._isAdmin())); }

  /** A row as a copy a slot cannot change. */
  _frozen(row) { return Object.freeze(structuredClone(row)); }

  /** What a slot is handed. */
  _slotArgs(thing) { return { lit, ui, thing, hass: this.hass, data: this.data }; }

  /** One badge per registration for a row's things: the first that has one, the emptiest battery asked first. */
  _liveBadges(things) {
    const regs = this._badgeRegs ?? this._slot("liveBadges");
    if (!regs.length) return [];
    const level = (p) => this._battery(p.ent) ?? 101;
    const frozen = things.map((p) => this._frozen(p)), emptiest = [...frozen].sort((a, b) => level(a) - level(b));
    return regs.map((r) => {
      for (const thing of r.id === "battery" ? emptiest : frozen) {
        const badge = answered(r, "render", () => r.render(this._slotArgs(thing)), nothing) || nothing;
        if (badge !== nothing) return drawn(r, "render", badge);
      }
      return nothing;
    });
  }

  /** The add-ons' rows: the plain ones on the card, those marked expert under its Details. */
  _liveDetails(sel, expert = false) {
    const thing = this._frozen(sel);
    return this._slot("liveDetails").filter((r) => !!r.expert === expert).map((r) => answered(r, "rows", () => {
      if (r.applies && !answered(r, "applies", () => r.applies(thing), false)) return nothing;
      return answered(r, "rows", () => r.rows(this._slotArgs(thing)), [])
        .map(({ label, value }) => html`<dt>${drawn(r, "rows", label)}</dt><dd>${drawn(r, "rows", value)}</dd>`);
    }, nothing));
  }

  /** The card's headline: the room and how long, the floor and spot under it, and what holds or hides it. */
  _renderHere(sel) {
    const name = this._label(sel.ent), pn = this._pn(sel.ent), st = this._state(sel);
    const spot = sel.sub_zone && sel.sub_zone !== "unknown" ? sel.sub_zone : null;
    const room = sel.zone && sel.zone !== "unknown" ? sel.zone : null;
    const stays = st.away ? null : this._stays(sel);
    // The recorder can trail the published room by a few seconds; until it catches up it is "just arrived".
    const stay = st.away ? null : this._roomSince(sel), ago = stay && Date.now() / 1000 - stay.since;
    const how = stay ? `for ${stay.over && ago >= 60 ? "over " : ""}${longAge(ago)}` : stays ? "just arrived" : "";
    const heardAt = typeof sel.updated === "number" && sel.updated > 0 ? `last heard ${longAge(Math.max(0, Date.now() / 1000 - sel.updated))} ago` : "not heard since the last restart";
    const where = st.away ? [heardAt, spot || room, sel.floor] : [spot, sel.floor];
    const low = this._battery(sel.ent);
    const chip = (icon, text, title, cls = "") => html`<span class="pill ${cls}" title=${title}><ha-icon icon=${icon}></ha-icon>${text}</span>`;
    const chips = [
      !st.away && st.ghost ? chip("mdi:timer-sand", typeof sel.updated === "number" && sel.updated > 0 ? `not heard for ${longAge(st.age)}` : "not heard", `This is where ${name} ${pn.was} last placed`, "warn") : nothing,
      !st.away && sel.zone_locked ? chip("mdi:lock", "staying put", "Still for a while, so the room holds") : nothing,
      !st.away && sel.shut_in ? chip("mdi:door-closed-lock", "shut in", `The door closed with ${name} inside, so the room and floor hold until it opens`) : nothing,
      low !== null && low <= BATTERY_LOW ? chip("mdi:battery-alert-variant-outline", `battery ${Math.round(low)}%`, "Battery is low", low <= BATTERY_CRITICAL ? "bad" : "warn") : nothing,
    ].filter((c) => c !== nothing);
    return html`<div class="here">
      <div class="headline"><b>${st.away ? "Away" : room || sel.floor || "Unknown"}</b>${how ? ` · ${how}` : ""}</div>
      <div class="muted">${where.filter(Boolean).join(" · ")}</div>
      ${chips.length ? html`<div class="chipline">${chips}</div>` : nothing}
    </div>`;
  }

  /** What the owner's location takes from this thing, in words; null for nothing worth saying. */
  _role(ent) {
    if (this._watchLocked(ent)) return "Not being worn, so it isn't used to find anyone";
    const who = this._speaksFor(ent), pair = this._pair(ent), use = this._phoneInUse(ent);   // in use or locked has its own row
    if (pair === "proves") return "Worn, and next to the phone that is showing where its owner is";
    if (pair) return `This phone is showing where ${who || "its owner"} is. Their watch is with it.`;
    if (who) return `This is showing where ${who} is`;
    return use === false && !this._isVia(ent) ? "Not in use, and not what is showing where its owner is" : null;
  }

  /** The card's Details fold: how sure PitterPatter is and why, and the tools for putting it right. */
  _renderMore(sel, own) {
    const admin = this._isAdmin(), pn = this._pn(sel.ent), name = this._label(sel.ent);
    const models = this._models?.ent === sel.ent && !this._state(sel).ghost ? this._models : null;
    const role = this._role(sel.ent);
    // The other fit stays beside "Fitted by"; raw 3D and the barometer are for troubleshooting.
    const others = models ? otherModels(models.said, models.model, models.at, this.data?.layout) : [], spare = (m) => m.model === "raw" || m.model === "barometer";
    const modelRow = (m) => html`<dt>${m.label}</dt><dd class=${m.differs ? "warn" : ""} title=${m.differs ? "Not where PitterPatter shows it" : ""}>${m.text}${models.at?.[m.model] && models.at[m.model].floor !== this.floor ? html`<br><span class="muted small">its mark is on that floor's map</span>` : nothing}</dd>`;
    return html`<details class="telemetry more" ?open=${this._detailsOpen} @toggle=${(e) => this._detailsToggled(e.target.open)}>
      <summary>Details <span class="muted small">${own ? "heard, battery" : "how it was found, battery"}</span></summary>
      <dl>
        <dt>Last heard</dt><dd>${typeof sel.updated === "number" && sel.updated > 0 ? `${fmtAge(Date.now() / 1000 - sel.updated)} ago` : html`<span class="muted">not since the last restart</span>`}</dd>
        ${!models ? nothing : html`${fittedBy(models) ? html`<dt>Fitted by</dt><dd>${fittedBy(models)}</dd>` : nothing}
          ${others.filter((m) => !spare(m)).map(modelRow)}`}
        ${this._liveDetails(sel, true)}
        ${own ? nothing : html`<dt>Location from</dt><dd>${sel.radii?.length ?? 0} ${sel.radii?.length === 1 ? "proxy" : "proxies"}${sel.anchor ? html`<br><span class="pill ok" title=${`Only one proxy hears ${name} within arm's reach, so ${pn.subj} ${pn.is} shown at that proxy`}>right next to ${proxyName(this.data, sel.anchor)}</span>` : nothing}${sel.radar ? html`<details class="radar" title=${`A radar sees someone where Bluetooth puts ${name}, so its exact spot is used`}><summary><span class="pill ok">exact spot from a radar</span></summary><span class="muted small">${sel.radar}</span></details>` : nothing}</dd>`}
        ${this._renderWorn(sel.ent)}
        ${role ? html`<dt>Tracking</dt><dd>${role}</dd>` : nothing}
        ${this._battery(sel.ent) === null ? nothing : html`<dt>Battery</dt><dd class="battery ${this._batteryTone(sel.ent)}">${this._batteryIcon(sel.ent)}${Math.round(this._battery(sel.ent))}%</dd>`}
      </dl>
      ${own ? nothing : html`${this._renderHeardBy(sel)}
      <details class="telemetry">
        <summary>How sure is this? <span class="muted small">floor and spot odds</span></summary>
        <dl>
          <dt>Floor</dt><dd>${sel.floors ? Object.entries(sel.floors).sort((a, b) => b[1] - a[1]).map(([f, p]) => `${f} ${(p * 100).toFixed(0)}%`).join(" · ") : "—"}</dd>
          <dt>Spot</dt><dd>${sel.sub_zones ? Object.entries(sel.sub_zones).sort((a, b) => b[1] - a[1]).map(([s, p]) => `${s === "unknown" ? "none" : s} ${(p * 100).toFixed(0)}%`).join(" · ") : "—"}</dd>
          <dt>Confidence</dt><dd>${sel.conf ?? "—"}${sel.rms_m != null ? html` <span class="muted small">proxies differ by ${fmtLen(sel.rms_m, this.hass)}</span>` : nothing}</dd>
          <dt>Speed</dt><dd>${fmtSpeed(sel.speed, this.hass)}</dd>
        </dl>
      </details>
      ${!admin ? nothing : html`<details class="telemetry">
        <summary>Troubleshooting <span class="muted small">other readings and signal tuning</span></summary>
        <dl>
          ${others.filter(spare).map(modelRow)}
          <dt>Estimator</dt><dd>${sel.estimator || "geometric"}${sel.fp ? html` <span class="muted small">fp ${sel.fp.conf}${sel.fp.gain != null ? ` · gain ×${sel.fp.gain}` : ""} · ${(sel.fp.refs || []).map((r) => proxyName(this.data, r[0])).slice(0, 2).join(", ")}</span>` : nothing}</dd>
          <dt>Trust</dt><dd>${sel.fp?.trust != null ? `${Math.round(sel.fp.trust * 100)}%` : "—"} <span class="muted small">${sel.fp?.ratio != null ? `ratio ${fmtNum(sel.fp.ratio, 2)}` : ""}</span></dd>
        </dl>
        ${this._renderBlend(sel)}
      </details>`}
      ${this._renderTruth(sel)}
      ${this._renderLinks(sel.ent)}`}
    </details>`;
  }

  /** The last day as a band of stays, then the stays newest first. ``who`` is the person or pet shown as the thing
   * (_historyOf): their own last few, the rest being behind "Where has … been?". */
  _renderTimeline(sel, who = null) {
    const stays = who ? this._whoStays(who) : this._stays(sel);
    if (!stays || !stays.length) return nothing;
    const from = stays[0].start, to = stays[stays.length - 1].end;
    const span = Math.max(1, to - from);
    const at = (s) => new Date(s * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    const place = (s) => s.unheard ? "not heard" : `${s.room || (who ? "Not placed" : "unknown")}${s.spot ? ` · ${spotInRoom(s.spot, s.room)}` : ""}`;
    const colour = (s) => s.unheard ? "transparent" : `hsl(${thingHue(s.room || "?")}, 55%, ${s.spot ? 42 : 58}%)`;
    const newest = longStays(stays).reverse();   // the band above keeps every stay
    const floors = new Set(newest.map((s) => s.floor).filter(Boolean));
    const shown = who ? newest.slice(0, 5) : this._timelineAll ? newest : newest.slice(0, 8);
    const now = Date.now() / 1000;
    return html`
      <details class="timeline" open>
        <summary>Timeline <span class="muted small">last ${longAge(span)}${stays[0].partial ? " (all that is kept)" : ""}</span></summary>
        <div class="band" role="img" aria-label=${`Where ${who?.label || this._label(sel.ent)} has been, oldest on the left`}>
          ${stays.map((s) => html`<span class="seg ${s.unheard ? "unheard" : ""}" style="left: min(${(100 * (s.start - from)) / span}%, calc(100% - 1px)); width: ${(100 * (s.end - s.start)) / span}%; background: ${colour(s)}" title="${at(s.start)}–${at(s.end)} · ${place(s)} · ${longAge(s.end - s.start)}"></span>`)}
        </div>
        <div class="band-ends muted small"><span>${at(from)}</span><span>${to >= now - 5 ? "now" : at(to)}</span></div>
        ${newest.length < stays.length ? html`<div class="muted small">Earlier stays under ${SHORT_VISIT_SECS / 60} min are left out of the list.</div>` : nothing}
        <ol class="tl">
          ${shown.map((s, n) => {
            const cur = n === 0 && s.end >= now - 5;
            return html`<li class="ev ${cur ? "cur" : ""} ${s.unheard || !s.room ? "nowhere" : ""}" style="--who: ${colour(s)}">
              <span class="t" title="${at(s.start)}–${cur ? "now" : at(s.end)}">${at(s.start)}</span>
              <span class="what"><span class="to">${place(s)}</span>${floors.size > 1 && s.floor && !s.unheard ? html` <small>· ${s.floor}</small>` : nothing}</span>
              <span class="d">${cur ? "now · " : ""}${fmtAge(s.end - s.start)}</span></li>`;
          })}
        </ol>
        ${!who && newest.length > 8 ? html`<button class="linkbtn" @click=${() => { this._timelineAll = !this._timelineAll; }}>${this._timelineAll ? "Show fewer" : `Show all ${newest.length}`}</button>` : nothing}
      </details>`;
  }

  _renderBlend(sel) {
    const ent = sel.ent;
    const own = this.data?.layout?.thing_fp_weights?.[ent];
    const value = this._blend != null ? this._blend : Math.round(this._blendOf(ent) * 100);
    const what = value <= 0 ? "distance only" : value >= 100 ? "signal pattern only" : `${value}% signal pattern`;
    return html`<div class="blend" title="How this thing is found: from how far away each proxy reads it, by matching the pattern of signals against known places, or a blend. Applies on the next cycle.">
      <span class="muted small">Distance</span>
      <input type="range" min="0" max="100" step="5" .value=${String(value)}
             @input=${(e) => { this._blend = Number(e.target.value); }}
             @change=${(e) => this._setBlend(ent, Number(e.target.value) / 100)}>
      <span class="muted small">Signal pattern</span>
      <span class="small">${what}${typeof own === "number" ? nothing : html` <span class="muted">(default)</span>`}</span>
      ${typeof own === "number" ? uiButton({ label: "Default", kind: "text", onClick: () => this._setBlend(ent, null), title: "Follow the tuning again" }) : nothing}
    </div>`;
  }

  /** Forget a ghost. The server decides how much goes: a thing Bermuda no
   * longer tracks (a phone after an IRK swap, a Tile after its ID rotated)
   * loses its sighting, history and settings and is gone for good; one that
   * is merely away loses the sighting and history and comes back, settings
   * intact, the next time it is heard. */
  async _forget(ent) {
    const name = this._label(ent), pn = this._pn(ent);
    if (!(await confirmAsync(`Forget ${name}?\n\nRemoves where ${pn.subj} ${pn.was} last seen and ${pn.poss} history. If nothing tracks ${pn.obj} any more, ${pn.poss} name, class and other settings go too and ${pn.subj} ${pn.is} gone for good; if ${pn.subj} ${pn.is} only away, ${pn.subj} ${pn.is} back - settings kept - the next time ${pn.subj} ${pn.is} heard.`, { ok: "Forget", danger: true }))) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/thing/forget", entity: ent });
    if (!r) return;
    toast(this, r.tracked ? `${name}: last sighting and history forgotten; ${pn.subj} will be back when heard` : `${name} forgotten${r.settings_dropped?.length ? " - settings removed too" : ""}`, 6000);
    this._select(null);
    this.dispatchEvent(new CustomEvent("layout-changed"));
  }

  /** Let a thing go from a room or floor it is wrongly held in (release_thing). */
  async _release(ent) {
    const r = await callWS(this, this.hass, { type: "pitterpatter/thing/release", entity: ent });
    if (r) toast(this, `${this._label(ent)} released: placed afresh at the next update`, 5000);
  }

  _renderTruth(sel) {
    const ent = sel.ent;
    const when = (t) => new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    const t = this._truth && this._truth.mark?.entity === ent ? this._truth : null;
    const rows = (t?.rows || []).filter((r) => !r.cross).slice(0, 6);
    // The cross-floor fit is a comparison only: nothing places a thing that way.
    const cross = (t?.rows || []).find((r) => r.cross);
    return html`<div class="truth">
      <div class="row">${this._marks.length ? html`<span class="muted small">${this._marks.length} pin${this._marks.length === 1 ? "" : "s"}</span>` : nothing}</div>
      ${t ? html`<div class="card inner">
        <h4>Mark ${t.mark.id} <span class="muted small">${t.mark.samples} cycles re-solved · now ${Math.round((t.current_weight ?? 0) * 100)}% fingerprint</span></h4>
        ${rows.length ? html`<table class="small"><tr><th>Estimator</th><th class="num">Gain</th><th class="num">Error</th><th class="num">Room</th><th></th></tr>
          ${rows.map((r) => html`<tr><td>${r.estimator}${r.estimator === "fused" ? ` ${Math.round(r.weight * 100)}%` : ""}</td><td class="num">×${fmtNum(r.gain, 1)}</td><td class="num">${fmtLen(r.mean_m, this.hass)}</td><td class="num">${Math.round(r.room_ok * 100)}%</td>
            <td>${uiButton({ label: "Apply", kind: "text", onClick: () => this._applyRow(ent, r) })}</td></tr>`)}
        </table>
        ${cross ? html`<p class="small">With the other floors' proxies helping: ${fmtLen(cross.mean_m, this.hass)} from the pin, right room ${Math.round(cross.room_ok * 100)}% (${cross.samples} cycles)${cross.alone_m != null ? html`; this floor's proxies alone over the same cycles: ${fmtLen(cross.alone_m, this.hass)}, ${Math.round(cross.alone_room_ok * 100)}%` : nothing}. <span class="muted">A comparison only, nothing to apply.</span></p>` : nothing}
        <p class="muted small">Error is the mean distance from the pin; Room is how often the fix landed in the pin's room. One pin can overfit: pin ${this._pn(ent).obj} in another room too.</p>` : html`<p class="muted small">Nothing could be re-solved for this mark.</p>`}
        <div class="row">${uiButton({ label: "Close", kind: "text", onClick: () => { this._truth = null; } })}${uiButton({ label: "Forget pin", kind: "text", onClick: () => this._deleteMark(t.mark.id) })}</div>
      </div>` : nothing}
      ${!t && this._marks.length ? html`<details class="marks" ?open=${this._marks.some((m) => m.stale)}><summary>Pins</summary>
        <ul class="plain pinlist">${this._marks.map((m) => html`<li>
          <span class="pinid">Pin ${m.id} <span class="muted">· ${m.floor}</span></span>
          <span class="pinbtns">
            <button class="forget ${m.keep ? "on" : ""}" title=${m.keep ? `Stop keeping pin ${m.id} fresh` : `Keep pin ${m.id} fresh: re-take its readings hourly while it sits still there`} aria-label=${`Keep pin ${m.id} fresh`} aria-pressed=${!!m.keep} @click=${() => this._keepMark(m.id, !m.keep)}><ha-icon icon="mdi:pin-outline"></ha-icon></button>
            <button class="forget" title="Forget pin ${m.id}" aria-label="Forget pin ${m.id}" @click=${() => this._deleteMark(m.id)}><ha-icon icon="mdi:trash-can-outline"></ha-icon></button>
          </span>
          <span class="muted small pinwhen">${when(m.t)} · ${m.samples} cycles${m.keep ? html` · kept fresh${m.refreshed ? `, last ${when(m.refreshed)}` : ""}` : nothing}${m.stale ? html` · <span class="warn">readings changed ${when(m.stale)}: moved? Re-pin it</span>` : nothing}</span>
        </li>`)}</ul></details>` : nothing}
    </div>`;
  }

  _renderLinks(ent) {
    if (this._links?.ent !== ent) return html`<div class="muted small">Loading proxies…</div>`;
    const everything = this._links.receivers;
    if (!everything.length) return html`<div class="muted small">No proxy hears it now.</div>`;
    // Only proxies placed on a floor plan take part in positioning; the rest (a kiosk, a test board) are noise here.
    const placedSlugs = new Set((this.data?.layout?.floor || []).flatMap((f) => (f.receivers || []).map((r) => r.entity_id)));
    const placedAddr = new Set((this.data?.layout?.floor || []).flatMap((f) => (f.receivers || []).map((r) => String(r.address || "").toLowerCase())));
    const addrOf = (slug) => Object.entries(this.data?.scanners || {}).find(([, s]) => s.slug === slug)?.[0];
    const recs = everything.filter((r) => placedSlugs.has(r.scanner) || placedAddr.has(String(addrOf(r.scanner) || "").toLowerCase()));
    const dropped = everything.length - recs.length;
    return html`<details class="links">
      <summary>Heard by ${recs.length} placed ${recs.length === 1 ? "proxy" : "proxies"}${dropped ? html` <span class="muted small">(+${dropped} unplaced and ignored)</span>` : nothing}</summary>
      <table class="small"><tr><th>Proxy</th><th class="num">Distance</th></tr>
        ${recs.slice(0, 16).map((r) => html`<tr><td>${proxyName(this.data, r.scanner)}</td><td class="num">${fmtLen(r.distance, this.hass)}</td></tr>`)}
        ${recs.length > 16 ? html`<tr><td class="muted" colspan="2">and ${recs.length - 16} more</td></tr>` : nothing}
      </table>
    </details>`;
  }

  static styles = [sharedStyles, widgetStyles, mapOverlayStyles, timelineStyles, css`
    /* The map, and beside it a docked column: the picked card over the list.
       Under 720px they are stacked instead (see the end). */
    :host { display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 340px); grid-template-rows: minmax(0, 1fr); min-height: 0; position: relative; }
    .narrow-only { display: none; }
    .stage { grid-column: 1; grid-row: 1; position: relative; min-width: 0; min-height: 0; overflow: hidden; }
    canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; --pitterpatter-map-bg: var(--card-background-color, #fff); }
    /* Under the 2.5D picture the map's canvas stays in the layout, only
       invisible: taken out of it (display: none) the stage's height fell back
       to the canvas's own backing store, which grew with it on every resize. */
    canvas.hidden { visibility: hidden; }
    /* The 2.5D picture fills the stage; its buttons sit where the map's zoom
       cluster does, and its note under the toolbar. */
    pitterpatter-stack { position: absolute; inset: 0; --pitterpatter-stack-zoom-right: 10px; --pitterpatter-stack-zoom-bottom: 10px; --pitterpatter-stack-note-top: 60px; }
    /* The map's toolbar: one compact floating panel of icon-only buttons, the
       active ones filled. The names are in each button's tooltip and aria
       label; the narrow sheet below keeps its labelled buttons. */
    .overlay { position: absolute; left: 10px; top: 10px; display: flex; flex-wrap: wrap; gap: 2px; padding: 4px; border-radius: 12px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0,0,0,0.25)); font-size: 12px; align-items: center; max-width: calc(100% - 20px); z-index: 2; }
    .overlay .qa.opt { flex-direction: row; min-width: 0; width: 34px; height: 34px; padding: 0; gap: 0; justify-content: center; border: 0; border-radius: 8px; background: transparent; position: relative; }
    .overlay .qa.opt > span { display: none; }
    .overlay .qa.opt:hover { background: var(--secondary-background-color, rgba(0,0,0,0.06)); filter: none; }
    .overlay .qa.opt.on { ${pickedStyle} }
    .tools { display: contents; }
    .zoom { position: absolute; right: 10px; bottom: 10px; display: flex; gap: 2px; padding: 4px; border-radius: 12px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0,0,0,0.25)); z-index: 2; }
    .zoom.lifted { bottom: 62px; }
    .maplegends { position: absolute; right: 10px; bottom: 62px; z-index: 2; display: flex; flex-direction: column; gap: 6px; max-width: min(340px, calc(100% - 20px)); }
    .maplegend { display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; border-radius: 10px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0,0,0,0.25)); font-size: 12px; }
    .maplegends.lifted { bottom: 114px; }
    .heard li { display: flex; align-items: center; gap: 8px; padding: 2px 0; }
    .heard .dot { flex: none; width: 10px; height: 10px; border-radius: 50%; }
    .heard .grow { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .zoom button { display: flex; align-items: center; justify-content: center; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 8px; background: transparent; color: var(--primary-text-color); cursor: pointer; }
    .zoom button:hover { background: var(--secondary-background-color, rgba(0,0,0,0.06)); }
    .zoom button:disabled { opacity: 0.35; cursor: default; background: transparent; }
    .zoom button:focus-visible, .overlay .qa.opt:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 1px; }
    .zoom ha-icon { --mdc-icon-size: 20px; }
    .chipwrap { display: inline-flex; }
    .chipwrap > ha-formfield, .chipwrap > label.inline { border: 1px solid var(--divider-color); border-radius: 999px; padding: 0 12px 0 2px; }
    .chipwrap > label.inline { padding: 4px 12px 4px 8px; }
    .links table { margin-top: 6px; }
    .scrub { position: absolute; left: 10px; right: 10px; bottom: 10px; display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-radius: 8px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 1px 4px rgba(0,0,0,0.2)); font-size: 12px; font-variant-numeric: tabular-nums; }
    .scrub input { flex: 1; }
    .stage[hidden] { display: none; }
    .side.rooms { grid-column: 1 / -1; border-left: 0; }
    .side.rooms > pitterpatter-occupancy { max-width: 900px; margin: 0 auto; }
    .side.rooms { padding-top: 10px; }
    .side > .list:first-child { margin-top: 8px; }
    .list li.grouphead:hover { background: none; }
    .list .grouphead h3 { margin: 10px 4px 2px; font-size: 12px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: var(--secondary-text-color); }
    .list .grouphead:first-child h3 { margin-top: 0; }
    .side { grid-column: 2; grid-row: 1; min-height: 0; overflow: auto; padding: 10px 12px; background: var(--card-background-color); border-left: 1px solid var(--divider-color); }
    .detail { margin: 0 0 10px; }
    .devices { list-style: none; margin: 4px 0 8px; padding: 0; }
    .devices button { display: flex; justify-content: space-between; align-items: center; gap: 8px; width: 100%; min-height: 34px; padding: 4px 8px; border: 0; border-top: 1px solid var(--divider-color); background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
    .devices button[aria-pressed="true"] { ${pickedStyle} font-weight: 600; }
    .detail h4 { display: flex; align-items: center; gap: 6px; }
    .here { margin: 0 0 8px; font-size: 13px; }
    .here .headline { font-size: 18px; }
    .here .chipline { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
    .here .pill ha-icon { --mdc-icon-size: 14px; margin-right: 3px; }
    .list { list-style: none; margin: 0 0 12px; padding: 0; }
    .searchrow { display: flex; align-items: center; gap: 6px; margin: 0 0 8px; }
    .tsearch { flex: 1; min-width: 0; box-sizing: border-box; margin: 0; padding: 6px 8px; font: inherit; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 6px; }
    .list li > button { width: 100%; text-align: start; font: inherit; color: inherit; background: none; border: 0; display: grid; grid-template-columns: 30px 1fr auto; grid-template-rows: auto auto; column-gap: 10px; align-items: center; padding: 6px 8px; border-radius: 6px; cursor: pointer; }
    .avatar { grid-row: 1 / 3; width: 30px; height: 30px; border-radius: 50%; border: 2px solid #fff; box-shadow: 0 0 0 1px rgba(0,0,0,0.15); display: flex; align-items: center; justify-content: center; overflow: hidden; color: #fff; }
    .avatar ha-icon { --mdc-icon-size: 18px; }
    .avatar img { width: 100%; height: 100%; object-fit: cover; }
    .avatar .initials { font-size: 11px; font-weight: 700; }
    .list li.muted { padding: 6px 8px; }
    .list li:hover { background: var(--secondary-background-color); border-radius: 6px; }
    .list li.selected { ${pickedStyle} border-radius: 6px; }
    .list li > button:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: -2px; }
    .list .name { font-weight: 600; grid-column: 2; }
    /* A badge on the disc of the thing its owner's location is read from. */
    .list .avslot { grid-row: 1 / 3; position: relative; display: inline-flex; }
    .list .avslot .viabadge.waitbadge { background: var(--warning-color, #e6a100); color: #23272e; }
    .list .avslot .viabadge.ghostbadge { background: var(--secondary-background-color, #666); color: var(--secondary-text-color); }
    .list .avslot .batterybadge { position: absolute; right: -3px; bottom: -3px; --mdc-icon-size: 12px; width: 16px; height: 16px; display: flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--warning-color, #e6a100); color: #23272e; box-shadow: 0 0 0 2px var(--card-background-color, #fff); }
    .list .avslot .viabadge.lockbadge { background: var(--primary-text-color, #e1e1e1); color: var(--card-background-color, #1c1c1c); }
    .list .avslot .batterybadge.crit { background: var(--error-color, #db4437); color: #fff; }
    dd.warn { color: var(--warning-color, #e6a100); font-weight: 600; }
    dd.crit { color: var(--error-color, #db4437); font-weight: 600; }
    dd.battery { display: flex; align-items: center; }
    .batteryicon { --mdc-icon-size: 16px; margin-right: 4px; display: inline-flex; }  /* no taller than the line, so the Battery label stays level */
    .batteryicon.ok { color: var(--success-color, #43a047); }
    .batteryicon.mid { color: #fdd835; }
    .batteryicon.low { color: var(--orange-color, #ff9800); }
    .batteryicon.crit { color: var(--error-color, #db4437); }
    .list .avslot .viabadge { position: absolute; right: -3px; top: -3px; --mdc-icon-size: 13px; width: 17px; height: 17px; display: flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); box-shadow: 0 0 0 2px var(--card-background-color, #fff); }
    /* A flex row so the icon centres on the text instead of sitting on its baseline. */
    .list .where { grid-row: 1 / 3; grid-column: 3; display: flex; align-items: center; justify-content: flex-end; gap: 4px; text-align: right; font-size: 12px; }
    .list .small.floorline { grid-column: 2; }
    .list li.ghost { opacity: 0.7; }
    .list li.away { opacity: 0.45; }
    .list li.ghost .avatar { filter: grayscale(0.6); outline: 1px dashed var(--secondary-text-color); outline-offset: 1px; }
    details.timeline { margin: 8px 0; }
    details.timeline summary { cursor: pointer; font-weight: 500; }
    /* Placed by time: a flex row with a minimum width per stay ran past the band once there
       were a couple of hundred stays, giving every stay the same sliver and clipping the newest. */
    .band { position: relative; height: 14px; border-radius: 4px; overflow: hidden; margin-top: 8px; background: var(--secondary-background-color); }
    .band .seg { position: absolute; top: 0; bottom: 0; min-width: 1px; }
    .band .seg.unheard { background: repeating-linear-gradient(45deg, transparent 0 3px, var(--divider-color) 3px 5px) !important; }
    .band-ends { display: flex; justify-content: space-between; margin-top: 2px; }
    .linkbtn { background: none; border: none; color: var(--primary-color); cursor: pointer; padding: 4px 0; font: inherit; }
    .list .small { grid-column: 2 / 4; }
    .dot { width: 10px; height: 10px; border-radius: 50%; grid-row: 1 / 3; }
    dl { display: grid; grid-template-columns: 90px 1fr; gap: 4px 8px; margin: 8px 0; font-size: 13px; }
    dt { color: var(--secondary-text-color); }
    dd { margin: 0; }
    .telemetry summary { cursor: pointer; font-size: 13px; }
    .telemetry dl { margin-top: 6px; }
    .radar summary { list-style: none; cursor: pointer; }
    .radar summary::-webkit-details-marker { display: none; }
    .blend { display: flex; align-items: center; gap: 6px; margin: 10px 0 4px; flex-wrap: wrap; }
    .blend input { flex: 1; min-width: 90px; }
    .truth { margin-top: 6px; }
    .heat { align-items: center; gap: 8px; flex-wrap: wrap; }
    .roomicon { --mdc-icon-size: 16px; flex: none; color: var(--secondary-text-color); }
    /* One pin per row: what and where, when underneath, Forget on the right. */
    .pinlist li { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 0 10px; padding: 5px 0; border-bottom: 1px solid var(--divider-color); }
    .pinlist li:last-child { border-bottom: 0; }
    .pinlist .pinid { grid-column: 1; grid-row: 1; font-size: 13px; }
    .pinlist .pinwhen { grid-column: 1; grid-row: 2; }
    .pinlist .pinbtns { grid-column: 2; grid-row: 1 / 3; display: inline-flex; gap: 6px; }
    .pinlist .forget.on { color: var(--primary-color); border-color: var(--primary-color); }
    .pinlist .warn { color: var(--warning-color, #b26a00); }
    .pinlist .forget { align-self: center; display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 34px; border: 1px solid var(--divider-color); border-radius: 8px; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .pinlist .forget ha-icon { --mdc-icon-size: 18px; }
    .pinlist .forget:hover:not(.on) { color: var(--error-color, #c62828); border-color: var(--error-color, #c62828); }
    /* Clicked on the map: floats over the plan's top-left, out of the way. */
    .proxycard { position: absolute; left: 10px; top: 64px; z-index: 3; max-width: 320px; max-height: 60%; overflow: auto; padding: 10px 12px; border-radius: 10px; background: var(--card-background-color); box-shadow: var(--ha-card-box-shadow, 0 2px 8px rgba(0,0,0,0.3)); }
    .proxycard h4 { margin: 0 0 6px; display: flex; align-items: center; gap: 8px; justify-content: space-between; }
    .proxycard .link { display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px; border-radius: 999px; background: var(--secondary-background-color); color: var(--secondary-text-color); font-size: 11px; font-weight: 500; white-space: nowrap; }
    .proxycard .link ha-icon { --mdc-icon-size: 14px; }
    .proxycard .link.good { background: var(--success-color, #2e7d32); color: #fff; }
    .proxycard .link.fair { background: var(--warning-color, #e6a100); color: #23272e; }
    .proxycard .link.poor { background: var(--error-color, #c62828); color: #fff; }
    .proxycard dl { display: grid; grid-template-columns: auto 1fr; gap: 3px 10px; margin: 0; font-size: 13px; }
    .proxycard dt { color: var(--secondary-text-color); }
    .proxycard dd { margin: 0; font-variant-numeric: tabular-nums; }
    .quick { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 6px; margin: 2px 0 8px; }
    .quick .qa { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 0; padding: 6px 2px; border: 1px solid var(--divider-color, #ddd); border-radius: 10px; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); font: inherit; font-size: 11px; cursor: pointer; }
    /* Four (with Forget) are too narrow side by side on a phone. */
    .quick:has(> :nth-child(4)) { grid-auto-flow: row; grid-template-columns: 1fr 1fr; }
    .quick .qa:hover { filter: brightness(0.97); }
    .quick .qa ha-icon { --mdc-icon-size: 22px; }
    .quick .qa.on, .qa.opt.on { ${pickedStyle} }
    /* The map's switches: the same button as a thing's quick actions. */
    .qa.opt { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 66px; padding: 5px 8px; border: 1px solid var(--divider-color, #ddd); border-radius: 10px; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); font: inherit; font-size: 11px; line-height: 1.1; white-space: nowrap; cursor: pointer; }
    .qa.opt ha-icon { --mdc-icon-size: 20px; }
    .qa.opt:hover { filter: brightness(0.97); }
    .qa.opt:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    .optgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 6px; }
    .quick .qa:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    .marking .zoomto { display: flex; flex-wrap: wrap; gap: 2px 6px; margin: 4px 0; }
    .marking { background: var(--warning-color, #c77800); color: #fff; padding: 6px 8px; border-radius: 6px; font-size: 13px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .card.inner { margin-top: 8px; padding: 8px; }
    ul.plain { list-style: none; padding: 0; margin: 4px 0; font-size: 12px; }
    .opts-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,0.35); z-index: 9; }
    .opts-sheet { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; background: var(--card-background-color); border-radius: 14px 14px 0 0; padding: 14px 16px max(14px, env(safe-area-inset-bottom)); box-shadow: 0 -2px 12px rgba(0,0,0,0.25); display: flex; flex-direction: column; gap: 10px; max-height: 70vh; overflow: auto; }
    .opts-sheet .chips.optgrid { flex-direction: row; align-items: stretch; }
    @media (min-width: 721px) {
      .opts-sheet { left: 50%; right: auto; bottom: 16px; width: 440px; transform: translateX(-50%); border-radius: 14px; }
    }
    .opts-sheet .chipwrap { justify-content: space-between; }
    .opts-sheet .chipwrap > ha-formfield, .opts-sheet .chipwrap > label.inline { width: 100%; justify-content: space-between; }
    /* "That's wrong" on a phone (see _startPin). The done step is a sheet over
       the whole screen; the map step is the stage itself gone full-screen,
       with the chips, the ring and one button laid over it. */
    .pinsheet { position: fixed; inset: 0; z-index: 8; display: flex; flex-direction: column; background: var(--primary-background-color, #fafafa); color: var(--primary-text-color); }
    .pinhead { display: flex; align-items: center; gap: 12px; padding: calc(12px + env(safe-area-inset-top, 0px)) 16px 8px; }
    .pinhead h3, .pinbar h3 { margin: 0; font-size: 18px; font-weight: 600; line-height: 1.2; text-transform: none; letter-spacing: 0; color: var(--primary-text-color); }
    .iconbtn.round { width: 40px; height: 40px; background: var(--secondary-background-color, rgba(0,0,0,0.06)); color: var(--primary-text-color); display: inline-flex; align-items: center; justify-content: center; flex: none; }
    .pincheck { width: 40px; height: 40px; border-radius: 50%; background: var(--success-color, #43a047); color: #fff; display: inline-flex; align-items: center; justify-content: center; flex: none; }
    .pinbody { flex: 1 1 auto; min-height: 0; overflow: auto; -webkit-overflow-scrolling: touch; }
    .pinbody ul.plain { margin: 0; padding: 0; }
    .pinbody .pad { padding: 0 16px; }
    .pintable { width: calc(100% - 32px); margin: 0 16px; border-collapse: collapse; }
    .pintable th, .pintable td { padding: 8px 6px; border-bottom: 1px solid var(--divider-color, #e0e0e0); font-variant-numeric: tabular-nums; }
    .pintable th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; }
    .pintable .num { text-align: right; }
    .pintable tr.best td { background: color-mix(in srgb, var(--success-color, #43a047) 18%, transparent); font-weight: 600; }
    .pinbar { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: var(--card-background-color); }
    .pintop { position: absolute; left: 0; right: 0; top: 0; z-index: 2; display: flex; flex-direction: column; background: var(--card-background-color); box-shadow: 0 1px 0 var(--divider-color, #e0e0e0); padding-bottom: 4px; }
    .pinbar.top { padding-top: calc(10px + env(safe-area-inset-top, 0px)); padding-bottom: 6px; }
    .pinbar.bottom { position: absolute; left: 0; right: 0; bottom: 0; z-index: 2; padding-bottom: calc(14px + env(safe-area-inset-bottom, 0px)); box-shadow: 0 -1px 0 var(--divider-color, #e0e0e0); }
    .pinsheet .pinbar.bottom { position: static; }
    .pinbar.stack { flex-direction: column; align-items: stretch; gap: 10px; }
    .pinpair { display: flex; gap: 10px; }
    .pinplace { flex: 1 1 auto; display: inline-flex; align-items: center; justify-content: center; gap: 8px; height: 54px; border: 0; border-radius: 14px; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); font: inherit; font-size: 17px; font-weight: 600; cursor: pointer; }
    .pinplace[disabled] { opacity: 0.6; cursor: default; }
    .pinplace ha-icon { --mdc-icon-size: 22px; }
    .pinsecondary { flex: 1 1 0; height: 46px; border: 1px solid var(--divider-color, #e0e0e0); border-radius: 14px; background: var(--card-background-color); color: var(--primary-text-color); font: inherit; font-weight: 500; cursor: pointer; }
    .pinchips { display: flex; gap: 6px; padding: 4px 12px; overflow-x: auto; scrollbar-width: none; }
    .pinchips::-webkit-scrollbar { display: none; }
    .pinchip { flex: none; padding: 7px 12px; border-radius: 999px; border: 1px solid var(--divider-color, #e0e0e0); background: var(--secondary-background-color, rgba(0,0,0,0.04)); color: var(--primary-text-color); font: inherit; font-size: 13px; font-weight: 500; white-space: nowrap; cursor: pointer; }
    .pinchip.spot { font-weight: 400; }
    .pinsep { flex: none; width: 1px; margin: 6px 2px; background: var(--divider-color, #e0e0e0); }
    .pinchip.on { ${pickedStyle} }
    .pinring { position: absolute; left: 50%; top: 50%; width: 56px; height: 56px; margin: -28px 0 0 -28px; border-radius: 50%; border: 2px solid var(--warning-color, #ffb648); box-shadow: 0 0 0 1px rgba(0,0,0,0.5), inset 0 0 0 1px rgba(0,0,0,0.5); pointer-events: none; z-index: 1; }
    .pinring span { position: absolute; background: var(--warning-color, #ffb648); box-shadow: 0 0 0 1px rgba(0,0,0,0.4); }
    .pinring .n, .pinring .s { left: 50%; width: 2px; height: 16px; margin-left: -1px; }
    .pinring .n { top: -26px; } .pinring .s { bottom: -26px; }
    .pinring .w, .pinring .e { top: 50%; height: 2px; width: 16px; margin-top: -1px; }
    .pinring .w { left: -26px; } .pinring .e { right: -26px; }
    .pinring .dot { left: 50%; top: 50%; width: 6px; height: 6px; margin: -3px 0 0 -3px; border-radius: 50%; }
    .pinhint, .pinunder { position: absolute; z-index: 2; padding: 6px 12px; border-radius: 999px; background: var(--card-background-color); color: var(--secondary-text-color); font-size: 13px; box-shadow: 0 1px 4px rgba(0,0,0,0.25); pointer-events: none; }
    .pinhint { left: 50%; transform: translateX(-50%); top: calc(50% - 76px); white-space: nowrap; }
    .pinunder { left: 12px; bottom: calc(92px + env(safe-area-inset-bottom, 0px)); color: var(--primary-text-color); font-weight: 500; }
    /* The map step: the stage is the screen. Its own toolbar, zoom cluster
       and scrubber step aside; the rest of the page sits under it. */
    :host(.pinning) .stage { display: block; position: fixed; inset: 0; z-index: 8; flex: none; background: var(--card-background-color); }
    :host(.pinning) .overlay, :host(.pinning) .zoom, :host(.pinning) .scrub, :host(.pinning) .opts-sheet, :host(.pinning) .opts-backdrop { display: none; }

    @media (max-width: 720px) {
      /* One screen: the floor bar, the map as tall as the plan needs, the list.
         With something picked the card takes the list's place. */
      :host { display: flex; flex-direction: column; }
      .stage { order: 1; flex: none; height: min(calc(100vw / var(--pitterpatter-plan-aspect, 1.3) + 90px), 55%); }
      .stage.full { flex: 1 1 0; height: auto; }
      .side { order: 2; flex: 1 1 0; border-left: 0; padding: 0 12px 12px; }
      /* 3D, map look and zoom in one row in the bottom corner, so no button sits on the top rooms. */
      .tools { display: flex; position: absolute; right: 10px; bottom: 10px; gap: 6px; z-index: 2; }
      .tools.lifted { bottom: 62px; }
      .tools > .overlay, .tools > .zoom { position: static; flex-wrap: nowrap; max-width: none; }
      pitterpatter-stack { --pitterpatter-stack-zoom-right: 114px; }   /* its Fit button sits beside that row */
      .side.picked { flex: 0 0 auto; display: flex; flex-direction: column; max-height: 55%; overflow: hidden; padding: 0; }
      .side.picked > :not(.detail) { display: none; }
      /* The card takes what it needs unless the grip has set a height; then
         it is that tall and scrolls inside, and the map gets the rest. */
      .detail { min-height: 0; overflow: auto; margin: 8px 10px 10px; }
      :host([style*="--pitterpatter-detail-h"]) .side.picked { max-height: none; }
      :host([style*="--pitterpatter-detail-h"]) .detail { flex: none; height: var(--pitterpatter-detail-h); }
      .detail .grip { display: flex; justify-content: center; align-items: center; height: 22px; margin: -12px -14px 0; touch-action: none; cursor: ns-resize; position: sticky; top: -12px; z-index: 1; background: var(--card-background-color); }
      .detail .grip span { width: 44px; height: 5px; border-radius: 3px; background: var(--divider-color, #c0c0c0); }
      .detail .grip:active span, .detail .grip:focus-visible span { background: var(--primary-color, #03a9f4); }
      .detail .grip:focus-visible { outline: none; }
      /* The find box stays reachable however far the list is scrolled. */
      .searchrow { position: sticky; top: 0; z-index: 2; margin: 0; padding: 8px 0; background: var(--card-background-color); }
      .wide-only { display: none; }
      .narrow-only { display: flex; }
    }
  `];
}

/** The page of an add-on's tab: loads it, and passes on what the panel gives its own pages. */
class PitterPatterAddonTab extends LitElement {
  static properties = {
    tab: { attribute: false },
    hass: { attribute: false },
    data: { attribute: false },
    floor: { attribute: false },
    expert: { attribute: false },
    narrow: { attribute: false },
    _page: { state: true },
    _error: { state: true },
  };

  willUpdate(changed) {
    if (changed.has("tab")) this._open(this.tab);
    if (!this._page) return;
    try {   // the element is the add-on's, and so are its setters
      Object.assign(this._page, { hass: this.hass, data: this.data, floor: this.floor, expert: this.expert, narrow: this.narrow });
    } catch (err) { this._failed(this.tab, err); }
  }

  async _open(tab) {
    this._page = this._error = null;
    try {
      const tag = await tabTag(tab, { lit, ui, map });
      if (this.tab === tab) this._page = document.createElement(tag);
    } catch (err) { this._failed(tab, err); }
  }

  _failed(tab, err) {
    try { console.error(`pitterpatter add-on tab ${tab.id}`, err); } catch { /* an error that cannot be printed */ }
    if (this.tab !== tab) return;
    this._page = null;
    this._error = `The ${tab.label} page did not load: ${said(err)}`;
  }

  render() { return this._page || html`<div class="empty">${this._error || "Loading…"}</div>`; }

  static styles = [sharedStyles, css`
    :host { display: flex; min-height: 0; }
    :host > * { flex: 1; min-width: 0; }
  `];
}

if (!customElements.get("pitterpatter-addon-tab")) customElements.define("pitterpatter-addon-tab", PitterPatterAddonTab);
if (!customElements.get("pitterpatter-live")) customElements.define("pitterpatter-live", PitterPatterLive);
if (!customElements.get("pitterpatter-panel")) customElements.define("pitterpatter-panel", PitterPatterPanel);

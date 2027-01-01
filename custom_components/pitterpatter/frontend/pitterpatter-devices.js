/**
 * Household, and the page under Expert tools: Bermuda without its options flow.
 *
 * section="things": the household - people, pets and things, each with a
 * dialog for its name, class (the icon on the map), owner and picture, and a
 * guided add (kind, name, pick it from what is heard nearby).
 * section="bermuda": everything Bermuda hears but does not track, the FindMy
 * accessories, the Tiles' binding state and Bermuda's global options.
 */
import { LitElement, html, css, nothing } from "./lit.js";
import * as lit from "./lit.js";
import * as ui from "./pitterpatter-ui.js";
import { Sections, thingDraft, optionRows, saveSettings, personRows, hasPersonRow } from "./pitterpatter-settings.js";
import "./pitterpatter-option-battery.js";
import "./pitterpatter-option-pressure.js";
import { slot, said } from "./pitterpatter-addons.js";
import { pointInPolygon, thingColor } from "./pitterpatter-map.js";
import { LOCATES_BY_DEFAULT, PET_CLASSES } from "./pitterpatter-groups.js";

import { sortRows } from "./pitterpatter-sort.js";
import { pickedStyle, sharedStyles, widgetStyles, fmtAge, fmtNum, toast, callWS, confirmAsync, uiField, uiSelect, uiSwitch, uiButton, thingName, lenUnit, toDisplayLen, fromDisplayLen, THING_CLASSES, classIcon, pronounKey } from "./pitterpatter-ui.js";

const KIND_FILTERS = [["all", "Everything"], ["tile", "Tiles"], ["ibeacon", "iBeacons"], ["device", "Other devices"]];
const RECENT_SECS = 60;
const PEOPLE_CLASSES = ["person", "man", "woman", "child"];
// The guided add: the three kinds, and the class each starts on (a pet's is asked: a dog is not to be added as a cat).
const ADD_KINDS = [["person", "Person", "mdi:account"], ["pet", "Pet", "mdi:paw"], ["thing", "Thing", "mdi:tag-outline"]];
const ADD_CLASS = { person: "phone", pet: "", thing: "tag" };
const NEARBY_SHOWN = 6;

/** How near a signal says a device is to the proxy that hears it best. */
function nearness(rssi, room) {
  const how = !(rssi < 0) ? "No signal reading" : rssi >= -55 ? "Very close" : rssi >= -70 ? "Close" : rssi >= -85 ? "Further off" : "Far away";
  return room ? `${how}, ${room}` : how;
}
// Quick colours for a thing; the picker next to them takes any colour.
const PALETTE = ["#e53935", "#fb8c00", "#fdd835", "#43a047", "#00897b", "#1e88e5", "#3949ab", "#8e24aa", "#d81b60", "#6d4c41", "#8d6e63", "#546e7a"];
const CROP_SIZE = 260;   // the cropper on screen (px)
const ICON_SIZE = 192;   // the icon that is uploaded (px)
// The iBeacon every calibration probe advertises (README, "make each probe advertise"), hex without dashes.
const PROBE_BEACON_UUID = "fde3b1502f6443baaee9867f75ee4a6f";
const FINDMY_KEYS = ["master_key", "skn", "sks", "paired_at"];
const FINDMY_GUIDE = "https://github.com/davidcoulson/bermuda/blob/main/docs/findmy.md";

class PitterPatterDevices extends LitElement {
  static properties = {
    expert: { type: Boolean },
    hass: { attribute: false },
    data: { attribute: false },
    positions: { attribute: false },
    heard: { attribute: false },   // when and where the stream last had each thing: newer than data.last_seen
    section: { type: String },
    openThing: { attribute: false },
    openAdd: { attribute: false },   // the map's "+": open the guided add at once
    _tracked: { state: true },
    _candidates: { state: true },
    _tiles: { state: true },
    _identities: { state: true },
    _bindPick: { state: true },
    _adoptPick: { state: true },
    _findmy: { state: true },
    _options: { state: true },
    _filter: { state: true },
    _kind: { state: true },
    _showAll: { state: true },
    _heardOpen: { state: true },
    _sort: { state: true },
    _findAt: { state: true },
    _busy: { state: true },
    _wizard: { state: true },
    _findmyWizard: { state: true },
    _addWizard: { state: true },
    _loaded: { state: true },
  };

  constructor() {
    super();
    this.section = "things";
    this.openThing = null;   // a thing another page asked us to open the dialog for
    this._handledThing = null;  // the request already answered (not reactive, on purpose)
    this._loaded = false;    // whether the first Bermuda fetch has come back
    this._tracked = null;
    this._candidates = null;
    this._tiles = null;
    this._identities = null;
    this._bindPick = {};
    this._adoptPick = {};
    this._findmy = null;
    this._options = null;
    this._filter = "";
    this._kind = "all";
    this._showAll = false;
    this._findAt = "";        // find mode: the placed proxy's address the list is sorted by
    this._busy = false;
    this._wizard = null;        // thing dialog state
    this._findmyWizard = null;  // FindMy add-accessory dialog state
    this._addWizard = null;     // the guided add: {kind, who, name, cls, pick, key, irk, all, adding, late}
    this._heardOpen = true;
    this._sort = null;          // the heard list's column sort, {key, dir}; null is most recently seen first
    this._pendingTrack = null;  // config_value just sent to Bermuda: open its dialog once it appears
    this._sections = new Sections(() => this._sectionContext());
    this._onAddons = () => this.requestUpdate();   // an add-on can arrive after the page is open
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("pitterpatter-addons", this._onAddons);
    this._sections.attach();
    this._refresh();
    this._timer = setInterval(() => this._refreshLight(), 15000);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("pitterpatter-addons", this._onAddons);
    clearInterval(this._timer);
    if (!this._pendingTrack) this._stopAddTick();   // a track still waiting keeps its tick: the settings are owed
    this._setFindAt("");
    this._sections.stop();
  }

  _isAdmin() { return this.hass?.user?.is_admin !== false; }

  /** What a thingsSections registration is made with, and a personSections one is drawn with. */
  _sectionContext() {
    const page = this;
    const host = {
      get hass() { return page.hass; },
      get data() { return page.data; },
      get renderRoot() { return page.renderRoot; },   // where ui.toast(host, ...) puts its message
      callWS: (message) => callWS(page, page.hass, message),
      refresh: () => page.requestUpdate(),
      busy: (v) => { page._busy = v; },
      layoutChanged: () => page.dispatchEvent(new CustomEvent("layout-changed", { bubbles: true, composed: true })),
    };
    return { lit, ui, host };
  }

  /** Find mode: sort what is heard by its signal at one proxy, refreshed every
   * 3 s, so a device held against that proxy rises to the top. */
  _setFindAt(address) {
    this._findAt = address;
    if (address) this._heardOpen = true;
    clearInterval(this._findTimer);
    this._findTimer = null;
    if (!address) return;
    this._refreshLight();
    this._findTimer = setInterval(() => this._refreshLight(), 3000);
  }

  /** Dialog keyboard handling: focus moves in when one opens and goes back to
   * the control that opened it when it closes. Escape closes (see _dialogKey). */
  _dialogFocus() {
    // Which one is on screen: the FindMy walkthrough takes the guided add's place, and hands it back.
    const open = this._findmyWizard ? "findmy" : this._wizard ? "thing" : this._addWizard ? "add" : null;
    if (open && open !== this._dialogWasOpen) {
      if (!this._dialogWasOpen) this._dialogOpener = this.renderRoot.activeElement;
      const d = this.renderRoot.querySelector(".modal .dialog");
      const first = d?.querySelector("input:not([type=hidden]), select, textarea, ha-textfield, ha-input, button");
      (first || d)?.focus?.();
    } else if (!open && this._dialogWasOpen) {
      try { this._dialogOpener?.focus?.(); } catch { /* gone */ }
      this._dialogOpener = null;
    }
    this._dialogWasOpen = open;
  }

  /** Back: close the dialog that is open; false when none is. */
  closeTop() {
    const open = ["_findmyWizard", "_wizard", "_addWizard"].find((k) => this[k]);
    if (open) this[open] = null;
    return !!open;
  }

  _dialogKey(e, close) {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
  }

  /** Open the dialog for a thing another page sent us to.
   *
   * Waited for rather than done on the way in: the Live page knows the slug
   * before this page has its data, and the dialog reads names, classes and
   * heights out of the layout. Announcing it back lets the panel forget the
   * request, so returning here later does not reopen it. */
  updated() {
    // One updated() only: this class had two, and the later definition
    // silently replaced this one, so everything below had never run.
    if (this._wizard?.crop) this._drawCropper();
    this._dialogFocus();
    if (this.openAdd && !this._addOpened) {
      this._addOpened = true;
      this._openAddWizard(typeof this.openAdd === "string" ? this.openAdd : undefined);
    }
    // While the guided add is open the nearby list keeps up, and while a track is waiting its device is looked for.
    if ((this._addWizard || this._pendingTrack) && !this._addTimer) this._addTimer = setInterval(() => this._addTick(), 3000);
    // Wait for the Bermuda fetch as well as the layout. The six calls behind
    // _refresh are still in flight when this page mounts, so a request that
    // arrived with the page used to be answered with no address at all - and
    // answered once, because the request is cleared either way. The click on
    // Live's Edit then dropped you in the full list to hunt for the thing you
    // had already picked.
    if (!this.openThing || !this.data?.layout || !this._loaded) return;
    const slug = this.openThing;
    // Once per request, and never again: opening the dialog sets _wizard,
    // which schedules another update, which re-enters this method with
    // openThing still set - the panel clears it a tick later. Without this
    // guard that is an endless render loop, and the page locks up.
    if (this._handledThing === slug) return;
    this._handledThing = slug;
    // _tracked is a map keyed by address, as every other reader of it treats
    // it - this one asked it for .find and threw a TypeError instead, every
    // time, which is why the dialog never opened and the request was never
    // cleared either.
    const address = Object.entries(this._tracked || {}).find(([, d]) => d.slug === slug)?.[0]
      || (this.data?.entities || {})[slug]
      || null;
    this._openWizard(slug, address);
    this.dispatchEvent(new CustomEvent("thing-opened", { bubbles: true, composed: true }));
  }

  get _hasApi() { return (this.data?.features || []).includes("device_management"); }

  /** A callWS that resolves null on failure and toasts the error text, once
   * per distinct message every 30 s (a batch of calls shares one backend). */
  _quietWS() {
    return (msg) => this.hass.callWS(msg).catch((e) => {
      const text = said(e);
      const now = Date.now();
      if (this._lastWsErr?.text !== text || now - this._lastWsErr.at > 30000) {
        this._lastWsErr = { text, at: now };
        toast(this, `${msg.type}: ${text}`, 6000);
      }
      return null;
    });
  }

  async _refresh() {
    // No hass yet (connectedCallback can beat the property being set): try
    // again rather than leaving _loaded false forever, which would strand a
    // pending openThing request.
    if (!this.hass) { setTimeout(() => this._refresh(), 100); return; }
    const ws = this._quietWS();
    const [tracked, candidates, tiles, findmy, options, identities] = await Promise.all([
      ws({ type: "pitterpatter/bermuda/tracked" }),
      ws({ type: "pitterpatter/bermuda/candidates" }),
      ws({ type: "pitterpatter/bermuda/tiles" }),
      ws({ type: "pitterpatter/bermuda/findmy" }),
      ws({ type: "pitterpatter/bermuda/options" }),
      ws({ type: "pitterpatter/bermuda/tile_identities" }),
    ]);
    this._sections.load(this._isAdmin());
    this._tracked = tracked?.tracked ?? null;
    this._candidates = candidates?.candidates ?? null;
    this._tiles = tiles?.tiles ?? null;
    this._identities = identities?.identities ?? null;
    this._findmy = findmy?.accessories ?? null;
    this._options = options?.options ?? null;
    this._loaded = true;
    this._openPendingTrack();
  }

  async _refreshLight() {
    if (!this.hass) return;
    const ws = this._quietWS();
    const [candidates, tiles, identities] = await Promise.all([
      ws({ type: "pitterpatter/bermuda/candidates" }),
      ws({ type: "pitterpatter/bermuda/tiles" }),
      ws({ type: "pitterpatter/bermuda/tile_identities" }),
    ]);
    if (candidates) this._candidates = candidates.candidates;
    if (tiles) this._tiles = tiles.tiles;
    if (identities) this._identities = identities.identities;
  }

  // --- Bermuda actions -------------------------------------------------------

  async _bindTile(uid) {
    const tileId = this._bindPick[uid];
    if (!tileId) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/tile/bind", tile_id: tileId, uid });
    if (r) {
      toast(this, r.address ? `${thingName(this.data, tileId)} is now ${r.address}` : `${thingName(this.data, tileId)} remembered as ${uid}; it binds when that Tile is next heard`);
      this._bindPick = { ...this._bindPick, [uid]: "" };
      await this._refreshLight();
    }
  }

  async _adoptTile(tileId) {
    const address = this._adoptPick[tileId];
    if (!address) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/tile/adopt", tile_id: tileId, address });
    if (r) {
      toast(this, `${thingName(this.data, tileId)} is now ${r.address}`);
      this._adoptPick = { ...this._adoptPick, [tileId]: "" };
      await this._refreshLight();
      this.dispatchEvent(new CustomEvent("layout-changed"));
    }
  }

  async _track(add, remove, name) {
    this._busy = true;
    const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/track", add, remove });
    this._busy = false;
    if (r) {
      toast(this, add.length ? "Adding it. This takes a few seconds…" : `Stopped tracking ${name || "it"}.`);
      for (const ms of [4000, 9000, 15000]) setTimeout(() => { this._refresh(); this.dispatchEvent(new CustomEvent("layout-changed")); }, ms);
    }
    return r;
  }

  /** What was last sent to be tracked and has not shown up yet, or null. One at a time: a second would drop its settings. */
  _waiting() {
    const p = this._pendingTrack;
    return p && Date.now() - p.since <= 90000 ? p : null;
  }

  _stillAdding() { return `Still adding ${this._waiting()?.settings?.name || "the last one"}. Wait for it to show up.`; }

  /** A device just sent to Bermuda shows up in the tracked list a few seconds
   *  later, with its slug: apply the settings chosen in the dialog to it then. */
  async _openPendingTrack() {
    const p = this._pendingTrack;
    if (!p || Date.now() - p.since > 90000) {
      this._pendingTrack = null;
      if (p && this._addWizard?.adding) this._addWizard = { ...this._addWizard, late: true };
      return;
    }
    const want = String(p.value).toLowerCase();
    const hit = Object.entries(this._tracked || {}).find(([address, d]) => address.toLowerCase() === want || String(d.slug).toLowerCase() === want || String(d.config_value || "").toLowerCase() === want);
    if (!hit) return;
    this._pendingTrack = null;
    const slug = hit[1].slug;
    if (!p.settings) { this._openWizard(slug, hit[0]); return; }
    let icon = p.settings.icon;
    if (p.file) { const uploaded = await this._uploadIcon(slug, p.file); if (uploaded) icon = uploaded; }
    const r = await this._tune(slug, { ...p.settings, icon });
    if (r) toast(this, `${p.settings.name || thingName(this.data, slug)} is tracked and set up`);
    if (this._addWizard?.adding) this._addWizard = null;
  }

  /** Track: the dialog first, Bermuda only after Save (so nothing changes if you change your mind). */
  _startTrack(c) {
    this._wizard = {
      new: true, config_value: c.config_value, address: c.address, slug: null,
      name: "", placeholder: c.name || c.address, thing_class: c.kind === "tile" ? "tag" : "", height: "", ref: "", icon: "", file: null,
      extra: thingDraft(this.data?.layout, null, this._isAdmin()),
    };
  }

  async _tune(entity, patch) {
    const r = await callWS(this, this.hass, { type: "pitterpatter/thing/tune", entity, ...patch });
    if (r) this.dispatchEvent(new CustomEvent("layout-changed"));
    return r;
  }

  async _uploadIcon(entity, file) {
    if (!file) return null;
    const form = new FormData();
    form.append("icon", file, `${entity}-icon.png`);  // named at upload: a new thing has no slug when its photo is cropped
    try {
      const resp = await this.hass.fetchWithAuth("/api/pitterpatter/upload_thing_icon", { method: "POST", body: form });
      if (!resp.ok) throw new Error(await resp.text());
      const body = await resp.json().catch(() => ({}));
      return body.icon_url || body.value || body.path || `/local/pitterpatter_icons/${entity}-icon.png`;
    } catch (e) {
      toast(this, `icon upload failed: ${said(e)}`, 6000);
      return null;
    }
  }

  async _removeFindMy(address, name) {
    if (!(await confirmAsync(`Remove FindMy accessory ${name}?`, { ok: "Remove", danger: true }))) return;
    const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/findmy/remove", address });
    if (r) { toast(this, "Removed"); this._refresh(); }
    return r;
  }

  async _saveOptions() {
    const options = {};
    for (const [key, value] of Object.entries(this._options || {})) if (value !== null && value !== undefined) options[key] = value;
    const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/options/set", options });
    if (r) { toast(this, "Bermuda options saved; Bermuda is reloading…"); this._options = r.options; }
  }

  // --- Thing dialog --------------------------------------------------------

  /** Battery-state and charging sensors to offer for "On-charger sensor"; the current choice always included. */
  _batterySensors(current) {
    const ids = Object.keys(this.hass?.states || {}).filter((e) =>
      (e.startsWith("sensor.") && /batter(y|ies)_(state|status)$/.test(e)) || (e.startsWith("binary_sensor.") && /charg/.test(e)));
    if (current && !ids.includes(current)) ids.push(current);
    return ids.sort();
  }

  /** Trackers to offer for "Home tracker" (a car's or a phone's own GPS, or a
   * person); the current choice always included, the thing's namesakes first. */
  _homeTrackers(current, slug) {
    const ids = Object.keys(this.hass?.states || {}).filter((e) => e.startsWith("device_tracker.") && this.hass.entities?.[e]?.platform !== "pitterpatter");
    if (current && !ids.includes(current)) ids.push(current);
    const mine = (e) => (slug && e.includes(slug) ? 0 : 1);
    return ids.sort((a, b) => mine(a) - mine(b) || a.localeCompare(b));
  }

  /** Whether this class is always home: the dialog's unsaved switch, the layout's setting, else pets. */
  _classHome(w) {
    return w.classHome ?? this.data?.layout?.class_always_home?.[w.thing_class] ?? PET_CLASSES.includes(w.thing_class);
  }

  _openWizard(slug, address) {
    const layout = this.data?.layout || {};
    this._wizard = {
      slug, address,
      name: layout.thing_names?.[slug] || "",
      placeholder: thingName({ ...this.data, names: { ...(this.data?.names || {}), [slug]: undefined } }, slug),
      thing_class: layout.thing_classes?.[slug] || "",
      pronouns: layout.thing_pronouns?.[slug] || "",
      owner: layout.thing_owners?.[slug] || "",
      locates: typeof layout.thing_locates_owner?.[slug] === "boolean" ? (layout.thing_locates_owner[slug] ? "yes" : "no") : "",
      alwaysHome: typeof layout.thing_always_home?.[slug] === "boolean" ? (layout.thing_always_home[slug] ? "yes" : "no") : "",
      charging: layout.thing_charging_entity?.[slug] || "",
      extra: thingDraft(layout, slug, this._isAdmin()),   // the thing options' values
      home: layout.thing_home_entity?.[slug] || "",
      height: toDisplayLen(layout.thing_heights?.[slug], this.hass),
      ref: layout.thing_ref_offsets?.[slug] ?? "",
      icon: layout.thing_icons?.[slug] || "",
      estimator: layout.thing_estimators?.[slug] || "",
      fitModel: layout.thing_fit_models?.[slug] || "",
      color: layout.thing_colors?.[slug] || "",
      file: null,     // the cropped photo (a Blob) waiting to be uploaded on Save
      preview: null,  // its object URL
      crop: null,     // the cropper state while a photo is being framed
    };
  }

  // --- Photo cropper: drag and zoom a picture inside a circle; the circle becomes the icon. ---

  _startCrop(file) {
    const w = this._wizard;
    if (!w || !file) return;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      if (this._wizard !== w) return;
      w.crop = { img, url, zoom: 1, x: 0, y: 0 };
      this.requestUpdate();
      this.updateComplete.then(() => this.renderRoot.querySelector("canvas.cropper")?.scrollIntoView({ block: "nearest" }));
    };
    img.onerror = () => { toast(this, "That file is not an image the browser can read", 5000); URL.revokeObjectURL(url); };
    img.src = url;
  }

  /** Draw the photo into a square of `size` px with the crop's zoom and pan; `clip` cuts the circle. */
  _paintCrop(ctx, size, clip) {
    const c = this._wizard?.crop;
    if (!c) return;
    const base = size / Math.min(c.img.naturalWidth, c.img.naturalHeight);
    const k = base * c.zoom, f = size / CROP_SIZE;
    const dw = c.img.naturalWidth * k, dh = c.img.naturalHeight * k;
    ctx.save();
    if (clip) { ctx.beginPath(); ctx.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2); ctx.clip(); }
    ctx.drawImage(c.img, (size - dw) / 2 + c.x * f, (size - dh) / 2 + c.y * f, dw, dh);
    ctx.restore();
  }

  _drawCropper() {
    const canvas = this.renderRoot.querySelector("canvas.cropper");
    const c = this._wizard?.crop;
    if (!canvas || !c) return;
    const ctx = canvas.getContext("2d"), S = CROP_SIZE;
    ctx.clearRect(0, 0, S, S);
    ctx.fillStyle = "#222"; ctx.fillRect(0, 0, S, S);
    this._paintCrop(ctx, S, false);
    // Dim everything outside the circle.
    ctx.beginPath(); ctx.rect(0, 0, S, S); ctx.arc(S / 2, S / 2, S / 2 - 1, 0, Math.PI * 2, true);
    ctx.fillStyle = "rgba(0,0,0,0.55)"; ctx.fill("evenodd");
    ctx.beginPath(); ctx.arc(S / 2, S / 2, S / 2 - 1, 0, Math.PI * 2); ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke();
  }

  _cropPointer(e) {
    const c = this._wizard?.crop;
    if (!c) return;
    if (e.type === "pointerdown") { e.currentTarget.setPointerCapture(e.pointerId); c.drag = { x: e.clientX - c.x, y: e.clientY - c.y }; }
    else if (e.type === "pointermove" && c.drag) { c.x = e.clientX - c.drag.x; c.y = e.clientY - c.drag.y; this._drawCropper(); }
    else if (e.type === "pointerup" || e.type === "pointercancel") { c.drag = null; }
  }

  _cropWheel(e) {
    const c = this._wizard?.crop;
    if (!c) return;
    e.preventDefault();
    c.zoom = Math.min(4, Math.max(1, c.zoom * (e.deltaY < 0 ? 1.08 : 1 / 1.08)));
    this._drawCropper(); this.requestUpdate();
  }

  _acceptCrop() {
    const w = this._wizard;
    if (!w?.crop) return;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = ICON_SIZE;
    this._paintCrop(canvas.getContext("2d"), ICON_SIZE, true);
    canvas.toBlob((blob) => {
      if (!blob || this._wizard !== w) return;
      if (w.preview) URL.revokeObjectURL(w.preview);
      w.file = new File([blob], `${w.slug}-icon.png`, { type: "image/png" });
      w.preview = URL.createObjectURL(blob);
      w.icon = "";
      URL.revokeObjectURL(w.crop.url);
      w.crop = null;
      this.requestUpdate();
    }, "image/png");
  }

  /** The thing as its options see it: with what the dialog holds now. */
  _optionThing(w) {
    return { slug: w.slug, address: w.address, name: w.name || w.placeholder, thing_class: w.thing_class, owner: w.owner };
  }

  async _saveWizard() {
    const w = this._wizard;
    if (!w) return;
    const settings = {
      name: w.name.trim() || null,
      thing_class: w.thing_class || null,
      pronouns: w.pronouns || null,
      owner: w.owner || null,
      locates_owner: w.locates === "yes" ? true : w.locates === "no" ? false : null,
      always_home: w.alwaysHome === "yes" ? true : w.alwaysHome === "no" ? false : null,
      charging_entity: w.charging || null,
      home_entity: w.home || null,
      // Only when the switch was touched, and only for a thing that has a class.
      ...(typeof w.classHome === "boolean" && w.thing_class ? { class_always_home: w.classHome } : {}),
      // Only for the class it was typed for: changing the thing's class in the dialog must not carry the number over.
      ...(w.classHabit !== undefined && w.thing_class && w.classHabitFor === w.thing_class
        ? { class_habit_gain: w.classHabit === "" || !Number.isFinite(Number(w.classHabit)) ? null : Math.min(0.3, Math.max(0, Number(w.classHabit))) } : {}),
      ...(w.classFloorHabit !== undefined && w.thing_class && w.classFloorHabitFor === w.thing_class
        ? { class_habit_floor_weight: w.classFloorHabit === "" || !Number.isFinite(Number(w.classFloorHabit)) ? null : Math.min(1, Math.max(0, Number(w.classFloorHabit))) } : {}),
      height: w.height === "" || w.height == null ? null : fromDisplayLen(w.height, this.hass),
      ref_offset_db: w.ref === "" || w.ref == null ? null : Number(w.ref),
      icon: w.icon || null,
      estimator: w.estimator || null,
      fit_model: w.fitModel || null,
      color: w.color || null,
    };
    const sent = saveSettings(settings, w.extra, this._optionThing(w), this._isAdmin());
    if (w.new) {
      if (this._waiting()) { toast(this, this._stillAdding()); return; }
      // Nothing has touched Bermuda yet. Now it does; the settings follow once the device has a slug.
      this._pendingTrack = { value: w.config_value, since: Date.now(), settings: sent, file: w.file };
      const r = await this._track([w.config_value], []);
      if (r) this._wizard = null; else this._pendingTrack = null;
      return;
    }
    this._busy = true;
    let icon = sent.icon;
    if (w.file) { const uploaded = await this._uploadIcon(w.slug, w.file); if (uploaded) icon = uploaded; }
    const r = await this._tune(w.slug, { ...sent, icon });
    this._busy = false;
    if (r) { toast(this, `${w.name.trim() || w.placeholder} saved`); this._wizard = null; }
  }

  /** The address Stop tracking removes: the one the dialog was opened for, as two devices may share a slug.
   * A Tile is opened by its radio address, which Bermuda does not track: then the slug's, if only one has it.
   * Undefined for a thing that is not Bermuda's to stop (a robot). */
  _trackedAddress(w) {
    if (w.stops) return w.stops;   // settled once: a list that changes under the open dialog never swaps the device
    const { slug, address } = w;
    if (this._tracked?.[address]?.slug === slug) return (w.stops = address);
    const named = Object.keys(this._tracked || {}).filter((a) => this._tracked[a].slug === slug);
    return named.length === 1 ? (w.stops = named[0]) : undefined;
  }

  async _stopTracking(w) {
    const name = thingName(this.data, w.slug);
    if (!(await confirmAsync(`Stop tracking ${name}?\n\nIts PitterPatter sensors are removed now. About an hour later its settings and PitterPatter history are cleared, unless you add it back first. If it is the only thing Bermuda tracks, they are kept; a Home Assistant restart starts the hour again. Accuracy pins and Home Assistant's own history are not touched.`, { ok: "Stop tracking", danger: true }))) return;
    if (await this._track([], [this._trackedAddress(w)], name)) this._wizard = null;
  }

  _renderWizard() {
    const w = this._wizard;
    if (!w) return nothing;
    const unit = lenUnit(this.hass);
    return html`<div class="modal" @click=${(e) => { if (e.target === e.currentTarget) this._wizard = null; }}>
      <div class="dialog card" role="dialog" aria-modal="true" tabindex="-1" aria-label="Thing settings" @keydown=${(e) => this._dialogKey(e, () => { this._wizard = null; })}>
        <h3>${w.new ? "Track " : ""}${w.placeholder}</h3>
        ${w.new ? html`<p class="small muted">Nothing changes until you press Track.</p>` : nothing}
        <div class="row">
          ${uiField({ label: "Name", value: w.name, placeholder: w.placeholder, onChange: (v) => { w.name = v; this.requestUpdate(); }, style: "flex: 1; min-width: 220px" })}
        </div>
        <p class="small muted">Leave blank to keep its current name.</p>
        <h4>What is this?</h4>
        <div class="classes">
          ${THING_CLASSES.map(([key, label, icon]) => html`<button class="cls ${w.thing_class === key ? "on" : ""}" title=${label} @click=${() => { w.thing_class = key; this.requestUpdate(); }}>
            ${icon ? html`<ha-icon icon=${icon}></ha-icon>` : html`<span class="initials">Ab</span>`}<span>${label}</span></button>`)}
        </div>
        <div class="row">
          ${uiSelect({ label: "Belongs to", value: w.owner || "", options: [{ value: "", label: "Nobody" },
            ...this._haPeople().map((p) => ({ value: p.id, label: p.name }))],
            onChange: (v) => { w.owner = v; this.requestUpdate(); }, style: "width: 220px" })}
          <span class="small muted">Their things are grouped on Live, and the one they carry tells PitterPatter where they are.</span>
        </div>
        <div class="row colour">
          <span class="avatar-preview" style="background: ${w.slug || w.color ? thingColor(w.slug, w.color || null) : "var(--secondary-text-color, #888)"}" title="how this thing will look">${w.preview || w.icon ? html`<img src=${w.preview || w.icon} alt="">` : classIcon(w.thing_class) ? html`<ha-icon icon=${classIcon(w.thing_class)}></ha-icon>` : html`<span class="initials">${(w.name || w.placeholder || "?").slice(0, 2).toUpperCase()}</span>`}</span>
          <span class="small">Colour</span>
          ${PALETTE.map((c) => html`<button class="swatch ${w.color === c ? "on" : ""}" style="background: ${c}" title=${c} @click=${() => { w.color = c; this.requestUpdate(); }}></button>`)}
          <input type="color" title="Any colour" .value=${w.color || "#1e88e5"} @input=${(e) => { w.color = e.target.value; this.requestUpdate(); }}>
          ${w.color ? uiButton({ label: "Auto", kind: "text", onClick: () => { w.color = ""; this.requestUpdate(); }, title: "Back to the automatic colour" }) : nothing}
        </div>
        <h4>Photo or custom icon <span class="muted small">optional, drawn instead of the class icon</span></h4>
        ${w.crop ? html`<div class="cropper">
          <canvas class="cropper" width=${CROP_SIZE} height=${CROP_SIZE}
                  @pointerdown=${(e) => this._cropPointer(e)} @pointermove=${(e) => this._cropPointer(e)} @pointerup=${(e) => this._cropPointer(e)} @pointercancel=${(e) => this._cropPointer(e)}
                  @wheel=${(e) => this._cropWheel(e)}></canvas>
          <div class="row">
            <span class="small muted">Drag to move</span>
            <input type="range" min="1" max="4" step="0.02" .value=${String(w.crop.zoom)} title="Zoom" @input=${(e) => { w.crop.zoom = Number(e.target.value); this._drawCropper(); }}>
            ${uiButton({ label: "Use this crop", kind: "primary", onClick: () => this._acceptCrop() })}
            ${uiButton({ label: "Cancel", kind: "text", onClick: () => { URL.revokeObjectURL(w.crop.url); w.crop = null; this.requestUpdate(); } })}
          </div>
        </div>` : html`<div class="row">
          ${w.preview ? html`<img class="icon round" src=${w.preview} alt=""><span class="small muted">cropped photo, uploaded on ${w.new ? "Track" : "Save"}</span>` : w.icon ? html`<img class="icon round" src=${w.icon} alt="">` : nothing}
          <label class="btn small" title="Pick a photo, then frame it in the circle">Photo…<input type="file" accept="image/*" hidden @change=${(e) => { this._startCrop(e.target.files[0] || null); e.target.value = ""; }}></label>
          ${uiSelect({ label: "Icon", value: w.preview ? "none" : (w.icon || "none"), options: [{ value: "none", label: w.preview ? "the cropped photo" : "class icon" }, ...(this.data?.icons || []).map((i) => ({ value: i.value, label: i.label }))], onChange: (v) => { w.icon = v === "none" ? "" : v; if (w.icon) { w.file = null; if (w.preview) URL.revokeObjectURL(w.preview); w.preview = null; } this.requestUpdate(); }, style: "min-width: 180px" })}
          ${(w.preview || w.icon) ? uiButton({ label: "Remove", kind: "text", onClick: () => { w.icon = ""; w.file = null; if (w.preview) URL.revokeObjectURL(w.preview); w.preview = null; this.requestUpdate(); } }) : nothing}
        </div>`}
        <details class="more"><summary>More options: pronouns, charger, home${this.expert ? ", battery, height, positioning" : ""}</summary>
        <div class="row">
          ${uiSelect({ label: "Pronouns", value: w.pronouns || "", options: [
            { value: "", label: `From its class (${pronounKey({ thing_classes: { [w.slug]: w.thing_class || undefined } }, w.slug)})` },
            { value: "he", label: "He / him" }, { value: "she", label: "She / her" },
            { value: "they", label: "They / them" }, { value: "it", label: "It" },
          ], onChange: (v) => { w.pronouns = v; this.requestUpdate(); }, style: "width: 220px" })}
          <span class="small muted">How PitterPatter talks about it.</span>
        </div>
        ${w.owner ? html`<div class="row">
          ${uiSelect({ label: "Gives the owner's location", value: w.locates || "", options: [
            { value: "", label: `From its class (${LOCATES_BY_DEFAULT.has(w.thing_class) ? "yes" : "no"})` },
            { value: "yes", label: "Yes" }, { value: "no", label: "No" },
          ], onChange: (v) => { w.locates = v; this.requestUpdate(); }, style: "width: 220px" })}
          <span class="small muted">Phones, watches and pet tags do by default. Keys, bags and headphones get left behind, so they don't.</span>
        </div>
        <div class="row">
          ${uiSelect({ label: "On-charger sensor", value: w.charging || "", options: [
            { value: "", label: "None" },
            ...this._batterySensors(w.charging).map((e) => ({ value: e, label: `${this.hass?.states?.[e]?.attributes?.friendly_name || e} (${this.hass?.states?.[e]?.state ?? "?"})` })),
          ], onChange: (v) => { w.charging = v; this.requestUpdate(); }, style: "width: 320px" })}
          <span class="small muted">While it says Charging, Charged or Full (or on), ${w.name || w.placeholder || "this thing"} does not place its owner until it moves again.</span>
        </div>` : nothing}
        ${optionRows(w.extra, this._optionThing(w), this._isAdmin(), { lit, ui, hass: this.hass, data: this.data, expert: !!this.expert }, () => this.requestUpdate())}
        <div class="row">
          ${uiSelect({ label: "Home tracker", value: w.home || "", options: [
            { value: "", label: "None" },
            ...this._homeTrackers(w.home, w.slug).map((e) => ({ value: e, label: `${this.hass?.states?.[e]?.attributes?.friendly_name || e} (${this.hass?.states?.[e]?.state ?? "?"})` })),
          ], onChange: (v) => { w.home = v; this.requestUpdate(); }, style: "width: 320px" })}
          <span class="small muted">Its own GPS, like a car's. If that says home but PitterPatter can't hear it, you get a repair in Home Assistant.</span>
        </div>
        <div class="row">
          ${uiSelect({ label: "Always home", value: w.alwaysHome || "", options: [
            { value: "", label: `From its class (${this._classHome(w) ? "yes" : "no"})` },
            { value: "yes", label: "Yes" }, { value: "no", label: "No" },
          ], onChange: (v) => { w.alwaysHome = v; this.requestUpdate(); }, style: "width: 220px" })}
          ${w.thing_class ? uiSwitch({ label: `Every ${THING_CLASSES.find((c) => c[0] === w.thing_class)?.[1] || w.thing_class} is always home`, checked: this._classHome(w),
            onChange: (v) => { w.classHome = v; this.requestUpdate(); } }) : nothing}
          <span class="small muted">When on, you get a repair in Home Assistant if it is not heard for a day. Pet tags are always home by default. A quiet thing with a battery at 10% or less gets one either way.</span>
        </div>
        ${w.thing_class && this.expert ? html`<div class="row">
          ${uiField({ label: `Routine pull for every ${THING_CLASSES.find((c) => c[0] === w.thing_class)?.[1] || w.thing_class} (0 to 0.3)`, type: "number", step: 0.01, min: 0, max: 0.3,
            value: (w.classHabitFor === w.thing_class ? w.classHabit : undefined) ?? this.data?.layout?.class_habit_gain?.[w.thing_class] ?? "", placeholder: PET_CLASSES.includes(w.thing_class) ? "0 (pets)" : String(this.data?.layout?.tuning?.habit_margin_gain ?? 0.1),
            onChange: (v) => { w.classHabit = v; w.classHabitFor = w.thing_class; this.requestUpdate(); }, style: "width: 260px" })}
          <span class="small muted">How much its usual room at this hour settles a close call. Blank uses the Tuning value (none for pets); 0 turns it off.</span>
        </div>
        <div class="row">
          ${uiField({ label: `Floor routine for every ${THING_CLASSES.find((c) => c[0] === w.thing_class)?.[1] || w.thing_class} (0 to 1)`, type: "number", step: 0.05, min: 0, max: 1,
            value: (w.classFloorHabitFor === w.thing_class ? w.classFloorHabit : undefined) ?? this.data?.layout?.class_habit_floor_weight?.[w.thing_class] ?? "", placeholder: String(this.data?.layout?.tuning?.habit_floor_weight ?? 0),
            onChange: (v) => { w.classFloorHabit = v; w.classFloorHabitFor = w.thing_class; this.requestUpdate(); }, style: "width: 260px" })}
          <span class="small muted">How much the floor it is usually on at this hour counts in the floor election (0.25 is a good start). Not while it is charging, or for a watch off a wrist. Blank uses the Tuning value; 0 turns it off.</span>
        </div>` : nothing}
        ${!this.expert ? nothing : html`<div class="row">
          ${uiField({ label: `Height (${unit})`, type: "number", step: 0.05, min: 0, max: unit === "ft" ? 16 : 5, value: w.height, placeholder: String(toDisplayLen(this._defaultHeight(), this.hass)), onChange: (v) => { w.height = v; this.requestUpdate(); }, style: "width: 150px" })}
          ${uiField({ label: "Ref trim (dB)", type: "number", step: 0.5, min: -20, max: 20, value: w.ref, placeholder: "0", onChange: (v) => { w.ref = v; this.requestUpdate(); }, style: "width: 150px" })}
        </div>
        <p class="small muted">How high it is usually carried: a phone in a pocket is about 1 m, a dog's collar 0.3 m. Ref trim: a few dB if it always reads too near or too far.</p>
        <div class="row">
          ${uiSelect({ label: "Positioning", value: w.estimator || "default", options: [{ value: "default", label: `Default (${this.data?.layout?.tuning?.position_estimator || "geometric"})` }, { value: "geometric", label: "Geometric only, no fingerprint" }, { value: "fused", label: "Fused" }, { value: "fingerprint", label: "Fingerprint only" }], onChange: (v) => { w.estimator = v === "default" ? "" : v; this.requestUpdate(); }, style: "min-width: 280px" })}
        </div>
        <p class="small muted">Positioning for this thing only. Pick geometric if the fingerprint places it worse.</p>
        ${!w.fitModel && (this.data?.layout?.tuning?.shadow_model || "off") === "off" ? nothing : html`<div class="row">
          ${uiSelect({ label: "Fit model", value: w.fitModel || "standard", options: [{ value: "standard", label: "Standard" }, { value: "3d", label: "3D fit" }], onChange: (v) => { w.fitModel = v === "standard" ? "" : v; this.requestUpdate(); }, style: "min-width: 280px" })}
        </div>
        <p class="small muted">Which model's floor and position PitterPatter shows for this thing. The other one runs beside it, to compare on the map.</p>`}`}
        </details>
        ${w.new ? nothing : this._renderKeys(w)}
        ${w.new || !this._trackedAddress(w) ? nothing : html`<div class="row stop">${uiButton({ label: `Stop tracking ${w.name || w.placeholder}`, kind: "danger", icon: "mdi:trash-can-outline", disabled: this._busy, onClick: () => this._stopTracking(w) })}</div>`}
        <div class="row end">
          ${uiButton({ label: "Cancel", kind: "text", onClick: () => { this._wizard = null; } })}
          ${uiButton({ label: this._busy ? (w.new ? "Tracking…" : "Saving…") : (w.new ? "Track" : "Save"), kind: "primary", disabled: this._busy, onClick: () => this._saveWizard() })}
        </div>
      </div>
    </div>`;
  }

  // --- FindMy dialog ---------------------------------------------------------

  _openFindMyWizard() { this._findmyWizard = { step: 1, text: "", parsed: [], errors: [], names: {} }; }

  _parseFindMy(text) {
    const w = this._findmyWizard;
    w.text = text;
    w.parsed = []; w.errors = [];
    const trimmed = text.trim();
    if (!trimmed) { this.requestUpdate(); return; }
    let items;
    try {
      const value = JSON.parse(trimmed);
      items = Array.isArray(value) ? value : [value];
    } catch {
      // Several objects pasted one after another, or one per line.
      items = [];
      for (const chunk of trimmed.split(/\}\s*(?:,|\n)\s*\{/)) {
        const s = chunk.trim().replace(/^\{?/, "{").replace(/\}?$/, "}");
        try { items.push(JSON.parse(s)); } catch { w.errors.push(`Not valid JSON: ${s.slice(0, 40)}…`); }
      }
    }
    items.forEach((it, i) => {
      if (!it || typeof it !== "object") { w.errors.push(`Item ${i + 1} is not an object`); return; }
      const missing = FINDMY_KEYS.filter((k) => !it[k]);
      if (missing.length) { w.errors.push(`Item ${i + 1}${it.name ? ` (${it.name})` : ""} is missing ${missing.join(", ")}`); return; }
      w.parsed.push({ json: JSON.stringify(it), name: it.name || "", model: it.model || "", identifier: it.identifier || "" });
    });
    this.requestUpdate();
  }

  async _addFindMyAll() {
    const w = this._findmyWizard;
    if (!w?.parsed.length) return;
    this._busy = true;
    let added = 0;
    for (const [i, item] of w.parsed.entries()) {
      const name = (w.names[i] ?? item.name ?? "").trim() || null;
      const r = await callWS(this, this.hass, { type: "pitterpatter/bermuda/findmy/add", accessory_json: item.json, name });
      if (r) added++;
    }
    this._busy = false;
    toast(this, `Added ${added} of ${w.parsed.length} accessor${w.parsed.length === 1 ? "y" : "ies"}`);
    if (added) { this._findmyWizard = null; this._refresh(); }
  }

  // --- Guided add ------------------------------------------------------------

  _openAddWizard(kind = "person") { this._addWizard = { kind, who: "", name: "", cls: "", pick: "", key: false, irk: "", all: false }; }

  async _addTick() {
    if (this._addWizard && !this._addWizard.adding) await this._refreshLight();
    if (this._pendingTrack) {
      // Waiting for the new one to show up among the tracked, to give it its name.
      const r = await this._quietWS()({ type: "pitterpatter/bermuda/tracked" });
      if (r) this._tracked = r.tracked;
      await this._openPendingTrack();
    }
    if (!this._pendingTrack && (!this._addWizard || this.isConnected === false)) this._stopAddTick();
  }

  _stopAddTick() {
    clearInterval(this._addTimer);
    this._addTimer = null;
  }

  _haPeople() {
    return Object.values(this.hass?.states || {}).filter((s) => s.entity_id.startsWith("person."))
      .map((s) => ({ id: s.entity_id, name: s.attributes.friendly_name || s.entity_id.slice(7) }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  _ownedBy(person) {
    const owners = this.data?.layout?.thing_owners || {};
    return Object.keys(owners).filter((slug) => owners[slug] === person);
  }

  /** A pet is a person to Home Assistant whose things are all pet tags. */
  _isPetPerson(person) {
    const owned = this._ownedBy(person), classes = this.data?.layout?.thing_classes || {};
    return owned.length > 0 && owned.every((t) => PET_CLASSES.includes(classes[t]));
  }

  /** What the guided add will set on the device picked. `label` is "" until it has a name. */
  _addPlan(w) {
    const people = this._haPeople(), typed = w.name.trim(), thing_class = w.cls || ADD_CLASS[w.kind];
    if (w.kind === "person") {
      const who = people.find((p) => p.id === w.who), label = who?.name || typed;
      // A tag stands for the person; a phone or watch is theirs.
      const name = thing_class === "person" ? label : `${label}'s ${thing_class}`;
      return { label, name, thing_class, owner: who?.id || null };
    }
    if (w.kind === "pet") {
      // A Home Assistant person of the pet's name is the pet's own, unless it carries anything that is not a pet's.
      const own = people.find((p) => p.name.toLowerCase() === typed.toLowerCase() && (!this._ownedBy(p.id).length || this._isPetPerson(p.id)));
      return { label: typed, name: typed, thing_class, owner: own?.id || null };
    }
    return { label: typed, name: typed, thing_class, owner: w.who || null };
  }

  /** What is heard now and not tracked, strongest first. */
  _nearby() {
    const placed = this._placedAddresses(), index = this._placedIndex();
    return (this._candidates || [])
      .filter((c) => !this._isProxyBeacon(c) && !this._onlyUnplaced(c, placed) && (c.last_seen_age ?? 1e9) <= RECENT_SECS)
      .map((c) => {
        const w = this._heardWhere(c, index), rssi = w ? w.rssi : c.best_rssi;
        return { c, rssi: rssi < 0 ? rssi : null, room: w ? w.room || w.floor : c.area_name };
      })
      .sort((a, b) => (b.rssi ?? -999) - (a.rssi ?? -999));
  }

  /** The person or pet already called this: a name is never taken to mean them. */
  _named(name) { return this._haPeople().find((p) => p.name.toLowerCase() === name.toLowerCase()); }

  /** A new Home Assistant person of this name; their entity id, or null if that failed. */
  async _createPerson(name) {
    const person = await callWS(this, this.hass, { type: "person/create", name });
    if (!person) return null;
    const entities = await callWS(this, this.hass, { type: "config/entity_registry/list" });
    const id = entities?.find((e) => e.platform === "person" && e.unique_id === person.id)?.entity_id || null;
    if (!id) toast(this, `${name} was added to Home Assistant, but nothing is tracked yet. Choose ${name} under Who? and press Add again.`, 10000);
    return id;
  }

  async _saveAdd() {
    const w = this._addWizard, plan = this._addPlan(w);
    // The list moves under the dialog: what was picked may be gone (an address that rotated, or tracked meanwhile).
    if (this._waiting() || !this._nearby().some((n) => n.c.config_value === w.pick) || !plan.label || !plan.thing_class) return;
    const create = w.kind === "person" && !w.who && this._isAdmin();
    if (create && this._named(plan.label)) return;   // the dialog says so
    this._addWizard = { ...w, adding: plan.label };
    // The one add at a time is taken before the first wait. The settings follow once the device has a slug (_openPendingTrack),
    // the owner even when nobody: a device added again keeps its old settings for a while.
    const pending = this._pendingTrack = { value: w.pick, since: Date.now(), file: null,
      settings: { name: plan.name, thing_class: plan.thing_class, owner: plan.owner } };
    const back = (patch) => { this._pendingTrack = null; if (this._addWizard) this._addWizard = { ...this._addWizard, ...patch, adding: "" }; };
    if (create) {
      const owner = await this._createPerson(plan.label);
      if (!owner) return back({});
      pending.settings.owner = owner;
    }
    pending.since = Date.now();
    if (await this._track([w.pick], [])) return;
    // The person made stays: picked, so another try makes no second one.
    back(create ? { who: pending.settings.owner } : {});
    if (create) toast(this, `${plan.label} was added to Home Assistant, but the device was not tracked. Press Add to try again.`, 10000);
  }

  async _addIrk() {
    const w = this._addWizard;
    this._busy = "irk";
    const r = await callWS(this, this.hass, { type: "pitterpatter/irk/add", irk: (w.irk || "").trim() });
    this._busy = false;
    if (r) {
      toast(this, `${r.title || "Phone"} added; pick it from the list once a proxy hears it`);
      if (this._addWizard) this._addWizard = { ...this._addWizard, key: false, irk: "" };
      this._refresh();
    }
  }

  _renderAddWizard() {
    const w = this._addWizard;
    if (!w) return nothing;
    const close = () => { this._addWizard = null; };
    const set = (patch) => { this._addWizard = { ...this._addWizard, ...patch }; };
    const dialog = (body, buttons) => html`<div class="modal" @click=${(e) => { if (e.target === e.currentTarget) close(); }}>
      <div class="dialog card add" role="dialog" aria-modal="true" tabindex="-1" aria-label="Add to your household" @keydown=${(e) => this._dialogKey(e, close)}>
        <h3>Add to your household</h3>
        ${body}
        <div class="row end">${buttons}</div>
      </div>
    </div>`;

    if (w.adding) {
      return dialog(html`<p role="status">${w.late ? `${w.adding} is tracked, but has not shown up yet. Set its name from Household once it is listed.` : `Adding ${w.adding}…`}</p>`,
        uiButton({ label: "Close", kind: "text", onClick: close }));
    }
    if (w.key) {
      return dialog(html`
          <ol class="steps">
            <li><b>Get the key.</b> On an iPhone it is in a HomeKit or a Home Assistant companion-app export; on Android, from a Bluetooth pairing dump. It is 32 hex characters, or base64 ending in <code>=</code>. An <code>irk:</code> in front is fine.</li>
            <li><b>Keep the phone awake and near a proxy</b> while you add it: Home Assistant only accepts a key it can watch resolve an address right now.</li>
            <li><b>Pick it</b> from the list once it appears.</li>
          </ol>
          ${uiField({ label: "Identity Resolving Key", value: w.irk, placeholder: "a1b2c3…  or  irk:a1b2c3…", onInput: (v) => set({ irk: v }), onChange: (v) => set({ irk: v }), style: "width: 100%" })}
          <p class="small muted">Home Assistant's Private BLE Device integration keeps the key. PitterPatter only fills in its form.</p>`,
        html`${uiButton({ label: "Back", kind: "text", onClick: () => set({ key: false }) })}
          ${uiButton({ label: this._busy === "irk" ? "Adding…" : "Add the phone", kind: "primary", disabled: this._busy === "irk" || !(w.irk || "").trim(), onClick: () => this._addIrk() })}`);
    }

    const plan = this._addPlan(w), people = this._haPeople();
    const chip = (on, label, icon, onClick) => html`<button class="cls ${on ? "on" : ""}" aria-pressed=${on ? "true" : "false"} @click=${onClick}>
      ${icon ? html`<ha-icon icon=${icon}></ha-icon>` : nothing}<span>${label}</span></button>`;
    const classes = w.kind === "person" ? [["phone", "Phone", "mdi:cellphone"], ["watch", "Watch", "mdi:watch"], ["person", "Tag", "mdi:tag-outline"]]
      : w.kind === "pet" ? [["cat", "Cat", "mdi:cat"], ["dog", "Dog", "mdi:dog"], ["paw", "Other pet", "mdi:paw"]]
      : null;   // a thing has too many kinds for buttons
    const owners = (none, mine) => uiSelect({ label: w.kind === "person" ? "Who?" : "Belongs to", value: w.who || "none",   // an empty value draws as an empty box
      options: [{ value: "none", label: none }, ...people.filter(mine).map((p) => ({ value: p.id, label: p.name }))], onChange: (v) => set({ who: v === "none" ? "" : v }), style: "width: 100%" });
    const nameField = uiField({ label: "Name", value: w.name, onInput: (v) => set({ name: v }), onChange: (v) => set({ name: v }), style: "width: 100%" });
    const taken = w.kind === "person" && !w.who && this._isAdmin() && plan.label && this._named(plan.label);
    const nearby = this._nearby(), picked = nearby.find((n) => n.c.config_value === w.pick), waiting = this._waiting();
    const shown = w.all ? nearby : nearby.slice(0, NEARBY_SHOWN);
    if (picked && !shown.includes(picked)) shown.push(picked);   // the pick stays in sight when others come closer
    return dialog(html`
        <div class="classes kind">${ADD_KINDS.map(([kind, label, icon]) => chip(w.kind === kind, label, icon, () => set({ kind, cls: "", who: "" })))}</div>
        ${w.kind === "person" ? html`${people.length ? owners(this._isAdmin() ? "New person" : "Someone not in Home Assistant", (p) => !this._isPetPerson(p.id)) : nothing}
            ${w.who ? nothing : html`${nameField}<p class="small muted" role=${taken ? "alert" : nothing}>${taken ? (this._isPetPerson(taken.id) ? `${taken.name} is already a pet here. Use another name.`
              : `${taken.name} is already in Home Assistant. Choose them under Who?, or use another name.`) : this._isAdmin() ? `${plan.label || "They"} ${plan.label ? "is" : "are"} created in Home Assistant when you press Add.`
              : "To keep their things together and know which room they are in, an admin has to add them to Home Assistant."}</p>`}
            <h4>What do they carry?</h4>`
          : html`${nameField}
            ${w.kind === "pet" && plan.owner ? html`<p class="small muted">Goes with ${plan.label} in Home Assistant.</p>` : nothing}
            ${w.kind === "thing" && people.length ? owners("Nobody", () => true) : nothing}
            ${classes ? html`<h4>What is it?</h4>` : nothing}`}
        ${classes ? html`<div class="classes">${classes.map(([k, label, icon]) => chip(plan.thing_class === k, label, icon, () => set({ cls: k })))}</div>`
          : uiSelect({ label: "What is it?", value: plan.thing_class, options: THING_CLASSES.filter(([k]) => k && !PEOPLE_CLASSES.includes(k) && !PET_CLASSES.includes(k)).map(([value, label]) => ({ value, label })), onChange: (v) => set({ cls: v }), style: "width: 100%" })}
        <h4>Hold it near a proxy</h4>
        <p class="small muted">The closest is listed first.</p>
        <div class="nearby">
          ${shown.map(({ c, rssi, room }) => html`<button class="near ${w.pick === c.config_value ? "on" : ""}" aria-pressed=${w.pick === c.config_value ? "true" : "false"} @click=${() => set({ pick: c.config_value })}>
            <span><b>${c.name || "Unnamed device"}</b>${c.kind === "tile" ? html` <span class="pill">Tile</span>` : nothing}<br>
              <span class="muted small">${nearness(rssi, room)}${(c.first_seen_age ?? 1e9) < 120 ? ", just appeared" : ""}${c.family || c.manufacturer ? ` · ${c.family || c.manufacturer}` : ""}</span>
              ${this.expert ? html`<br><span class="muted small">${c.address} · ${rssi ?? "—"} dBm</span>` : nothing}</span>
            ${w.pick === c.config_value ? html`<ha-icon icon="mdi:check-circle"></ha-icon>` : nothing}
          </button>`)}
          ${shown.length ? nothing : html`<div class="muted small">${this._candidates ? "Nothing new is heard yet. Hold it against a proxy for a few seconds." : "Listening…"}</div>`}
        </div>
        ${nearby.length > shown.length ? uiButton({ label: `Show ${nearby.length - shown.length} more`, kind: "text", onClick: () => set({ all: true }) }) : nothing}
        <h4>Not in the list?</h4>
        <div class="row">
          ${uiButton({ label: "A phone or watch, by its key", icon: "mdi:cellphone-key", onClick: () => set({ key: true }) })}
          ${uiButton({ label: "AirTag or Find My tag", icon: "mdi:apple", onClick: () => this._openFindMyWizard() })}
          ${uiButton({ label: "Everything heard", kind: "text", onClick: () => { close(); this.dispatchEvent(new CustomEvent("quick-nav", { detail: "bermuda", bubbles: true, composed: true })); } })}
        </div>
        ${waiting ? html`<p class="small muted" role="status">${this._stillAdding()}</p>` : nothing}`,
      html`${uiButton({ label: "Cancel", kind: "text", onClick: close })}
        ${uiButton({ label: plan.label ? `Add ${plan.label}` : "Add", kind: "primary", disabled: this._busy || !!waiting || !picked || !plan.label || !plan.thing_class || !!taken, onClick: () => this._saveAdd() })}`);
  }

  _renderFindMyWizard() {
    const w = this._findmyWizard;
    if (!w) return nothing;
    return html`<div class="modal" @click=${(e) => { if (e.target === e.currentTarget) this._findmyWizard = null; }}>
      <div class="dialog card wide" role="dialog" aria-modal="true" tabindex="-1" aria-label="Add FindMy accessories" @keydown=${(e) => this._dialogKey(e, () => { this._findmyWizard = null; })}>
        <h3>Add FindMy accessories</h3>
        <ol class="steps">
          <li><b>Export the keys.</b> An AirTag or FindMy tag changes its address every 15 minutes on a schedule seeded when it was paired, so following it takes the pairing keys rather than an address. Where they come from depends on your Mac: macOS 14 and earlier still keeps them on disk, and <code>tools/findmy_export.py</code> reads them; macOS 15 and later does not, so they have to come out of iCloud first. <a href=${FINDMY_GUIDE} target="_blank" rel="noopener">The walkthrough</a> has the commands for both, and what to expect from AirPods and a Siri Remote.</li>
          <li><b>Paste them here</b>, one or several, in any order. Each needs ${FINDMY_KEYS.map((k, i) => html`${i ? ", " : ""}<code>${k}</code>`)}; a name and model come along when the export had them.</li>
          <li><b>Name and add.</b> Then add it to your household: it is listed as nearby once a proxy has heard it.</li>
        </ol>
        <textarea placeholder='{"master_key": "...", "skn": "...", "sks": "...", "paired_at": "...", "name": "Keys"}' .value=${w.text} @input=${(e) => this._parseFindMy(e.target.value)}></textarea>
        ${w.errors.length ? html`<ul class="errors">${w.errors.map((e) => html`<li>${e}</li>`)}</ul>` : nothing}
        ${w.parsed.length ? html`<div class="wrap"><table>
          <tr><th>Accessory</th><th>Model</th><th>Name</th></tr>
          ${w.parsed.map((p, i) => html`<tr>
            <td>${p.name || html`<span class="muted">unnamed</span>`}<br><span class="muted small">${p.identifier || "id from the key"}</span></td>
            <td>${p.model || "—"}</td>
            <td>${uiField({ value: w.names[i] ?? p.name ?? "", placeholder: p.name || "name", onChange: (v) => { w.names[i] = v; }, style: "width: 220px" })}</td>
          </tr>`)}
        </table></div>` : nothing}
        <div class="row end">
          ${uiButton({ label: "Cancel", kind: "text", onClick: () => { this._findmyWizard = null; } })}
          ${uiButton({ label: this._busy ? "Adding…" : `Add ${w.parsed.length || ""} accessor${w.parsed.length === 1 ? "y" : "ies"}`, kind: "primary", disabled: this._busy || !w.parsed.length, onClick: () => this._addFindMyAll() })}
        </div>
      </div>
    </div>`;
  }

  // --- render ----------------------------------------------------------------

  render() {
    if (!this._hasApi) {
      return html`<div class="page"><div class="card">This Bermuda build has no device-management API. Update to the latest release of the Bermuda fork to manage things from here.</div></div>`;
    }
    const page = this.section === "bermuda" ? html`${this._renderHeard()}${this._renderBermuda()}`
      : html`${this._renderHousehold()}${this._sections.render(this._isAdmin())}${this._vacuumsHint()}`;
    return html`<div class="page">${page}</div>${this._renderWizard()}${this._renderFindMyWizard()}${this._findmyWizard ? nothing : this._renderAddWizard()}`;
  }

  /** The carry height used for a thing without one of its own: the layout's thing_height, else 1 m. */
  _defaultHeight() {
    const h = this.data?.layout?.thing_height;
    return typeof h === "number" && h >= 0 && h <= 5 ? h : 1.0;
  }

  /** The proxies' own iBeacon (every ESPHome probe advertises the same one) is not a device to track.
   *  Its name is the ESPHome device name, which ends in the WiFi MAC's last six hex digits; the
   *  scanner's slug carries the same six (great_room_eth_d83d6c for ble-esp32-eth-d83d6c). */
  _isProxyBeacon(c) {
    if (c.kind !== "ibeacon") return false;
    if (String(c.address || c.config_value || "").toLowerCase().replace(/-/g, "").startsWith(PROBE_BEACON_UUID)) return true;
    const name = String(c.name || "").toLowerCase();
    const scanners = Object.values(this.data?.scanners || {});
    if (scanners.some((s) => [s.name, s.slug].filter(Boolean).some((n) => n.toLowerCase() === name))) return true;
    const hex = /([0-9a-f]{6})$/.exec(name.replace(/[^0-9a-z]/g, ""))?.[1];
    return !!hex && scanners.some((s) => `${s.slug || ""} ${s.name || ""}`.toLowerCase().includes(hex));
  }

  /** Addresses of every proxy placed on a floor plan: the only ones whose hearing counts. */
  _placedAddresses() {
    const out = new Set();
    for (const f of this.data?.layout?.floor || []) for (const r of f.receivers || []) if (r.address) out.add(String(r.address).toLowerCase());
    return out;
  }

  /** Heard only by proxies that are not on any floor plan (a kiosk, a test board): not worth listing. */
  _onlyUnplaced(c, placed) {
    if (!Array.isArray(c.scanner_addresses) || !placed.size) return false;
    return c.scanner_addresses.length > 0 && !c.scanner_addresses.some((a) => placed.has(String(a).toLowerCase()));
  }

  /** Where a heard device is: the room (and floor) of the loudest placed proxy that hears it. */
  _heardWhere(c, index) {
    const heard = Array.isArray(c.heard_by) ? c.heard_by : [];
    const hit = heard.find((h) => index.has(String(h.address || "").toLowerCase()));
    if (!hit) return null;
    const p = index.get(String(hit.address).toLowerCase());
    return { room: p.room, floor: p.floor, proxy: p.name, rssi: hit.rssi };
  }

  _renderHeard() {
    const placed = this._placedAddresses();
    const index = this._placedIndex();
    const filter = this._filter.toLowerCase();
    const placedHearing = (c) => (Array.isArray(c.heard_by) ? c.heard_by : []).filter((h) => placed.has(String(h.address || "").toLowerCase())).length;
    const all = (this._candidates || []).filter((c) => !this._isProxyBeacon(c) && !this._onlyUnplaced(c, placed));
    const recent = all.filter((c) => (c.last_seen_age ?? 1e9) <= RECENT_SECS);
    // One proxy cannot place a device (the solver wants three), so something only one placed proxy hears is
    // noise here: a neighbour's gadget at the edge of range, a proxy's own radar module. "Show all" lifts this.
    const lonely = new Set(placed.size ? recent.filter((c) => placedHearing(c) < 2) : []);
    const haystack = (c) => { const w = this._heardWhere(c, index); return `${c.name} ${c.address} ${c.manufacturer || ""} ${c.apple_summary || ""} ${c.area_name || ""} ${c.kind} ${w ? `${w.room || ""} ${w.floor || ""} ${w.proxy || ""}` : ""}`.toLowerCase(); };
    // heard_by holds the last minute's reading from each proxy that heard it.
    // A positive RSSI (Bermuda's +127) means no reading, not a loud one.
    const rssiAt = (c) => { const r = (Array.isArray(c.heard_by) ? c.heard_by : []).find((h) => String(h.address || "").toLowerCase() === this._findAt)?.rssi; return r < 0 ? r : undefined; };
    const finding = !!this._findAt;
    const shown = (finding ? all.filter((c) => rssiAt(c) != null) : this._showAll ? all : recent.filter((c) => !lonely.has(c)))
      .filter((c) => (this._kind === "all" || c.kind === this._kind) && (!filter || haystack(c).includes(filter)));
    // Column sorts, each with the direction a first click gives. Find mode keeps loudest first.
    const where = (c) => { const w = this._heardWhere(c, index); return w ? w.room || w.floor : c.area_name; };
    const signal = (c) => { const w = this._heardWhere(c, index), r = w ? w.rssi : c.best_rssi; return r < 0 ? r : null; };
    const sorts = { name: [(c) => c.name, 1], maker: [(c) => c.family || c.manufacturer, 1], where: [where, 1],
      proxies: [(c) => (placed.size ? placedHearing(c) : c.scanners), -1], signal: [signal, -1], seen: [(c) => c.last_seen_age, 1] };
    const sort = finding ? null : this._sort;
    const candidates = finding ? sortRows(shown, rssiAt, -1) : sort ? sortRows(shown, sorts[sort.key][0], sort.dir) : sortRows(shown, (c) => c.last_seen_age, 1);
    const th = (key, label, cls = "") => finding ? html`<th class=${cls}>${label}</th>`
      : html`<th class=${cls} aria-sort=${sort?.key === key ? (sort.dir > 0 ? "ascending" : "descending") : "none"}><button class="sort"
          title="Sort by ${label.toLowerCase()}" @click=${() => { this._sort = sort?.key === key ? { key, dir: -sort.dir } : { key, dir: sorts[key][1] }; }}>${label}${sort?.key === key ? (sort.dir > 0 ? " ▲" : " ▼") : ""}</button></th>`;
    const findName = finding ? index.get(this._findAt)?.name || this._findAt : null;
    return html`
      <section class="card"><details class="heard" ?open=${this._heardOpen} @toggle=${(e) => { this._heardOpen = e.target.open; }}>
        <summary><h3>Heard, not tracked <span class="muted">${candidates.length}${finding ? ` near ${findName}` : ""}</span></h3></summary>
        <div class="row">
          <input class="grow" type="search" placeholder="Filter by name, address, maker, room, floor, proxy or kind" .value=${this._filter} @input=${(e) => { this._filter = e.target.value; }}>
          ${uiSelect({ label: "Kind", value: this._kind, options: KIND_FILTERS.map(([v, l]) => ({ value: v, label: l })), onChange: (v) => { this._kind = v; }, style: "min-width: 150px" })}
          ${uiSelect({ label: "Find near", value: this._findAt, style: "min-width: 200px",
            options: [{ value: "", label: "Off" }, ...[...index].map(([a, p]) => ({ value: a, label: `${p.name}${p.room ? ` · ${p.room}` : ""}` })).sort((a, b) => a.label.localeCompare(b.label))],
            onChange: (v) => this._setFindAt(v) })}
          ${finding ? nothing : html`<span class="chips">${uiSwitch({ label: `Show all (${all.length})`, checked: this._showAll, onChange: (v) => { this._showAll = v; } })}</span>`}
          ${uiButton({ label: "Refresh", kind: "text", icon: "mdi:refresh", onClick: () => this._refreshLight() })}
        </div>
        ${finding ? html`<p class="small">Hold the device against <b>${findName}</b>. The loudest comes first and the list updates every 3 s. Set Find near to Off when you are done.</p>` : nothing}
        <div class="wrap"><table class="compact p-2 p-4 p-5 stack act sortable">
          <tr>${th("name", "Device")}${th("maker", "Maker")}${th("where", "Where")}${th("proxies", "Proxies", "num")}${th("signal", "Signal", "num")}${th("seen", "Seen")}<th></th></tr>
          ${candidates.slice(0, 200).map((c, i) => { const w = this._heardWhere(c, index); return html`<tr>
            <td><b>${c.name}</b> ${finding && i === 0 ? html`<span class="pill ok">loudest</span>` : nothing} ${c.kind === "tile" ? html`<span class="pill">Tile</span>` : c.kind === "ibeacon" ? html`<span class="pill">iBeacon</span>` : nothing}<br><span class="muted small">${c.address}</span></td>
            <td>${c.family || c.manufacturer || html`<span class="muted">unknown</span>`}
              ${c.family && c.manufacturer && c.manufacturer !== c.family ? html`<br><span class="small muted">${c.manufacturer}</span>` : nothing}
              ${c.apple_summary ? html`<br><span class="small muted">${c.apple_summary}</span>`
                : c.family_rotates ? html`<br><span class="small muted" title="Its address changes, so it cannot be followed by address alone">rotating address</span>`
                : c.address_type === "bd_addr_random_resolvable" ? html`<br><span class="small muted">rotating address (IRK)</span>` : nothing}</td>
            <td>${w ? html`${w.room || w.floor}${w.room ? html`<br><span class="muted small">${w.floor}</span>` : nothing}<br><span class="muted small">${w.proxy}</span>` : c.area_name ? html`${c.area_name}` : html`<span class="muted">—</span>`}</td>
            <td class="num" title="placed proxies hearing it">${placed.size ? placedHearing(c) : c.scanners}</td>
            <td class="num" title=${finding ? `reading at ${findName} (RSSI)` : "strongest reading (RSSI)"}>${finding ? rssiAt(c) : w ? w.rssi : c.best_rssi ?? "—"} dBm</td>
            <td class="small">${fmtAge(c.last_seen_age)} ago<br><span class="muted">first ${fmtAge(c.first_seen_age)}</span><span class="ponly"><br>${finding ? rssiAt(c) : w ? w.rssi : c.best_rssi ?? "—"} dBm</span></td>
            <td>${uiButton({ label: "Track…", kind: "primary", disabled: this._busy, onClick: () => this._startTrack(c), title: "Choose its name and class first; it is tracked when you confirm" })}</td>
          </tr>`; })}
          ${candidates.length ? nothing : html`<tr><td colspan="7" class="muted">${this._candidates ? (this._showAll ? "No matching devices." : finding ? `Nothing heard near ${findName}.` : filter || this._kind !== "all" ? "No matching devices." : `Nothing heard in the last ${RECENT_SECS} s. Turn on "Show all" to see everything Bermuda remembers.`) : "Loading…"}</td></tr>`}
        </table></div>
        <p class="small muted">${finding || this._showAll ? "" : html`Lists devices at least two placed proxies heard in the last ${RECENT_SECS} s${lonely.size ? `; ${lonely.size} heard by one proxy are left out` : ""}. Show all lifts that. `}An AirTag needs its keys first: see Find My accessories below.</p>
      </details></section>`;
  }

  /** Where the Robot vacuums section would be, in a house that has one: what brings it. */
  _vacuumsHint() {
    if (!this._isAdmin() || slot("thingsSections").some((r) => r.id === "robots") || !Object.keys(this.hass?.states || {}).some((id) => id.startsWith("vacuum."))) return nothing;
    return html`<p class="small muted">Robot vacuums are placed by the add-on <a href="https://github.com/davidcoulson/pitterpatter-vacuums" target="_blank" rel="noopener">PitterPatter: Vacuums</a>.</p>`;
  }

  _findmyStatus(a) {
    return a.current_source ? html`<span class="pill ok">seen as ${a.current_source}</span> <span class="muted small">${fmtAge(a.last_seen_age)} ago</span>` : a.alignment_index ? html`<span class="pill warn" title="Bermuda knows where this accessory is in its key schedule, so it knows which addresses to look for. No proxy has heard one of them yet - the tag is out of range, or its battery is flat.">not heard yet</span>` : html`<span class="pill" title="No key alignment for this accessory yet, so Bermuda is working through a wide range of addresses it could be using. This narrows the moment a proxy hears it once.">looking for it</span>`;
  }

  /** Find My and Tile management for the thing whose dialog is open. */
  _renderKeys(w) {
    const at = String(w.address || "").toLowerCase();
    const acc = (this._findmy || []).find((a) => String(a.address).toLowerCase() === at);
    if (acc) {
      return html`<h4>Find My</h4><div class="row">${this._findmyStatus(acc)}
        ${uiButton({ label: "Remove its keys", kind: "danger", onClick: async () => { if (await this._removeFindMy(acc.address, acc.name)) this._wizard = null; } })}</div>`;
    }
    const tile = [at, w.slug].find((k) => this._tiles?.bindings?.[k]);
    return tile ? html`<h4>Tile</h4>${this._renderTiles(tile)}` : nothing;
  }

  _renderBermuda() {
    return html`<div class="cols">
      <section class="card">
        <h3>Signal settings <span class="muted small">Bermuda global options</span></h3>
        <p class="small muted">How Bluetooth signals are turned into distances.</p>
        <details class="more"><summary>Learn more</summary><p class="small muted">Bermuda reloads to apply a save. These are Bermuda's units, metres and dBm.</p></details>
        ${this._options ? html`
          <form @submit=${(e) => { e.preventDefault(); this._saveOptions(); }}>
            <div class="row">
              ${[["ref_power", "Signal strength at 1 m", "Ref power, dBm", 1], ["attenuation", "Signal fade", "Attenuation", 0.1], ["max_area_radius", "Room reach", "Max area radius, m", 0.1],
                 ["max_velocity", "Fastest movement", "Max velocity, m/s", 0.1], ["devtracker_nothome_timeout", "Away after", "Not-home timeout, s", 1],
                 ["update_interval", "Refresh every", "Update interval, s", 0.1], ["smoothing_samples", "Smoothing", "Smoothing samples", 1]].map(([k, l, term, step]) =>
                html`<div class="named">${uiField({ label: l, type: "number", step, value: this._options[k] ?? "", style: "width: 170px", onChange: (v) => { this._options = { ...this._options, [k]: v === "" ? null : Number(v) }; } })}<span class="muted small">${term}</span></div>`)}
              <span class="chips">${uiSwitch({ label: "Create scanner entities", checked: !!this._options.create_scanner_entities, onChange: (v) => { this._options = { ...this._options, create_scanner_entities: v }; } })}</span>
              <span class="chips" title="Read Tile IDs over Bluetooth. Off by default: Private ID Tiles rotate the readable ID with the address, and a connection makes them rotate on the spot.">${uiSwitch({ label: "Tile identity probes", checked: !!this._options.tile_identity_probes, onChange: (v) => { this._options = { ...this._options, tile_identity_probes: v }; } })}</span>
            </div>
            <div class="row">${uiButton({ label: "Save options", kind: "primary", onClick: () => this._saveOptions() })}</div>
          </form>` : html`<div class="muted">Loading…</div>`}
      </section>

      <section class="card">
        <h3>FindMy accessories <span class="muted">${(this._findmy || []).length}</span></h3>
        <div class="wrap"><table class="compact p-2">
          <tr><th>Accessory</th><th>Model</th><th>Status</th><th></th></tr>
          ${(this._findmy || []).map((a) => html`<tr>
            <td><b>${a.name}</b><br><span class="muted small">${a.address}</span></td>
            <td>${a.model || "—"}</td>
            <td>${this._findmyStatus(a)}</td>
            <td><button class="iconbtn danger" title="Remove ${a.name}" aria-label="Remove ${a.name}" @click=${() => this._removeFindMy(a.address, a.name)}><ha-icon icon="mdi:trash-can-outline"></ha-icon></button></td>
          </tr>`)}
          ${(this._findmy || []).length ? nothing : html`<tr><td colspan="4" class="muted">None configured.</td></tr>`}
        </table></div>
        <div class="row">${uiButton({ label: "Add accessories…", kind: "primary", icon: "mdi:plus", onClick: () => this._openFindMyWizard() })}<span class="muted small">Walks through exporting the keys and pasting them.</span></div>
      </section>

      <section class="card wide">
        <h3>Tiles</h3>
        ${this._renderTiles()}
      </section>
    </div>`;
  }

  _people() {
    return [...new Set(Object.values(this.data?.layout?.thing_owners || {}).filter((p) => typeof p === "string" && p.startsWith("person.")))].sort();
  }

  /** People, pets and things: each thing once, under whose it is, else by its class. */
  _renderHousehold() {
    const layout = this.data?.layout || {}, classes = layout.thing_classes || {}, owners = layout.thing_owners || {};
    const tracked = Object.entries(this._tracked || {}).sort((a, b) => thingName(this.data, a[1].slug).localeCompare(thingName(this.data, b[1].slug)));
    const people = this._people();
    const loose = tracked.filter(([, d]) => !people.includes(owners[d.slug]));
    const kindOf = (cls) => (PEOPLE_CLASSES.includes(cls) ? "People" : PET_CLASSES.includes(cls) ? "Pets" : "Things");
    const wifi = slot("personSections").some((r) => r.id === "wifi");
    return html`<section class="card wide household">
      <h3><span class="muted small">${this._tracked ? `${tracked.length} tracked` : ""}</span><span class="grow"></span>
        ${uiButton({ label: "Add", kind: "primary", icon: "mdi:plus", onClick: () => this._openAddWizard() })}</h3>
      ${["People", "Pets", "Things"].map((kind) => {
        const persons = people.filter((p) => (this._isPetPerson(p) ? "Pets" : "People") === kind);
        const rows = loose.filter(([, d]) => kindOf(classes[d.slug]) === kind);
        return !persons.length && !rows.length ? nothing : html`<h4>${kind}</h4>
          ${persons.map((p) => this._renderPerson(p, kind === "Pets", tracked.filter(([, d]) => owners[d.slug] === p)))}
          ${rows.map(([address, d]) => this._renderThing(address, d))}`;
      })}
      ${tracked.length || people.length ? nothing : html`<p class="muted">${this._loaded ? "Nobody here yet. Press Add." : "Loading…"}</p>`}
      ${!people.length ? nothing : html`<p class="muted small">${wifi ? "People are placed by what they carry, then Wi-Fi, then GPS." : "People are placed by what they carry, then GPS. Placing them by Wi-Fi comes with the add-on PitterPatter: Wi-Fi."}
        ${hasPersonRow("gps") ? nothing : "Choosing which GPS trackers place a person comes with the PitterPatter: People add-on."}</p>`}
    </section>`;
  }

  /** One owner: where they read as being (their things place them while home, else GPS or Wi-Fi), what an add-on puts under them, and their things. */
  _renderPerson(p, isPet, things) {
    const slug = p.split(".", 1)[1] || p.slice(7);
    const name = this.hass?.states?.[p]?.attributes?.friendly_name || slug;
    const picture = this.hass?.states?.[p]?.attributes?.entity_picture;
    const loc = this.hass?.states?.[`sensor.${slug}_pitterpatter_person_location`] || this.hass?.states?.[`sensor.${slug}_pitterpatter_pet_location`];
    const a = loc?.attributes || {};
    const source = !this.expert || !a.source ? "" : ` · via ${a.source === "ble" ? (a.with ? `PitterPatter (${thingName(this.data, a.via)} with ${thingName(this.data, a.with)})` : "PitterPatter") : a.source === "held" ? "PitterPatter (last known place)" : a.source === "wifi" ? `Wi-Fi (${this.hass?.states?.[a.via]?.attributes?.friendly_name || a.via} on ${a.access_point || "an access point"})` : a.source === "gps" ? (this.hass?.states?.[a.tracker]?.attributes?.friendly_name || a.tracker) : "nothing usable"}`;
    return html`<div class="person">
      <div class="hrow">
        ${picture ? html`<img class="icon round" src=${picture} alt="">` : html`<ha-icon class="icon" icon=${isPet ? "mdi:paw" : "mdi:account"}></ha-icon>`}
        <div class="grow"><b>${name}</b><br><span class="muted small">${loc ? html`${loc.state}${source}${a.distance_m != null && a.source === "gps" ? ` · ${a.distance_m >= 1000 ? `${(a.distance_m / 1000).toFixed(1)} km` : `${a.distance_m} m`} from home` : ""}` : "no location yet"}</span></div>
        <span class="muted small" ?hidden=${!this.expert}>device_tracker.${slug}_pitterpatter</span>
      </div>
      <div class="owned">
        ${things.map(([address, d]) => this._renderThing(address, d))}
        ${personRows(this._isAdmin(), { ...this._sectionContext(), person: p, name, pet: isPet, expert: !!this.expert })}
      </div>
    </div>`;
  }

  _renderThing(address, d) {
    const layout = this.data?.layout || {}, slug = d.slug, name = thingName(this.data, slug);
    const cls = layout.thing_classes?.[slug], icon = layout.thing_icons?.[slug], color = thingColor(slug, layout.thing_colors?.[slug]);
    const p = (this.positions?.positions || []).find((x) => x.ent === slug);
    const last = this.heard?.[slug] || this.data?.last_seen?.[slug];   // what Live goes by; Bermuda forgets a thing long gone
    const room = last?.zone && last.zone !== "unknown" ? `in ${last.zone}` : null;
    const where = p ? `${p.zone}${p.sub_zone && p.sub_zone !== "unknown" ? ` · ${p.sub_zone}` : ""} · ${p.floor}`
      : d.last_seen_age != null ? `no position${room ? `, last ${room}` : ""}, seen ${fmtAge(d.last_seen_age)} ago`
      : last?.updated > 0 ? `away · last ${room ? `${room},` : "heard"} ${fmtAge(Date.now() / 1000 - last.updated)} ago` : "not heard yet";
    const estimator = this.expert && layout.thing_estimators?.[slug];
    return html`<button class="hrow thing" title="Edit ${name}" @click=${() => this._openWizard(slug, address)}>
      ${icon ? html`<img class="icon round" src=${icon} alt="" style="box-shadow: 0 0 0 2px ${color}">` : html`<ha-icon class="icon" icon=${classIcon(cls) || "mdi:tag-outline"} style="color: ${color}"></ha-icon>`}
      <span class="grow"><b class="name">${name}</b><br>
        <span class="muted small">${where}${estimator ? ` · ${estimator} only` : ""}</span></span>
      <ha-icon class="go" icon="mdi:chevron-right"></ha-icon>
    </button>`;
  }

  _renderTiles(only) {
    const t = this._tiles;
    if (!t) return html`<div class="muted">Loading…</div>`;
    const bindings = Object.entries(t.bindings || {}).filter(([id]) => !only || id === only);
    if (!bindings.length) return html`<div class="muted">No Tiles configured. Add one from Household; Tiles show as <span class="pill">Tile</span>.</div>`;
    // Live, unbound Tile addresses with where they are, for the adopt pickers.
    const index = this._placedIndex();
    const liveTiles = (this._candidates || []).filter((c) => c.kind === "tile" && (c.last_seen_age ?? 1e9) <= 60)
      .map((c) => { const w = this._heardWhere(c, index); return { address: c.address, where: w ? `${w.room || w.floor} · ${w.proxy} (${w.rssi} dBm)` : c.area_name || "unplaced proxies only" }; })
      .sort((a, b) => a.where.localeCompare(b.where));
    return html`
      ${only ? html`<p class="small muted">A Tile changes its address. If this one is marked not heard, pick the live address where it is and press Adopt.</p>` : html`<p class="small muted">Click a Tile's name to call it "Kitchen keys"; the map and the Household page use that name.</p>
        <details class="more"><summary>Learn more</summary><p class="small muted">Bermuda follows each Tile across its address rotations by RSSI pattern and remembers where it last was, so it finds it again after a restart; that works while the Tile is not sitting among other Tiles. A Tile marked <span class="pill warn">not heard</span> has rotated away unseen: pick the live address that is where the Tile is and Adopt. On Private ID Tiles the ID readable over Bluetooth rotates too, so it cannot name a tag; probing stays off unless "Tile identity probes" is on above.</p></details>`}
      <div class="wrap"><table class="compact p-4 stack">
        <tr>${only ? nothing : html`<th>Tile</th>`}<th>Bound address</th><th>This Tile is…</th>${only ? nothing : html`<th>History</th>`}</tr>
        ${bindings.map(([id, sources]) => { const lost = t.bound_age?.[id] == null || t.bound_age[id] > 300; return html`<tr>
          ${only ? nothing : html`<td><a href="#" class="name" title="Name this Tile (and set its class, height and icon)" @click=${(e) => { e.preventDefault(); this._openWizard(id, sources[0]); }}>${thingName(this.data, id)}</a>${this.data?.layout?.thing_names?.[id] ? nothing : html`<br><span class="muted small">click to name it</span>`}${t.uids?.[id] ? html`<br><code class="small">${t.uids[id]}</code>` : nothing}</td>`}
          <td><code>${sources[0] || "—"}</code>${t.bound_age?.[id] != null ? html` <span class="muted small">heard ${fmtAge(t.bound_age[id])} ago</span>` : html` <span class="pill warn">not heard</span>`}</td>
          <td>${liveTiles.length ? html`<div class="row">
            ${uiSelect({ label: lost ? "pick the tag it is now" : "re-point it", value: this._adoptPick[id] || "", options: [{ value: "", label: lost ? "choose a live Tile address…" : "leave as is" }, ...liveTiles.map((c) => ({ value: c.address, label: `${c.address} · ${c.where}` }))], onChange: (v) => { this._adoptPick = { ...this._adoptPick, [id]: v }; }, style: "min-width: 300px" })}
            ${uiButton({ label: "Adopt", kind: lost ? "primary" : "outline", disabled: !this._adoptPick[id], onClick: () => this._adoptTile(id) })}</div>` : html`<span class="muted small">no unbound Tile address heard right now</span>`}</td>
          ${only ? nothing : html`<td class="small muted">${sources.slice(1, 4).join(" → ") || "—"}</td>`}
        </tr>`; })}
      </table></div>
      ${!only && this._options?.tile_identity_probes ? this._renderIdentities(bindings.map(([id]) => id)) : nothing}
      <p class="small muted" ?hidden=${!!only}>Handovers ${t.handovers ?? 0} (${t.ambiguous_handovers ?? 0} ambiguous) · probes ${t.probes ?? 0}, failed ${t.probe_failures ?? 0}${t.probes_inherited ? `, ${t.probes_inherited} inherited` : ""}${t.probes_pending?.length ? `, pending ${t.probes_pending.length}` : ""}${t.probe_budget_left != null ? ` · ${t.probe_budget_left} connections left this hour` : ""}.
        ${t.last_handover ? html`Last: ${thingName(this.data, t.last_handover.tile)} → <code>${t.last_handover.to}</code> by ${t.last_handover.reason || "rssi pattern"}${t.last_handover.score != null ? ` (${fmtNum(t.last_handover.score, 1)} dB over ${t.last_handover.scanners} proxies)` : ""}.` : nothing}
        ${t.last_probe?.detail ? html`<br>Last probe of <code>${t.last_probe.address}</code>: ${t.last_probe.error || "ok"} ${t.last_probe.detail}` : nothing}
      </p>`;
  }

  /** The placed proxy (address -> {name, floor, room}) index, for "where is this Tile". */
  _placedIndex() {
    const out = new Map();
    for (const f of this.data?.layout?.floor || []) {
      for (const r of f.receivers || []) {
        if (!r.address || !r.cords) continue;
        const room = (f.zones || []).find((z) => !z.no_go && (z.cords || []).length >= 3 && pointInPolygon({ x: r.cords.x, y: r.cords.y }, z.cords));
        out.set(String(r.address).toLowerCase(), { name: this.data?.scanners?.[r.address]?.name || r.entity_id, floor: f.name, room: room?.entity_id || null });
      }
    }
    return out;
  }

  _renderIdentities(tileIds) {
    const ids = Object.values(this._identities || {}).sort((a, b) => (a.last_seen_age ?? 1e9) - (b.last_seen_age ?? 1e9));
    if (!ids.length) return nothing;
    const options = [{ value: "", label: "choose a Tile…" }, ...tileIds.map((id) => ({ value: id, label: thingName(this.data, id) }))];
    const placed = this._placedIndex();
    const where = (row) => {
      const heard = row.heard_by || (row.strongest ? [row.strongest] : []);
      const hit = heard.find((h) => placed.has(String(h.address || "").toLowerCase()));
      if (!hit) return { room: row.area_name || null, proxy: null, unplaced: heard.length };
      const p = placed.get(String(hit.address).toLowerCase());
      return { room: p.room ? `${p.room} · ${p.floor}` : p.floor, proxy: `${p.name} (${hit.rssi} dBm)`, unplaced: heard.length - heard.filter((h) => placed.has(String(h.address || "").toLowerCase())).length };
    };
    return html`<h4>Tile IDs heard <span class="muted small">read from the tags; pick which configured Tile each one is. To tell two apart, ring one from the Tile app, carry it to another room for two minutes and watch which ID moves.</span></h4>
      <div class="wrap"><table class="compact p-4 p-6 stack">
        <tr><th>Tile ID</th><th>Last heard</th><th>Where</th><th>Loudest placed proxy</th><th>Is</th><th></th></tr>
        ${ids.map((row) => { const w = where(row); return html`<tr>
          <td><code>${row.uid}</code></td>
          <td>${row.last_seen_age != null ? `${fmtAge(row.last_seen_age)} ago` : "—"}</td>
          <td>${w.room || "—"}</td>
          <td class="small">${w.proxy || html`<span class="muted">only unplaced proxies hear it</span>`}${w.unplaced && w.proxy ? html` <span class="muted">(+${w.unplaced} unplaced and ignored)</span>` : nothing}</td>
          <td>${row.tile_id ? html`<b>${thingName(this.data, row.tile_id)}</b>` : html`<div class="row">
            ${uiSelect({ label: "", value: this._bindPick[row.uid] || "", options, onChange: (v) => { this._bindPick = { ...this._bindPick, [row.uid]: v }; }, style: "min-width: 200px" })}
            ${uiButton({ label: "Bind", kind: "primary", disabled: !this._bindPick[row.uid], onClick: () => this._bindTile(row.uid) })}</div>`}</td>
          <td class="small muted">${row.addresses?.length || 0} address${row.addresses?.length === 1 ? "" : "es"}</td>
        </tr>`; })}
      </table></div>`;
  }

  static styles = [sharedStyles, widgetStyles, css`
    .hrow { display: flex; align-items: center; gap: 10px; padding: 6px 0; }
    .hrow .grow { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .hrow > .icon { margin: 0 3px; }
    .household h4 { margin: 14px 0 2px; }
    .household h4 ~ .hrow, .person { border-top: 1px solid var(--divider-color); }
    .owned { padding-left: 38px; }
    .nearby { display: grid; gap: 6px; }
    button.near { display: flex; align-items: center; justify-content: space-between; gap: 10px; text-align: left; padding: 8px 12px; border: 1px solid var(--divider-color); border-radius: 10px; background: var(--card-background-color); color: inherit; font: inherit; cursor: pointer; min-width: 0; overflow-wrap: anywhere; }
    button.near.on { ${pickedStyle} }
    button.near ha-icon { color: var(--primary-color); flex: none; }
    .classes.kind { grid-template-columns: repeat(3, 1fr); }
    h3 .grow { flex: 1; }
    th button.sort { all: unset; cursor: pointer; font: inherit; color: inherit; }
    th button.sort:hover, th[aria-sort="ascending"] button.sort, th[aria-sort="descending"] button.sort { color: var(--primary-text-color); }
    @media (pointer: coarse), (max-width: 720px) { th button.sort { display: inline-block; min-height: 44px; } }
    th button.sort:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 2px; }
    h3 { display: flex; align-items: center; gap: 8px; }
    :host { display: block; overflow: auto; position: relative; }
    .cols { grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); }
    @media (max-width: 720px) { .cols { grid-template-columns: 1fr; } .row > ha-textfield, .row > ha-input, .row > ha-select, .row > .chips, .row > label.field { width: 100% !important; min-width: 0 !important; box-sizing: border-box; } .card { min-width: 0; overflow-x: hidden; } }
    .card.wide { grid-column: 1 / -1; }
    table.compact th, table.compact td { padding: 5px 8px; }
    .icon { width: 28px; height: 28px; object-fit: contain; flex: none; color: var(--secondary-text-color); --mdc-icon-size: 26px; }
    a.name { font-weight: 600; color: var(--primary-text-color); text-decoration: none; border-bottom: 1px dotted var(--secondary-text-color); }
    a.name:hover { color: var(--primary-color); border-bottom-color: var(--primary-color); }
    @media (pointer: coarse) { a.name { display: inline-block; padding: 6px 0; } }
    /* A household row is one button: tap or Enter opens its dialog. */
    button.hrow.thing { width: 100%; min-height: 48px; border: 0; border-radius: 0; background: none; text-align: start; font: inherit; color: inherit; }
    .household h4 ~ button.hrow.thing { border-top: 1px solid var(--divider-color); }
    button.hrow.thing:hover { background: var(--secondary-background-color, rgba(0,0,0,0.06)); }
    button.hrow.thing:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: -2px; }
    button.hrow.thing .go { color: var(--secondary-text-color); flex: none; }
    .named { display: flex; flex-direction: column; gap: 2px; }
    .row.stop { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--divider-color); }
    /* The pinned column held a long id on one line and took the whole screen,
       leaving a letter's width of the next column: here it wraps instead. */
    @media (max-width: 720px) { .wrap td:first-child { min-width: 150px; max-width: 46vw; overflow-wrap: anywhere; } }
    details.heard > summary { cursor: pointer; } details.heard > summary h3 { display: inline-flex; margin: 0; }
    .ponly { display: none; }
    /* p-N: column N is left out on a phone (it is in the dialog, or only detail). */
    @media (max-width: 720px) { .p-2 tr > :nth-child(2):not([colspan]), .p-4 tr > :nth-child(4), .p-5 tr > :nth-child(5), .p-6 tr > :nth-child(6) { display: none; } .dialog h3 { overflow-wrap: anywhere; flex-wrap: wrap; } .dialog h3 span { flex-basis: 100%; } .ponly { display: inline; } }
    /* stack: on a phone each row is a block, its cells one under another; act puts the last cell (the action) at the right. */
    @media (max-width: 720px) {
      .stack, .stack tbody { display: block; } .stack th { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }   /* off screen, still read out */
      .stack tr:first-child { border: 0; padding: 0; }
      .stack tr { display: grid; grid-template-columns: minmax(0, 1fr) auto; border-top: 1px solid var(--divider-color); padding: 6px 0; }
      .stack td { display: block; grid-column: 1; border: 0; }
      .wrap .stack td:first-child { min-width: 0; max-width: none; position: static; background: none; box-shadow: none; border-right: 0; }
      .stack.act td:last-child:not(:first-child) { grid-column: 2; grid-row: 1 / span 3; align-self: center; }
      /* sortable: the header row stays, as a row of sort buttons */
      .stack.sortable tr:first-child { display: flex; flex-wrap: wrap; gap: 4px 16px; padding-bottom: 6px; }
      .stack.sortable tr:first-child th { position: static; width: auto; height: auto; overflow: visible; clip-path: none; }
    }
    td.actions { white-space: nowrap; }
    button.iconbtn.danger { color: var(--error-color, #b00020); border-color: transparent; }
    button.iconbtn.danger:hover { border-color: var(--error-color, #b00020); }
    .icon.round { border-radius: 50%; object-fit: cover; }
    .row.colour { align-items: center; gap: 6px; }
    .swatch { width: 22px; height: 22px; border-radius: 50%; border: 2px solid transparent; padding: 0; cursor: pointer; }
    .swatch.on { border-color: var(--primary-text-color); box-shadow: 0 0 0 1px #fff inset; }
    .row.colour input[type=color] { width: 34px; height: 26px; border: 0; padding: 0; background: none; cursor: pointer; }
    .avatar-preview { width: 32px; height: 32px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; overflow: hidden; color: #fff; border: 2px solid #fff; box-shadow: 0 0 0 1px rgba(0,0,0,0.15); --mdc-icon-size: 20px; }
    .avatar-preview img { width: 100%; height: 100%; object-fit: cover; }
    .avatar-preview .initials { font-size: 11px; font-weight: 700; }
    .cropper canvas { display: block; border-radius: 8px; touch-action: none; cursor: grab; max-width: 100%; }
    .cropper input[type=range] { flex: 1; min-width: 100px; }
    .modal { position: fixed; inset: 0; background: rgba(0,0,0,0.45); display: flex; align-items: center; justify-content: center; z-index: 20; padding: 16px; }
    .dialog { width: min(640px, 100%); max-height: 90vh; overflow: auto; }
    .dialog.wide { width: min(820px, 100%); }
    .row.end { justify-content: flex-end; margin-top: 12px; }
    /* The guided add scrolls on a phone; its buttons stay in reach. */
    .dialog.add .row.end { position: sticky; bottom: -12px; margin-bottom: -12px; padding: 8px 0 12px; background: var(--card-background-color); }
    .classes { display: grid; grid-template-columns: repeat(auto-fill, minmax(88px, 1fr)); gap: 6px; margin: 4px 0 10px; }
    button.cls { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 8px 4px; font-size: 11px; line-height: 1.1; }
    button.cls ha-icon { --mdc-icon-size: 26px; }
    button.cls.on { ${pickedStyle} }
    .initials { font-weight: 700; font-size: 16px; line-height: 26px; }
    ol.steps { padding-left: 20px; margin: 4px 0 10px; }
    ol.steps li { margin: 6px 0; font-size: 13px; }
    ul.errors { color: var(--error-color, #b00020); font-size: 13px; margin: 6px 0; padding-left: 20px; }
    details { margin-top: 8px; }
    summary { cursor: pointer; }
  `];
}

if (!customElements.get("pitterpatter-devices")) customElements.define("pitterpatter-devices", PitterPatterDevices);

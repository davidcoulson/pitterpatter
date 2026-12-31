/**
 * PitterPatter feedback card for Lovelace: what each floor model says of a person, a pet or a thing, and a tap on the right one.
 *
 *   type: custom:pitterpatter-feedback-card
 *   things: [person.alex, fry_tag]     # persons, or things as PitterPatter names them
 *   classes: [cat, dog]                # and every thing of these classes that has been heard
 *   disagreeing: true                  # start with only the things whose models disagree
 *
 * No resource to add: PitterPatter has the frontend load it (_load_feedback_card in __init__.py). As that is on every page, this
 * file imports little, and the rest when a card is drawn. See docs/recipes.md.
 */
import { LitElement, html, css, nothing, repeat } from "./lit.js";
import { answers, answerMessage, noneMessage, placeText, tallyLine, ago, shownGroups, emptyText, deviceName, who } from "./pitterpatter-feedback.js";
import { forwardHaContext, loadHaEditors } from "./pitterpatter-ha-editors.js";
import { sortFloors } from "./pitterpatter-floors.js";
import { said } from "./pitterpatter-addons.js";

const EVERY_MS = 5000;
const list = (v) => (Array.isArray(v) ? v : v ? [v] : []).map(String);

class PitterPatterFeedbackCard extends LitElement {
  static properties = {
    hass: { attribute: false }, _config: { state: true }, _data: { state: true }, _error: { state: true }, _busy: { state: true },
    _picking: { state: true },   // "None of them" was tapped: {row: as it was then, floor, room}
    _kept: { state: true },      // the last answer: {id, text}
    _ui: { state: true }, _search: { state: true }, _disagreeing: { state: true },
  };

  static getConfigElement() { return document.createElement("pitterpatter-feedback-card-editor"); }
  static getStubConfig() { return { classes: ["cat", "dog", "phone"] }; }

  setConfig(config) {
    this._config = { ...config, things: list(config?.things), classes: list(config?.classes) };
    this._data = this._picking = this._kept = this._error = null;
    this._search = "";
    this._disagreeing = !!config?.disagreeing;
    this._drop();
    if (this.hass) this._load();
  }

  /** A reading under way is not drawn when it comes: it is about something else, or from before what was just said. */
  _drop() { this._asked = (this._asked || 0) + 1; }

  getCardSize() { return 1 + (this._data?.rows.length || 1); }

  connectedCallback() {
    super.connectedCallback();
    this._tick = setInterval(() => { if (document.visibilityState !== "hidden") this._load(); }, EVERY_MS);
    if (this.hass) this._load();
    import("./pitterpatter-ui.js").then((ui) => { this._ui = ui; }, () => {});   // the classes' icons
  }
  disconnectedCallback() { super.disconnectedCallback(); clearInterval(this._tick); this._drop(); }

  // hass changes many times a second and nothing drawn here is a state.
  shouldUpdate(changed) {
    if (!changed.has("hass") || changed.size > 1) return true;
    return !changed.get("hass") || this._isAdmin(changed.get("hass")) !== this._isAdmin(this.hass);
  }
  updated(changed) { if (changed.has("hass") && !changed.get("hass")) this._load(); }

  _isAdmin(hass) { return hass?.user?.is_admin === true; }

  async _load() {
    const { things, classes } = this._config || {}, asked = this._asked;
    if (!this.hass || this._loading === asked || !(things?.length || classes?.length)) return;
    this._loading = asked;
    try {
      const data = await this.hass.callWS({ type: "pitterpatter/feedback/get", things, classes });
      if (asked !== this._asked) return;
      this._data = data;
      this._offline = false;
      if (this._picking && !data.rows.some((r) => r.thing === this._picking.row.thing)) this._picking = null;
    } catch (e) {
      if (asked === this._asked) { this._offline = said(e); this.requestUpdate(); }
    } finally {
      if (this._loading === asked) this._loading = null;
    }
  }

  async _send(message, then) {
    if (this._busy) return;
    const config = this._config;
    this._busy = true;
    this._error = null;
    try {
      const got = await this.hass.callWS(message);
      if (config !== this._config) return;
      if (this._data) this._data = { ...this._data, tally: got.tally };
      then(got);
      this._drop();
      this._load();
    } catch (e) {
      if (config !== this._config) return;
      this._error = said(e);
      if (e?.code === "not_kept") this._kept = null;   // taken back, or answered again, on another page
    } finally {
      this._busy = false;
    }
  }

  _answer(row, message) {
    this._send(message, (got) => {
      this._kept = { id: got.id, text: `${who(row)}: ${placeText(message.truth)}` };
      this._picking = null;
    });
  }

  _undo() { this._send({ type: "pitterpatter/feedback/undo", answer: this._kept.id }, () => { this._kept = null; }); }

  _face(row) {
    let src = null;
    try { src = row.picture && this.hass.hassUrl(row.picture); } catch (e) { /* a malformed picture URL: the icon instead */ }
    return src ? html`<img class="face" src=${src} alt="">`
      : html`<span class="face"><ha-icon icon=${this._ui?.classIcon(row.class) || "mdi:map-marker"}></ha-icon></span>`;
  }

  _row({ lines }) {
    const [first] = lines;
    return html`<li class=${lines.some((r) => r.fresh) ? "" : "old"}>
      ${this._face(first)}
      <div class="what">
        ${first.via ? html`<div class="name">${first.name}</div>` : nothing}
        ${repeat(lines, (row) => row.thing, (row) => this._line(row))}
      </div></li>`;
  }

  _line(now) {
    // While a place is chosen the line stays as it was when none of its answers was right.
    const picking = this._picking && this._picking.row.thing === now.thing ? this._picking : null;
    const row = picking ? picking.row : now, name = who(row);
    const can = this._isAdmin(this.hass) && row.fresh, said = answers(row.said, row.model);
    return html`<div class="line ${row.fresh ? "" : "old"}">
        <div class=${row.via ? "device" : "name"}>${row.via ? deviceName(row) : row.name}
          ${now.speaks ? html`<span class="muted">speaks for ${row.name}</span>` : nothing}
          ${row.fresh ? nothing : html`<span class="muted">${row.word}${row.thing == null ? "" : row.age == null ? " yet" : ` for ${ago(row.age)}`}</span>`}</div>
        <div class="answers">
          ${repeat(said, (a) => JSON.stringify(a.place), (a) => (can
            ? html`<button ?disabled=${this._busy || !!picking} @click=${() => this._answer(row, answerMessage(row, a.place))} aria-label="${name} is in ${a.label}, as ${a.models} says">${a.label}<small>${a.models}</small></button>`
            : html`<span class="said">${a.label}<small>${a.models}</small></span>`))}
          ${can && said.length ? html`<button class="none" aria-label="None of them, for ${name}" aria-expanded=${picking ? "true" : "false"} ?disabled=${this._busy}
            @click=${() => { this._picking = picking ? null : { row, floor: "", room: "" }; }}>None of them</button>` : nothing}
        </div>
        ${picking ? this._picker(picking) : nothing}</div>`;
  }

  _filters() {
    return html`<div class="filters">
      <input type="search" aria-label="Search by name" placeholder="Search" .value=${this._search} @input=${(e) => { this._search = e.target.value; }}>
      <label><input type="checkbox" .checked=${this._disagreeing} @change=${(e) => { this._disagreeing = e.target.checked; }}> Disagreeing only</label></div>`;
  }

  _list(rows) {
    const shown = shownGroups(rows, { search: this._search, disagreeing: this._disagreeing, picking: this._picking?.row.thing });
    // By thing, not by place: a row that moves up must not take the tap meant for the one that was there.
    return shown.length ? html`<ul>${repeat(shown, (group) => group.key, (group) => this._row(group))}</ul>` : html`<p class="muted" role="status">${emptyText(this._search, this._disagreeing)}</p>`;
  }

  _picker(p) {
    const floors = sortFloors(this._data.floors), rooms = floors.find((f) => f.name === p.floor)?.rooms || [];
    return html`<div class="pick">
      <select aria-label="${who(p.row)}: floor" @change=${(e) => { this._picking = { ...p, floor: e.target.value, room: "" }; }}>
        <option value="" .selected=${!p.floor}>I don't know where</option>
        ${floors.map((f) => html`<option value=${f.name} .selected=${p.floor === f.name}>${f.name}</option>`)}
        <option value="Outside" .selected=${p.floor === "Outside"}>Outside</option></select>
      ${rooms.length ? html`<select aria-label="${who(p.row)}: room" @change=${(e) => { this._picking = { ...p, room: e.target.value }; }}>
        <option value="" .selected=${!p.room}>I don't know which room</option>
        ${rooms.map((r) => html`<option value=${r} .selected=${p.room === r}>${r}</option>`)}</select>` : nothing}
      <button ?disabled=${this._busy} @click=${() => this._answer(p.row, noneMessage(p.row, p.floor, p.room))}>Save</button>
      <button class="none" @click=${() => { this._picking = null; }}>Cancel</button></div>`;
  }

  render() {
    if (!this._config) return nothing;
    const { things, classes } = this._config, rows = this._data?.rows || [], admin = this._isAdmin(this.hass);
    return html`<ha-card>
      <h3>${admin ? "Where is it really?" : "What each model says"}</h3>
      ${!things.length && !classes.length ? html`<p class="muted">Choose things or classes for this card.</p>`
        : this._offline ? html`<p class="muted" role="alert">${this._offline}</p>`
        : !this._data ? html`<p class="muted">Loading…</p>`
        : !rows.length ? html`<p class="muted">None of these has been heard since PitterPatter started.</p>`
        : html`${this._filters()}${this._list(rows)}`}
      <div role="status">${this._kept ? html`<p class="kept">Saved. ${this._kept.text}
        <button class="none" ?disabled=${this._busy} @click=${this._undo}>Undo</button></p>` : nothing}</div>
      ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
      ${this._data && tallyLine(this._data.tally) ? html`<p class="muted tally">${tallyLine(this._data.tally)}</p>` : nothing}
    </ha-card>`;
  }

  static styles = css`
    :host { display: block; }
    ha-card { padding: 12px 16px; }
    h3 { margin: 0 0 8px; font-size: 16px; font-weight: 500; }
    ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; }
    li { display: flex; gap: 10px; align-items: flex-start; }
    .old .answers, li.old .face { opacity: 0.55; }
    .face { width: 36px; height: 36px; flex: none; border-radius: 50%; object-fit: cover; display: grid; place-items: center;
      background: var(--secondary-background-color); color: var(--secondary-text-color); --mdc-icon-size: 20px; }
    .what { flex: 1; min-width: 0; }
    .name { font-weight: 500; margin-bottom: 4px; overflow-wrap: anywhere; }
    .device { font-size: 14px; margin-bottom: 4px; overflow-wrap: anywhere; }
    .line + .line { margin-top: 10px; }
    .answers, .pick { display: flex; flex-wrap: wrap; gap: 8px; }
    .pick { margin-top: 8px; }
    button, .said, select { font: inherit; font-size: 14px; min-height: 40px; padding: 4px 12px; border-radius: 10px; box-sizing: border-box; max-width: 100%;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); text-align: left; }
    /* 16px: an iPhone zooms the page in on a smaller field. */
    select, .filters input { font-size: 16px; }
    .filters { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; margin-bottom: 12px; }
    .filters input[type=search] { flex: 1 1 140px; min-width: 0; min-height: 40px; padding: 4px 12px; border-radius: 10px; box-sizing: border-box;
      font-family: inherit; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .filters label { display: flex; align-items: center; gap: 8px; min-height: 40px; cursor: pointer; }
    .filters input[type=checkbox] { width: 18px; height: 18px; margin: 0; accent-color: var(--primary-color); }
    button { cursor: pointer; }
    button:hover:not([disabled]) { border-color: var(--primary-color); }
    button:focus-visible, select:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    button[disabled] { opacity: 0.55; cursor: default; }
    .none { border-color: transparent; background: none; color: var(--secondary-text-color); }
    small { display: block; font-size: 12px; color: var(--secondary-text-color); }
    p { margin: 10px 0 0; } .kept .none { min-height: 32px; color: var(--primary-color); }
    .muted { color: var(--secondary-text-color); font-weight: 400; font-size: 13px; }
    .tally { font-size: 12px; }
    .error { color: var(--error-color); }
  `;
}

class PitterPatterFeedbackCardEditor extends LitElement {
  static properties = { hass: { attribute: false }, _config: { state: true }, _ready: { state: true } };

  constructor() { super(); forwardHaContext(this); }

  setConfig(config) { this._config = config; }

  connectedCallback() { super.connectedCallback(); this._open(); }

  async _open() {
    const [ui] = await Promise.all([import("./pitterpatter-ui.js"), loadHaEditors()]);
    this._classes = ui.THING_CLASSES.filter(([value]) => value).map(([value, label]) => ({ value, label }));
    this._layout = await this.hass?.callWS({ type: "pitterpatter/layout/get" }).catch(() => null);
    this._ready = true;
  }

  /** Not for every state in the house: the lists are long. */
  shouldUpdate(changed) {
    return changed.size > 1 || !changed.has("hass") || !changed.get("hass");
  }

  _things() {
    const { entities = [], names = {} } = this._layout || {}, layout = this._layout?.layout || {}, chosen = list(this._config.things);
    const label = (id) => (id.startsWith("person.") ? this.hass.states[id]?.attributes.friendly_name : names[id]) || id;
    const persons = [...new Set(Object.values(layout.thing_owners || {}).filter((p) => String(p).startsWith("person.")))].sort((a, b) => label(a).localeCompare(label(b)));
    const things = [...new Set([...entities, ...chosen.filter((id) => !persons.includes(id))])].sort((a, b) => label(a).localeCompare(label(b)));
    return [...persons, ...things].map((value) => ({ value, label: label(value) }));
  }

  _changed(e) {
    e.stopPropagation();
    const config = { ...this._config, ...e.detail.value };
    for (const k of ["things", "classes"]) if (!config[k]?.length) delete config[k];
    if (!config.disagreeing) delete config.disagreeing;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    if (!this._ready) return html`<div class="wait">Loading…</div>`;
    const select = (options) => ({ select: { multiple: true, mode: "dropdown", options } });
    return html`<ha-form .hass=${this.hass} .data=${{ things: list(this._config.things), classes: list(this._config.classes), disagreeing: !!this._config.disagreeing }}
      .schema=${[{ name: "things", selector: select(this._things()) }, { name: "classes", selector: select(this._classes) }, { name: "disagreeing", selector: { boolean: {} } }]}
      .computeLabel=${(s) => ({ things: "People, pets and things", classes: "Every thing of these classes", disagreeing: "Start with only those whose models disagree" })[s.name]} @value-changed=${this._changed}></ha-form>`;
  }

  static styles = css`.wait { padding: 16px; color: var(--secondary-text-color); }`;
}

if (!customElements.get("pitterpatter-feedback-card")) {
  customElements.define("pitterpatter-feedback-card", PitterPatterFeedbackCard);
  customElements.define("pitterpatter-feedback-card-editor", PitterPatterFeedbackCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "pitterpatter-feedback-card", name: "PitterPatter Feedback", description: "What each floor model says, and a tap on the one that is right.", preview: true, documentationURL: "https://github.com/davidcoulson/pitterpatter" });
}

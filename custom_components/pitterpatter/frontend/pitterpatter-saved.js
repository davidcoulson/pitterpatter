// What was saved under the old name, Sextant, read under the new one.

// The browser's own choices (the map's look, auto-save, panel heights ...): copied once, never over a newer choice. The
// old keys stay for a browser that goes back. `storage` is asked for inside the try: some browsers throw on the access.
export function carryOverSaved(storage = () => globalThis.localStorage) {
  try {
    const s = storage();
    if (s.getItem("pitterpatter.carriedOver") !== null) return;   // once: a choice reset later must not come back
    const old = [];
    for (let i = 0; i < s.length; i += 1) if (s.key(i)?.startsWith("sextant.")) old.push(s.key(i));
    for (const key of old) {
      const now = `pitterpatter.${key.slice("sextant.".length)}`;
      if (s.getItem(now) === null) s.setItem(now, s.getItem(key));
    }
    s.setItem("pitterpatter.carriedOver", "1");
  } catch { /* no storage, or it is blocked: nothing to carry over */ }
}

/** Expert mode, kept per Home Assistant user: the old name's choice counts until one is made under the new. */
export async function expertFrom(hass) {
  try {
    const saved = async (key) => (await hass.callWS({ type: "frontend/get_user_data", key }))?.value;
    return ((await saved("pitterpatter.expert")) ?? (await saved("sextant.expert"))) === true;
  } catch { return false; }
}

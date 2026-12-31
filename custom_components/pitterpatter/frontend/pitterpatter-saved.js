// What this browser saved under the old name, Sextant (the Expert switch, the map's look, auto-save ...), read under
// the new one. Copied, never over a newer choice; the old keys stay for a browser that goes back.
export function carryOverSaved(storage) {
  try {
    const old = [];
    for (let i = 0; i < storage.length; i += 1) if (storage.key(i)?.startsWith("sextant.")) old.push(storage.key(i));
    for (const key of old) {
      const now = `pitterpatter.${key.slice("sextant.".length)}`;
      if (storage.getItem(now) === null) storage.setItem(now, storage.getItem(key));
    }
  } catch { /* no storage, or it is blocked: nothing to carry over */ }
}

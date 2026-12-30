// Light, dark, or whatever the computer is set to. The choice is kept in this browser; a line in
// the page's head puts it on before the first paint, so nothing flashes.

export const THEMES = [['', 'Match system'], ['light', 'Light'], ['dark', 'Dark']];
export const BACKDROPS = [['', 'Match the studio'], ['dark', 'Dark'], ['mid', 'Grey'], ['light', 'Light']];

const read = (key, storage) => { try { return storage?.getItem(key) || ''; } catch { return ''; } };
const write = (key, value, storage) => { try { if (value) storage?.setItem(key, value); else storage?.removeItem(key); } catch { /* blocked: it lasts until the page closes */ } };
const known = (list, value) => (list.some(([id]) => id === value) ? value : '');

export function savedTheme(storage = globalThis.localStorage) {
  return known(THEMES, read('theme', storage));
}

export function setTheme(value, { root = document.documentElement, storage = globalThis.localStorage } = {}) {
  const theme = known(THEMES, value);
  if (theme) root.dataset.theme = theme; else delete root.dataset.theme;
  write('theme', theme, storage);
  return theme;
}

/** What is behind the model: remembered on its own, because judging a dark model wants a light
 *  ground whatever the rest of the studio looks like. */
export function savedBackdrop(storage = globalThis.localStorage) {
  return known(BACKDROPS, read('backdrop', storage));
}

export function setBackdrop(stage, value, storage = globalThis.localStorage) {
  const backdrop = known(BACKDROPS, value);
  if (backdrop) stage.dataset.backdrop = backdrop; else delete stage.dataset.backdrop;
  write('backdrop', backdrop, storage);
  return backdrop;
}

/** The next backdrop when its button is pressed, in the order above. */
export function nextBackdrop(current) {
  const ids = BACKDROPS.map(([id]) => id);
  return ids[(ids.indexOf(known(BACKDROPS, current)) + 1) % ids.length];
}

export const backdropLabel = (value) => BACKDROPS.find(([id]) => id === known(BACKDROPS, value))[1];

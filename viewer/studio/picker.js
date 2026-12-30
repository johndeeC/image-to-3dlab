// "Pick one from your Library": pictures in a grid, with a search, over whatever is open. Create
// uses it to start from a picture you have; a canvas box uses it for a picture or a 3D model.

import { esc } from './html.js';

/** The Library's pictures, newest first, each once however many versions share it. Every word
 *  of `query` must be in the name. */
export function pictureChoices(assets, query = '') {
  const words = String(query).toLowerCase().split(/\s+/).filter(Boolean), seen = new Set();
  return (assets || []).filter((asset) => {
    if (!asset.picture || asset.hidden || seen.has(asset.picture)) return false;
    if (!words.every((word) => String(asset.name || '').toLowerCase().includes(word))) return false;
    seen.add(asset.picture);
    return true;
  });
}

/** A grid of choices, each { id, name, note, picture } or { ..., model } for one drawn here. */
export function choicesHtml(list, selected = null, limit = 150) {
  if (!list.length) return '<p class="nothing">Nothing matches.</p>';
  return `<ul class="cards small">${list.slice(0, limit).map((one) => `<li><button type="button" class="card" data-pick="${esc(one.id)}" aria-pressed="${one.id === selected}">
      <span class="thumb">${one.picture ? `<img src="/api/thumb?size=384&amp;path=${encodeURIComponent(one.picture)}" alt="" loading="lazy">`
        : `<img class="mark" data-kit-file="${esc(one.model)}" src="./studio/mark.svg" alt="">`}</span><span class="nm">${esc(one.name)}</span>${one.note ? `<span class="st"><span>${esc(one.note)}</span></span>` : ''}</button></li>`).join('')}</ul>`;
}

/** Ask for one of `list(query)`. Answers its id, or null when they close it. `thumb(img, file)`
 *  draws the ones that are 3D models. */
export function openPicker({ title, empty, list, selected = null, thumb = null }) {
  return new Promise((resolve) => {
    const box = document.createElement('dialog');
    box.className = 'ask picker';
    box.setAttribute('aria-label', title);
    const any = list('').length > 0;
    box.innerHTML = `<header class="place-head"><h2>${esc(title)}</h2><span class="grow"></span><button type="button" class="ghost" data-close>Close</button></header>
      ${any ? '<div class="picker-find"><input type="search" placeholder="Search by name" aria-label="Search your Library" autocomplete="off"></div>' : ''}
      <div class="scroll" data-list>${any ? '' : `<p class="nothing">${esc(empty)}</p>`}</div>`;
    let picked = null;
    const search = box.querySelector('input'), grid = box.querySelector('[data-list]');
    const draw = () => {
      grid.innerHTML = choicesHtml(list(search.value), selected);
      if (thumb) grid.querySelectorAll('[data-kit-file]').forEach((image) => thumb(image, image.dataset.kitFile));
    };
    search?.addEventListener('input', draw);
    if (any) draw();
    box.addEventListener('click', (event) => {
      const card = event.target.closest('[data-pick]');
      if (card) picked = card.dataset.pick;
      if (card || event.target === box || event.target.closest('[data-close]')) box.close();
    });
    box.addEventListener('close', () => { box.remove(); resolve(picked); });
    document.body.append(box);
    box.showModal();
  });
}

/** Ask for one of the Library's pictures. Answers the asset, or null. */
export async function pickFromLibrary({ assets, selected = null }) {
  const id = await openPicker({ title: 'Pick a picture', selected, empty: 'No pictures in your Library yet. Start from an idea to make one.',
    list: (query) => pictureChoices(assets, query) });
  return assets.find((asset) => asset.id === id) ?? null;
}

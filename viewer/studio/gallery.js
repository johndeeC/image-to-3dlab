// The Library as a gallery: one card for each thing you made, whatever its number of versions.
// Markup only (strings in, strings out), so Node tests import this exact file; app.js puts it on
// the page and answers the clicks.

import { esc, icon } from './html.js';
import { STEPS, stepCount, stepDone, statusText } from './library.js';
import { runLine, runSteps } from './run-words.js';

const LOGO = './studio/mark.svg';
const KIND_ICON = { character: 'character', prop: 'prop', 'prop set': 'prop', model: 'prop', picture: 'picture' };

/** A card's picture: a small copy the server makes, or a render of the model when it has none. */
export function cardThumb(asset) {
  return asset?.picture
    ? `<img src="/api/thumb?size=384&amp;path=${encodeURIComponent(asset.picture)}" alt="" loading="lazy" decoding="async">`
    : `<img class="mark" ${asset ? `data-thumb-id="${esc(asset.id)}" ` : ''}src="${LOGO}" alt="">`;
}

/** Five small dots: how far along it is. The words beside them say the same. */
export function pips(asset) {
  return `<span class="pips" aria-hidden="true">${STEPS.slice(0, stepCount(asset))
    .map((step) => `<i class="${stepDone(asset, step.id) ? 'done' : ''}"></i>`).join('')}</span>`;
}

/** One family: the version marked main, else the newest, and how many there are. */
export function familyCard({ shown, members }, { currentId = null } = {}) {
  const many = members.length > 1;
  return `<li><a class="card${shown.hidden ? ' is-hidden' : ''}" href="#asset=${esc(shown.id)}" data-id="${esc(shown.id)}"${shown.id === currentId ? ' data-last' : ''}>
      <span class="thumb">${cardThumb(shown)}
        ${shown.main ? `<span class="badge star">${icon('star', 's')}<span class="vh">Main version</span></span>` : ''}
        ${many ? `<span class="badge count">${members.length} versions</span>` : ''}</span>
      <span class="nm">${esc(shown.name)}</span>
      <span class="st">${pips(shown)}<span>${esc(statusText(shown))}</span></span></a></li>`;
}

/** What is being made right now, first in the Library until it is done. */
export function makingCard(run, url) {
  if (!run) return '';
  const line = runLine(run);
  const thumb = run.made?.picture ? `<img src="${esc(url(run.made.picture))}" alt="">` : `<img class="mark" src="${LOGO}" alt="">`;
  const dots = runSteps(run).map((step) => `<i class="${{ done: 'done', now: 'run', stopped: 'stop' }[step.state] || ''}"></i>`).join('');
  return `<li><a class="card making ${line.state}" href="#making"><span class="thumb">${thumb}</span>
      <span class="nm">${esc(run.title)}</span>
      <span class="st"><span class="pips" aria-hidden="true">${dots}</span><span>${esc(line.step)}${line.going ? ` · ${esc(line.count.toLowerCase())}` : ''}</span></span></a></li>`;
}

/** The props cut from one sheet, to pick from. Their pictures are rendered from the models. */
export function propCards(props) {
  return `<ul class="cards small prop-cards">${props.map((prop, i) => `<li><button type="button" class="card" data-prop="${i}" data-file="${esc(prop.file)}" aria-pressed="false">
      <span class="thumb"><img class="mark" data-kit-file="${esc(prop.file)}" src="${LOGO}" alt=""></span><span class="nm">${esc(prop.name.replace(/[_-]/g, ' '))}</span></button></li>`).join('')}</ul>`;
}

export function kitCard(kit, character) {
  const gear = kit.gear.length;
  return `<li><a class="card" href="#kit=${esc(kit.id)}" data-kit="${esc(kit.id)}">
      <span class="thumb">${cardThumb(character)}</span>
      <span class="nm">${esc(kit.name)}</span>
      <span class="st">${icon('kit', 's')}<span>${esc(character?.name || 'Character missing')} · ${gear} piece${gear === 1 ? '' : 's'} of gear</span></span></a></li>`;
}

/** Nothing to show: say why, and offer the one thing to do about it. */
export function emptyLibrary({ total, filter, narrowed }) {
  if (filter === 'kits' && !narrowed) return '<li class="nothing"><p>No kits yet. A kit keeps a character and its gear together: open a character and press Make gear.</p></li>';
  if (total && narrowed) return '<li class="nothing"><p>Nothing matches.</p><button type="button" class="ghost" data-clear>Show everything</button></li>';
  if (total) return `<li class="nothing"><p>${filter === 'props' ? 'No props yet.' : 'No characters yet.'}</p><a class="primary" href="#create">Create one</a></li>`;
  return '<li class="nothing"><p>Everything you make lands here. Start from an idea, a picture or a 3D model.</p><a class="primary" href="#create">Make your first</a></li>';
}

/** How many of the Filter menu's choices are on, for the number on its button. */
export function filtersOn({ stage = 'all', engine = 'all', starred = false, showHidden = false } = {}) {
  return [stage !== 'all', engine !== 'all', starred, showHidden].filter(Boolean).length;
}

/** The versions of one asset, newest first, for the picker on its page. */
export function versionItems(members, currentId, when) {
  return [...members].sort((a, b) => (b.version || 1) - (a.version || 1)).map((asset) => `<a class="item version" href="#asset=${esc(asset.id)}" ${asset.id === currentId ? 'aria-current="true"' : ''}>
      <span class="num">v${esc(asset.version || 1)}</span><span class="grow">${esc(statusText(asset))}<small>${esc(when(asset))}</small></span>${asset.main ? icon('star', 's') : ''}</a>`).join('');
}


// A kit's page: one row of steps per member (the character, then its gear), each step with its
// tries and a way to make more, and every split prop in one grid. Logic lives in kit.js; this
// file only draws it and hands clicks back to the page (app.js).

import { kitLanes, kitProps, nodeActions, stepMade, TRY_COUNTS } from './kit.js';
import { esc, icon } from './html.js';
import { ask } from './menus.js';

const STATE_WORDS = { done: '', now: 'Ready to make', later: 'After the step before' };

/** The file a step's picture comes from: the picture itself, or a model to render. */
function nodeFile(asset, stepId) {
  if (stepId === 'picture') return { picture: asset.picture };
  if (stepId === 'finished' && asset.kind === 'prop set') return { model: asset.props?.[0]?.file };
  if (stepId === 'animated') return {};
  return { model: stepMade(asset, stepId) };
}

function thumbHtml({ picture, model }, alt = '', size = 384) {
  if (picture) return `<img src="/api/thumb?size=${size}&amp;path=${encodeURIComponent(picture)}" alt="${esc(alt)}" loading="lazy">`;
  if (model) return `<img class="mark" data-kit-file="${esc(model)}" src="./studio/mark.svg" alt="${esc(alt)}">`;
  return '';
}

/** Make a step again: a menu of how many more tries. The ones there are kept. */
export function againHtml(stepId, label) {
  return `<select class="again" data-again="${esc(stepId)}" aria-label="Make ${esc(label)} again"><option value="">Make again</option>
    ${TRY_COUNTS.map((n) => `<option value="${n}">${n} more ${n === 1 ? 'try' : 'tries'}</option>`).join('')}</select>`;
}

function nodeHtml(lane, node) {
  const asset = lane.asset;
  const shown = node.state === 'done' ? thumbHtml(nodeFile(asset, node.id), node.label) : '';
  const moves = node.id === 'animated' && asset.clips?.length ? `${asset.clips.length} move${asset.clips.length === 1 ? '' : 's'}` : '';
  const actions = nodeActions(node, asset);
  const button = actions.includes('make')
    ? `<button type="button" class="ghost small" data-run="${node.id}" aria-label="Make ${esc(node.label)}">Make</button>`
    : actions.includes('try') ? againHtml(node.id, node.label) : '';
  const chosen = stepMade(asset, node.id);
  const options = node.options.length > 1 ? `<div class="options" role="group" aria-label="Which try the kit uses">${node.options.map((o, i) => `<button type="button" class="option" data-use="${esc(o.id)}" aria-pressed="${stepMade(o, node.id) === chosen}" title="Use try ${i + 1}">${thumbHtml(nodeFile(o, node.id), `Try ${i + 1}`, 128) || i + 1}</button>`).join('')}</div>` : '';
  return `<li class="kit-step ${node.state}" data-node="${node.id}">
      <h4>${esc(node.label)}</h4>
      ${shown || moves ? `<button type="button" class="shot" data-open="${node.id}" aria-label="Open ${esc(node.label)}">${shown || `<span>${icon('play')}${esc(moves)}</span>`}</button>`
        : `<span class="shot none">${esc(STATE_WORDS[node.state])}</span>`}
      ${options}${button}
    </li>`;
}

function laneHtml(lane) {
  const title = lane.missing ? 'Not in your Library any more' : esc(lane.asset.name);
  const remove = lane.role === 'gear' ? `<button type="button" class="linkish meta" data-remove="${esc(lane.id)}">Take out of the kit</button>` : '';
  return `<section class="lane" data-lane="${esc(lane.id)}">
      <div class="lane-who"><span class="meta">${lane.role === 'character' ? 'Character' : 'Gear'}</span><h3>${title}</h3>${remove}</div>
      ${lane.missing ? '<p class="hint">It was deleted. Take it out, or leave it as a reminder.</p>' : `<ol class="kit-steps">${lane.nodes.map((node) => nodeHtml(lane, node)).join('')}</ol>`}
    </section>`;
}

/**
 * Draw the page into `stage`. `on` holds the page's handlers: back(), open(asset, stepId),
 * prop(asset, index), run(asset, stepId, count), use(laneId, assetId), remove(assetId),
 * add(assetId), rename(name), drop(), makeGear(), thumb(img, file).
 * Returns { render(kit, assets, waiting) } for the page to redraw it when the Library changes.
 */
export function openKitPane({ stage, on }) {
  stage.querySelector('.sheet')?.onSheetClose?.();
  stage.querySelector('.sheet')?.remove();
  const el = document.createElement('div');
  el.className = 'sheet kit';
  el.innerHTML = `<header class="place-head kit-head"><button type="button" class="plain icon" data-back aria-label="Back to the Library">${icon('back')}</button>
      <input type="text" class="name-field" maxlength="80" aria-label="Kit name"><span class="meta" data-waiting role="status"></span><span class="grow"></span>
      <button type="button" class="ghost" data-drop>Delete kit</button><button type="button" class="primary" data-gear>Make gear</button></header>
    <div class="scroll" data-body></div>`;
  stage.appendChild(el);
  const name = el.querySelector('.name-field'), body = el.querySelector('[data-body]');
  let state = null;

  const render = (kit, assets, waiting = 0) => {
    state = { kit, assets };
    const [character, ...gear] = kitLanes(kit, assets);
    const props = kitProps(kit, assets);
    const inKit = new Set([kit.character, ...kit.gear]);
    const loose = assets.filter((a) => (a.kind === 'prop set' || a.kind === 'prop') && !inKit.has(a.id) && !a.hidden);
    if (name !== document.activeElement) name.value = kit.name;
    el.querySelector('[data-waiting]').textContent = waiting ? `${waiting} ${waiting === 1 ? 'try' : 'tries'} waiting. They run one after another.` : '';
    body.innerHTML = `<div class="lanes">${laneHtml(character)}${gear.map(laneHtml).join('')}</div>
      ${gear.length ? '' : '<p class="hint">No gear yet. Make gear draws nine things for this character and turns them into props.</p>'}
      ${loose.length ? `<label class="field kit-add">Add gear you already have<select data-add><option value="">Pick a prop or a set of nine</option>${loose.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('')}</select></label>` : ''}
      ${props.length ? `<h2>All props <span class="meta">${props.length}</span></h2>
        <ul class="cards small">${props.map((p) => `<li><button type="button" class="card" data-prop="${esc(p.setId)}" data-index="${p.index}">
          <span class="thumb">${thumbHtml({ model: p.file })}</span><span class="nm">${esc(p.name)}</span><span class="st"><span>${esc(p.set)}</span></span></button></li>`).join('')}</ul>` : ''}`;
    body.querySelectorAll('[data-kit-file]').forEach((image) => on.thumb(image, image.dataset.kitFile));
  };

  const assetOf = (id) => state.assets.find((a) => a.id === id);
  el.addEventListener('click', async (event) => {
    const t = event.target.closest('button');
    if (!t || !state) return;
    const lane = t.closest('[data-lane]')?.dataset.lane;
    if (t.dataset.back !== undefined) on.back();
    else if (t.dataset.gear !== undefined) on.makeGear();
    else if (t.dataset.open) on.open(assetOf(lane), t.dataset.open);
    else if (t.dataset.prop) on.prop(assetOf(t.dataset.prop), Number(t.dataset.index));
    else if (t.dataset.run) on.run(assetOf(lane), t.dataset.run, 1);
    else if (t.dataset.use && t.getAttribute('aria-pressed') !== 'true') on.use(lane, t.dataset.use);
    else if (t.dataset.remove) on.remove(t.dataset.remove);
    else if (t.dataset.drop !== undefined) {
      if (await ask({ title: `Delete ${state.kit.name}?`, text: 'Only the grouping goes. The character and its gear stay in your Library.', yes: 'Delete kit', danger: true })) on.drop();
    }
  });
  el.addEventListener('change', (event) => {
    const { target } = event;
    if (target.matches('[data-add]') && target.value) on.add(target.value);
    if (target.matches('[data-again]') && target.value) {
      const count = Number(target.value);
      target.value = '';
      on.run(assetOf(target.closest('[data-lane]').dataset.lane), target.dataset.again, count);
    }
    if (target === name) on.rename(name.value);
  });
  name.addEventListener('keydown', (event) => { if (event.key === 'Enter') name.blur(); });
  return { render, element: el };
}

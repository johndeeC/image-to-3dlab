// The canvas pane: boxes on a board you can zoom and pan, joined by lines; Run all, or run one
// box. Everything that decides something lives in the canvas*.js modules (Node-tested); this file
// turns events into those calls and patches the boxes by id. The runs happen on the server
// (/api/graphs, docs/canvas.md).

import { NODES, NODE_W, PORT_Y, newGraph, addNode, removeNodes, moveNodes, setSetting, connect, canConnect, removeEdge,
  edgePath, starter, nodeState, runningNode, takersOf, addConnected, connectSelected, group, ungroup, renameGroup,
  groupBounds, pickResult, downstreamOf, isChoice, edgeFile, useResult, addFromResult, tileFace, tagText,
  optionTiles, makeRoom, curve, OPTION_W, OPTION_OFFSET, redoChoices, mergeRun, finishRun, runBanner, lineStarts, queuedBoxes, downloads } from './canvas.js';
import { openPeek } from './canvas-peek.js';
import { libraryChoices, assetIdsFor } from './canvas-library.js';
import { identity, screenToBoard, zoomAt, zoomTo, zoomStep, panBy, wheelFactor, wheelIntent, pinch, reveal, fitAll, zoomPercent, rememberView, recallView, placeTip } from './canvas-view.js';
import { nodesInRect, toggle, addAll, keepExisting } from './canvas-select.js';
import { createHistory, record, undo, redo } from './canvas-history.js';
import { copyNodes, pasteNodes } from './canvas-clip.js';
import { tidy } from './canvas-layout.js';
import { SHORTCUTS, actionFor } from './canvas-keys.js';
import { FIELDS, NOTED, defaultsFor, readField, toggleValue, fieldNote } from './canvas-settings.js';
import { esc, icon } from './html.js';
import { ask, attachMenu } from './menus.js';
import { openPicker } from './picker.js';

const STATE_WORDS = { done: 'Done', error: 'Stopped', skipped: 'Skipped', cancelled: 'Cancelled', waiting: 'Waiting' };
const PICTURE = /\.(png|jpe?g|webp)$/i;
const STARTERS = [['character', 'Moving character', 'Picture, 3D model, Finish, Rig and a move.'],
  ['sheet', 'Nine props', 'A sheet of nine, cut into nine game-ready props.'],
  ['parts', 'Pick out parts', 'One picture, each part you name redrawn on its own, then a 3D model of each.'],
  ['compare', 'Two engines', 'One picture, built by two engines side by side.']];
let clipboard = null;   // kept while the studio is open, so a copy survives closing the canvas

async function json(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(payload.error || `the server answered ${response.status}`);
    error.stale = !!payload.stale;
    throw error;
  }
  return payload;
}
const post = (fetchImpl, url, body) => fetchImpl(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });

/**
 * Draw the canvas into `stage`, on the board `openId` if it is given. `tools` holds the ready 3D
 * engines, the moves and the picture engines; `on` holds the page's handlers: open(file) answers
 * false when there is nothing to open, thumb(img, file), name(id) when another board is shown,
 * ran() once a run ends.
 */
export function openCanvasPane({ stage, tools, on, openId = null, fetchImpl = fetch, interval = 1500 }) {
  stage.querySelector('.sheet')?.onSheetClose?.();
  stage.querySelector('.sheet')?.remove();
  const el = document.createElement('div');
  el.className = 'sheet canvas-sheet';
  stage.appendChild(el);
  let graph = newGraph(), saved = [], view = identity(), selection = [], history = createHistory();
  let run = null, chain = null, timer = null, saveTimer = null, saving = Promise.resolve();
  let elsewhere = null, watchTimer = null;   // a run on another canvas (an agent's, another tab's)
  let queuedRuns = [];                        // runs waiting their turn, on any canvas
  let side = null;                            // a run of tool boxes going beside the main one (any canvas)
  let tool = 'pointer', spaceHeld = false, drag = null, menu = null, pastes = 0;
  let kits = [];   // the Library's kits (docs/kits.md): a box's models can be filed into one
  const cards = new Map();   // box id -> its element
  let options = new Map();   // box id -> its option tiles (optionTiles), one per try
  const ROOM = OPTION_OFFSET + OPTION_W + 60;   // what a column of options needs before the next box
  const sizes = {};          // box id -> {w, h}, measured

  const tool_ = (name, label, attrs, words = '') => `<button type="button" class="plain${words ? '' : ' icon'}" ${attrs} title="${esc(label)}" aria-label="${esc(label)}">${icon(name)}${words}</button>`;
  el.innerHTML = `<header class="place-head canvas-head">
      <h1 class="vh">Canvas</h1>
      <input type="text" class="name-field canvas-name" maxlength="80" aria-label="Canvas name">
      <label class="canvas-pick" title="Open another canvas">${icon('down')}<select data-pick aria-label="Open a saved canvas"></select></label>
      <span class="canvas-tools" role="toolbar" aria-label="Canvas tools">
        <button type="button" class="ghost" data-add-menu title="Add a box (Tab, or double-click the board)">${icon('create')}Add</button>
        <span class="seg by-mouse"><button type="button" data-tool="pointer" title="Pick and move boxes (V)" aria-label="Pick and move boxes">${icon('pointer')}</button><button type="button" data-tool="hand" title="Drag the board about (H, or hold Space)" aria-label="Drag the board about">${icon('hand')}</button></span>
        <span class="canvas-zoom by-mouse">${tool_('minus', 'Zoom out', 'data-zoom="-1"')}<button type="button" class="plain zoom" data-zoom="0" title="Back to life size">100%</button>${tool_('create', 'Zoom in', 'data-zoom="1"')}</span>
        ${tool_('fit', 'Fit everything on screen', 'data-fit')}
        ${tool_('undo', 'Undo', 'data-undo')}${tool_('redo', 'Redo', 'data-redo')}
        ${tool_('more', 'More for this canvas', 'data-more')}
      </span>
      <span class="grow"></span>
      <button type="button" class="primary" data-run>Run all</button>
      <button type="button" class="ghost" data-stop hidden>${icon('stop')}Stop</button>
    </header>
    <div class="menu" data-more-menu aria-label="More for this canvas">
      <button type="button" class="item" data-check>Show how it will run</button>
      <button type="button" class="item" data-tidy>Tidy the layout</button>
      <button type="button" class="item" data-lines aria-pressed="true">Hide the lines</button>
      <button type="button" class="item" data-help>Keyboard shortcuts</button>
      <hr><button type="button" class="item" data-new>New canvas</button>
      <button type="button" class="item bad" data-drop>Delete this canvas</button>
    </div>
    <div class="canvas-body">
      <div class="canvas-board" tabindex="0" aria-label="Canvas board">
        <div class="canvas-space"><div class="canvas-frames"></div><svg class="canvas-lines" aria-hidden="true"></svg><div class="canvas-options"></div><div class="canvas-nodes"></div></div>
        <div class="canvas-empty"><h2>Join steps into one run</h2><p class="hint">Start with one of these, or press Add for a single box.</p>
          <div class="canvas-starters">${STARTERS.map(([kind, label, hint]) => `<button type="button" class="ghost" data-starter="${kind}"><b>${esc(label)}</b><small class="hint">${esc(hint)}</small></button>`).join('')}</div></div>
        <div class="canvas-marquee" hidden></div>
        <div class="canvas-menu" role="menu" hidden></div>
        <div class="canvas-tip" role="tooltip" hidden></div>
      </div>
      <aside class="canvas-side" aria-label="The chosen box" hidden></aside>
    </div>
    <footer class="canvas-foot">
      <div class="canvas-running" role="status" hidden><span class="spin" aria-hidden="true"></span><span data-running-words></span>
        <button type="button" class="ghost small" data-run-open>Open it</button>
        <button type="button" class="ghost small" data-run-stop>Stop</button>
        <button type="button" class="ghost small" data-run-stop-side hidden>Stop the one beside it</button></div>
      <p class="hint canvas-say" aria-live="polite"></p>
    </footer>`;
  const $ = (sel) => el.querySelector(sel);
  const board = $('.canvas-board');
  const say = (text, bad = false) => { $('.canvas-say').textContent = text; $('.canvas-say').classList.toggle('bad', bad); };
  const HOW = 'Drag from the dot on a box to join it to another, or to empty board to add the next one.';
  say(HOW);
  const moreMenu = attachMenu($('[data-more]'), $('[data-more-menu]'));

  // ---------------------------------------------------------------- changing the graph
  function apply(next, { key = null } = {}) {
    history = record(history, graph, key);
    graph = next;
    selection = keepExisting(selection, graph);
    render();
    saveSoon();
  }

  function boardPoint(event) {
    const r = board.getBoundingClientRect();
    return screenToBoard(view, event.clientX - r.left, event.clientY - r.top);
  }

  // ---------------------------------------------------------------- drawing
  function fieldHtml(node, field) {
    const [key, label, hint, kind, choices] = field;
    if (kind === 'area') return `<label class="field">${esc(label)}<textarea data-key="${key}" rows="4" placeholder="${esc(hint)}"></textarea></label>`;
    if (kind === 'file') return `<div class="field">${esc(label)}<div class="cfile" data-file-field="${key}"></div></div>`;
    if (kind === 'toggle') return `<label class="check"><input type="checkbox" data-key="${key}"> <span>${esc(label)}<small class="hint">${esc(hint)}</small></span></label>`;
    let control;
    if (kind === 'select') {
      const options = choices(tools);
      if (!options.length) return `<small class="hint">${esc(label)}: nothing installed yet. Setup adds it.</small>`;
      control = `<select data-key="${key}">${options.map(([v, words]) => `<option value="${esc(v)}">${esc(words)}</option>`).join('')}</select>`;
      if (NOTED.has(key)) control += `<small class="hint field-note" data-note-for="${key}"></small>`;
    } else if (kind === 'number') {
      control = `<input type="number" data-key="${key}" step="0.1" min="${choices[0]}" max="${choices[1]}">`;
    } else {
      control = `<input type="text" data-key="${key}" placeholder="${esc(hint)}">`;
    }
    return `<label class="field">${esc(label)}${control}${NOTED.has(key) || kind === 'text' ? '' : `<small class="hint">${esc(hint)}</small>`}</label>`;
  }

  function cardHtml(node) {
    const def = NODES[node.type];
    const runs = def.step || def.takes.length === 0;
    return `<span class="tag tone-${def.tone}" data-grip data-tip="${esc(def.hint)}"></span>
      ${def.takes.length ? '<span class="port in" aria-hidden="true"></span>' : ''}
      ${def.makes ? '<span class="port out" data-port title="Drag to another box to join them, or to empty board to add the next one"></span>' : ''}
      <div class="face" data-grip></div>
      <div class="tile-bar"><span class="state"></span><span class="steps"></span>
        ${runs ? `<button type="button" class="x" data-box-run aria-label="Run this box" data-tip="Run this box">${icon('play', 's')}</button>` : ''}</div>`;
  }

  /** The side panel: the chosen box's settings, its runs and its tries. */
  function sideHtml(node) {
    const def = NODES[node.type];
    const fields = FIELDS[node.type] || [];
    const main = fields.filter((f) => !f[5]), more = fields.filter((f) => f[5]);
    return `<header><i class="tone tone-${def.tone}" aria-hidden="true"></i><h2>${esc(def.label)}</h2>
        <button type="button" class="plain small" data-side-tall aria-expanded="false">Taller</button>
        <button type="button" class="plain icon" data-side-close aria-label="Close this panel">${icon('close')}</button></header>
      <div class="scroll"><p class="hint">${esc(def.hint)}</p>
        ${main.map((f) => fieldHtml(node, f)).join('')}
        <div class="cresults"></div>
        ${more.length ? `<details class="fold"><summary>More settings</summary><div class="side-more">${more.map((f) => fieldHtml(node, f)).join('')}</div></details>` : ''}
        <div class="side-kit"></div>
        <button type="button" class="plain" data-remove>Remove this box</button></div>
      <footer class="side-runs"></footer>`;
  }

  function syncFields(card, node) {
    for (const input of card.querySelectorAll('[data-key]')) {
      if (input === document.activeElement) continue;
      const value = node.settings[input.dataset.key];
      if (input.type === 'checkbox') input.checked = toggleValue(input.dataset.key, node.settings);
      else input.value = value == null ? '' : String(value);
    }
    for (const note of card.querySelectorAll('[data-note-for]')) {   // what the chosen engine or file type is good for
      const chosen = card.querySelector(`[data-key="${note.dataset.noteFor}"]`)?.value;
      note.textContent = fieldNote(note.dataset.noteFor, chosen, node.type, tools);
    }
    for (const box of card.querySelectorAll('[data-file-field]')) {
      const file = node.settings[box.dataset.fileField];
      const html = file
        ? `<span class="hint" title="${esc(file)}">${esc(file.split('/').pop())}</span><button type="button" class="plain icon" data-clear-file aria-label="Stop using this file">${icon('close', 's')}</button>`
        : `<button type="button" class="ghost small" data-library>From your Library</button>${['picture', 'repaint', 'asset'].includes(node.type) ? '<button type="button" class="ghost small" data-upload>Upload</button>' : ''}`;
      if (box.dataset.shown !== html) { box.innerHTML = html; box.dataset.shown = html; }
    }
  }

  // a box made again keeps its old tries beside the new; a try done over is swapped in its place
  const sideHere = () => (side && side.graph === graph.id ? side : null);
  const merged = () => {
    const beside = sideHere();
    return { status: run?.status === 'running' || beside ? 'running' : run?.status,
      stages: [...(run?.stages || []), ...(beside?.stages || [])],
      results: mergeRun(mergeRun(graph.last_run?.results || {}, beside), run) };
  };

  function resultsHtml(node) {
    const { state, files, errors } = nodeState(merged(), node.id);
    const choice = isChoice(graph, node.id) && files.length > 1;
    const carried = new Set(graph.edges.filter((e) => e.from === node.id && e.file).map((e) => e.file));
    const loose = downloads(files);   // FBX, USDZ, an OBJ's zip: to download
    if (loose.length) {
      return { state, partly: false, html: `<div class="downloads">${loose.map((f) => `<a class="ghost small" href="${esc((tools.url || ((x) => `/output/${x}`))(f.file))}" download>Download ${esc(String(f.file).split('/').pop())}</a>`).join('')}</div>${errors.length ? `<small class="error">${esc(errors[0])}</small>` : ''}` };
    }
    const shown = files.slice(0, 12).map((f, i) => {
      const img = PICTURE.test(f.file)
        ? `<img src="/api/thumb?path=${encodeURIComponent(f.file)}" alt="" loading="lazy" draggable="false">`
        : `<img class="mark" data-kit-file="${esc(f.file)}" src="./studio/mark.svg" alt="" draggable="false">`;
      const name = f.label || (choice ? `Try ${i + 1}` : '');
      const picked = choice && node.picked === f.file;
      return `<button type="button" class="try${picked ? ' picked' : ''}${carried.has(f.file) ? ' carried' : ''}" data-result="${esc(f.file)}" data-from="${esc(node.id)}"
        data-name="${esc(name)}" data-tip="${esc(`${name ? `${name}: ` : ''}click to look closer, drag onto the board to carry on from it`)}">${img}${name && choice ? `<small>${esc(name)}</small>` : ''}</button>`;
    }).join('');
    const more = files.length > 12 ? `<small class="hint">+${files.length - 12} more</small>` : '';
    // a line that carries its own try needs no pick on the box
    const below = graph.edges.filter((e) => e.from === node.id && !e.file).length;
    const carry = choice && node.picked && below
      ? '<button type="button" class="ghost small" data-carry>Carry on with the one you picked</button>'
      : choice && below && !node.picked ? '<small class="hint">Pick one to carry on: click a try, or drag it onto the next box.</small>' : '';
    return { state, partly: state === 'error' && files.length > 0,
      html: `${shown || more ? `<div class="tries">${shown}${more}</div>` : ''}${carry}${errors.length ? `<small class="error">${esc(errors[0])}</small>` : ''}` };
  }

  const thumbImg = (file, cls = '') => (PICTURE.test(file)
    ? `<img class="${cls}" src="/api/thumb?path=${encodeURIComponent(file)}" alt="" loading="lazy" draggable="false">`
    : `<img class="mark ${cls}" data-kit-file="${esc(file)}" src="./studio/mark.svg" alt="" draggable="false">`);

  function faceHtml(node, face) {
    if (face.kind === 'empty') return `<p class="face-words">${esc(face.text)}</p>`;
    if (face.kind === 'mosaic') {
      return `<div class="mosaic n${Math.min(9, face.files.length)}">${face.files.map((f) => `<span class="cell" data-result="${esc(f.file)}"
        data-name="${esc(f.label || '')}" data-tip="${esc(`${f.label || ''}: click to look closer, drag out to carry on from this one`)}">${thumbImg(f.file)}</span>`).join('')}</div>`;
    }
    return `<span class="one" data-result="${esc(face.file)}" data-name="${esc(face.count > 1 ? `Try ${face.tryIndex + 1}` : '')}">${thumbImg(face.file)}</span>`;
  }

  function peek(id, file, name) {
    const node = graph.nodes.find((n) => n.id === id);
    const choice = isChoice(graph, id) && nodeState(merged(), id).files.length > 1;   // nothing to choose between one
    const title = `${NODES[node.type].label}${name ? ` · ${name}` : ''}`;
    const redo = redoChoices(graph, id, file);
    const busy = () => (run ? (say('Wait for this run to finish first.', true), true) : false);
    openPeek(board, { file, url: tools.url || ((f) => `/output/${f}`), title, onClose: () => board.focus({ preventScroll: true }),
      ask: redo.note ? { placeholder: "What's wrong? e.g. make the cape dark red", label: 'Fix it',
        hint: 'Draws this picture again with that change. The rest stays as it is.',
        send: (note) => { if (!busy()) start({ node: id, mode: 'only', try: file, note }); } } : null,
      note: !redo.note && redo.again ? "3D engines don't read words. To change its look, fix the picture it came from, then make this again." : '',
      actions: [
        ...(redo.again ? [['Make this one again', 'The same box makes this try again, in its place.', () => { if (!busy()) start({ node: id, mode: 'only', try: file }); }]] : []),
        ...(choice ? [['Use this one', 'The boxes after this one carry on from it.', () => { apply(pickResult(graph, id, file)); say('Picked. Carry on, or drag it onto the next box.'); }]] : []),
        ['Open its page', 'Opens it in the 3D view, with its steps. The canvas keeps everything.', async () => {
          if (await on.open?.(file) === false) say('It is not in your Library yet. Give it a moment, then try again.', true);
        }],
      ] });
  }

  function renderNodes() {
    const box = $('.canvas-nodes');
    const live = runningNode(run, graph, chain);
    const liveBeside = runningNode(sideHere(), graph, { current: sideHere()?.now });
    const inLine = queuedBoxes(queuedRuns, graph, graph.id);
    const seen = new Set();
    for (const n of graph.nodes) {
      seen.add(n.id);
      let card = cards.get(n.id);
      if (!card || card.dataset.type !== n.type) {
        card?.remove();
        card = document.createElement('div');
        card.dataset.node = n.id;
        card.dataset.type = n.type;
        card.style.width = `${NODE_W}px`;
        card.innerHTML = cardHtml(n);
        box.appendChild(card);
        cards.set(n.id, card);
      }
      card.style.transform = `translate(${n.x}px, ${n.y}px)`;
      const st = nodeState(merged(), n.id);
      const face = tileFace(graph, n, st);
      const { partly } = resultsHtml(n);
      const place = inLine.get(n.id);   // queued to run, at this place in line
      const shown = n.id === live || n.id === liveBeside ? 'running' : place && st.state !== 'waiting' ? 'queued' : st.state;
      card.className = `node cnode tile ${shown || ''}${face.kind === 'empty' ? ' blank' : ''}${selection.includes(n.id) ? ' chosen' : ''}`;
      card.querySelector('.tag').textContent = tagText(n, face.count);
      card.querySelector('.state').textContent = n.id === liveBeside ? 'Running'
        : n.id === live ? (chain?.percent != null ? `${Math.round(chain.percent)}%` : 'Running') : shown === 'queued' ? `Queued (${place})` : partly ? 'Some stopped'
          : st.state === 'waiting' && run?.status !== 'running' ? 'Waits for a pick' : st.errors.length ? 'Stopped' : STATE_WORDS[st.state] || '';
      card.querySelector('.state').title = st.errors[0] || '';
      // a box with tries steps through them on its tile; the one shown is the one it hands on
      card.querySelector('.steps').innerHTML = face.kind === 'one' && face.count > 1 && isChoice(graph, n.id)
        ? `<button type="button" class="x" data-step="-1" aria-label="Previous try">‹</button>${face.tryIndex + 1}/${face.count}<button type="button" class="x" data-step="1" aria-label="Next try">›</button>` : '';
      const faceBox = card.querySelector('.face');
      const html = faceHtml(n, face);
      if (faceBox.dataset.shown !== html) {
        faceBox.innerHTML = html;
        faceBox.dataset.shown = html;
        faceBox.querySelectorAll('[data-kit-file]').forEach((img) => on.thumb?.(img, img.dataset.kitFile));
      }
    }
    for (const [id, card] of cards) if (!seen.has(id)) { card.remove(); cards.delete(id); }
    refreshOptions();
    for (const [id, card] of cards) {
      const h = card.offsetHeight || NODE_W, tiles = options.get(id);
      sizes[id] = tiles ? { w: NODE_W + OPTION_OFFSET + OPTION_W, h: Math.max(h, tiles.at(-1).y + OPTION_W - tiles[0].y) }
        : { w: card.offsetWidth || NODE_W, h };
    }
    renderOptions();
    $('.canvas-empty').hidden = graph.nodes.length > 0;
    $('[data-run]').disabled = !graph.nodes.length;
    renderSide();
  }

  function renderSide() {
    if (drag) return;   // the board must not change size under a drag; pointerup draws it
    const panel = $('.canvas-side');
    const node = selection.length === 1 ? graph.nodes.find((n) => n.id === selection[0]) : null;
    if (!node) { panel.hidden = true; panel.dataset.node = ''; panel.classList.remove('tall'); return; }
    const opened = panel.hidden || panel.dataset.node !== node.id;
    if (panel.dataset.node !== node.id || panel.dataset.type !== node.type) {
      panel.dataset.node = node.id;
      panel.dataset.type = node.type;
      panel.innerHTML = sideHtml(node);
    }
    panel.hidden = false;
    if (opened) {   // the panel takes some of the board: keep the chosen box in sight
      const next = reveal(view, { x: node.x, y: node.y - 26, ...(sizes[node.id] || { w: NODE_W, h: NODE_W }) }, board.clientWidth, board.clientHeight);
      if (next !== view) setView(next);
    }
    syncFields(panel, node);
    const def = NODES[node.type];
    const made = nodeState(merged(), node.id).files.length;
    const below = downstreamOf(graph, node.id).length;
    const runs = (def.step || !def.takes.length) ? `<button type="button" class="ghost" data-side-run="only" title="Runs just this step, from what the boxes before it made. Replaces what it made.">Run this box</button>
        ${made && isChoice(graph, node.id) ? '<button type="button" class="ghost" data-side-run="again" title="One more try beside the ones it has.">Make another</button>' : ''}
        ${below ? '<button type="button" class="ghost" data-side-run="from" title="Runs this step and every box after it.">Run from here</button>' : ''}` : '';
    const runsBox = panel.querySelector('.side-runs');
    if (runsBox.dataset.shown !== runs) { runsBox.innerHTML = runs; runsBox.dataset.shown = runs; }
    runsBox.hidden = !runs;
    const kitBox = panel.querySelector('.side-kit');
    const models = nodeState(merged(), node.id).files.filter((f) => /\.glb$/i.test(f.file));
    const kitHtml = models.length ? `<label class="field">Keep in a kit
        <select data-kit-pick>${kits.map((k) => `<option value="${esc(k.id)}">${esc(k.name)}</option>`).join('')}
          <option value="new">A new kit, with this as its character</option></select></label>
        <button type="button" class="ghost small" data-kit-add>Add to the kit</button>` : '';
    if (kitBox.dataset.shown !== kitHtml) { kitBox.innerHTML = kitHtml; kitBox.dataset.shown = kitHtml; }
    const results = panel.querySelector('.cresults');
    const { html } = resultsHtml(node);
    const live = runningNode(run, graph, chain) === node.id && chain?.message ? `<small class="hint">${esc(chain.message)}</small>` : '';
    if (results.dataset.shown !== html + live) {
      results.innerHTML = html + live;
      results.dataset.shown = html + live;
      results.querySelectorAll('[data-kit-file]').forEach((img) => on.thumb?.(img, img.dataset.kitFile));
    }
  }

  function refreshOptions() {
    options = new Map(graph.nodes.map((n) => [n.id, optionTiles(graph, n, nodeState(merged(), n.id).files)]).filter(([, t]) => t.length));
  }

  /** Each try of a box with several, as a tile of its own with its own dot to carry on from. */
  function renderOptions() {
    const box = $('.canvas-options');
    const html = [...options].map(([id, tiles]) => {
      const node = graph.nodes.find((n) => n.id === id);
      const carried = new Set(graph.edges.filter((e) => e.from === id && e.file).map((e) => e.file));
      return tiles.map((t) => `<div class="rtile${node.picked === t.file ? ' picked' : ''}${carried.has(t.file) ? ' carried' : ''}"
          style="transform:translate(${t.x}px,${t.y}px)" data-node="${esc(id)}" data-result="${esc(t.file)}" data-name="${esc(t.label)}"
          data-tip="${esc(`${t.label}: click to look closer; drag its dot (or it) to carry on from this one`)}">
          ${thumbImg(t.file)}<small>${esc(t.label)}</small><span class="port out" data-rport></span></div>`).join('');
    }).join('');
    if (box.dataset.shown === html) return;
    box.innerHTML = html;
    box.dataset.shown = html;
    box.querySelectorAll('[data-kit-file]').forEach((img) => on.thumb?.(img, img.dataset.kitFile));
  }

  /** Where a line leaves: the option tile of the try it carries, or the box. */
  const boxPort = (n) => ({ x: n.x + NODE_W, y: n.y + PORT_Y });
  // a line being drawn: from the try dragged out, else from the box
  const lineStart = (from, file) => lineStarts(graph, { from, file }, file ? options.get(from) || [] : [], boxPort)[0];

  function renderLines(extra = null) {
    const at = new Map(graph.nodes.map((n) => [n.id, n]));
    $('.canvas-lines').innerHTML = graph.edges.map((e) => {
      const a = at.get(e.from), b = at.get(e.to);
      if (!a || !b) return '';
      // a box whose tries all go on (parts, props, sides): one wire from each tile, gathering in
      const starts = lineStarts(graph, e, options.get(e.from) || [], boxPort);
      const carries = e.file ? ' carries' : '';
      return `<g class="edge${carries}" data-from="${esc(e.from)}" data-to="${esc(e.to)}">${starts.map((start) => {
        const d = curve(start.x, start.y, b.x, b.y + PORT_Y);
        return `<path class="hit" d="${d}"><title>${e.file ? 'Carries one try. ' : ''}Click to remove this line</title></path><path class="wire" d="${d}"/>`;
      }).join('')}</g>`;
    }).join('') + [...options].map(([id, tiles]) => {   // faint ties: box -> each of its option tiles
      const a = at.get(id);
      return a ? tiles.map((t) => `<path class="tie" d="${curve(a.x + NODE_W, a.y + PORT_Y, t.x, t.y + OPTION_W / 2)}"/>`).join('') : '';
    }).join('') + (extra ? `<path class="wire draft" d="${extra}"/>` : '');
  }

  function renderFrames() {
    $('.canvas-frames').innerHTML = (graph.groups || []).map((gr) => {
      const b = groupBounds(gr, graph.nodes, sizes);
      if (!b) return '';
      return `<div class="frame" data-group="${esc(gr.id)}" style="transform:translate(${b.x}px,${b.y}px);width:${b.w}px;height:${b.h}px">
        <div class="frame-bar" data-frame-grip><input class="frame-label" value="${esc(gr.label)}" maxlength="60" aria-label="Frame name"></div></div>`;
    }).join('');
  }

  function renderView() {
    $('.canvas-space').style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.k})`;
    $('.zoom').textContent = zoomPercent(view);
    board.style.backgroundSize = `${22 * view.k}px ${22 * view.k}px`;
    board.style.backgroundPosition = `${view.x}px ${view.y}px`;
  }

  function renderTools() {
    el.querySelectorAll('[data-tool]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.tool === tool)));
    board.classList.toggle('hand', tool === 'hand' || spaceHeld);
    $('[data-undo]').disabled = !history.past.length;
    $('[data-redo]').disabled = !history.future.length;
    const going = run?.status === 'running';
    $('[data-run]').hidden = going;
    $('[data-stop]').hidden = !going;
  }

  function render() {
    renderNodes();
    renderFrames();
    renderLines();
    renderView();
    renderTools();
  }

  function renderPicker() {
    $('.canvas-name').value = graph.name;
    $('[data-pick]').innerHTML = `${graph.id ? '' : `<option value="" selected>${esc(graph.name)}</option>`}${saved.map((g) => `<option value="${esc(g.id)}" ${g.id === graph.id ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}`;
  }

  let storage = null;
  try { storage = window.localStorage; } catch { /* storage blocked: the view is just not kept */ }
  const saveView = () => rememberView(storage, graph.id, view);   // this browser's, never the shared file
  function setView(next) {
    view = next;
    renderView();
    saveView();
  }
  function fit() {
    renderNodes();
    setView(fitAll(graph.nodes, sizes, board.clientWidth, board.clientHeight));   // sizes include option columns
  }

  function openGraph(next) {
    if (run && run.graph !== next.id) {   // its boxes are not on this canvas: show it above the board instead
      clearTimeout(timer);
      elsewhere = run;
      run = null;
      chain = null;
    }
    graph = { groups: [], ...next };
    on.name?.(graph.id);
    history = createHistory();
    selection = [];
    for (const card of cards.values()) card.remove();
    cards.clear();
    renderPicker();
    render();
    const kept = recallView(storage, graph.id);
    if (kept) { view = kept; renderView(); } else if (graph.nodes.length) fit();
  }

  // ---------------------------------------------------------------- saving
  function saveNow() {
    clearTimeout(saveTimer);
    saveTimer = null;
    saving = saving.catch(() => {}).then(async () => {
      const { last_run: _kept, view: _mine, ...body } = graph;   // the server keeps the last run; the view is this browser's
      let stored;
      try {
        stored = await json(await post(fetchImpl, '/api/graphs', body));
      } catch (error) {
        if (!error.stale || !graph.id) throw error;
        // someone else (another tab, an agent) saved it since: show theirs
        openGraph(await json(await fetchImpl(`/api/graphs/${graph.id}`)));
        say('This canvas was changed somewhere else, so it now shows those changes.', true);
        return graph;
      }
      const fresh = graph.id !== stored.id;
      graph = { ...graph, id: stored.id, updated: stored.updated };
      if (fresh) { rememberView(storage, stored.id, view); on.name?.(stored.id); }
      // the list must follow every save: opening a board from an old copy of it was refused as stale
      saved = [stored, ...saved.filter((g) => g.id !== stored.id)];
      renderPicker();
      return graph;
    });
    return saving;
  }
  const saveSoon = () => { clearTimeout(saveTimer); saveTimer = setTimeout(() => saveNow().catch((e) => say(e.message, true)), 600); };

  async function loadList() {
    try { saved = (await json(await fetchImpl('/api/graphs'))).graphs || []; } catch { saved = []; }
  }

  // ---------------------------------------------------------------- running
  async function follow(id) {
    clearTimeout(timer);
    try {
      run = await json(await fetchImpl(`/api/graph-runs/${id}`));
      chain = run.current_chain ? await fetchImpl(`/api/chains/${run.current_chain}`).then((r) => (r.ok ? r.json() : null)).catch(() => null) : null;
    } catch (error) {
      say(error.message, true);
      run = null;
      render();
      return;
    }
    render();
    renderBanner();
    if (run.status === 'running') {
      say('You can leave this page; it keeps going.');
      timer = setTimeout(() => follow(id), interval);
      return;
    }
    const waiting = run.waiting_for_pick?.length;
    say(run.status === 'done'
      ? (waiting ? 'Choose the Picture box, pick a picture, then press Carry on.' : 'Done. Everything it made is in your Library.')
      : run.status === 'cancelled' ? 'Stopped. Everything finished before that is kept.'
        : `It stopped: ${run.error || 'see the boxes marked Stopped.'}`, run.status === 'error');
    graph = finishRun(graph, run);   // a try done over: its lines and pick carry the new one
    run = null;
    chain = null;
    // a box that now has several tries shows each as a tile: move what comes after it out of their way
    let roomy = graph;
    for (const n of graph.nodes) if (optionTiles(roomy, n, nodeState(merged(), n.id).files).length) roomy = makeRoom(roomy, n.id, ROOM);
    if (roomy !== graph) apply(keepRun(roomy));
    render();
    renderBanner();
    on.ran?.();
    watch();   // the next queued run may start now
  }

  // ---------------------------------------------------------------- what is running, and where
  function renderBanner() {
    const said = runBanner(run || elsewhere, graph.id, queuedRuns.length, side);
    const box = $('.canvas-running');
    box.hidden = !said;
    if (!said) return;
    box.querySelector('[data-running-words]').textContent = said.text;
    box.querySelector('[data-run-open]').hidden = said.here;
    box.querySelector('[data-run-stop]').hidden = !!run;   // this board's own run has Stop at the top
    box.querySelector('[data-run-stop-side]').hidden = !(side && (run || elsewhere));   // two runs: stop either
  }

  /** Every few seconds: a run started anywhere (an agent, another tab) shows above the board,
   *  and this canvas's own run is followed on its boxes. */
  async function watch() {
    clearTimeout(watchTimer);
    if (!el.isConnected) return;
    let running = null, queued = [], beside = null;
    try { ({ running, queued = [], side: beside = null } = await json(await fetchImpl('/api/graph-runs'))); } catch { /* the studio is restarting */ }
    const ended = sideHere();
    side = beside;
    if (ended && side?.id !== ended.id) {   // the run beside it on this canvas ended: keep what it made
      try { graph = finishRun(graph, await json(await fetchImpl(`/api/graph-runs/${ended.id}`))); } catch { /* a restart forgot it */ }
      render();
    }
    const was = JSON.stringify(queuedRuns.map((q) => [q.id, q.position]));
    queuedRuns = queued;
    if (!run) {
      if (running && running.graph === graph.id) { elsewhere = null; follow(running.id); }
      else elsewhere = running;
    }
    if (was !== JSON.stringify(queuedRuns.map((q) => [q.id, q.position])) || side || ended) renderNodes();
    renderBanner();
    watchTimer = setTimeout(watch, Math.max(interval * 2, 3000));
  }

  async function start(body) {
    try {
      await saveNow();
      const started = await json(await post(fetchImpl, `/api/graphs/${graph.id}/run`, body));
      say(started.plan.join(' · '));
      // queued: it starts by itself when its turn comes; tool boxes beside a model run show from watch
      if (started.status === 'queued' || started.lane === 'side') { watch(); return; }
      follow(started.id);
    } catch (error) { say(error.message, true); watch(); }
  }

  // ---------------------------------------------------------------- menus
  /** Closing gives the keyboard back to the board, so undo works right after a pick. */
  function closeMenu() {
    const held = $('.canvas-menu').contains(document.activeElement);
    menu = null;
    $('.canvas-menu').hidden = true;
    if (held) board.focus({ preventScroll: true });
  }

  /** A menu at a screen point inside the board. `items` are [label, hint, action]. */
  function openMenu(sx, sy, title, items) {
    const box = $('.canvas-menu');
    menu = { items };
    box.innerHTML = `<p class="hint">${esc(title)}</p>${items.map(([label, hint], i) => `<button type="button" role="menuitem" data-item="${i}" title="${esc(hint)}"><b>${esc(label)}</b><small class="hint">${esc(hint)}</small></button>`).join('')}`;
    box.hidden = false;
    box.style.left = `${Math.max(4, Math.min(sx, board.clientWidth - box.offsetWidth - 4))}px`;
    box.style.top = `${Math.max(4, Math.min(sy, board.clientHeight - box.offsetHeight - 4))}px`;
    box.querySelector('button')?.focus();
  }

  /** Put a ready-made line of boxes on the board. On an empty one it also names the canvas. */
  function startWith(kind, at = { x: 40, y: 60 }) {
    const made = starter(kind, { engines: (tools.engines || []).map((e) => e.id), move: (tools.presets || []).find((p) => !p.take)?.id });
    const empty = !graph.nodes.length;
    const { graph: next, ids } = pasteNodes(graph, made, at.x - 40, at.y - 60);
    apply(empty ? { ...next, name: made.name } : next);
    if (empty) renderPicker();
    selection = ids.slice(0, 1);   // the first box, open and ready for words
    render();
    fit();
    say('Describe what you want in the first box, then press Run all.');
  }

  function addMenu(sx, sy) {
    const at = screenToBoard(view, sx, sy);
    const boxes = Object.entries(NODES).map(([type, def]) => [def.label, def.hint, () => {
      apply(addNode(graph, type, at.x, at.y, defaultsFor(type, tools)));
      selection = [graph.nodes.at(-1).id];
      render();
    }]);
    const starters = STARTERS.map(([kind, label, hint]) => [`Start: ${label}`, hint, () => startWith(kind, at)]);
    openMenu(sx, sy, 'Add a box', [...boxes, ...starters]);
  }

  /** The try on a box's tile when it has several: a line drawn from it carries that one. */
  function shownTry(id) {
    const node = graph.nodes.find((n) => n.id === id);
    const face = tileFace(graph, node, nodeState(merged(), id));
    return face.kind === 'one' && face.count > 1 && isChoice(graph, id) ? face.file : null;
  }
  const additiveClick = (event) => event.shiftKey || event.metaKey || event.ctrlKey;

  function takersMenu(from, sx, sy, file = null) {
    const at = screenToBoard(view, sx, sy);
    const type = graph.nodes.find((n) => n.id === from)?.type;
    const items = takersOf(type).map((t) => [NODES[t].label, NODES[t].hint, () => {
      const shown = file || shownTry(from);
      apply(shown ? addFromResult(graph, from, shown, t, at.x, at.y - PORT_Y, defaultsFor(t, tools, type))
        : addConnected(graph, from, t, at.x, at.y - PORT_Y, defaultsFor(t, tools, type)));
      selection = [];   // the new box stays in view; click it for its settings
      render();
    }]);
    if (!items.length) { say(`Nothing takes what ${NODES[type].label} makes.`, true); return; }
    const name = file && options.get(from)?.find((o) => o.file === file)?.label;
    openMenu(sx, sy, name ? `Make from ${name}` : 'Add the next box', items);
  }

  function runMenu(id, sx, sy) {
    const below = downstreamOf(graph, id).length;
    const made = nodeState(merged(), id).files.length;
    const mine = queuedRuns.filter((q) => q.graph === graph.id && q.queued_for === id);
    openMenu(sx, sy, 'Run', [
      ...(mine.length ? [['Take out of the queue', 'It will not run when its turn comes.', () => {
        for (const q of mine) fetchImpl(`/api/graph-runs/${q.id}/cancel`, { method: 'POST' }).catch(() => {});
        say('Taken out of the queue.');
        setTimeout(watch, 300);
      }]] : []),
      ['Run this box', 'Runs just this step, from what the boxes before it made last time. Replaces what it made.', () => start({ node: id, mode: 'only' })],
      ...(made && isChoice(graph, id) ? [['Make another', 'One more try beside the ones it has. Pick the best after.', () => start({ node: id, mode: 'only', again: true })]] : []),
      ...(below ? [['Run from here', 'Runs this step and every box after it.', () => start({ node: id, mode: 'from' })]] : []),
    ]);
  }

  // ---------------------------------------------------------------- the Library picker
  async function pickFromLibrary(id) {
    const node = graph.nodes.find((n) => n.id === id);
    const want = ['picture', 'repaint'].includes(node.type) ? 'picture' : 'model';   // a Repaint box takes a picture too
    let assets = [];
    try { assets = (await json(await fetchImpl('/api/assets'))).assets || []; } catch (error) { say(error.message, true); return; }
    const picture = want === 'picture';
    const file = await openPicker({ title: picture ? 'Pick a picture' : 'Pick a 3D model', thumb: on.thumb, selected: node.settings.file,
      empty: `No ${picture ? 'pictures' : '3D models'} in your Library yet.`,
      list: (query) => libraryChoices(assets, want, query).map((c) => ({ id: c.file, name: c.name, note: c.what, ...(picture ? { picture: c.file } : { model: c.file }) })) });
    if (file) apply(setSetting(graph, id, 'file', file));
  }

  /** File a box's models into a kit (or start one with the first as its character). */
  async function fileInKit(id, kitId) {
    try {
      const files = nodeState(merged(), id).files.map((f) => f.file);
      const ids = assetIdsFor((await json(await fetchImpl('/api/assets'))).assets || [], files);
      if (!ids.length) { say('Those are not in the Library yet. Give it a moment after the run, then try again.', true); return; }
      let target = kitId;
      if (kitId === 'new') target = (await json(await post(fetchImpl, '/api/kits', { character: ids[0] }))).id;
      for (const asset of kitId === 'new' ? ids.slice(1) : ids) {
        await json(await post(fetchImpl, `/api/kits/${target}/add`, { asset })).catch?.(() => {});
      }
      await loadKits();
      say('Kept in the kit. Find it in your Library, under Kits.');
    } catch (error) { say(error.message, true); }
  }

  async function loadKits() {
    try { kits = (await json(await fetchImpl('/api/kits'))).kits || []; } catch { kits = []; }
    renderSide();
  }

  function upload(id) {
    const input = document.createElement('input');
    input.type = 'file';
    const model = graph.nodes.find((n) => n.id === id)?.type === 'asset';
    input.accept = model ? '.glb,model/gltf-binary' : 'image/png,image/jpeg,image/webp';
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      const form = new FormData();
      form.append('file', file);
      try {
        const { file: kept } = await json(await fetchImpl('/api/graphs/upload', { method: 'POST', body: form }));
        apply(setSetting(graph, id, 'file', kept));
      } catch (error) { say(error.message, true); }
    };
    input.click();
  }

  // ---------------------------------------------------------------- actions (buttons and keys)
  const keepRun = (next) => ({ ...next, last_run: graph.last_run, updated: graph.updated });
  const actions = {
    add: () => addMenu(board.clientWidth / 2 - 110, board.clientHeight / 4),
    pointer: () => { tool = 'pointer'; renderTools(); },
    hand: () => { tool = 'hand'; renderTools(); },
    zoomIn: () => setView(zoomStep(view, 1, board.clientWidth, board.clientHeight)),
    zoomOut: () => setView(zoomStep(view, -1, board.clientWidth, board.clientHeight)),
    fit,
    selectAll: () => { selection = graph.nodes.map((n) => n.id); render(); },
    copy: () => {
      clipboard = copyNodes(graph, selection);
      pastes = 0;
      if (clipboard) say(`Copied ${clipboard.nodes.length} box${clipboard.nodes.length === 1 ? '' : 'es'}.`);
    },
    paste: () => {
      if (!clipboard) return;
      pastes += 1;
      const { graph: next, ids } = pasteNodes(graph, clipboard, 40 * pastes, 40 * pastes);
      apply(next);
      selection = ids;
      render();
    },
    delete: () => { if (selection.length) apply(removeNodes(graph, selection)); },
    undo: () => {
      const u = undo(history, graph);
      if (!u) return;
      history = u.history;
      graph = keepRun(u.graph);
      selection = keepExisting(selection, graph);
      render();
      saveSoon();
    },
    redo: () => {
      const r = redo(history, graph);
      if (!r) return;
      history = r.history;
      graph = keepRun(r.graph);
      selection = keepExisting(selection, graph);
      render();
      saveSoon();
    },
    connect: () => {
      const { graph: next, made } = connectSelected(graph, selection);
      if (made) apply(next);
      say(made ? `Joined ${made} pair${made === 1 ? '' : 's'}.` : 'Choose two or more boxes that fit together, left to right.', !made);
    },
    group: () => { if (selection.length) { apply(group(graph, selection, 'Group')); say('Framed. Click the frame\'s name to rename it.'); } },
    ungroup: () => apply(ungroup(graph, selection)),
    tidy: () => { apply(tidy(graph, sizes)); fit(); },
    lines: () => {
      const off = board.classList.toggle('no-lines');
      $('[data-lines]').textContent = off ? 'Show the lines' : 'Hide the lines';
      $('[data-lines]').setAttribute('aria-pressed', String(!off));
    },
    help: () => {
      const keys = document.createElement('dialog');
      keys.className = 'ask canvas-keys';
      keys.setAttribute('aria-label', 'Keyboard shortcuts');
      keys.innerHTML = `<div class="row"><h2 class="grow">Keyboard shortcuts</h2><button type="button" class="ghost" data-keys-close>Close</button></div>
        <dl>${SHORTCUTS.map(([, what, shown]) => `<dt>${esc(what)}</dt><dd>${esc(shown)}</dd>`).join('')}</dl>`;
      keys.addEventListener('click', (event) => { if (event.target === keys || event.target.closest('[data-keys-close]')) keys.close(); });
      keys.addEventListener('close', () => { keys.remove(); board.focus({ preventScroll: true }); });
      el.append(keys);
      keys.showModal();
    },
    escape: () => {
      if (menu) closeMenu();
      else if (selection.length) { selection = []; render(); }
    },
  };

  // ---------------------------------------------------------------- the one tooltip
  // Tips on the board are drawn here, above every box and at their normal size: drawn by each
  // box itself they sat under the next box and shrank as you zoomed out.
  const tipBox = $('.canvas-tip');
  let tipFor = null;
  const hideTip = () => { tipFor = null; tipBox.hidden = true; };
  board.addEventListener('pointerover', (event) => {
    const target = event.target.closest?.('.canvas-space [data-tip]');
    if (!target || drag) { if (!target) hideTip(); return; }
    if (target === tipFor) return;
    tipFor = target;
    tipBox.textContent = target.dataset.tip;
    tipBox.hidden = false;
    const b = board.getBoundingClientRect(), t = target.getBoundingClientRect();
    const at = placeTip({ left: t.left - b.left, top: t.top - b.top, width: t.width, height: t.height },
      { width: board.clientWidth, height: board.clientHeight }, { width: tipBox.offsetWidth, height: tipBox.offsetHeight });
    tipBox.style.left = `${at.left}px`;
    tipBox.style.top = `${at.top}px`;
  });
  board.addEventListener('pointerleave', hideTip);
  board.addEventListener('pointerdown', hideTip, true);
  board.addEventListener('wheel', hideTip, { passive: true });

  // ---------------------------------------------------------------- pointer
  // a try in the side panel can be dragged onto the board, which follows the pointer from here
  $('.canvas-side').addEventListener('pointerdown', (event) => {
    const thumb = event.target.closest('[data-result]');
    if (!thumb) return;
    drag = { kind: 'result', from: thumb.dataset.from, file: thumb.dataset.result, name: thumb.dataset.name,
      img: thumb.querySelector('img')?.src, sx: event.clientX, sy: event.clientY, moved: false };
    event.preventDefault();
    board.setPointerCapture?.(event.pointerId);
  });

  // two fingers: move and zoom the board, whatever one finger was doing
  const fingers = new Map();
  const fingerAt = (event) => { const r = board.getBoundingClientRect(); return { x: event.clientX - r.left, y: event.clientY - r.top }; };
  board.addEventListener('pointerdown', (event) => {
    if (event.pointerType !== 'touch') return;
    fingers.set(event.pointerId, fingerAt(event));
    if (fingers.size !== 2) return;
    if (drag?.kind === 'move' && drag.moved) graph = keepRun(drag.base);
    drag = { kind: 'pinch' };
    board.querySelector('.canvas-ghost')?.remove();
    render();
    event.stopImmediatePropagation();
    event.preventDefault();
  }, true);
  board.addEventListener('pointermove', (event) => {
    if (!fingers.has(event.pointerId)) return;
    const before = [...fingers.values()];
    fingers.set(event.pointerId, fingerAt(event));
    if (drag?.kind === 'pinch' && fingers.size === 2) setView(pinch(view, before, [...fingers.values()]));
  }, true);
  const fingerUp = (event) => {
    fingers.delete(event.pointerId);
    if (drag?.kind !== 'pinch') return;
    if (!fingers.size) { drag = null; renderSide(); }
    event.stopImmediatePropagation();
  };
  board.addEventListener('pointerup', fingerUp, true);
  board.addEventListener('pointercancel', (event) => {
    fingerUp(event);
    if (!drag || drag.kind === 'pinch') return;
    if (drag.kind === 'move') graph = keepRun(drag.base);
    drag = null;
    $('.canvas-marquee').hidden = true;
    board.querySelector('.canvas-ghost')?.remove();
    render();
  }, true);

  board.addEventListener('pointerdown', (event) => {
    if (event.target.closest('.canvas-menu, .canvas-empty, .canvas-peek')) return;
    if (menu) closeMenu();
    const option = event.target.closest('.rtile');
    if (option && !(event.button === 1 || tool === 'hand' || spaceHeld)) {
      drag = event.target.closest('[data-rport]')
        ? { kind: 'line', from: option.dataset.node, file: option.dataset.result }
        : { kind: 'result', from: option.dataset.node, file: option.dataset.result, name: option.dataset.name,
          img: option.querySelector('img')?.src, sx: event.clientX, sy: event.clientY, moved: false };
      event.preventDefault();
      board.focus({ preventScroll: true });
      board.setPointerCapture?.(event.pointerId);
      return;
    }
    const card = event.target.closest('.cnode');
    const additive = event.shiftKey || event.metaKey || event.ctrlKey;
    const pt = boardPoint(event);
    const bare = event.pointerType === 'touch' && !card && !event.target.closest('.edge, .frame-bar');   // one finger on empty board moves it
    if (bare || event.button === 1 || ((tool === 'hand' || spaceHeld) && event.button === 0)) {
      drag = { kind: 'pan', x: event.clientX, y: event.clientY, sx: event.clientX, sy: event.clientY, bare };
    } else if (card && event.target.closest('.mosaic [data-result]')) {
      const thumb = event.target.closest('[data-result]');
      drag = { kind: 'result', from: card.dataset.node, file: thumb.dataset.result, name: thumb.dataset.name,
        img: thumb.querySelector('img')?.src, sx: event.clientX, sy: event.clientY, moved: false };
    } else if (card && event.target.closest('[data-port]')) {
      drag = { kind: 'line', from: card.dataset.node };
    } else if (card && event.target.closest('[data-grip]') && !event.target.closest('button')) {
      const id = card.dataset.node;
      if (additive) selection = toggle(selection, id, true);
      else if (!selection.includes(id)) selection = [id];
      const one = event.target.closest('.one[data-result]');
      drag = { kind: 'move', ids: [...selection], start: pt, key: `move:${Date.now()}`, base: graph, moved: false,
        peek: one ? [id, one.dataset.result, one.dataset.name] : null };
      render();
    } else if (event.target.closest('[data-frame-grip]') && !event.target.matches('input')) {
      const gr = graph.groups.find((g) => g.id === event.target.closest('[data-group]').dataset.group);
      drag = { kind: 'move', ids: [...gr.nodes], start: pt, key: `move:${Date.now()}`, base: graph, moved: false };
    } else if (card) {
      const id = card.dataset.node;
      selection = additive ? toggle(selection, id, true) : selection.includes(id) ? selection : [id];
      for (const [cid, c] of cards) c.classList.toggle('chosen', selection.includes(cid));
      return;   // a field inside the box: leave the click to it
    } else if (!event.target.closest('.edge, .frame-label')) {
      drag = { kind: 'marquee', start: pt, sx: event.clientX, sy: event.clientY, additive, before: additive ? selection : [] };
    } else return;
    event.preventDefault();
    board.focus({ preventScroll: true });
    board.setPointerCapture?.(event.pointerId);
  });

  board.addEventListener('pointermove', (event) => {
    if (!drag) return;
    if (drag.kind === 'result') {
      if (!drag.moved && Math.hypot(event.clientX - drag.sx, event.clientY - drag.sy) < 6) return;
      drag.moved = true;
      const start = lineStart(drag.from, drag.file);
      const pt = boardPoint(event);
      renderLines(curve(start.x, start.y, pt.x, pt.y));
      const r = board.getBoundingClientRect();
      let ghost = board.querySelector('.canvas-ghost');
      if (!ghost) {
        ghost = document.createElement('img');
        ghost.className = 'canvas-ghost';
        ghost.alt = '';
        if (drag.img) ghost.src = drag.img;
        board.appendChild(ghost);
      }
      Object.assign(ghost.style, { left: `${event.clientX - r.left + 8}px`, top: `${event.clientY - r.top + 8}px` });
      return;
    }
    if (drag.kind === 'pan') {
      setView(panBy(view, event.clientX - drag.x, event.clientY - drag.y));
      drag.x = event.clientX;
      drag.y = event.clientY;
    } else if (drag.kind === 'move') {
      const pt = boardPoint(event);
      graph = keepRun(moveNodes(drag.base, drag.ids, pt.x - drag.start.x, pt.y - drag.start.y));
      drag.moved = true;
      for (const id of drag.ids) {
        const n = graph.nodes.find((x) => x.id === id);
        cards.get(id).style.transform = `translate(${n.x}px, ${n.y}px)`;
      }
      refreshOptions();   // a box's option tiles go where it goes
      renderOptions();
      renderLines();
      renderFrames();
    } else if (drag.kind === 'line') {
      const start = lineStart(drag.from, drag.file);
      const pt = boardPoint(event);
      renderLines(curve(start.x, start.y, pt.x, pt.y));
    } else if (drag.kind === 'marquee') {
      const r = board.getBoundingClientRect();
      const box = $('.canvas-marquee');
      Object.assign(box.style, { left: `${Math.min(drag.sx, event.clientX) - r.left}px`, top: `${Math.min(drag.sy, event.clientY) - r.top}px`,
        width: `${Math.abs(event.clientX - drag.sx)}px`, height: `${Math.abs(event.clientY - drag.sy)}px` });
      box.hidden = false;
      const pt = boardPoint(event);
      selection = addAll(drag.before, nodesInRect(graph.nodes, sizes, { x: drag.start.x, y: drag.start.y, w: pt.x - drag.start.x, h: pt.y - drag.start.y }), drag.additive);
      for (const [id, card] of cards) card.classList.toggle('chosen', selection.includes(id));
    }
  });

  board.addEventListener('pointerup', (event) => {
    if (!drag) return;
    const was = drag;
    drag = null;
    $('.canvas-marquee').hidden = true;
    if (was.bare && Math.hypot(event.clientX - was.sx, event.clientY - was.sy) < 6) { selection = []; render(); }   // a tap on empty board lets go
    renderSide();
    if (was.kind === 'move' && was.moved) {
      const moved = graph;
      graph = keepRun(was.base);
      apply(keepRun(moved), { key: was.key });
    } else if (was.kind === 'move' && was.peek && !additiveClick(event)) {
      peek(...was.peek);   // a click on a tile's picture: look closer
    } else if (was.kind === 'marquee') {
      if (Math.abs(event.clientX - was.sx) < 3 && Math.abs(event.clientY - was.sy) < 3 && !was.additive) selection = [];
      render();
    } else if (was.kind === 'result') {
      board.querySelector('.canvas-ghost')?.remove();
      renderLines();
      if (!was.moved) { peek(was.from, was.file, was.name); return; }
      const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('.cnode');
      if (target?.dataset.node === was.from) return;
      if (target) {
        try {
          apply(useResult(graph, was.from, was.file, target.dataset.node));
          say(`${NODES[graph.nodes.find((n) => n.id === target.dataset.node).type].label} will start from ${was.name || 'that one'}. Press play on it to make it.`);
        } catch (error) { say(error.message, true); }
        return;
      }
      const r = board.getBoundingClientRect();
      const sx = event.clientX - r.left, sy = event.clientY - r.top;
      const at = screenToBoard(view, sx, sy);
      const type = graph.nodes.find((n) => n.id === was.from).type;
      const items = takersOf(type).map((t) => [NODES[t].label, NODES[t].hint, () => {
        apply(addFromResult(graph, was.from, was.file, t, at.x, at.y - PORT_Y, defaultsFor(t, tools, type)));
        selection = [];   // the new box stays in view; click it for its settings
        render();
        say(`A new ${NODES[t].label} box, starting from ${was.name || 'that one'}. Press play on it to make it.`);
      }]);
      if (items.length) openMenu(sx, sy, `Make from ${was.name || 'this one'}`, items);
      else say(`Nothing takes what ${NODES[type].label} makes.`, true);
    } else if (was.kind === 'line') {
      const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('.cnode');
      renderLines();
      if (!target) {
        const r = board.getBoundingClientRect();
        takersMenu(was.from, event.clientX - r.left, event.clientY - r.top, was.file);
        return;
      }
      if (target.dataset.node === was.from) return;
      const joined = graph.edges.some((e) => e.from === was.from && e.to === target.dataset.node);
      const ok = joined && was.file ? true : canConnect(graph, was.from, target.dataset.node);
      if (ok !== true) { say(ok, true); return; }
      const shown = was.file || shownTry(was.from);
      apply(shown ? useResult(graph, was.from, shown, target.dataset.node) : connect(graph, was.from, target.dataset.node));
      say('Joined. Press Check to see how it will run.');
    }
  });

  board.addEventListener('dblclick', (event) => {
    if (event.target.closest('.cnode, .canvas-menu, .frame-bar, .canvas-empty, .canvas-peek')) return;
    const r = board.getBoundingClientRect();
    addMenu(event.clientX - r.left, event.clientY - r.top);
  });

  board.addEventListener('wheel', (event) => {
    if (event.target.closest('.canvas-menu, .canvas-empty, textarea')) return;
    event.preventDefault();
    const r = board.getBoundingClientRect();
    if (wheelIntent(event) === 'zoom') setView(zoomAt(view, wheelFactor(event.deltaY, event.deltaMode), event.clientX - r.left, event.clientY - r.top));
    else setView(panBy(view, -event.deltaX, -event.deltaY));
  }, { passive: false });

  // ---------------------------------------------------------------- clicks
  const BUTTONS = { fit: 'fit', tidy: 'tidy', lines: 'lines', undo: 'undo', redo: 'redo', help: 'help' };
  el.addEventListener('click', async (event) => {
    const item = event.target.closest('[data-item]');
    if (item && menu) { const chosen = menu.items[Number(item.dataset.item)][2]; closeMenu(); chosen(); return; }
    const t = event.target.closest('button, .edge');
    if (!t) return;
    if (t.closest('[data-more-menu]')) moreMenu.close();
    const id = t.closest('[data-node]')?.dataset.node;
    const near = () => { const r = board.getBoundingClientRect(), b = t.getBoundingClientRect(); return [Math.max(0, b.left - r.left), Math.max(0, b.bottom - r.top)]; };
    if (t.classList.contains('edge')) { apply(removeEdge(graph, t.dataset.from, t.dataset.to)); return; }
    if (t.dataset.starter) { startWith(t.dataset.starter); return; }
    if (t.dataset.new !== undefined) { if (saveTimer) await saveNow().catch(() => {}); openGraph(newGraph()); say(HOW); return; }
    if (t.dataset.addMenu !== undefined) { addMenu(near()[0], 4); return; }
    if (t.dataset.tool) { actions[t.dataset.tool](); return; }
    if (t.dataset.zoom) {
      const d = Number(t.dataset.zoom);
      setView(d ? zoomStep(view, d, board.clientWidth, board.clientHeight) : zoomTo(view, 1, board.clientWidth / 2, board.clientHeight / 2));
      return;
    }
    const named = Object.keys(BUTTONS).find((k) => t.dataset[k] !== undefined);
    if (named) { actions[BUTTONS[named]](); return; }
    if (t.dataset.library !== undefined) { pickFromLibrary(id); return; }
    if (t.dataset.upload !== undefined) { upload(id); return; }
    if (t.dataset.clearFile !== undefined) { apply(setSetting(graph, id, 'file', '')); return; }
    if (t.dataset.remove !== undefined) { apply(removeNodes(graph, [id])); return; }
    if (t.dataset.boxRun !== undefined) { runMenu(id, ...near()); return; }
    if (t.dataset.sideRun) {
      const how = t.dataset.sideRun;
      start({ node: id, mode: how === 'again' ? 'only' : how, ...(how === 'again' ? { again: true } : {}) });
      return;
    }
    if (t.dataset.sideClose !== undefined) { selection = []; render(); board.focus({ preventScroll: true }); return; }
    if (t.dataset.sideTall !== undefined) {
      const tall = $('.canvas-side').classList.toggle('tall');
      t.textContent = tall ? 'Shorter' : 'Taller';
      t.setAttribute('aria-expanded', String(tall));
      return;
    }
    if (t.dataset.kitAdd !== undefined) { fileInKit(id, t.closest('.canvas-side').querySelector('[data-kit-pick]').value); return; }
    if (t.dataset.step) {
      const node = graph.nodes.find((n) => n.id === id);
      const face = tileFace(graph, node, nodeState(merged(), id));
      const next = face.files[(face.tryIndex + Number(t.dataset.step) + face.count) % face.count];
      apply(pickResult(graph, id, next.file));
      return;
    }
    if (t.dataset.result !== undefined) return;   // a try: click and drag are handled on the pointer
    if (t.dataset.carry !== undefined) { start({ node: id, mode: 'after' }); return; }
    if (t.dataset.check !== undefined) {
      try { say((await json(await post(fetchImpl, '/api/graphs/check', graph))).plan.join(' · ')); } catch (error) { say(error.message, true); }
    } else if (t.dataset.run !== undefined) {
      t.disabled = true;
      await start({});
      t.disabled = !graph.nodes.length;
    } else if (t.dataset.runStopSide !== undefined && side) {
      fetchImpl(`/api/graph-runs/${side.id}/cancel`, { method: 'POST' }).catch(() => {});
      say('Stopping the tool boxes beside it…');
    } else if (t.dataset.runStop !== undefined && (run || elsewhere || side)) {
      fetchImpl(`/api/graph-runs/${(run || elsewhere || side).id}/cancel`, { method: 'POST' }).catch(() => {});
      say('Stopping after the step that is running…');
    } else if (t.dataset.runOpen !== undefined && (elsewhere || side)) {
      await loadList();
      const there = saved.find((g) => g.id === (elsewhere || side).graph);
      if (there) { openGraph(there); watch(); } else say('That canvas was deleted; its run still finishes.', true);
    } else if (t.dataset.stop !== undefined && run) {
      fetchImpl(`/api/graph-runs/${run.id}/cancel`, { method: 'POST' }).catch(() => {});
      say('Stopping after the step that is running…');
    } else if (t.dataset.drop !== undefined) {
      if (!await ask({ title: `Delete ${graph.name}?`, text: 'Only this board goes. What it made stays in your Library.', yes: 'Delete canvas', danger: true })) return;
      clearTimeout(saveTimer);
      saveTimer = null;
      if (!graph.id) { openGraph(saved[0] || newGraph()); return; }
      await fetchImpl(`/api/graphs/${graph.id}/delete`, { method: 'POST' }).catch(() => {});
      await loadList();
      openGraph(saved[0] || newGraph());
    }
  });

  // ---------------------------------------------------------------- fields
  const fieldOf = (input) => {
    const id = input.closest('[data-node]').dataset.node;
    return [id, FIELDS[graph.nodes.find((n) => n.id === id).type].find((f) => f[0] === input.dataset.key)];
  };
  el.addEventListener('input', (event) => {
    const input = event.target.closest('[data-key]');
    if (input && input.type !== 'checkbox' && input.tagName !== 'SELECT') {
      const [id, field] = fieldOf(input);
      apply(setSetting(graph, id, field[0], readField(field, input.value)), { key: `type:${id}:${field[0]}` });
    }
    if (event.target.matches('.canvas-name')) { graph = { ...graph, name: event.target.value.trim() || 'Untitled canvas' }; saveSoon(); }
  });
  el.addEventListener('change', async (event) => {
    const input = event.target.closest('[data-key]');
    if (input && (input.type === 'checkbox' || input.tagName === 'SELECT')) {
      const [id, field] = fieldOf(input);
      apply(setSetting(graph, id, field[0], readField(field, input.type === 'checkbox' ? input.checked : input.value)));
      return;
    }
    if (event.target.matches('.frame-label')) {
      apply(renameGroup(graph, event.target.closest('[data-group]').dataset.group, event.target.value));
      return;
    }
    if (!event.target.matches('[data-pick]')) return;
    if (saveTimer) await saveNow().catch(() => {});
    const id = event.target.value;
    let next = newGraph();
    if (id) {
      try { next = await json(await fetchImpl(`/api/graphs/${id}`)); } catch { next = saved.find((g) => g.id === id) || next; }
    }
    openGraph(next);
  });

  // ---------------------------------------------------------------- keys
  el.addEventListener('keydown', (event) => {
    if (event.target.closest('dialog')) return;   // a question or the shortcuts list: its keys are its own
    const typing = !!event.target.closest('input, textarea, select');
    if (event.key === ' ' && !typing && !event.target.closest('button')) { spaceHeld = true; renderTools(); event.preventDefault(); return; }
    const action = actionFor(event, { typing });
    if (!action || !actions[action]) return;
    if (action === 'add' && event.target.closest('.canvas-menu')) return;   // Tab moves through the menu
    event.preventDefault();
    actions[action]();
  });
  el.addEventListener('keyup', (event) => { if (event.key === ' ' && spaceHeld) { spaceHeld = false; renderTools(); } });

  el.onSheetClose = () => { clearTimeout(timer); clearTimeout(watchTimer); if (saveTimer) saveNow().catch(() => {}); };

  // a run that is already going (the tab was reopened) is picked back up
  (async () => {
    await loadList();
    loadKits();
    let running = null;
    try { ({ running } = await json(await fetchImpl('/api/graph-runs'))); } catch { /* an older server */ }
    if (!el.isConnected) return;   // left before it loaded
    openGraph(saved.find((g) => g.id === openId) || (running && saved.find((g) => g.id === running.graph)) || saved[0] || newGraph());
    watch();   // follows this canvas's run, or shows another's above the board
    // ready for its shortcuts, but no ring round the whole board until a key is pressed
    board.classList.add('quiet');
    board.addEventListener('keydown', () => board.classList.remove('quiet'), { once: true });
    board.focus({ preventScroll: true });
  })();
  return { element: el };
}

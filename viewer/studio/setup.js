// Setup: what is installed, what the rest would cost, and the only place a download can be
// started. Reads GET /api/catalog (viewer/backend_catalog.py). The words, the order and the
// questions live in setup-list.js; this file draws them and starts what is agreed to.
//
// Nothing is fetched before the user has said yes to that one thing, with its size, source and
// licence in front of them (CLAUDE.md, "Weights are never downloaded without an explicit choice").

import { showsCaveat } from '../components/gated-caveat.js';
import { panelState, runTitle } from '../components/setup-progress.js';
import { helperCardHtml } from './helpers.js';
import { esc, icon } from './html.js';
import { ask, attachMenu } from './menus.js';
import { cardSize, downloadQuestion, formatBytes, partGone, rebuildQuestion, removeQuestion, setupGroups, setupSummary, setupWords, sizeWords } from './setup-list.js';
import { savedTheme, setTheme } from './theme.js';

export { cardSize };

const s = (id) => document.getElementById(id);

// `panelFor` is the backend whose run the progress panel shows. It outlives the run, so the
// result stays under the row that started it. `panel` is that same backend and `action` is what
// it was asked to do, so the title can be worked out again from any event.
const state = { catalog: null, source: null, running: null, panelFor: null, panel: null,
  action: 'download', tab: null, renderToken: 0, hfAccess: {}, open: new Set() };

/** Put the progress panel right under the row it belongs to: at the end of a long list the bar
 *  was off-screen, and a click on Set up looked like it had done nothing (issue #36). */
function placeRunPanel() {
  const row = state.panelFor
    && s('setup-backends').querySelector(`[data-backend="${CSS.escape(state.panelFor)}"]`);
  if (row) row.after(s('setup-run'));
}

/** One download row. The name is the file; the link stays the repo it comes from. Two files can
 *  share a repo (Qwen's text encoder and its vision projector), and the repo name alone made
 *  them look like one download. One size: measured when the file is here, else the advertised. */
export function weightRow(weight) {
  const name = weight.label || weight.source || '';
  const source = weight.source && weight.source !== name
    ? `<br><a href="${weight.source_url}" target="_blank" rel="noopener">${weight.source}</a>`
    : '';
  const linked = source
    ? name
    : `<a href="${weight.source_url}" target="_blank" rel="noopener">${name}</a>`;
  const size = weight.present ? (weight.human_present || '') : (weight.human_expected || '');
  const note = weight.note ? `<br><small>${weight.note}</small>` : '';
  return `${linked}${source} · ${size}${note}`;
}

/** Turn a repo path the row mentions into a link the lab can open. */
export function linkRepoPaths(text) {
  const path = 'docs/hunyuan-mlx-recipes.md';
  const link = `<a href="/${path}" target="_blank" rel="noopener">${path}</a>`;
  return String(text).split(path).join(link);
}

/** Every row on the page: a name, one line, how it stands, its button, and the rest folded away. */
function row({ id, name, pill = '', line, meta = '', on = 'off', more = '', open = false }) {
  const el = document.createElement('article');
  el.className = 'setup-row';
  el.dataset.backend = id;
  el.innerHTML = `<details ${open || state.open.has(id) ? 'open' : ''}><summary><i class="dot ${on}" aria-hidden="true"></i>
      <span class="who"><b>${esc(name)}${pill ? ` <span class="pill">${esc(pill)}</span>` : ''}</b><span>${line}</span>${meta ? `<span class="meta">${meta}</span>` : ''}</span></summary>
    <div class="more">${more}</div></details><div class="act"></div>`;
  el.querySelector('details').addEventListener('toggle', (event) => { state.open[event.target.open ? 'add' : 'delete'](id); });
  return el;
}

function button(words, className, onclick) {
  return Object.assign(document.createElement('button'), { type: 'button', textContent: words, className, onclick });
}

const readyMark = () => Object.assign(document.createElement('span'), { className: 'ready', innerHTML: `${icon('check', 's')}Ready` });

const STATE_WORDS = { ready: ['ok', 'Installed'], partial: ['warn', 'Partly downloaded'], missing: ['off', 'Not installed'], unsupported: ['off', 'Not for this machine'] };

function backendRow(backend, { readOnly = false, first = false } = {}) {
  // readOnly: another machine's list. What it is and what it costs, no state (this disk says
  // nothing about that machine) and no buttons.
  const [on, how] = readOnly ? ['off', ''] : STATE_WORDS[backend.state] || STATE_WORDS.missing;
  const words = setupWords(backend);
  const caveats = [!readOnly && backend.platform_note, showsCaveat(backend, readOnly ? {} : state.hfAccess) && backend.caveat].filter(Boolean);
  const el = row({
    id: backend.id, name: words.name, on, pill: backend.recommended ? 'Start here' : '',
    line: esc(words.line), meta: [words.model !== words.name && words.model, how, sizeWords(backend, { readOnly })].filter(Boolean).map(esc).join(' · '),
    more: `<p>${esc(backend.best_for)}</p><p>${esc(backend.tradeoff)}</p>
      ${caveats.map((text) => `<p class="notebox">${text}</p>`).join('')}
      <h4>What gets downloaded</h4>
      <ul>${backend.weights.map((w) => `<li>${weightRow(w)}</li>`).join('')}${(backend.also_fetches || []).map((x) => `<li><a href="${x.from}" target="_blank" rel="noopener">${x.what}</a> · ${x.size} · ${x.licence}</li>`).join('')}</ul>
      ${backend.extra_steps.length ? `<p>${backend.extra_steps.map(linkRepoPaths).join('<br>')}</p>` : ''}
      <p>Licence: ${backend.license.name}. <a href="${backend.license.url}" target="_blank" rel="noopener">Read it here</a>.</p>`,
  });
  if (readOnly) return el;
  if (caveats.length && backend.state !== 'ready') el.querySelector('.who').insertAdjacentHTML('beforeend', caveats.map((text) => `<span class="caveat">${text}</span>`).join(''));
  const act = el.querySelector('.act');
  // Driven by the server's `action`, not worked out from the state here. A built tree with no
  // weights gets Download, which fetches them. Set up is only for a tree that is not built yet:
  // running a finished bootstrap again fails on its own patches.
  const LABELS = { build: 'Set up', download: 'Download', resume: 'Resume download' };
  if (backend.supported_here === false) {
    act.innerHTML = '<span class="meta">Not on this system yet</span>';   // the note in its details says why
  } else if (backend.action === 'none') {
    act.append(readyMark());
  } else if (backend.action === 'manual') {
    // Some the studio cannot install for you (the older Hunyuan shape stage is a deliberate
    // manual clone, because it is Tencent-licensed code): show the command, not a dead button.
    act.append(Object.assign(document.createElement('span'), { className: 'meta', textContent: 'By hand' }));
    const how_ = document.createElement('p');
    how_.append('To install it, run ', Object.assign(document.createElement('code'), { textContent: backend.install }));
    el.querySelector('.more').prepend(how_);
  } else {
    const go = button(LABELS[backend.action], first ? 'primary' : 'ghost', async () => {
      if (await ask(downloadQuestion(backend))) startDownload(backend, go);   // the cost, then the question
    });
    act.append(go);
  }
  // A build that lost part of itself otherwise reads as "not installed" with nothing to act on:
  // say so on the row, and name the missing piece in its details.
  if (partGone(backend)) {
    el.querySelector('.who').insertAdjacentHTML('beforeend', '<span class="caveat">Part of it went missing. Set up puts it back.</span>');
    el.querySelector('.more').prepend(Object.assign(document.createElement('p'), { className: 'setup-build-hint meta', textContent: backend.build_hint }));
  }
  // An installed build older than one of our patches, or upstream's old NVIDIA download, which
  // Rebuild swaps for ours (that one downloads).
  if (backend.rebuild_reason && backend.supported_here !== false) {
    const rebuild = button(backend.rebuild_downloads ? 'Update' : 'Rebuild', 'ghost', async () => {
      if (await ask(rebuildQuestion(backend))) startDownload(backend, rebuild, 'rebuild');
    });
    act.append(rebuild);
  }
  // Remove is about bytes on disk, not about whether the thing works. Only what it would free:
  // files another one shares (the background remover) stay.
  if ((backend.bytes_removable ?? backend.bytes_present) > 0) {
    const remove = button(`Remove, frees ${formatBytes(backend.bytes_removable ?? backend.bytes_present)}`, 'danger small', () => removeFiles(backend, remove));
    el.querySelector('.more').append(remove);
  }
  return el;
}

/** Reclaim the disk. Kept apart from cancelling a download: that leaves partial files to resume
 *  from, and clearing them would turn a pause into a restart. */
async function removeFiles(backend, remove) {
  const typed = await ask(removeQuestion(backend));
  if (typed === null) return;
  if (typed.trim().toLowerCase() !== backend.id.toLowerCase()) {
    await ask({ title: 'Nothing was deleted', text: `You typed "${typed}". It asked for "${backend.id}".`, no: '' });
    return;
  }
  remove.disabled = true;
  try {
    const response = await fetch(`/api/setup/${encodeURIComponent(backend.id)}/remove`, { method: 'POST' });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  } catch (error) {
    await ask({ title: 'It could not be removed', text: error.message, no: '' });
  }
  load();
}

function openRunPanel(backend, action, detail) {
  s('setup-run').hidden = false;
  s('setup-run-cancel').hidden = false;
  s('setup-run-title').textContent = runTitle(backend, action, null);
  s('setup-run-detail').textContent = detail;
  s('setup-log').textContent = '';
}

async function startDownload(backend, button, action = 'download') {
  button.disabled = true;
  openRunPanel(backend, action, 'Starting…');
  s('setup-run-bar').style.width = '0%';
  state.panelFor = backend.id;
  state.panel = backend;
  state.action = action;
  placeRunPanel();
  s('setup-run').scrollIntoView({ block: 'nearest' });
  try {
    const response = await fetch(`/api/setup/${encodeURIComponent(backend.id)}/${action}`, {
      method: 'POST',
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    state.running = backend.id;
    watch(payload);
  } catch (error) {
    button.disabled = false;
    s('setup-run-detail').textContent = `Could not start: ${error.message}`;
  }
}

function resume(run) {
  const found = state.catalog.backends.find((b) => b.id === run.backend);
  const backend = found || { label: run.backend };
  const action = run.rebuild ? 'rebuild' : 'download';
  openRunPanel(backend, action, 'Picking it back up…');
  state.running = run.backend;
  state.panelFor = run.backend;
  state.panel = backend;
  state.action = action;
  placeRunPanel();
  watch(run);
}

function watch(payload) {
  state.source?.close();
  state.source = new EventSource(payload.events_url);
  state.source.onmessage = (message) => applyEvent(JSON.parse(message.data));
  s('setup-run-cancel').onclick = async () => {
    await fetch(`/api/setup/${encodeURIComponent(state.running)}/cancel`, { method: 'POST' });
  };
}

function applyEvent(event) {
  if (!event) return;
  if (typeof event.overall_pct === 'number') {
    s('setup-run-bar').style.width = `${event.overall_pct}%`;
  }
  // A compile has no percentage to show; an empty bar for half an hour reads as stuck.
  s('setup-run-bar').classList.toggle('busy',
    event.phase === 'building' || event.phase === 'queued');
  // The title follows the run, so a finished setup says so instead of announcing a download
  // that ended ten minutes ago. It is the line the log scrolls away from, and the state it is
  // painted with: a finished panel goes green rather than sitting at 100% looking unfinished.
  s('setup-run-title').textContent = runTitle(state.panel, state.action, event);
  s('setup-run').className = `setup-run ${panelState(event)}`;
  if (event.detail) s('setup-run-detail').textContent = event.detail;
  if (event.log) {
    const log = s('setup-log');
    log.textContent += `${event.log}\n`;
    log.scrollTop = log.scrollHeight;
  }
  if (event.phase === 'done' || event.phase === 'error' || event.phase === 'cancelled') {
    state.source?.close();
    state.source = null;
    state.running = null;
    s('setup-run-cancel').hidden = true;
    load();
  }
}

/** This machine's backends: its own tab's list, or every backend on an unknown machine. */
function hereBackends(catalog) {
  return (catalog.views && catalog.views[catalog.host.id]) || catalog.backends;
}

/** One button per kind of machine. This machine's opens first and is the only one with anything
 *  to press; the others say what that machine would get. */
function renderTabs(catalog) {
  const here = catalog.host.id;
  if (!state.tab) state.tab = catalog.platforms.some((p) => p.id === here) ? here : catalog.platforms[0].id;
  s('setup-tabs').replaceChildren(...catalog.platforms.map((platform) => {
    const tab = button(platform.id === here ? 'This machine' : platform.label, '', () => {
      state.tab = platform.id;
      renderTabs(catalog);
      s('setup-summary').textContent = setupSummary(catalog, state.tab);
      renderBackends(catalog);
    });
    tab.setAttribute('aria-pressed', String(platform.id === state.tab));
    return tab;
  }));
}

function group(title, hint, rows) {
  const el = document.createElement('section');
  el.className = 'setup-group';
  el.innerHTML = `<h2>${esc(title)}</h2><p class="hint">${esc(hint)}</p>`;
  el.append(...rows);
  return el;
}

async function renderBackends(catalog) {
  // Renders can overlap (startup and changing the machine both load). Ask everything first, then
  // write in one go, and only if no newer render has started since.
  const token = ++state.renderToken;
  const readOnly = state.tab !== catalog.host.id;
  const [blender, gltfpack, hf, folder, helper] = readOnly ? [] : await Promise.all([blenderCard(), gltfpackCard(), hfCard(), modelsFolderCard(), helperCard()]);
  if (token !== state.renderToken) return;
  const host = s('setup-backends');
  host.after(s('setup-run')); // park it outside the rows before they are rebuilt
  const platform = catalog.platforms?.find((p) => p.id === state.tab);
  if (platform?.coming) {
    host.innerHTML = `<p class="notebox">Nothing here runs on ${esc(platform.label)} yet.</p>`;
    return;
  }
  const list = readOnly ? catalog.views[state.tab] : hereBackends(catalog);
  const fresh = !readOnly && !list.some((b) => b.state === 'ready');
  const groups = setupGroups(list);
  // one orange button on a new machine: the first thing to press
  const next = fresh ? groups.flatMap((g) => g.items).find((b) => b.recommended && b.action !== 'none') : null;
  // a missing Blender goes first: Finish can't run without it, and at the bottom nobody reached it
  const blenderMissing = blender && blender.dataset.found !== '1';
  const parts = [];
  if (blenderMissing) parts.push(group('Needed first', 'Finish and Rig work through Blender, a free 3D app.', [blender]));
  if (folder || hf) parts.push(group('Before you download', 'Where the files go, and the sign-in a few of them ask for.', [folder, hf].filter(Boolean)));
  for (const { id, title, hint, items } of groups) {
    const rows = items.map((backend) => backendRow(backend, { readOnly, first: backend === next }));
    if (id === 'tool') rows.push(...[blenderMissing ? null : blender, gltfpack].filter(Boolean));
    parts.push(group(title, hint, rows));
  }
  if (helper) parts.push(group('Another computer', 'Share the work with a second machine on your Wi-Fi.', [helper]));   // last: an extra, not something a first install needs
  host.replaceChildren(...parts);
  placeRunPanel();
}

/** A GET that answers null when the studio is older or the call fails: the row then says so. */
async function told(path) {
  try {
    const response = await fetch(path);
    return response.ok ? await response.json() : null;
  } catch { return null; }
}

/* Hugging Face sign-in. Some models are gated (DINOv3 for TRELLIS.2, Stable Fast 3D). The token
 * goes to the lab, which checks it with Hugging Face and saves it where `hf auth login` would;
 * it is never shown again. */
async function hfCard() {
  const st = await told('/api/hf/status');
  const signedIn = Boolean(st?.signed_in);
  // The other rows render after this one and read it to drop warnings already met.
  state.hfAccess = Object.fromEntries((st ? st.repos : []).map((r) => [r.repo, r.access]));
  const el = row({ id: 'huggingface', name: 'Hugging Face sign-in', on: signedIn ? 'ok' : 'off',
    line: 'Two models ask you to accept their licence there first.', meta: signedIn ? `Signed in as ${esc(st.user)}` : 'Not signed in',
    more: `<ul>${(st ? st.repos : []).map((r) => `<li><code>${esc(r.repo)}</code> for ${esc(r.for)}: ${r.access === 'yes' ? 'you have access'
      : r.access === 'no' ? `<a href="${esc(r.request_url)}" target="_blank" rel="noopener">Ask for access</a> (someone there approves it)` : 'sign in to check'}</li>`).join('')}</ul>` });
  if (signedIn) { el.querySelector('.act').append(readyMark()); return el; }
  const form = document.createElement('form');
  form.className = 'setup-form';
  form.innerHTML = `<label class="field">Your token<input type="password" placeholder="hf_…" autocomplete="off"></label><button class="ghost">Sign in</button>
    <p class="hint" aria-live="polite">Make one at <a href="https://huggingface.co/settings/tokens" target="_blank" rel="noopener">huggingface.co/settings/tokens</a>, with the type Read. Signing in downloads nothing.</p>`;
  const input = form.querySelector('input'), note = form.querySelector('p');
  form.onsubmit = async (event) => {
    event.preventDefault();
    form.querySelector('button').disabled = true;
    note.textContent = 'Checking with Hugging Face…';
    try {
      const response = await fetch('/api/hf/sign-in', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: input.value }) });
      const result = await response.json();
      input.value = '';
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      load();
    } catch (error) {
      note.textContent = error.message;
      form.querySelector('button').disabled = false;
    }
  };
  el.querySelector('.more').append(form);
  el.querySelector('.act').append(button('Sign in', 'ghost', () => { el.querySelector('details').open = true; input.focus(); }));
  return el;
}

/* Where models go. They run to tens of GB, and a small system drive fills up: pick a folder on
 * any drive before downloading. Models already downloaded stay where they are. */
async function modelsFolderCard() {
  const st = await told('/api/models-folder');
  if (!st) return null;   // an older studio
  const where = (path) => path || st.default;
  const el = row({ id: 'models-folder', name: 'Models folder', on: 'ok', line: `Downloads go to ${esc(where(st.in_use))}`,
    more: `<form class="setup-form"><label class="field">Folder<input type="text" placeholder="/Volumes/Models (empty: the usual places)"></label><button class="ghost">Save</button>
      <p class="hint" aria-live="polite">Models are big. Pick a folder on another drive before you download. The ones you have stay where they are: move them yourself, or download them again.</p></form>` });
  const form = el.querySelector('form'), input = form.querySelector('input'), note = form.querySelector('p');
  input.value = st.saved || '';
  const restart = (path) => { note.textContent = `Restart the studio (stop it, then ./lab) to use ${where(path)}.`; };
  if (st.restart_needed) restart(st.saved);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const save = form.querySelector('button');
    save.disabled = true;
    try {
      const response = await fetch('/api/models-folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: input.value }) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      if (result.restart_needed) restart(result.saved);
      else note.textContent = 'Saved. Nothing changes.';
    } catch (error) { note.textContent = error.message; }
    save.disabled = false;
  };
  el.querySelector('.act').append(button('Change', 'ghost', () => { el.querySelector('details').open = true; input.focus(); }));
  return el;
}

/* Helper machine: a second computer on your Wi-Fi that does jobs for this studio (docs/helper.md).
 * The switch opens a second, helper-only listener on this machine's home-network address; off,
 * nothing listens. "Add a helper" shows the address and a one-time key, once: it is kept only in
 * this card's memory and gone on the next reload. The words are in helpers.js. */
async function helperCard() {
  let now = await told('/api/helpers');
  if (!now) return null;   // an older studio
  const card = document.createElement('div');
  card.className = 'setup-helper';
  card.dataset.backend = 'helper-machine';
  const labels = Object.fromEntries((state.catalog?.picture_engines || []).map((e) => [e.id, e.label]));
  let added = null, note = '';
  const post = async (path, body = {}) => {
    const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const result = await response.json();
    if (result.helpers) now = result;   // every answer carries the card's new state, a refusal too
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    return result;
  };
  const act = async (work) => {
    card.querySelectorAll('button, input').forEach((el) => { el.disabled = true; });
    try { note = (await work()) || ''; } catch (error) { note = error.message; }
    draw();
  };
  function draw() {
    card.innerHTML = helperCardHtml(now, { added, note, labels });
    card.querySelector('[data-helper-listen]').onchange = (event) => act(async () => {
      added = null;
      await post('/api/helpers/listen', { on: event.target.checked });
    });
    card.querySelector('[data-helper-add]')?.addEventListener('click', () => act(async () => {
      added = (await post('/api/helpers/add')).added;
    }));
    card.querySelectorAll('[data-helper]').forEach((row) => {
      const id = encodeURIComponent(row.dataset.helper);
      row.querySelector('[data-helper-test]')?.addEventListener('click', () => {
        card.querySelector('[data-helper-note]').textContent = 'Sending a small file there and back…';
        act(async () => (await post(`/api/helpers/${id}/test`)).test.words);
      });
      row.querySelector('[data-helper-forget]').addEventListener('click', () => act(async () => {
        if (added?.id === row.dataset.helper) added = null;
        await post(`/api/helpers/${id}/forget`);
      }));
    });
  }
  draw();
  return card;
}

/* Blender is the one requirement the studio never installs on a Mac: it is an application people
 * choose for themselves. Finish and Rig need it, so its state belongs here, before anyone presses
 * Finish and finds out. */
async function blenderCard() {
  const caps = await told('/api/finish/capabilities');
  const found = Boolean(caps?.blender && !caps.blender_problem);
  const el = row({ id: 'blender', name: 'Blender', on: found ? 'ok' : 'off', line: 'Finish and Rig use it in the background.',
    meta: found ? `Version ${esc(caps.blender_version || '')}` : 'Not found',
    more: found ? `<p>Found at <code>${esc(caps.blender)}</code></p>` : `<p>${esc(caps?.blender_problem || 'Install it, then open this page again.')}</p>` });
  el.dataset.found = found ? '1' : '';
  if (found) el.querySelector('.act').append(readyMark());
  // Linux: install blender.org's LTS build from here (scripts/bootstrap_blender.py).
  else if (caps?.blender_installable) installer(el, { path: '/api/blender/install', title: 'Install Blender 4.2 LTS?', what: 'From blender.org, licence GPL. About 380 MB to download, about 1 GB unpacked in your home folder (~/blender-lts). No admin rights needed.' });
  else el.querySelector('.act').innerHTML = '<a class="ghost" href="https://www.blender.org/download/" target="_blank" rel="noopener">Get Blender</a>';
  return el;
}

/* gltfpack shrinks props' files. Optional: without it props still split and bake, just bigger. A
 * small MIT tool, so Setup offers it on every machine with a build (scripts/bootstrap_gltfpack.py). */
async function gltfpackCard() {
  const tools = await told('/api/props/tools');
  const found = Boolean(tools?.gltfpack);
  const el = row({ id: 'gltfpack', name: 'Smaller props', on: found ? 'ok' : 'off', line: 'Makes the files of split props much smaller, good for web games.',
    meta: `gltfpack · ${found ? 'Installed' : 'Optional'}`,
    more: found ? `<p>Found at <code>${esc(tools.gltfpack)}</code></p>` : '<p>Without it props still work, just bigger.</p>' });
  if (found) el.querySelector('.act').append(readyMark());
  else if (tools?.gltfpack_installable) installer(el, { path: '/api/gltfpack/install', title: 'Install gltfpack 1.3?', what: 'From GitHub, licence MIT. Under 2 MB, into vendor/gltfpack/ in this folder. No admin rights needed.' });
  else el.querySelector('.act').innerHTML = '<a class="ghost" href="https://github.com/zeux/meshoptimizer/releases" target="_blank" rel="noopener">Get gltfpack</a>';
  return el;
}

/** An Install button for a small tool: ask, start it, and say how it goes on the row. */
function installer(el, { path, title, what }) {
  const progress = Object.assign(document.createElement('p'), { textContent: what });
  progress.setAttribute('aria-live', 'polite');
  el.querySelector('.more').append(progress);
  const go = button('Install', 'ghost', async () => {
    if (!await ask({ title, text: what, yes: 'Install' })) return;
    go.disabled = true;
    el.querySelector('details').open = true;
    try {
      const response = await fetch(path, { method: 'POST' });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      const source = new EventSource(payload.events_url);
      source.onmessage = (message) => {
        const event = JSON.parse(message.data);
        if (event.message) progress.textContent = event.message;
        if (event.phase === 'setup_done') { source.close(); load(); }
      };
    } catch (error) {
      progress.textContent = `Could not start: ${error.message}`;
      go.disabled = false;
    }
  });
  el.querySelector('.act').append(go);
}

export async function load() {
  try {
    const response = await fetch('/api/catalog');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.catalog = await response.json();
    if (state.catalog.platforms) renderTabs(state.catalog); else state.tab = state.catalog.host.id;
    s('setup-summary').textContent = setupSummary(state.catalog, state.tab);
    await renderBackends(state.catalog);
    // A setup runs for up to an hour. Reloaded or reopened mid-run, pick it back up; the
    // event stream replays from the start, so the bar and the log come back whole.
    if (state.catalog.running_setup && !state.source) resume(state.catalog.running_setup);
  } catch (error) {
    s('setup-summary').textContent = `Could not read what is installed: ${error.message}`;
  }
}

/** Help, and Light or Dark: the same menu the studio's other places have. */
function wireMenu() {
  attachMenu(s('helpBtn'), s('helpMenu'), { side: 'right' });
  const picks = s('themeSeg').querySelectorAll('[data-theme-pick]');
  const show = () => picks.forEach((pick) => pick.setAttribute('aria-pressed', String(pick.dataset.themePick === savedTheme())));
  picks.forEach((pick) => { pick.onclick = () => { setTheme(pick.dataset.themePick); show(); }; });
  show();
}

// A browser opens the page and reads the catalogue. Node imports this file to test it, and has
// no document.
if (typeof document !== 'undefined') { wireMenu(); load(); }

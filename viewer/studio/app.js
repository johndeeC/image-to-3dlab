// AssetFurnace studio: a rail of places (Library, Create, Sound, Canvas) and one asset page with
// the 3D view and its steps. This file holds what the page knows and joins the parts together;
// the words, the markup and the rules live in the modules beside it, where Node can test them.

import { stepState, stepDone, statusText, displayModel, canFixShown, fixBlockedNote, engineOf, servedUrl, visibleFamilies, madeVersion, engineChoices, isModelFile, duration, sizeText, deletionWords, statsRows, canReveal, robloxLines } from './library.js';
import { parseRoute, routeHash, railItem, openingPlace } from './router.js';
import { savedTheme, setTheme } from './theme.js';
import { attachMenu, ask } from './menus.js';
import { esc, icon } from './html.js';
import { familyCard, propCards, makingCard, kitCard, emptyLibrary, filtersOn, versionItems } from './gallery.js';
import { stripSteps, openingStep, stepView, nextAfter, downloadFor, fileSummary, startedFrom } from './step-view.js';
import { runStrip, runBody, runFoot } from './run-panel.js';
import { clock, runLine, runState, tabTitle, pageTitle } from './run-words.js';
import { createStudioViewer } from './viewer.js';
import { readyEngines, readableLog, copyDetails, logScroll } from './jobs.js';
import { stepBody, wireStep, wireBrush, wireVersions } from './steps.js';
import { retryWant, stoppedStep } from './plan.js';
import { closeBrushStage } from './brush.js';
import { openCreate, runChain } from './create.js';
import { openActivity, openAbout, openGuide, openReport, closeSheet, usageNotice, openNews, refreshNews } from './pages.js';
import { mountSkins } from './skins.js';
import { installTooltips } from './tooltips.js';
import { setLibraryLoading, showLibraryError, showLibraryLoadError, runLibraryLoad } from './library-loading.js';
import { createLibraryPictureLoader } from './library-picture.js';
import { pickFromLibrary } from './picker.js';
import { thumbFile, createThumbCache, createThumbQueue } from './model-thumbs.js';
import { createThumbnailRenderer } from './model-thumb-renderer.js';
import { gearPrompt, kitsWith, tryPlans } from './kit.js';
import { openKitPane } from './kit-pane.js';
import { openCanvasPane } from './canvas-pane.js';
import { openSoundPlace } from './sound-place.js';
import { mountFootsteps, closeFootsteps } from './footsteps-pane.js';
import { clipName } from './moves.js';
import { hereWords, pairedHelpers, lostHelperButtons } from './helpers.js';
import { openFromVideo } from './copy-video.js';

const $ = (id) => document.getElementById(id);
const PAGE = 48;   // cards before "Show more"
installTooltips();

// ------------------------------------------------------------------ what the page knows
let base = '/output/';
let assets = [], kits = [];
let filter = 'all', query = '', showHidden = false, limit = PAGE;
let stageFilter = 'all', engineFilter = 'all', starredOnly = false, sortBy = 'newest';
let engines = [], presets = [], yourMoves = [], moveImport = null, moveMaker = null, recipes = null, frontBack = null, pictureEngines = [], helpers = [], here = 'This Mac';
let blenderReady = true;      // Finish and Split need Blender; the Finish step says so before anyone clicks
let libraryReady = false, libraryLoadToken = 0, toolsReady = null, busy = false;

let place = null;             // the place on screen
let current = null;           // the asset on its page
let openStep = null;          // the step open on it; the 3D view shows what that step made
let viewingSkin = null;       // a skin id when the 3D view shows one of the model's skins
let comparing = false;        // the view shows two pictures side by side instead (a skin's, a kept back)
let shownKey = null;          // what the 3D view holds, so opening a step twice does not load it twice
let playNext = null;          // the move to open on: the one just made
let wanted = null;            // {id, step, play, prop}: how to open an asset the address is about to name

let making = null;            // the run going on, or the last one until it is put away
let createHandle = null, createInput = null;   // Create's form, and the Library picture in it
let copyVideo = null;         // what Copy a video allows and says (viewer/actionmesh_api.py); null on a server without it
let soundPane = null, kitPane = null;
const kitQueue = [];          // Redo / ×2-×4 tries waiting their turn: the studio runs one thing at a time
let kitReturn = null;         // the kit to go back to once its tries are done

const url = (relative) => servedUrl(base, relative);
const fileName = (relative) => relative?.split('/').pop() ?? '';
// A picture redrawn, brushed or swapped keeps its file name: ask past the browser's copy
const fresh = (relative) => `${url(relative)}?v=${Date.now()}`;
const postJson = (path, body) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const running = () => !!making && !making.failed && !making.finished;
const when = (asset) => new Date(asset.updated * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

// ------------------------------------------------------------------ places
const HOSTS = { library: 'libraryPlace', asset: 'assetPlace', making: 'assetPlace', file: 'assetPlace', create: 'createPlace', sound: 'soundPlace', canvas: 'canvasPlace', kit: 'kitPlace' };
let libraryScroll = 0;

/** Put one place on screen and light its item on the rail. What it shows is the caller's job. */
function showPlace(next) {
  const host = HOSTS[next] || 'pagePlace', before = place;
  if (before === 'library' && next !== 'library') libraryScroll = $('libScroll').scrollTop;
  if (before !== next) leavePlace(before, next);
  place = next;
  document.querySelectorAll('#places > .place').forEach((section) => { section.hidden = section.id !== host; });
  document.querySelectorAll('.rail [data-go]').forEach((item) => {
    if (item.dataset.go === railItem(next)) item.setAttribute('aria-current', 'page'); else item.removeAttribute('aria-current');
  });
  document.title = pageTitle(next, { run: making });   // an asset, a kit and a file put their name on it next
  viewer.setActive(host === 'assetPlace');
  if (next === 'library') $('libScroll').scrollTop = libraryScroll;
  [helpMenu, filterMenu, versionMenu, moreMenu, infoMenu].forEach((menu) => menu.close());
}

function leavePlace(before, next) {
  if (['asset', 'making', 'file'].includes(before)) { closeBrushStage($('stage')); closeFootsteps($('steps')); }
  if (before === 'canvas') closeSheet($('canvasPlace'));   // saves the canvas on its way out
  if (before === 'kit') { closeSheet($('kitPlace')); kitPane = null; }
  if (before === 'sound') soundPane?.quiet();
  if (HOSTS[before] === undefined && HOSTS[next] !== undefined) $('pagePlace').innerHTML = '';
}

/** Go somewhere. The address changes, and route() shows it. */
function go(next, id = null, { replace = false } = {}) {
  const hash = routeHash(next, id);
  if (location.hash === hash) { route(); return; }
  if (replace) { history.replaceState(null, '', hash); route(); } else location.hash = hash;
}

function openAsset(asset, how = {}) {
  if (!asset) { go('library'); return; }
  wanted = { id: asset.id, ...how };
  go('asset', asset.id, { replace: how.replace });
}

const PAGES = {
  activity: (host) => openActivity(host, { report: (about) => { reportAbout = about; go('report'); } }), guide: (host) => openGuide(host), about: (host) => openAbout(host),
  news: (host) => openNews(host, showNewsCount), report: (host) => openReport(host, reportOn()),
};
let reportAbout = null;       // the failed step Report was pressed on, if one was
const reportOn = () => { const about = reportAbout || {}; reportAbout = null; return about; };

async function route() {
  let at = parseRoute(location.hash);
  if (!at) {
    at = { place: openingPlace({ running: running(), count: assets.length }), id: null };
    history.replaceState(null, '', routeHash(at.place));
  }
  if (PAGES[at.place]) { showPlace(at.place); PAGES[at.place]($('pagePlace')); return; }
  if (at.place === 'library') { showPlace('library'); renderLibrary(); return; }
  if (at.place === 'making') { if (making) showMaking(); else go('library', null, { replace: true }); return; }
  if (at.place === 'file') { if (openedFile) showOpened(); else go('library', null, { replace: true }); return; }
  if (at.place === 'create') { showPlace('create'); await toolsReady; if (place === 'create' && !createHandle) mountCreate(); return; }
  if (at.place === 'sound') { showPlace('sound'); showSound(); return; }
  if (at.place === 'canvas') { showPlace('canvas'); await toolsReady; if (place === 'canvas') showCanvas(at.id); return; }
  if (at.place === 'kit') { showKit(at.id); return; }
  let asset = assets.find((a) => a.id === at.id);
  if (!asset) { await refreshAssets(); asset = assets.find((a) => a.id === at.id); }   // made by an agent since this page opened
  if (!asset) { go('library', null, { replace: true }); return; }
  const how = wanted?.id === asset.id ? wanted : {};
  wanted = null;
  show(asset, how);
}
window.addEventListener('hashchange', route);

// ------------------------------------------------------------------ the Library
// Cards with no picture get one rendered from their model: one at a time, only when the card is
// on screen, kept afterwards. A hidden tab renders nothing.
const thumbRenderer = createThumbnailRenderer();
const thumbCache = createThumbCache({ storage: (() => { try { return window.localStorage; } catch { return null; } })(), limit: 60 });
const showThumb = (selector, matches, data) => document.querySelectorAll(selector).forEach((image) => {
  if (!matches(image)) return;   // the card was redrawn or filtered away
  image.src = data;
  image.classList.remove('mark');   // the logo's size and dimming belong to the logo
});
const thumbQueue = createThumbQueue({
  render: (file) => thumbRenderer.render(url(file)), cache: thumbCache, limit: 60, isHidden: () => document.hidden,
  onThumb: ({ id }, data) => showThumb('[data-thumb-id]', (image) => image.dataset.thumbId === id, data),
});
const fileThumbs = createThumbQueue({
  render: (file) => thumbRenderer.render(url(file)), cache: thumbCache, isHidden: () => document.hidden,
  onThumb: ({ file }, data) => showThumb('[data-kit-file]', (image) => image.dataset.kitFile === file, data),
});
const wantFileThumb = (image, file) => { if (fileThumbs.offer({ file }) !== 'cached') fileThumbs.enqueue({ file }); };
document.addEventListener('visibilitychange', () => { if (!document.hidden) { thumbQueue.resume(); fileThumbs.resume(); } });
const thumbItems = new WeakMap();
let thumbObserver = null;

function watchThumb(image, asset) {
  const item = { id: asset.id, file: thumbFile(asset) };
  if (!item.file) return;
  if (thumbQueue.offer(item) === 'cached') return;
  if (typeof IntersectionObserver === 'undefined') { thumbQueue.enqueue(item); return; }
  if (!thumbObserver) {
    thumbObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        thumbObserver.unobserve(entry.target);
        thumbQueue.enqueue(thumbItems.get(entry.target));
      }
    }, { root: $('libScroll'), rootMargin: '160px' });
  }
  thumbItems.set(image, item);
  thumbObserver.observe(image);
}

function renderEngineChoices() {
  const select = $('engineFilter'), choices = engineChoices(assets);
  if (engineFilter !== 'all' && !choices.includes(engineFilter)) engineFilter = 'all';
  select.innerHTML = `<option value="all">Any engine</option>${choices.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join('')}`;
  select.value = engineFilter;
}

function renderLibrary() {
  if (!libraryReady || place !== 'library') return;   // drawn again on the way back in
  renderEngineChoices();
  const on = filtersOn({ stage: stageFilter, engine: engineFilter, starred: starredOnly, showHidden });
  $('filterCount').textContent = on ? String(on) : '';
  $('filterCount').hidden = !on;
  $('filterBtn').hidden = filter === 'kits';
  const hiddenCount = assets.filter((a) => a.hidden).length;
  $('hiddenLabel').textContent = hiddenCount ? `Show hidden (${hiddenCount})` : 'Show hidden';
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const narrowed = !!words.length || (filter !== 'kits' && !!on);
  let cards, foot, more = 0;
  if (filter === 'kits') {
    const list = kits.filter((kit) => words.every((word) => kit.name.toLowerCase().includes(word)));
    cards = list.map((kit) => kitCard(kit, assets.find((a) => a.id === kit.character))).join('') || emptyLibrary({ total: kits.length, filter, narrowed });
    foot = `${kits.length} kit${kits.length === 1 ? '' : 's'}`;
  } else {
    const found = visibleFamilies(assets, { filter, query, showHidden, limit, stage: stageFilter, engine: engineFilter, starred: starredOnly, sort: sortBy });
    more = found.more;
    cards = found.rows.map((row) => familyCard(row, { currentId: current?.id })).join('') || emptyLibrary({ total: assets.length, filter, narrowed });
    const shown = assets.filter((a) => !a.hidden).length;
    foot = `${shown} asset${shown === 1 ? '' : 's'}, saved in output/ on this machine`;
  }
  $('assetList').innerHTML = makingCard(making, url) + cards;
  $('libFoot').innerHTML = `${more ? `<button type="button" class="ghost" id="showMore">Show ${Math.min(more, PAGE)} more</button>` : ''}<span>${esc(foot)}</span>`;
  $('showMore')?.addEventListener('click', () => { limit += PAGE; renderLibrary(); });
  thumbObserver?.disconnect();   // every card is a new node, so old observations are stale
  $('assetList').querySelectorAll('[data-thumb-id]').forEach((image) => {
    const asset = assets.find((a) => a.id === image.dataset.thumbId);
    if (asset) watchThumb(image, asset);
  });
}

const narrow = (change) => { change(); limit = PAGE; renderLibrary(); };
$('search').addEventListener('input', (event) => narrow(() => { query = event.target.value; }));
$('stageFilter').addEventListener('change', (event) => narrow(() => { stageFilter = event.target.value; }));
$('engineFilter').addEventListener('change', (event) => narrow(() => { engineFilter = event.target.value; }));
$('sortBy').addEventListener('change', (event) => narrow(() => { sortBy = event.target.value; }));
$('starredOnly').addEventListener('change', (event) => narrow(() => { starredOnly = event.target.checked; }));
$('showHidden').addEventListener('change', (event) => narrow(() => { showHidden = event.target.checked; }));
document.querySelectorAll('[data-filter]').forEach((button) => button.addEventListener('click', () => narrow(() => { pickFilter(button.dataset.filter); })));
$('clearFilters').addEventListener('click', () => { clearFilters(); filterMenu.close(); });
$('assetList').addEventListener('click', (event) => { if (event.target.closest('[data-clear]')) clearFilters(); });

function pickFilter(next) {
  filter = next;
  document.querySelectorAll('[data-filter]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.filter === next)));
}

function clearFilters() {
  narrow(() => {
    stageFilter = engineFilter = 'all'; starredOnly = showHidden = false; query = '';
    $('search').value = ''; $('stageFilter').value = 'all'; $('starredOnly').checked = $('showHidden').checked = false;
    pickFilter('all');
  });
}

async function loadLibrary() {
  const requestId = ++libraryLoadToken;
  if (!libraryReady) setLibraryLoading($('libraryPlace'), true);
  await runLibraryLoad({
    requestId,
    isCurrent: () => requestId === libraryLoadToken,
    fetchAssets: async () => {
      const response = await fetch('/api/assets');
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || response.statusText);
      return payload;
    },
    onSuccess: (payload) => {
      takeAssets(payload);
      void loadKits();
      libraryReady = true;
      setLibraryLoading($('libraryPlace'), false);
      renderLibrary();
    },
    onError: (error) => {
      const again = async () => { await loadLibrary(); if (libraryReady && !place) route(); };
      if (libraryReady) showLibraryError($('libraryPlace'), error.message, again);
      else showLibraryLoadError($('libraryPlace'), error.message, again);
    },
  });
}

function takeAssets(payload) {
  base = payload.base;
  assets = payload.assets;
  if (current) current = assets.find((a) => a.id === current.id) ?? current;
}

async function refreshAssets() {
  const response = await fetch('/api/assets').catch(() => null);
  if (!response?.ok) return;
  takeAssets(await response.json());
  await loadKits();
}

// ------------------------------------------------------------------ the asset page
const viewer = createStudioViewer({ stage: $('stage'), onClipChange: (clip) => { if (clip) setDownload({ file: clip.file, label: 'Download GLB' }); markProp(clip?.file); showFootsteps(); }, fixSession: {
  // only a finished model on screen (not a rigged one, a move or the raw model)
  canFix: () => canFixShown(current, { step: openStep === 'finished' && !viewingSkin ? 'finished' : openStep, pictures: comparing || openStep === 'picture' }),
  blockedNote: () => fixBlockedNote(current),
  patch: async (spots, from) => {
    const body = await postFix('preview', { from: current.finished, base: from, spots });
    return { preview: body.preview, url: url(body.preview) };
  },
  keep: async (preview) => {
    const before = assets, family = current.family || current.id;
    const body = await postFix('keep', { from: current.finished, preview });
    await refreshAssets();
    openAsset(madeVersion(before, assets, family) ?? assets.find((a) => a.finished === body.file) ?? current, { step: 'finished' });
  },
  discard: (preview) => postFix('discard', { preview }).catch(() => {}),
} });

async function postFix(action, payload) {
  const response = await postJson(`/api/fix-spot/${action}`, payload);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'That did not work.');
  return body;
}

/** An asset's page: its name and versions on top, the 3D view, and one step at a time beside it. */
function show(asset, { step = null, play = null, prop = 0 } = {}) {
  showPlace('asset');
  if (making?.finished && making.result?.id === asset.id) { making = null; drawRunCard(); }   // it has been seen
  const same = current?.id === asset.id;
  current = asset;
  viewingSkin = null;
  comparing = false;
  playNext = play;
  openStep = step && stripSteps(asset).some((s) => s.id === step) ? step : same && openStep && !play ? openStep : openingStep(asset);
  if (play || prop) shownKey = null;
  renderHead(asset);
  renderPanel(asset);
  showInView(asset, openStep, prop);
}

function summaries(asset) {
  const faces = fileName(asset.finished).match(/_(\d+k)\.glb$/)?.[1];
  const out = {
    picture: asset.picture ? '' : 'No picture kept. The model was uploaded, or made before pictures were saved with it.',
    model: asset.model ? engineOf(asset.model) : asset.finished ? 'Made outside the app' : '',
    finished: asset.kind === 'prop set' ? `${asset.props.length} props cut out, each with detail levels` : faces ? `${faces.replace('k', ',000')} triangles` : /_full\.glb$/.test(fileName(asset.finished)) ? 'Full detail: every triangle, for renders' : /_hero\.glb$/.test(fileName(asset.finished)) ? 'Hero: a sharper face, built on its own' : '',
    rigged: asset.copied_video ? 'Loose joints, from a video' : 'Has a skeleton, ready to move',
    animated: asset.clips.map((c) => clipName(c.name)).join(', '),
  };
  if (asset.pixel_match && asset.kind !== 'prop set') out.finished += `${out.finished ? ' · ' : ''}Pixel Match: ${asset.pixel_match}`;
  return out;
}

const TITLES = { picture: 'Picture', model: '3D model', finished: 'Finish', rigged: 'Rig', animated: 'Animate' };
const WAITS_ON = { model: ['picture', 'This needs a picture first.'], finished: ['model', 'Make the 3D model first.'], rigged: ['model', 'Make the 3D model first.'], animated: ['rigged', 'Rig it first: moves need a skeleton.'] };

function renderStrip(asset) {
  $('strip').innerHTML = stripSteps(asset).map((step, i) => `<li><button type="button" class="tab ${step.state}" data-gostep="${step.id}" ${step.id === openStep ? 'aria-current="step"' : ''}>
      <span class="n">${step.state === 'done' ? icon('check', 's') : i + 1}</span><span>${esc(step.label)}</span><span class="vh">${step.state === 'done' ? ', done' : ''}</span></button></li>`).join('');
}

/** The open step: what came out of it, what you can do, and one button at the bottom. */
function renderPanel(asset) {
  closeBrushStage($('stage'));   // a brush layer belongs to the panel being replaced
  const panel = $('panel');
  panel.dataset.step = openStep;
  panel.classList.remove('stalled');
  renderStrip(asset);
  const state = stepState(asset, openStep), done = state === 'done';
  const split = asset.kind === 'prop set' && openStep === 'finished';
  const took = done && asset.timings?.[openStep] ? `<span class="meta num">${esc(duration(asset.timings[openStep]))}</span>` : '';
  // a picture no model is made from yet can still be fixed with the brush
  const body = state === 'later' ? `<p>${WAITS_ON[openStep]?.[1] || ''}</p>` : done && split ? propCards(asset.props) : stepBody(openStep, asset, ctx);
  $('steps').innerHTML = `<header class="step-head"><h2>${split ? 'Split into props' : TITLES[openStep]}</h2>${took}${done ? `<p class="sum">${esc(summaries(asset)[openStep])}</p>` : ''}</header><div class="body">${body}</div>`;
  $('steps').scrollTop = 0;
  renderFoot(asset, state);
  panel.querySelectorAll('[data-kit-file]').forEach((image) => wantFileThumb(image, image.dataset.kitFile));
  if (split) markProp(viewer.currentClip()?.file);
  wireStep(panel, openStep, asset, ctx);
  wireBrush(panel, asset, ctx);
  wireVersions(panel, asset, ctx);
  panel.querySelector('[data-newpicture]')?.addEventListener('click', () => openCreateSheet({
    text: asset.prompt, want: retryWant(asset.picture_want, asset.kind), pictureSettings: asset.picture_settings,
  }));
  if (openStep === 'finished') mountSkins($('steps'), asset, skinCtx);
  showFootsteps();
}

/** One orange button: run this step, or go on to the next, or download when nothing is left. */
function renderFoot(asset, state) {
  const foot = $('stepFoot');
  foot.replaceChildren();
  // the step's own button, moved where it is always in reach
  const action = $('steps').querySelector('.body > [data-foot]');
  if (state === 'now') { if (action) foot.append(action); return; }
  if (state === 'later') {
    foot.innerHTML = `<button type="button" class="primary" data-gostep="${WAITS_ON[openStep]?.[0]}">Go to ${TITLES[WAITS_ON[openStep]?.[0]]}</button>`;
    return;
  }
  // moves are the one step you do again and again: its button stays, and Download steps aside
  const more = openStep === 'animated' ? action : null;
  const next = more || nextAfter(asset, openStep);
  foot.innerHTML = `<a class="${next ? 'ghost' : 'primary'}" id="download" download hidden></a>${next && !more ? `<button type="button" class="primary" data-gostep="${next.id}">Next: ${esc(next.label)}</button>` : ''}`;
  if (more) foot.append(more);
  setDownload(downloadFor(stepView(asset, openStep)));
}

$('panel').addEventListener('click', (event) => {
  const step = event.target.closest('[data-gostep]')?.dataset.gostep;
  if (step && current && place === 'asset') selectStep(step);
  const prop = event.target.closest('[data-prop]')?.dataset.prop;
  if (prop) viewer.setClips(propClips(current), { still: true, index: Number(prop) });
});

/** The prop on show, marked in the panel's list. */
function markProp(file) {
  $('steps').querySelectorAll('[data-prop]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.file === file)));
}

function selectStep(stepId) {
  openStep = stepId;
  viewingSkin = null;
  comparing = false;
  renderPanel(current);
  showInView(current, stepId);
}

const propClips = (asset) => asset.props.map((p) => ({ name: p.name.replace(/[_-]/g, ' '), url: url(p.file), file: p.file }));

/** Put what a step made in the 3D view, unless it is there already. */
function showInView(asset, stepId, prop = 0) {
  const view = stepView(asset, stepId);
  const key = [view.show, view.file, asset.id, asset.updated].join('|');
  if (key === shownKey) return;
  shownKey = key;
  // only rigged files are turned: the skeleton is what says which way the feet point
  viewer.setFacing(asset.rigged && ['moves', 'model'].includes(view.show) && view.file === asset.rigged ? asset.facing : null);
  if (view.show === 'moves') {
    // open on the move just made, else a calm one (idle, then walk), never alphabetically first ("death")
    const prefer = [playNext, 'idle', 'walk'].map((name) => asset.clips.findIndex((c) => c.name === name)).find((i) => i >= 0);
    playNext = null;
    viewer.setClips(asset.clips.map((c) => ({ name: clipName(c.name), url: url(c.file), file: c.file })), { restUrl: url(asset.rigged), index: prefer ?? 0 });
    return;
  }
  if (view.show === 'props') { viewer.setClips(propClips(asset), { still: true, index: prop }); return; }
  viewer.setClips([]);
  if (view.show === 'model') viewer.load(url(view.file), { label: asset.name });
  // the back keeps its name when drawn again, so ask past the browser's copy
  else if (view.show === 'picture') viewer.showImage(fresh(asset.picture), displayModel(asset) ? 'What the model was made from.' : '', asset.back ? fresh(asset.back) : null);
  else viewer.showEmpty('Nothing to show for this one yet.');
}

// The Footsteps part (viewer/studio/footsteps-pane.js) follows the move on show. A move worn with
// a skin is a dressed copy; the marks belong to the character's own move file, found by name.
const stepsCtx = {
  url: (relative) => url(relative),
  clip: () => {
    // a model that copies a video has loose joints and no feet to find
    const shown = openStep === 'animated' && place === 'asset' && !current?.copied_video ? viewer.currentClip() : null;
    return (shown && current?.clips?.find((c) => clipName(c.name) === shown.name)) || null;
  },
  viewer: { onFrame: (listener) => viewer.onFrame(listener), replay: () => viewer.replay() },
  newSound: () => go('sound'),
};
function showFootsteps() {
  // `viewer` is still being made the first time this can run
  queueMicrotask(() => mountFootsteps($('steps'), stepsCtx));
}

// what the Skins part needs from the page (viewer/studio/skins.js)
const skinCtx = {
  url: (relative) => url(relative),
  asset: () => (openStep === 'finished' ? current : null),
  viewing: () => viewingSkin,
  view: async (skin) => {
    shownKey = null;
    if (!skin) { selectStep('finished'); return; }
    const asset = current;
    viewingSkin = skin.id;
    comparing = false;
    if (asset.rigged && asset.clips.length) {
      // a character: its rest pose and every move, each wearing the skin (made once, then kept)
      const dress = async (file) => (await (await fetch(`/api/skins/${skin.id}/dressed?file=${encodeURIComponent(file)}`)).json()).file;
      try {
        const rest = await dress(asset.rigged);
        const clips = [];
        for (const clip of asset.clips) clips.push({ name: clipName(clip.name), file: await dress(clip.file) });
        if (current !== asset || viewingSkin !== skin.id) return;   // moved on while dressing
        viewer.setFacing(asset.facing);
        viewer.setClips(clips.map((c) => ({ ...c, url: url(c.file) })), { restUrl: url(rest) });
      } catch { viewer.showEmpty('Could not put this skin on the rigged model.'); }
    } else {
      viewer.setFacing(null);
      viewer.setClips([]);
      viewer.load(url(skin.file), { label: `${asset.name} · ${skin.name}` });
    }
    renderPanel(asset);   // offers to delete the skin on show
    if (!(asset.rigged && asset.clips.length)) setDownload({ file: skin.file, label: 'Download GLB' });
  },
  onBusy: (on) => ctx.onBusy(on),
  // a skin's original and new picture, full size where the model usually is
  compare: (original, fresher, caption, version) => {
    viewingSkin = null;
    comparing = true;
    shownKey = null;
    viewer.setFacing(null);
    viewer.setClips([]);
    viewer.showImage(url(original), esc(caption), `${url(fresher)}?v=${version}`, ['Original', 'New']);
  },
  // a finished skin: reload the Library and show the model wearing it
  onDone: async (skin) => {
    const keepId = current?.id;
    shownKey = null;
    await refreshAssets();
    const asset = assets.find((a) => a.id === keepId) ?? current;
    show(asset, { step: 'finished' });
    const made = skin && (asset?.skins || []).find((k) => k.id === skin.id);
    if (made) skinCtx.view(made);
  },
};

// what the step actions need from the page
const ctx = {
  get engines() { return engines; },
  get presets() { return presets; },
  get yourMoves() { return yourMoves; },
  get moveImport() { return moveImport; },
  get moveMaker() { return moveMaker; },
  get copyVideo() { return copyVideo; },
  get blenderReady() { return blenderReady; },
  get frontBack() { return frontBack; },
  get pictureEngines() { return pictureEngines; },
  url: (relative) => url(relative),
  stage: () => $('stage'),
  // one back (a kept version, or the one in use) full size, beside the front
  showBack: (file) => {
    if (!current?.picture) return;
    comparing = true;
    shownKey = null;
    viewer.setClips([]);
    viewer.showImage(fresh(current.picture), file === current.back ? 'The back in use.' : 'A kept version of the back.', fresh(file));
  },
  asset: () => current,
  // a step's run goes through the same chain as Create: a reopened studio picks it back up, and
  // the server runs one big job at a time whoever starts it
  startChain: (plan) => startChain(plan),
  onBusy: (on) => { busy = on; document.body.classList.toggle('busy', on); },
  // a move was added to "Your moves": read the lists again and show it, picked
  onMoveAdded: async (made) => {
    await loadMoves();
    if (!current || openStep !== 'animated') return;
    renderPanel(current);
    $('steps').querySelector(`[data-preset="${CSS.escape(made.id)}"]`)?.click();
  },
  // after a step that ran in its own card: a redo makes a new version, so open that one
  onDone: async (stepId, { preset } = {}) => {
    const before = assets, keepId = current?.id, family = current?.family || keepId;
    shownKey = null;
    await refreshAssets();
    const asset = madeVersion(before, assets, family) ?? assets.find((a) => a.id === keepId);
    openAsset(asset, { step: stepId, play: preset });
  },
};

// ------------------------------------------------------------------ the top of the page
function setTitle(text, meta = '', { rename = false } = {}) {
  const title = $('vTitle');
  title.replaceChildren();
  if (rename) {
    const button = Object.assign(document.createElement('button'), { type: 'button', className: 'rename-it', textContent: text, title: 'Rename' });
    button.addEventListener('click', () => rename_(current));
    title.append(button);
  } else title.textContent = text;
  $('vMeta').textContent = meta;
}

function renderHead(asset) {
  setTitle(asset.name, `${statusText(asset)}${asset.hidden ? ' · Hidden from the Library' : ''}`, { rename: true });
  const members = familyOf(asset);
  $('versionBtn').hidden = members.length < 2;
  $('versionBtn').innerHTML = `Version ${esc(asset.version || 1)} ${asset.main ? icon('star', 's') : ''}${icon('down', 's')}`;
  $('versionBtn').classList.toggle('starred', !!asset.main);
  $('gearBtn').hidden = ['prop set', 'prop'].includes(asset.kind);
  $('kitBtn').hidden = !kitsWith(kits, asset.id).length;
  $('moreBtn').hidden = false;
  document.title = pageTitle('asset', { name: asset.name });
}

function plainHead(text, meta) {
  setTitle(text, meta);
  ['versionBtn', 'gearBtn', 'kitBtn', 'moreBtn', 'infoBtn'].forEach((id) => { $(id).hidden = true; });
}

const familyOf = (asset) => assets.filter((a) => (a.family || a.id) === (asset.family || asset.id) && (!a.hidden || a === asset));

// rename: click the name, type, Enter (Escape keeps the old name). Only the Library's label
// changes; files keep their names.
function rename_(asset) {
  const input = Object.assign(document.createElement('input'), { className: 'rename', value: asset.name, maxLength: 80 });
  input.setAttribute('aria-label', 'Name');
  $('vTitle').replaceChildren(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    if (save && name !== asset.name) {
      const response = await postJson(`/api/assets/${asset.id}/name`, { name }).catch(() => null);
      if (response?.ok) await refreshAssets();
    }
    if (current?.id === asset.id && place === 'asset') renderHead(current);
  };
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') finish(true); if (e.key === 'Escape') { e.stopPropagation(); finish(false); } });
  input.addEventListener('blur', () => finish(true));
}

const versionMenu = attachMenu($('versionBtn'), $('versionMenu'), { before: (menu) => { menu.innerHTML = versionItems(familyOf(current), current.id, when); } });
const moreMenu = attachMenu($('moreBtn'), $('moreMenu'), { before: (menu) => {
  const kit = kitsWith(kits, current.id)[0], gear = !['prop set', 'prop'].includes(current.kind);
  const item = (act, words, extra = '') => `<button type="button" class="item${extra}" data-more="${act}">${words}</button>`;
  menu.innerHTML = [
    item('rename', 'Rename'),
    (current.versions || 1) > 1 ? item('main', current.main ? 'Stop using as the main version' : 'Use as the main version') : '',
    gear ? item('gear', 'Make gear for it') : '', kit ? item('kit', 'Open its kit') : '',
    item('hide', current.hidden ? 'Show in the Library again' : 'Hide from the Library'), '<hr>', item('delete', 'Delete this version', ' bad'),
  ].join('');
} });
$('moreMenu').addEventListener('click', (event) => {
  const act = event.target.closest('[data-more]')?.dataset.more;
  if (!act) return;
  moreMenu.close();
  ({ rename: () => rename_(current), main: toggleMain, gear: () => makeGear(current), kit: openItsKit, hide: toggleHidden, delete: deleteVersion })[act]();
});
$('gearBtn').addEventListener('click', () => makeGear(current));
$('kitBtn').addEventListener('click', openItsKit);

async function toggleHidden() {
  const hidden = !current.hidden;
  const response = await postJson(`/api/assets/${current.id}/hidden`, { hidden });
  if (!response.ok) return;
  current.hidden = hidden;
  renderHead(current);
}

async function toggleMain() {
  const response = await postJson(`/api/assets/${current.id}/main`, { main: !current.main });
  if (!response.ok) return;
  await refreshAssets();
  renderHead(current);
}

async function deleteVersion() {
  const asset = current;
  const response = await fetch(`/api/assets/${asset.id}/delete-plan`);
  const plan = await response.json().catch(() => ({}));
  if (!response.ok || plan.refused) {
    await ask({ title: 'This one stays', text: plan.refused || plan.error || 'This could not be checked.', no: '' });
    return;
  }
  const sure = await ask({ title: 'Delete this version?', danger: true, yes: 'Delete', no: 'Keep it',
    text: `This removes ${deletionWords(plan)} from your disk and frees ${sizeText(plan.bytes)}. It cannot be undone.` });
  if (!sure) return;
  const done = await postJson(`/api/assets/${asset.id}/delete`, { confirm: true });
  if (!done.ok) { await ask({ title: 'It was not deleted', text: (await done.json().catch(() => ({}))).error || 'Something went wrong. Try again.', no: '' }); return; }
  current = null;
  shownKey = null;
  await refreshAssets();
  const left = assets.find((x) => x.family === asset.family);
  if (left) openAsset(left, { replace: true }); else go('library', null, { replace: true });
}

// ------------------------------------------------------------------ the file on show
function setDownload(what) {
  const download = $('download');
  if (download) {
    download.hidden = !what;
    if (what) { download.href = url(what.file); download.setAttribute('download', fileName(what.file)); download.innerHTML = `${icon('download', 's')}${esc(what.label)}`; }
  }
  showModelInfo(what && /\.glb$/i.test(what.file) ? what.file : null);
}

// Its size and path, behind the line at the bottom of the 3D view. A newer file wins a race: the
// answer for one the person has already moved on from is dropped.
let info = null, infoFor = null;
async function showModelInfo(file) {
  infoFor = file;
  if (info?.file !== file) $('infoBtn').hidden = true;
  if (!file) return;
  const response = await fetch(`/api/model-info?file=${encodeURIComponent(file)}`).catch(() => null);
  const answer = response?.ok ? await response.json() : null;
  if (infoFor !== file || !answer) return;
  info = answer;
  $('infoBtn').textContent = fileSummary(info.stats, sizeText) || 'About this file';
  $('infoBtn').hidden = false;
}

const infoMenu = attachMenu($('infoBtn'), $('infoMenu'), { before: () => {
  $('infoName').textContent = fileName(info.file);
  $('modelStats').innerHTML = statsRows(info.stats).map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('');
  $('revealBtn').hidden = !canReveal(location.hostname);
  $('robloxResult').hidden = true;
} });

$('revealBtn').addEventListener('click', () => { postJson('/api/reveal', { file: info.file }); });
$('copyPathBtn').addEventListener('click', async (event) => {
  const button = event.currentTarget;
  button.textContent = await navigator.clipboard.writeText(info.path).then(() => 'Copied', () => 'Copy failed');
  setTimeout(() => { button.textContent = 'Copy path'; }, 1500);
});
$('robloxBtn').addEventListener('click', async (event) => {
  const button = event.currentTarget, { file } = info, list = $('robloxResult');
  button.disabled = true;
  button.textContent = 'Exporting…';
  const response = await postJson('/api/roblox-export', { file }).catch(() => null);
  const made = response ? await response.json().catch(() => null) : null;
  button.disabled = false;
  button.textContent = 'Export for Roblox';
  if (info.file !== file) return;   // the page has moved on
  const lines = response?.ok ? robloxLines(made)
    : [{ level: 'fail', text: made?.error || 'The export did not run. Is the studio still running?' }];
  list.innerHTML = lines.map((line) => `<li class="${esc(line.level)}">${esc(line.text)}</li>`).join('');
  list.hidden = false;
  infoMenu.place();
  if (response?.ok && canReveal(location.hostname)) postJson('/api/reveal', { file: made.file });
});

// ------------------------------------------------------------------ what is installed
// Both move lists and what "Add your own move" allows, from the one answer the server gives.
function readMoves(animate) {
  presets = animate?.installed ? animate.presets : [];
  yourMoves = animate?.installed ? animate.your_moves || [] : [];
  moveImport = animate?.installed ? animate.move_import || null : null;
  moveMaker = animate?.installed ? animate.move_maker || null : null;
}

async function loadMoves() {
  readMoves(await fetch('/api/animate/models').then((r) => r.json()).catch(() => null));
}

async function loadTools() {
  const read = (path) => fetch(path).then((r) => r.json()).catch(() => null);
  const [catalog, animate, finishCaps, words, videoTool] = await Promise.all([
    read('/api/catalog'), read('/api/animate/models'), read('/api/finish/capabilities'), read('/api/recipes'), read('/api/copy-video/defaults')]);
  copyVideo = videoTool;
  blenderReady = finishCaps ? !!finishCaps.ready : true;   // unknown: let the server say
  engines = readyEngines(catalog);
  frontBack = catalog?.front_back || null;
  pictureEngines = catalog?.picture_engines || [];
  helpers = pairedHelpers(catalog?.helpers);   // Create's "Run on"; empty until a helper is paired
  here = hereWords(catalog?.host?.id);
  readMoves(animate);
  recipes = words;
}

// ------------------------------------------------------------------ Kits
async function loadKits() {
  try {
    const response = await fetch('/api/kits');
    if (response.ok) kits = (await response.json()).kits || [];
  } catch { /* an older server without kits: none to show */ }
  renderLibrary();
  if (current && place === 'asset') $('kitBtn').hidden = !kitsWith(kits, current.id).length;
  drawKit();
}

async function kitPost(path, body) {
  const response = await postJson(`/api/kits${path ? `/${path}` : ''}`, body);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || 'That did not work.');
  await loadKits();
  return payload;
}

function drawKit() {
  if (place !== 'kit' || !kitPane) return;
  const kit = kits.find((k) => k.id === kitPane.id);
  if (!kit) { go('library', null, { replace: true }); return; }   // deleted
  kitPane.render(kit, assets, kitQueue.length);
  document.title = pageTitle('kit', { name: kit.name, run: making });
}

function openItsKit() {
  const kit = kitsWith(kits, current.id)[0];
  if (kit) go('kit', kit.id);
}

async function showKit(id) {
  if (!kits.some((k) => k.id === id)) await loadKits();
  if (!kits.some((k) => k.id === id)) { go('library', null, { replace: true }); return; }
  showPlace('kit');
  const character = () => assets.find((a) => a.id === kits.find((k) => k.id === id)?.character);
  kitPane = openKitPane({ stage: $('kitPlace'), on: {
    back: () => go('library'),
    open: (asset, stepId) => openAsset(asset, { step: stepId }),
    prop: (asset, index) => openAsset(asset, { step: 'finished', prop: asset?.kind === 'prop set' ? index : 0 }),
    run: (asset, stepId, count) => queueTries(asset, stepId, count),
    use: (laneId, assetId) => kitPost(`${id}/swap`, { from: laneId, to: assetId }).catch(() => {}),
    remove: (assetId) => kitPost(`${id}/remove`, { asset: assetId }).catch(() => {}),
    add: (assetId) => kitPost(`${id}/add`, { asset: assetId }).catch(() => {}),
    rename: (name) => kitPost(`${id}/name`, { name }).catch(() => {}),
    drop: () => kitPost(`${id}/delete`, {}).catch(() => {}),
    makeGear: () => {
      const kit = kits.find((k) => k.id === id);
      if (kit) openCreateSheet({ text: gearPrompt(character() || { name: kit.name }, recipes), want: 'set', useRecipe: true, kit: kit.id });
    },
    thumb: wantFileThumb,
  } });
  kitPane.id = id;
  drawKit();
}

/** Make gear for a character: its kit (made on first use), then Create on a sheet of nine. */
async function makeGear(character) {
  let kit = kits.find((k) => k.character === character.id);
  if (!kit) {
    try { kit = await kitPost('', { character: character.id }); } catch { return; }
  }
  openCreateSheet({ text: gearPrompt(character, recipes), want: 'set', useRecipe: true, kit: kit.id });
}

/** Redo or ×2-×4 on a step: that many one-step runs, one after another. */
function queueTries(asset, stepId, count) {
  if (!asset) return;
  const plans = tryPlans(stepId, asset, count, { engine: engines[0]?.id, move: presets.find((p) => !p.take)?.id });
  if (!plans.length) return;
  kitQueue.push(...plans.map((plan, i) => ({ ...plan, description: `${asset.name} · try ${i + 1} of ${plans.length}` })));
  kitReturn = kitPane?.id ?? null;
  drawKit();
  nextKitTry();
}

function nextKitTry() {
  if (busy || running()) return;
  const plan = kitQueue.shift();
  if (plan) { void startChain(plan); return; }
  if (kitReturn) { const id = kitReturn; kitReturn = null; refreshAssets().then(() => go('kit', id)); }
}

// ------------------------------------------------------------------ Create
function mountCreate(prefill = null) {
  closeSheet($('createPlace'));
  createInput = null;
  createHandle = openCreate({ stage: $('createPlace'), recipes, engines, presets, frontBack, pictureEngines, helpers, here, prefill,
    onSourceChange: () => { createInput = null; },
    onPickLibrary: pickPicture, onFromVideo: copyVideo?.limits ? mountFromVideo : null,
    onStart: (plan) => { createHandle = null; startChain(prefill?.kit ? { ...plan, kit: prefill.kit } : plan); } });
  createHandle.setBusy(running() ? making.title : null);
}

/** Create's "A video": the model is built from the video's own first frame (copy-video.js). */
function mountFromVideo() {
  closeSheet($('createPlace'));
  createHandle = openFromVideo({ stage: $('createPlace'), tool: copyVideo, engines, onBack: () => mountCreate(),
    onStart: (plan) => { createHandle = null; startChain(plan); } });
  createHandle.setBusy(running() ? making.title : null);
}

/** Create, filled in from somewhere else: a picture to draw again, a kit's gear, a file. */
async function openCreateSheet(prefill) {
  await toolsReady;
  mountCreate(prefill);
  go('create');
}

const libraryPictureLoader = createLibraryPictureLoader({
  fetchPicture: (picture) => fetch(picture),
  freshUrl: fresh,
  getTarget: () => createHandle,
  makeFile: (parts, name, options) => new File(parts, name, options),
  onUsed: (asset) => { createInput = asset.id; },
});

async function pickPicture() {
  const picked = await pickFromLibrary({ assets, selected: createInput });
  if (picked) await libraryPictureLoader.load(picked);
}

// ------------------------------------------------------------------ Sound and Canvas
function showSound() {
  if (!soundPane) soundPane = openSoundPlace({ stage: $('soundPlace') });
}

/** The asset a canvas result belongs to: any of its files, or one of its split props. */
function assetWithFile(file) {
  return assets.find((a) => ['picture', 'model', 'finished', 'rigged'].some((k) => a[k] === file)
    || (a.clips || []).some((c) => c.file === file) || (a.props || []).some((p) => p.file === file)) ?? null;
}

function showCanvas(id) {
  if ($('canvasPlace').querySelector('.sheet')) return;
  openCanvasPane({ stage: $('canvasPlace'), openId: id, tools: { engines, presets, pictureEngines, url }, on: {
    open: async (file) => {
      let asset = assetWithFile(file);
      if (!asset) { await refreshAssets(); asset = assetWithFile(file); }
      if (!asset) return false;
      const step = ['picture', 'model', 'finished', 'rigged'].find((k) => asset[k] === file) || (asset.clips?.some((c) => c.file === file) ? 'animated' : 'finished');
      const clip = asset.clips?.find((c) => c.file === file);
      openAsset(asset, { step, play: clip?.name, prop: Math.max(0, (asset.props || []).findIndex((p) => p.file === file)) });
      return true;
    },
    thumb: wantFileThumb,
    ran: () => { void refreshAssets(); },
    name: (canvasId) => { if (place === 'canvas') history.replaceState(null, '', routeHash('canvas', canvasId)); },
  } });
}

// ------------------------------------------------------------------ a run
/** The run's own page: the newest thing it made in the view, its steps and progress beside it. */
function showMaking() {
  showPlace('making');
  const state = runState(making);
  plainHead(making.title, { cancelled: 'Cancelled', failed: 'Stopped', finished: 'Done' }[state] || 'Being made');
  setDownload(null);
  $('panel').dataset.step = 'making';
  $('strip').innerHTML = runStrip(making);
  const logOpen = $('steps').querySelector('[data-runlog]')?.open;
  $('steps').innerHTML = runBody(making);
  const log = $('steps').querySelector('[data-runlog]');
  if (log && logOpen !== undefined) log.open = logOpen || log.open;
  const kept = running() ? null : making.done.length ? assets.find((a) => making.mine?.(a)) ?? null : making.from;
  const again = !making.done.length && !!(making.plan.prompt || making.plan.file || making.plan.made);
  $('stepFoot').innerHTML = runFoot(making, { kept, again, lost: lostAsk(making) });
  wireRunFoot(kept);
  // show the newest result while the next step runs
  const m = making.done.length ? making.made : making.plan.made || {}, shown = m.rigged || m.finished || m.model;
  const key = `making|${shown || m.picture || running()}|${m.back || ''}`;
  if (key !== shownKey) {
    shownKey = key;
    viewer.setFacing(null);   // a run in progress shows its files as they come
    viewer.setClips([]);
    if (shown) viewer.load(url(shown), { label: making.title });
    else if (m.picture) viewer.showImage(url(m.picture), '', m.back ? url(m.back) : null);   // front + back side by side
    else viewer.showEmpty(running() ? 'What it makes shows here as it comes.' : 'Nothing was made before it stopped.');
  }
  drawProgress();
}

function wireRunFoot(kept) {
  const foot = $('stepFoot');
  const on = (selector, handler) => foot.querySelectorAll(selector).forEach((b) => b.addEventListener('click', handler));
  on('[data-x]', (e) => { e.target.disabled = true; making.cancel?.(); });
  on('[data-report]', () => go('report'));   // the newest failure is this one
  // a lost helper: the same plan again there, or on this machine. Never started without this click.
  on('[data-lost]', (e) => { const plan = { ...making.plan, runOn: e.target.dataset.lost === 'here' ? null : making.plan.runOn }; making = null; startChain(plan); });
  on('[data-again]', () => { const { plan } = making; making = null; startChain(plan); });
  on('[data-copy]', () => copyDetails(making.why, making.fullLog));
  on('[data-close]', () => { making = null; drawRunCard(); if (kept) openAsset(kept, { replace: true }); else go('library', null, { replace: true }); });
}

/** The two buttons a run gets when it lost its helper, if this tab still holds the plan to run again. */
function lostAsk(run) {
  return run.lostHelper && (run.plan.prompt || run.plan.file) ? lostHelperButtons(run.lostHelper, here) : '';
}

/** What changes from second to second, without redrawing the page under the reader. */
function drawProgress() {
  drawRunCard();
  if (place !== 'making' || !making) return;
  const line = runLine(making), panel = $('steps');
  const bar = panel.querySelector('.bigbar span');
  if (bar) { bar.style.width = `${line.percent ?? 0}%`; bar.classList.toggle('busy', line.percent == null); }
  const message = panel.querySelector('.job-msg');
  if (message) message.textContent = `${making.message || 'Starting…'} · ${line.time}`;
  const log = panel.querySelector('.log');
  if (log) {
    const text = making.log || 'Nothing yet.';
    if (log.textContent !== text) {
      const kept = { scrollTop: log.scrollTop, clientHeight: log.clientHeight, scrollHeight: log.scrollHeight };
      log.textContent = text;
      log.scrollTop = logScroll(kept, log.scrollHeight);
    }
  }
}

/** The run on the rail, whatever screen you are on; and in the tab's title. */
function drawRunCard() {
  const card = $('runCard');
  card.hidden = !making;
  if (!making) return;
  if (place !== 'asset') document.title = tabTitle(making);
  const line = runLine(making);
  card.className = `run-card${line.state === 'failed' ? ' bad' : line.state === 'finished' || line.state === 'cancelled' ? ' ok' : ''}`;
  card.setAttribute('href', making.finished && making.result ? routeHash('asset', making.result.id) : '#making');
  card.innerHTML = `<b>${esc(making.title)}</b><span class="what"><span>${esc(line.step)}</span><span class="num">${esc(line.time)}</span></span>
    ${line.going ? `<span class="bigbar"><span class="${line.percent == null ? 'busy' : ''}" style="width:${line.percent ?? 0}%"></span></span>` : ''}`;
}

async function startChain(plan, attach = null) {
  const run = making = { plan, from: startedFrom(plan, assets, current), title: plan.description || plan.file?.name || 'New asset', done: [], current: null, made: {},
    percent: null, message: '', log: '', stepStarted: Date.now(), failed: false, finished: false, why: '' };
  ctx.onBusy(true);
  createHandle?.setBusy(run.title);
  shownKey = null;
  if (attach && parseRoute(location.hash)) drawRunCard(); else go('making');   // a reloaded page stays where it was
  const timer = setInterval(() => { if (running()) drawProgress(); }, 1000);
  const redraw = () => { renderLibrary(); if (place === 'making' && making === run) showMaking(); else drawRunCard(); };
  const ui = {
    begin: () => {},
    step: (step) => { Object.assign(run, { current: step, percent: null, message: '', log: '', stepStarted: Date.now(), stalled: false }); redraw(); },
    cancelWith: (fn) => { run.cancel = fn; },
    progress: ({ event, percent, log, stalled }) => {
      const wasStalled = run.stalled;
      Object.assign(run, { percent, message: event.message || event.phase || 'Working…', log: readableLog(log, 80), fullLog: log, stalled });
      if (!!stalled !== !!wasStalled) redraw(); else drawProgress();
    },
    done: (step, made, seconds) => { run.done.push(step); run.made = made; run.seconds = seconds || {}; redraw(); },
    cancelled: (step) => {
      kitQueue.length = 0;   // cancelling one try stops the ones waiting after it
      Object.assign(run, { current: stoppedStep(run.current, step, run.plan.steps), failed: true, cancelled: true, why: 'Everything finished before this step is kept.', log: '', fullLog: '' });
      redraw();
    },
    fail: (step, why, log, lostHelper = null) => {
      Object.assign(run, { current: stoppedStep(run.current, step, run.plan.steps), failed: true, why, log: readableLog(log, 80), fullLog: log, lostHelper });
      redraw();
    },
    finish: (mine) => {
      run.finished = true;
      run.result = assets.find(mine) ?? null;
      if (plan.kit && run.result) void kitPost(`${plan.kit}/add`, { asset: run.result.id });
      // land on the finished asset, playing its first move if it has one
      if (place === 'making' && run.result) { making = null; drawRunCard(); shownKey = null; openAsset(run.result, { play: run.plan.firstMove, step: openingStep(run.result), replace: true }); renderLibrary(); }
      else redraw();
    },
  };
  // the asset holding this run's files, for "Open what is done" when it stops early
  const holds = (asset) => ['picture', 'model', 'finished', 'rigged'].some((key) => run.made[key] && asset[key] === run.made[key]);
  run.mine = holds;
  try {
    await runChain(plan, { ui, attach, ctx: { url, reload: refreshAssets } });
  } finally {
    clearInterval(timer);
    ctx.onBusy(false);
    createHandle?.setBusy(null);
    nextKitTry();
  }
}

// a run keeps going on the server after its tab closes: a reopened studio picks it back up
async function runningChain() {
  try { return (await (await fetch('/api/chains')).json()).running ?? null; }
  catch { return null; }   // an older server without runs: nothing to resume
}

// ------------------------------------------------------------------ Open a file
// look at any GLB from this computer: view only, nothing is copied into the Library
let openedFile = null, openedUrl = null;

function openFile(file) {
  if (!file) return;
  openedFile = file;
  shownKey = null;
  go('file');
}

function showOpened() {
  const file = openedFile, model = isModelFile(file.name);
  showPlace('file');
  current = null;
  plainHead(file.name, model ? 'Opened from your computer. Not in your Library.' : '');
  document.title = pageTitle('file', { name: file.name, run: making });
  setDownload(null);
  $('panel').dataset.step = 'file';
  $('strip').innerHTML = '';
  $('steps').innerHTML = `<header class="step-head"><h2>${model ? 'Just looking' : 'This will not open'}</h2></header><div class="body"><p>${model
    ? 'Nothing was copied or saved. To rig it, give it moves or make it lighter, start something new from it.'
    : 'Only GLB files open here. To make a picture into 3D, start from it in Create.'}</p></div>`;
  $('stepFoot').innerHTML = '<button type="button" class="primary" data-usefile>Use it in Create</button>';
  $('stepFoot').firstElementChild.addEventListener('click', () => openCreateSheet({ file }));
  viewer.setFacing(null);
  viewer.setClips([]);
  if (shownKey === file) return;
  shownKey = file;
  if (!model) { viewer.showEmpty('Nothing to show.'); return; }
  if (openedUrl) URL.revokeObjectURL(openedUrl);
  openedUrl = URL.createObjectURL(file);
  viewer.load(openedUrl, { label: file.name, autoplay: true });
}

$('openBtn').addEventListener('click', () => $('openFile').click());
$('openFile').addEventListener('change', (event) => { openFile(event.target.files[0]); event.target.value = ''; });
// a file dropped anywhere opens in the 3D view, instead of the browser downloading it.
// Create and the canvas take their own drops first (and mark them handled).
window.addEventListener('dragover', (event) => event.preventDefault());
window.addEventListener('drop', (event) => {
  if (event.defaultPrevented) return;
  event.preventDefault();
  openFile(event.dataTransfer?.files?.[0]);
});

// ------------------------------------------------------------------ Help, colours, start
const filterMenu = attachMenu($('filterBtn'), $('filterMenu'));
const helpMenu = attachMenu($('helpBtn'), $('helpMenu'), { side: 'right', before: () => drawTheme(savedTheme()) });
$('helpMenu').addEventListener('click', (event) => {
  if (event.target.closest('a')) helpMenu.close();
  const pick = event.target.closest('[data-theme-pick]');
  if (pick) { drawTheme(setTheme(pick.dataset.themePick)); viewer.groundChanged(); }
});
function drawTheme(theme) {
  document.querySelectorAll('[data-theme-pick]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.themePick === theme)));
}
async function showNewsCount() {
  await refreshNews($('newsBtn'));   // the count only: the list opens when the person asks
  $('newsDot').hidden = $('newsBtn').querySelector('.news-count').hidden;
}

async function boot() {
  usageNotice(() => go('about'));   // also sends the daily count, unless sharing is off
  showNewsCount();
  toolsReady = loadTools();
  const asked = parseRoute(location.hash)?.place;
  if (!asked || asked === 'library') showPlace('library');   // the frame at once; the cards when they come
  const [chain] = await Promise.all([runningChain(), loadLibrary()]);
  if (chain) startChain({ steps: chain.steps, description: chain.title, firstMove: chain.first_move, want: chain.want }, chain.id);
  if ((asked || !chain) && (libraryReady || asked)) await route();
  await toolsReady;
  if (place === 'asset' && current) renderPanel(current);   // now that it is known what can run here
}

boot();

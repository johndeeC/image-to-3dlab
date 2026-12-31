// Copy a video: make a 3D model move the way the subject in a video moves (viewer/actionmesh_api.py).
// Two ways in. On a model you have: a folded form under the Rig step. From a video alone: Create,
// Start from A video, which builds the model from the video's first frame, then copies the video onto it.
// The words, the limits and the licence line all come from the server (`/api/copy-video/defaults`),
// so the studio, the agent tools and the command line say the same thing.
// The top half has no DOM, so Node tests import this exact file.

import { followJob } from './jobs.js';
import { engineTitle } from './canvas-settings.js';

const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** The steps "From a video" runs: the first frame becomes the picture, the engine you chose
 *  builds the model from it, Finish makes it game-ready, then it copies the video. */
export const FROM_VIDEO_STEPS = ['frame', 'model', 'finished', 'copied'];

/** Why this video cannot be sent, in words, or '' when it can. `tool` is the server's answer. */
export function videoFileProblem(file, tool) {
  if (!file) return `Pick a video first: ${(tool?.kinds || ['MP4', 'MOV', 'WEBM']).join(', ')}.`;
  if (!/\.(mp4|mov|webm)$/i.test(file.name || '')) return 'Pick an MP4, MOV or WEBM video.';
  const most = tool?.limits?.upload_mb;
  if (most && file.size > most * 1024 * 1024) return `That video is over ${most} MB. Cut it shorter first.`;
  return '';
}

/** A number box's value: '' stays unset, anything else is sent for the server to judge. */
const number = (raw) => (raw === '' || raw == null || !Number.isFinite(Number(raw)) ? null : Number(raw));

/** The part of the video asked for: {video, start?, seconds?, seed?, person?, pose_at?}. Blank boxes
 *  are left out, so the server picks the usual length and a fresh seed. `person` is who to copy
 *  when the video shows more than one: 1 is the one on the left. `poseAt` is the second of the
 *  video the 3D model is built from, when that is not the start. */
export function partRequest({ video, start, seconds, seed, person, poseAt }) {
  const body = { video };
  if (number(start) != null) body.start = number(start);
  if (number(seconds) != null) body.seconds = number(seconds);
  if (number(seed) != null) body.seed = Math.trunc(number(seed));
  if (number(person) != null) body.person = Math.trunc(number(person));
  if (number(poseAt) != null) body.pose_at = number(poseAt);
  return body;
}

/** The pick that still makes sense after the server has looked again: the same person, when
 *  the part starts where it did and shows as many people; otherwise nobody. */
export function keptPerson(picked, before, plan) {
  const people = plan?.people || [];
  if (people.length < 2 || !picked || picked > people.length) return null;
  if (!before || Number(before.start) !== Number(plan.start) || (before.people || []).length !== people.length) return null;
  return picked;
}

/** What is still missing before it can start, in words, or '' when nothing is. */
export function personProblem(plan, picked) {
  const people = plan?.people || [];
  if (people.length < 2 || picked) return '';
  return `There are ${people.length} people in the video. Pick who it should copy.`;
}

/** Whether a better moment to build from is worth looking for: the one being copied has a hand over
 *  their body in the first frame. Never while it is not known who that is. The server only says
 *  so when the 3D model will be built from that frame. */
export function wantsClearMoment(plan, picked) {
  if (!plan || personProblem(plan, picked)) return false;
  return (plan.hands_over_body || []).includes(picked || 1);
}

/** The better moment on offer: the server's words, and one button that takes it. `told` null: still
 *  looking. '' when there is nothing to say. It never stops anyone building from the start. */
export function clearMomentHtml(told) {
  if (!told) return '<p class="hint">A hand overlaps the body at the start. Looking for a better moment to build from…</p>';
  if (!told.words) return '';
  return `<p class="hint">${esc(told.words)}</p>${told.pose_at != null
    ? `<button type="button" class="ghost" data-cv="take">Build the model from ${Number(told.pose_at)} s</button>` : ''}`;
}

/** The same place once it is taken: what will happen, and the way back. */
export function takenMomentHtml(poseAt) {
  return `<p class="hint">The 3D model will be built from ${Number(poseAt)} s. The whole part is still copied, from its start.</p>
    <button type="button" class="ghost" data-cv="untake">Build it from the start instead</button>`;
}

/** "Who should it copy?": one real radio button for each person in the first frame of the part,
 *  each with their small picture. '' with one person or none: nothing to choose. */
export function peopleHtml(people, picked, group = 'cv-person') {
  if (!people || people.length < 2) return '';
  return `<fieldset class="who-pick"><legend>Who should it copy?</legend>
      <div class="who-row">${people.map((one) => `<label class="who-one">
        <input type="radio" class="vh" name="${esc(group)}" value="${esc(one.number)}"${Number(picked) === one.number ? ' checked' : ''}>
        <img src="${esc(one.picture)}" alt="">
        <span>${esc(one.number)}, ${esc(one.where)}</span></label>`).join('')}</div>
      <small class="hint">It follows one person. What they hold in a hand is left out.</small></fieldset>`;
}

/** What "Copy a video" on a model you have sends. */
export function copyVideoRequest(asked, model) {
  return { model, ...partRequest(asked) };
}

/** The model a copy starts from: the finished one when there is one, else the raw one. */
export function copyVideoModel(asset) {
  return asset?.finished || asset?.model || null;
}

/** The plan "From a video" hands the studio's run: Create's own kind of plan, so it shows and
 *  resumes like any other run. */
export function fromVideoPlan({ video, name, start, seconds, seed, person, poseAt, engine, want = 'character' }) {
  const part = partRequest({ video, start, seconds, seed, person, poseAt });
  // the picture is made from the same moment of the same person as the copy starts from
  const picture = Object.fromEntries(['video', 'start', 'person', 'pose_at'].filter((key) => part[key] != null).map((key) => [key, part[key]]));
  return {
    have: 'video', want, steps: [...FROM_VIDEO_STEPS], engine,
    description: name || 'From a video',
    videoSettings: picture,
    copySettings: part,
    // never stood upright: the model must stay in the pose the video starts in
    finishSettings: want === 'character' ? { height_m: 1.8 } : {},
  };
}

/** The line under the video once the server has looked at it: the part and how long it takes. */
export function partWords(plan) {
  if (!plan) return '';
  const from = Number(plan.start) ? ` from ${Number(plan.start)} s` : '';
  const whole = Math.round(Number(plan.video?.seconds ?? plan.seconds) * 10) / 10;
  return `Copies ${Number(plan.seconds)} s${from} of a ${whole} s video. ${plan.estimate}`;
}

/** A job update as the form says it. */
export function copyVideoProgress(update) {
  const words = update?.event?.message || 'Working…';
  return update?.percent != null ? `${words} · ${Math.round(update.percent)}%` : words;
}

/** The licence line: what you may do with what this makes. Shown before the button and beside
 *  the result, in the server's words. */
export function useLimitHtml(words) {
  return words ? `<p class="hint use-limit" role="note"><b>${esc(words)}</b></p>` : '';
}

/** The fields both forms share: the video, the part of it, the seed. `p` prefixes the data keys. */
function partFields(tool) {
  const l = tool.limits;
  return `<label class="drop" data-cv="drop"><input type="file" class="vh" data-cv="file" accept="${esc(tool.accept)}" aria-label="Video">
      <span data-cv="picked">Drop a video here, or click to choose</span>
      <small class="hint">${esc(tool.kinds.join(', '))}, up to ${esc(l.upload_mb)} MB. Show all of one subject, the whole way through.</small></label>
    <div class="row">
      <label class="field"><span>Start (s)</span><input type="number" data-cv="start" min="0" step="0.1" placeholder="0"></label>
      <label class="field"><span>Length (s)</span><input type="number" data-cv="seconds" min="${esc(l.min_seconds)}" max="${esc(l.max_seconds)}" step="0.1" placeholder="${esc(l.default_seconds)}"></label>
    </div>
    <small class="hint">Which part to copy: ${esc(l.min_seconds)} to ${esc(l.max_seconds)} seconds.</small>
    <div data-cv="who"></div>
    <div class="clear-moment" data-cv="clear" role="status"></div>
    <details class="adv"><summary>Advanced</summary>
      <label class="field"><span>Seed</span><input type="number" data-cv="seed" min="0" max="${esc(l.max_seed)}" step="1" placeholder="A new try each time">
        <small class="hint">The same seed gives the same result.</small></label></details>
    <p class="hint" data-cv="say" role="status"></p>`;
}

/** What a form says in place of its fields when it cannot run here: the wrong machine, or the
 *  engine not installed. Nothing is ever downloaded from here. */
function cannotRun(tool) {
  if (tool.not_here) return `<p class="hint" role="status">${esc(tool.not_here)}</p>`;
  if (!tool.installed) return `<p class="hint" role="status">${esc(tool.not_installed)}</p><a class="ghost" href="./setup.html">Open Setup</a>`;
  return '';
}

/** "Copy a video", folded under the Rig step of an asset that has a model. '' when the page was
 *  not told about the tool, or there is no model to animate. */
export function copyVideoHtml(tool, asset) {
  if (!tool?.limits || !copyVideoModel(asset) || asset.kind === 'prop set') return '';
  const blocked = cannotRun(tool);
  return `<details class="adv redo" data-cv="form"><summary>${esc(tool.name)}</summary><div class="move-form">
      <p class="hint">${esc(tool.hint)} ${esc(tool.model_hint)}</p>
      ${blocked || `${partFields(tool)}
      ${useLimitHtml(tool.use_limit)}
      <div class="row"><button type="button" class="ghost" data-cv="go">Copy the video</button><button type="button" class="ghost" data-cv="cancel" hidden>Cancel</button></div>`}
    </div></details>`;
}

/** The Animate step of a model that copies a video: what it is, and what you may do with it. */
export function copiedVideoHtml(asset, tool) {
  const move = asset.clips?.[0]?.name?.replace(/-/g, ' ');
  return `<p class="hint">This model copies a video${move ? `: “${esc(move)}”` : ''}. ${esc(tool?.not_a_skeleton
    || 'It moves by many loose joints, not a skeleton: ready-made moves cannot be played on it. Save as takes it.')}</p>
    ${useLimitHtml(asset.use_limit || tool?.use_limit)}`;
}

/** Create's form when it starts from a video: the same page shape as the rest of Create. */
export function fromVideoHtml(tool, engines = []) {
  const blocked = tool?.limits ? cannotRun(tool) : '<p class="hint">Copy a video is not available here.</p>';
  const none = !blocked && !engines.length ? '<p class="hint">No 3D engine is installed yet. <a href="./setup.html">Open Setup</a> to add one.</p>' : '';
  const ready = !blocked && !none;
  return `<form novalidate>
      <header class="place-head"><h1>Create</h1><span class="grow"></span></header>
      <div class="scroll"><div class="create-cols"><div class="create-main">
        <section><h2>Start from a video</h2>
          <p class="hint">${esc(tool?.from_video_hint || '')}</p>
          ${blocked || none || `<div class="move-form">${partFields(tool)}</div>`}</section>
        ${ready ? `<section><h2>What is it?</h2>
          <div class="move-form"><label class="field">Kind<select data-cv="want"><option value="character">A character</option><option value="prop">A prop</option></select></label>
          <label class="field">3D engine<select data-cv="engine">${engines.map((e) => `<option value="${esc(e.id)}">${esc(engineTitle(e.id, e.label))}</option>`).join('')}</select>
            <span class="hint">Builds the model from one frame of the video.</span></label></div></section>` : ''}
      </div></div></div>
      <footer class="place-foot"><div class="grow">${ready ? useLimitHtml(tool.use_limit) : ''}<p class="hint" data-cv="busy" role="status" hidden></p></div>
        <button type="button" class="ghost" data-cv="back">Back</button>${ready ? '<button type="submit" class="primary" data-cv="go">Make it</button>' : ''}</footer>
    </form>`;
}

// ------------------------------------------------------------------ the page (DOM from here on)

let forms = 0;   // each form's radio buttons are a group of their own

async function postJson(fetchImpl, url, body) {
  const response = await fetchImpl(url, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `${response.status} ${response.statusText}`);
  return payload;
}

/** Wire the shared fields. A picked video is sent and looked at straight away, so a video that
 *  cannot be used is refused now, in words, and a good one shows the part and the estimate
 *  before anything runs. Returns { ready(): the checked request or null, forget() }. */
export function wirePart(root, tool, { model = null, more = '', fetchImpl = fetch } = {}) {
  const at = (key) => root.querySelector(`[data-cv="${key}"]`);
  const say = (text) => { at('say').textContent = text; };
  let kept = null, checked = null, turn = 0, person = null, seen = null;
  let looking = 0, offer = null, poseAt = null;   // the better moment to build from: which look is the newest, what it found, and whether it is taken
  const group = `cv-person-${++forms}`;
  const asked = () => ({ video: kept?.video, start: at('start').value, seconds: at('seconds').value, seed: at('seed').value, person, poseAt });
  const told = () => say([partWords(checked) + more, checked?.pose_words, personProblem(checked, person)].filter(Boolean).join(' '));
  /** Draw who is in the part's first frame. A click, or the arrow keys, picks one. */
  const showPeople = () => {
    const who = at('who');
    who.innerHTML = peopleHtml(checked?.people, person, group);
    for (const radio of who.querySelectorAll('input')) radio.onchange = () => { person = Number(radio.value); told(); offerMoment(); };
  };
  const clearOffer = () => { looking += 1; offer = poseAt = null; at('clear').innerHTML = ''; };
  /** Take the moment on offer, or go back to the start (null). The part stays as it is; only how
   *  long it takes is asked again. */
  const buildFrom = async (moment) => {
    const mine = turn;
    poseAt = moment;
    drawOffer();
    at('clear').querySelector('button')?.focus();
    try {
      const plan = await postJson(fetchImpl, '/api/copy-video/check', partRequest(asked()));
      if (mine === turn && poseAt === moment && checked) { checked = { ...checked, estimate: plan.estimate }; told(); }
    } catch { /* the words on screen still hold */ }
  };
  const drawOffer = () => {
    const box = at('clear');
    box.innerHTML = poseAt != null ? takenMomentHtml(poseAt) : clearMomentHtml(offer);
    const take = box.querySelector('[data-cv="take"]'), back = box.querySelector('[data-cv="untake"]');
    if (take) take.onclick = () => buildFrom(offer.pose_at);
    if (back) back.onclick = () => buildFrom(null);
  };
  /** A hand over the body in the first frame: look for a better moment to build from and offer it.
   *  Only an offer: the button to start works all along, and a look that fails says nothing. */
  const offerMoment = async () => {
    clearOffer();
    if (!wantsClearMoment(checked, person)) return;
    const mine = looking;
    drawOffer();
    try {
      const found = await postJson(fetchImpl, '/api/copy-video/clear-moment', partRequest(asked()));
      if (mine !== looking) return;    // the part or the pick has changed since
      offer = found;
      drawOffer();
    } catch { if (mine === looking) at('clear').innerHTML = ''; }
  };
  const check = async () => {
    checked = null;
    clearOffer();
    if (!kept) return;
    const mine = ++turn;
    say('Looking at the video…');
    try {
      // looked at without the pick: the answer says who is there, and the pick is kept only if it still fits
      const plan = await postJson(fetchImpl, '/api/copy-video/check', model ? copyVideoRequest({ ...asked(), person: null }, model) : partRequest({ ...asked(), person: null }));
      if (mine !== turn) return;   // a newer look is on its way
      person = keptPerson(person, seen, plan);
      checked = seen = plan;
      showPeople();
      told();
      offerMoment();   // not waited for: the form is ready now
    } catch (error) { if (mine === turn) { person = null; showPeople(); say(error.message); } }
  };
  at('file').onchange = async () => {
    kept = checked = seen = person = null;
    showPeople();
    clearOffer();
    const file = at('file').files?.[0];
    at('picked').textContent = file?.name || 'Drop a video here, or click to choose';
    const problem = videoFileProblem(file, tool);
    if (problem) { say(problem); return; }
    say('Looking at the video…');
    const body = new FormData();
    body.append('file', file);
    try {
      const response = await fetchImpl('/api/copy-video/upload', { method: 'POST', body });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `${response.status} ${response.statusText}`);
      kept = payload;
      await check();
    } catch (error) { say(error.message); }
  };
  at('start').onchange = at('seconds').onchange = check;
  const drop = at('drop');
  drop.ondragover = (event) => event.preventDefault();
  drop.ondrop = (event) => {
    event.preventDefault();
    if (!event.dataTransfer?.files?.length) return;
    at('file').files = event.dataTransfer.files;
    at('file').onchange();
  };
  return {
    say,
    name: () => at('file').files?.[0]?.name?.replace(/\.[^.]+$/, '') || '',
    ready: () => {
      if (!kept) { say(videoFileProblem(at('file').files?.[0], tool) || 'Still looking at the video…'); return null; }
      if (!checked) return null;         // not checked: the line already says why
      if (personProblem(checked, person)) { told(); at('who').querySelector('input')?.focus(); return null; }
      return asked();
    },
  };
}

/** "Copy a video" under the Rig step: send it, show how it is going, then open the new version. */
export function wireCopyVideo(card, asset, ctx, { fetchImpl = fetch, follow = followJob } = {}) {
  const form = card.querySelector('[data-cv="form"]');
  const go = form?.querySelector('[data-cv="go"]');
  if (!go) return;   // not told about it, or it cannot run here: the form is only words
  const model = copyVideoModel(asset), cancel = form.querySelector('[data-cv="cancel"]');
  const part = wirePart(form, ctx.copyVideo, { model, fetchImpl });
  const failed = (text) => { part.say(String(text || '').replace(/^./, (c) => c.toUpperCase())); go.disabled = false; cancel.hidden = true; };
  go.onclick = async () => {
    const asked = part.ready();
    if (!asked) return;
    go.disabled = true;
    part.say('Starting…');
    ctx.onBusy?.(true);
    try {
      const start = await postJson(fetchImpl, '/api/copy-video', copyVideoRequest(asked, model));
      cancel.hidden = false;
      cancel.onclick = () => { cancel.hidden = true; fetchImpl(`/api/animate/${start.job_id}/cancel`, { method: 'POST' }).catch(() => {}); };
      const final = await follow(start.status_url, { onUpdate: (update) => part.say(copyVideoProgress(update)) }).done;
      ctx.onBusy?.(false);
      if (final.status === 'done') { await ctx.onDone?.('animated', { preset: final.made?.clip }); return; }
      failed(final.status === 'cancelled' ? 'Cancelled.' : final.last_event?.message || 'It stopped without saying why.');
    } catch (error) {
      ctx.onBusy?.(false);
      failed(error.message);
    }
  };
}

/** Put "Start from a video" in Create's place. `onStart(plan)` gets a plan for the studio's own
 *  run; `onBack()` returns to the rest of Create. Answers the handle Create's own form has, so
 *  the page can say when something else is being made. */
export function openFromVideo({ stage, tool, engines, onStart, onBack = () => {}, fetchImpl = fetch }) {
  const sheet = document.createElement('div');
  sheet.className = 'sheet create';
  sheet.innerHTML = fromVideoHtml(tool, engines);
  stage.appendChild(sheet);
  const at = (key) => sheet.querySelector(`[data-cv="${key}"]`);
  at('back').onclick = () => onBack();
  const go = at('go');
  if (go) {
    const part = wirePart(sheet, tool, { fetchImpl, more: ' Building the 3D model comes first, and takes a few minutes more.' });
    sheet.querySelector('form').onsubmit = (event) => {
      event.preventDefault();
      const asked = part.ready();
      if (!asked) return;
      onStart(fromVideoPlan({ ...asked, name: part.name(), engine: at('engine').value, want: at('want').value }));
    };
  }
  return {
    /** Another run started (its title) or ended (null): one thing at a time. */
    setBusy: (title) => {
      if (!go) return;
      go.disabled = !!title;
      at('busy').hidden = !title;
      at('busy').textContent = title ? `“${title}” is being made. One thing at a time: you can start this when it is done.` : '';
    },
    canUseLibraryPicture: () => false,   // a Library picture has nowhere to go on this form
  };
}

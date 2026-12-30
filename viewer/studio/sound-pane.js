// Effects and background loops: describe one on the left, four tries on the right, keep the one
// you like. Logic lives in sound.js; this file only draws it and talks to the server.
// The tabs and the list of kept sounds around it are sound-place.js.
// With the engine missing it says so and links to Setup. It never fetches anything itself.

import { esc } from './html.js';
import { lengthText, soundRequest, requestProblem, notInstalledText, kindButtons, tryCards, progressLine, barHeights, moreLikeThis, soundIdOf, kindLimits, formWords, isLoop, joinWindow } from './sound.js';

export const PLAY = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16"><path d="M4 2.5v11l9-5.5z" fill="currentColor"/></svg>';
export const STOP = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16"><rect x="3.5" y="3.5" width="9" height="9" rx="1.5" fill="currentColor"/></svg>';

export async function getJson(path) {
  const response = await fetch(path);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'That did not work.');
  return body;
}

export async function post(path, payload = {}) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'That did not work.');
  return body;
}

export { esc };

const GAP_MS = 180;     // the breath between sounds when a set plays on: about a walking step

let heard = null;       // the player making noise now: one sound at a time, whichever pane started it
/** Stop whatever is playing. */
export function hush() { heard?.stop(); }

/** Plays one sound at a time. The file is fetched whole first, so it plays in every browser
 *  (some refuse to stream audio from a server that cannot send it in pieces).
 *  `playEach(next)` keeps going: when a sound ends it asks `next()` for another, until stopped.
 *  `toggle(source, { loop: true })` plays it round and round until stopped, joined sample to
 *  sample (an audio element leaves a small gap, which would sound like a fault in the loop).
 *  `{ join: true }` plays only its last two seconds running into its first two, then stops. */
export function createPlayer(onChange = () => {}) {
  let audio = null, playing = null, follow = null, wait = null, mode = null, round = null, context = null, asked = 0;
  const urls = new Map(), decoded = new Map();
  const stop = () => {
    clearTimeout(wait);
    asked += 1;
    audio?.pause();
    audio = null;
    if (round) { round.onended = null; try { round.stop(); } catch { /* never started */ } round.disconnect(); }
    round = null;
    playing = null;
    mode = null;
    follow = null;
    onChange(null);
  };
  const startRound = async (source, join) => {
    const mine = asked;
    if (!context) {
      const Make = window.AudioContext || window.webkitAudioContext;
      try { context = new Make({ sampleRate: 48000 }); } catch { context = new Make(); }   // our files' own rate: nothing is re-made
    }
    if (!decoded.has(source)) {
      const response = await fetch(source);
      if (!response.ok) throw new Error('That sound could not be played.');
      decoded.set(source, await context.decodeAudioData(await response.arrayBuffer()));
    }
    if (asked !== mine) return;           // stopped, or something else started, while it was fetched
    await context.resume();
    const node = context.createBufferSource();
    node.buffer = decoded.get(source);
    node.loop = true;
    node.connect(context.destination);
    round = node;
    playing = source;
    mode = join ? 'join' : 'loop';
    if (join) {
      const part = joinWindow(node.buffer.duration);
      node.onended = () => { if (round === node) stop(); };
      node.start(0, part.offset, part.duration);
    } else node.start();
    onChange(source);
  };
  const start = async (source) => {
    const mine = follow;
    if (!urls.has(source)) {
      const response = await fetch(source);
      if (!response.ok) throw new Error('That sound could not be played.');
      urls.set(source, URL.createObjectURL(await response.blob()));
    }
    if (follow !== mine) return;          // stopped, or something else started, while it was fetched
    const made = new Audio(urls.get(source));
    audio = made;
    playing = source;
    made.addEventListener('ended', () => {
      if (audio !== made) return;
      if (!follow) { stop(); return; }
      const going = follow;
      wait = setTimeout(() => {
        const next = follow === going ? going() : null;
        if (next) start(next).catch(stop); else if (follow === going) stop();
      }, GAP_MS);
    });
    onChange(source);
    await made.play();
  };
  const api = {
    get playing() { return playing; },
    get playingOn() { return !!follow; },
    /** 'loop' while a sound plays round, 'join' while its join is heard, else null. */
    get mode() { return mode; },
    stop,
    async toggle(source, { loop = false, join = false } = {}) {
      const wanted = join ? 'join' : loop ? 'loop' : null;
      if (playing === source && !follow && mode === wanted) { stop(); return; }
      stop();
      mineAlone();
      if (wanted) await startRound(source, join); else await start(source);
    },
    async playEach(next) {
      stop();
      mineAlone();
      follow = next;
      const first = next();
      if (first) await start(first); else stop();
    },
    dispose() {
      stop();
      urls.forEach((made) => URL.revokeObjectURL(made));
      urls.clear();
      decoded.clear();
      context?.close?.().catch(() => {});
      context = null;
    },
  };
  const mineAlone = () => { if (heard !== api) hush(); heard = api; };
  return api;
}

export function waveHtml(bars, tallest = 64) {
  const heights = barHeights(bars, tallest);
  return `<div class="wave" aria-hidden="true">${(heights.length ? heights : Array(60).fill(3)).map((h) => `<i style="height:${h}px"></i>`).join('')}</div>`;
}

function tryHtml(card, player, busy = false, loop = false) {
  const ready = card.state === 'ready';
  const words = { making: 'Being made…', waiting: 'Waiting', missing: 'Came out silent', empty: '' }[card.state] ?? lengthText(card.seconds);
  const here = ready && player.playing === card.url;
  const on = here && player.mode !== 'join', joining = here && player.mode === 'join';
  return `<li class="try-card ${card.state}${card.kept ? ' kept' : ''}">
      <div class="try-top">
        <button type="button" class="play" data-play="${esc(card.url || '')}" ${loop ? 'data-loop data-tip="Plays round and round until you stop it."' : ''} aria-label="${on ? 'Stop' : 'Play'} try ${card.number}" ${ready ? '' : 'disabled'}>${on ? STOP : PLAY}</button>
        <b>Try ${card.number}</b><span class="meta">${esc(on && loop ? 'Playing round and round' : words)}</span>
      </div>
      ${waveHtml(card.bars)}
      <div class="row"><button type="button" class="ghost small keep" data-keep="${card.number}" ${ready && !card.kept ? '' : 'disabled'}
        data-tip="${card.kept ? 'It is in your sounds.' : 'Save this one to your sounds. The others are cleared when you make more.'}">${card.kept ? 'Kept' : 'Keep'}</button>
        ${loop && ready ? `<button type="button" class="ghost small more" data-join="${esc(card.url)}" aria-pressed="${joining}" data-tip="Plays the end running into the start, two seconds of each, so you can check there is no click.">${joining ? 'Stop' : 'Hear the join'}</button>` : ''}
        ${!loop && soundIdOf(card.kept) ? `<button type="button" class="ghost small keep" data-variations="${esc(soundIdOf(card.kept))}" data-tip="Small changes of this sound, so repeats don't sound copied. Takes seconds.">Make variations</button>` : ''}
        ${ready ? `<button type="button" class="ghost small more" data-more ${busy ? 'disabled' : ''} data-tip="New tries from the same description. Tries you have not kept are cleared.">Make more like this</button>` : ''}</div>
    </li>`;
}

/**
 * Draw it in `stage`. `kind` is "effect" or "loop". `on.kept()` tells the place a sound was kept;
 * `on.variations({ id })` asks for "Make variations" of a kept sound; `on.layers({ description })`
 * for Layers, split from what is described. Returns { element, setKind }.
 */
export function openSoundPane({ stage, on = {}, kind = 'effect' }) {
  stage.querySelector('.sheet')?.onSheetClose?.();
  stage.querySelector('.sheet')?.remove();
  const el = document.createElement('div');
  el.className = 'sheet sound-sheet';
  el.innerHTML = '<div class="sound-card"><p class="hint">Loading…</p></div>';
  stage.appendChild(el);

  let defaults = null, job = null, note = '', timer = null, open = true;
  const form = { prompt: '', seconds: 1.5, leaveOut: new Set(), kind };
  const player = createPlayer(() => { if (open) drawResults(); });
  const running = () => job && !['done', 'error', 'cancelled'].includes(job.status);

  const formHtml = () => {
    const limits = defaults.limits;
    const lengths = kindLimits(defaults, form.kind), words = formWords(form.kind);
    const chosen = kindButtons(defaults, form.kind).find((k) => k.pressed);
    const blocked = !defaults.installed;
    return `<section class="sound-form" aria-label="Make a sound"><div class="scroll">
      <p class="hint">${esc(chosen?.hint || '')}</p>
      ${blocked ? `<div class="sound-setup" role="status"><p>${esc(notInstalledText(defaults))}</p><a class="primary" href="./setup.html">Open Setup</a></div>` : ''}
      <label class="field"><span>Describe it</span>
        <textarea data-prompt rows="3" maxlength="${limits.max_prompt}" placeholder="${esc(words.placeholder)}">${esc(form.prompt)}</textarea>
        <small class="hint">${esc(words.describe)}</small></label>
      ${defaults.leave_out?.length ? `<div class="field"><span>Leave out</span>
        <div class="chips" role="group" aria-label="Leave out">${defaults.leave_out.map((word) => `<button type="button" class="chip${form.leaveOut.has(word) ? ' on' : ''}" data-leave="${esc(word)}" aria-pressed="${form.leaveOut.has(word)}">${esc(word)}</button>`).join('')}</div></div>` : ''}
      <label class="field"><span>Length <output data-length>${esc(lengthText(form.seconds))}</output></span>
        <input type="range" data-seconds min="${lengths.min}" max="${lengths.max}" step="0.5" value="${form.seconds}">
        <small class="hint">${esc(words.length)}</small></label></div>
      <div class="sound-go">
        <p class="sound-note" data-note role="status" aria-live="polite"></p>
        <div class="row"><button type="button" class="primary" data-make ${blocked ? 'disabled' : ''}>Make ${limits.tries}</button>
        ${form.kind === 'loop' ? '' : '<button type="button" class="ghost" data-layers data-tip="For a sound made of two or three things, like a whoosh then a thud. Each part is made on its own, then stacked.">Build it from layers</button>'}</div>
        <small class="hint">${limits.tries} tries, ${esc(words.make)}</small>
      </div>
    </section>`;
  };

  const resultsHtml = () => {
    const count = defaults.limits.tries;
    return `<div class="sound-head"><h2>${job ? `${job.count || count} tries` : 'Your tries'}</h2><span class="meta">Made on this computer · free to use in games</span></div>
      <p class="hint" data-progress role="status" aria-live="polite">${esc(progressLine(job) || formWords(form.kind).empty)}
        ${running() ? '<button type="button" class="ghost small" data-stop>Stop</button>' : ''}</p>
      ${job ? `<ul class="sound-tries">${tryCards(job, count).map((card) => tryHtml(card, player, !!running(), isLoop(job))).join('')}</ul>` : ''}`;
  };

  function drawResults() {
    const target = el.querySelector('.sound-results');
    if (target) target.innerHTML = resultsHtml();
    const make = el.querySelector('[data-make]');
    if (make) make.disabled = !defaults.installed || !!running();
  }

  function draw() {
    el.innerHTML = `<div class="sound-card">${formHtml()}<section class="sound-results" aria-label="Tries"></section></div>`;
    drawResults();
    say(note);
  }

  function say(text) {
    note = text || '';
    const target = el.querySelector('[data-note]');
    if (target) target.textContent = note;
  }

  async function poll() {
    if (!open || !job) return;
    try {
      job = await getJson(`/api/sound/${job.job_id}/status`);
    } catch (error) {
      say(error.message);
      return;
    }
    drawResults();
    if (running()) timer = setTimeout(poll, 1000);
  }

  async function make(again = null) {
    const request = again || soundRequest({ ...form, count: defaults.limits.tries });
    const problem = requestProblem(request, defaults);
    if (problem) { say(problem); return; }
    say('');
    player.stop();
    try {
      const started = await post('/api/sound', request);
      job = { job_id: started.job_id, status: 'queued', count: started.count, tries: [], kind: request.kind };
      drawResults();
      poll();
    } catch (error) {
      say(error.message);
    }
  }

  el.onSheetClose = () => { open = false; clearTimeout(timer); player.dispose(); };

  el.addEventListener('click', async (event) => {
    const t = event.target.closest('button');
    if (!t || !defaults) return;
    try {
      if (t.dataset.make !== undefined) await make();
      else if (t.dataset.layers !== undefined) on.layers?.({ description: form.prompt });
      else if (t.dataset.stop !== undefined) { await post(`/api/sound/${job.job_id}/cancel`); }
      else if (t.dataset.more !== undefined) {
        // the same description and settings, shown in the form so it is plain what is being made
        const again = moreLikeThis(job, defaults.limits.tries);
        Object.assign(form, { prompt: again.prompt, seconds: again.seconds, leaveOut: new Set(again.leave_out), kind: again.kind });
        draw();
        await make(again);
      } else if (t.dataset.variations) on.variations?.({ id: t.dataset.variations });
      else if (t.dataset.leave) {
        const word = t.dataset.leave;
        if (form.leaveOut.has(word)) form.leaveOut.delete(word); else form.leaveOut.add(word);
        t.classList.toggle('on', form.leaveOut.has(word));
        t.setAttribute('aria-pressed', String(form.leaveOut.has(word)));
      } else if (t.dataset.join) await player.toggle(t.dataset.join, { join: true });
      else if (t.dataset.play) await player.toggle(t.dataset.play, { loop: t.dataset.loop !== undefined });
      else if (t.dataset.keep) {
        t.disabled = true;
        await post(`/api/sound/${job.job_id}/keep`, { try: Number(t.dataset.keep) });
        job = await getJson(`/api/sound/${job.job_id}/status`);
        drawResults();
        on.kept?.();
      }
    } catch (error) {
      say(error.message);
    }
  });
  el.addEventListener('input', (event) => {
    if (event.target.matches('[data-prompt]')) form.prompt = event.target.value;
    if (event.target.matches('[data-seconds]')) {
      form.seconds = Number(event.target.value);
      el.querySelector('[data-length]').textContent = lengthText(form.seconds);
    }
  });

  (async () => {
    try {
      defaults = await getJson('/api/sound/defaults');
      form.seconds = kindLimits(defaults, form.kind).usual;
      if (open) draw();
    } catch (error) {
      el.innerHTML = `<div class="sound-card"><section class="sound-form"><div class="badbox" role="alert">${esc(error.message)}</div></section></div>`;
    }
  })();

  /** Effect or background loop. Each has its own lengths: a loop starts at its usual 8 s, an effect at 1.5 s. */
  function setKind(next) {
    if (form.kind === next) return;
    form.kind = next;
    if (!defaults) return;   // still loading: it draws with this kind when it is there
    form.seconds = kindLimits(defaults, next).usual;
    draw();
  }

  return { element: el, setKind };
}

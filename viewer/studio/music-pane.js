// Music: describe a tune on the left, its tries on the right, keep the one you like.
// Logic lives in music.js; this file only draws it and talks to the server.
// With the engine missing it says so and links to Setup. It never fetches anything itself,
// and it has no way to send a recording: music is made from words only.

import { esc, PLAY, STOP, getJson, post, createPlayer, waveHtml } from './sound-pane.js';
import { tryCards } from './sound.js';
import { musicLength, startForm, flip, musicRequest, musicNotInstalledText, musicProblem, makeWords, tryWords,
  musicProgress, moreMusicLikeThis, formOf } from './music.js';

function tryHtml(card, made, player, busy, loop) {
  const ready = card.state === 'ready';
  const words = { making: 'Being made…', waiting: 'Waiting', missing: 'Did not come out', empty: '' }[card.state] ?? tryWords(made);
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
        ${loop && ready ? `<button type="button" class="ghost small more" data-join="${esc(card.url)}" aria-pressed="${joining}" data-tip="Plays the end running into the start, two seconds of each, so you can hear how it comes round.">${joining ? 'Stop' : 'Hear the join'}</button>` : ''}
        ${ready ? `<button type="button" class="ghost small more" data-more ${busy ? 'disabled' : ''} data-tip="New tries from the same description. Tries you have not kept are cleared.">Make more like this</button>` : ''}</div>
    </li>`;
}

const switchHtml = (key, told, on) => `<label class="check music-switch"><input type="checkbox" data-switch="${key}" ${on ? 'checked' : ''}>
    <span>${esc(told?.label || key)} <span class="hint">${esc(told?.hint || '')}</span></span></label>`;

/**
 * Draw it in `stage` (a tab of sound-place.js). `on.kept()` tells the place a tune was kept.
 */
export function openMusicPane({ stage, on = {} }) {
  stage.querySelector('.sheet')?.onSheetClose?.();
  stage.querySelector('.sheet')?.remove();
  const el = document.createElement('div');
  el.className = 'sheet sound-sheet music-sheet';
  el.innerHTML = '<div class="sound-card"><p class="hint">Loading…</p></div>';
  stage.appendChild(el);

  let defaults = null, job = null, note = '', timer = null, open = true;
  let form = startForm(null);
  const player = createPlayer(() => { if (open) drawResults(); });
  const running = () => job && !['done', 'error', 'cancelled'].includes(job.status);

  const formHtml = () => {
    const limits = defaults.limits, blocked = !defaults.installed, words = makeWords(defaults, form);
    return `<section class="sound-form" aria-label="Make music"><div class="scroll">
      ${blocked ? `<div class="sound-setup" role="status"><p>${esc(musicNotInstalledText(defaults))}</p><a class="primary" href="./setup.html">Open Setup</a></div>` : ''}
      <label class="field"><span>Describe the music</span>
        <textarea data-prompt rows="3" maxlength="${limits.max_prompt}" placeholder="Calm fantasy village theme, harp, flute, soft strings">${esc(form.prompt)}</textarea>
        <small class="hint">Style, mood, instruments. It is made from your words only.</small></label>
      ${switchHtml('singing', defaults.singing, form.singing)}
      ${form.singing ? `<label class="field"><span>Words to sing</span>
        <textarea data-lyrics rows="5" maxlength="${limits.max_lyrics}" placeholder="One line of the song on each line">${esc(form.lyrics)}</textarea>
        <small class="hint">Write your own words. A longer song needs a longer length.</small></label>` : ''}
      <label class="field"><span>Length <output data-length>${esc(musicLength(form.seconds))}</output></span>
        <input type="range" data-seconds min="${limits.min_seconds}" max="${limits.max_seconds}" step="5" value="${form.seconds}">
        <small class="hint">A tune comes to its own ending, often a few seconds early. A loop is the length you pick.</small></label>
      ${switchHtml('plan', defaults.plan, form.plan)}
      ${switchHtml('loop', defaults.loop, form.loop)}</div>
      <div class="sound-go">
        <p class="sound-note" data-note role="status" aria-live="polite"></p>
        <button type="button" class="primary" data-make ${blocked ? 'disabled' : ''}>${esc(words.button)}</button>
        <small class="hint">${esc(words.hint)}</small>
      </div>
    </section>`;
  };

  const resultsHtml = () => {
    const count = defaults.limits.tries, loop = !!job?.music?.loop;
    const made = new Map((job?.tries || []).map((t) => [t.number, t]));
    return `<div class="sound-head"><h2>${job ? `${job.count || count} tries` : 'Your tries'}</h2><span class="meta">Made on this computer · free to use in games · stereo</span></div>
      <p class="hint" data-progress role="status" aria-live="polite">${esc(musicProgress(job) || 'Describe a tune and press Make. Your tries show here.')}
        ${running() ? '<button type="button" class="ghost small" data-stop>Stop</button>' : ''}</p>
      ${job ? `<ul class="sound-tries">${tryCards(job, count).map((card) => tryHtml(card, made.get(card.number), player, !!running(), loop)).join('')}</ul>` : ''}`;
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
    const request = again || musicRequest(form, defaults);
    const problem = musicProblem(request, defaults);
    if (problem) { say(problem); return; }
    say('');
    player.stop();
    try {
      const started = await post('/api/music', request);
      job = { job_id: started.job_id, status: 'queued', count: started.count, tries: [], kind: 'music', music: { loop: started.loop } };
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
      else if (t.dataset.stop !== undefined) await post(`/api/sound/${job.job_id}/cancel`);
      else if (t.dataset.more !== undefined) {
        // the same description and switches, shown in the form so it is plain what is being made
        const again = moreMusicLikeThis(job, defaults);
        form = formOf(again);
        draw();
        await make(again);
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
  el.addEventListener('change', (event) => {
    const key = event.target.dataset.switch;
    if (!key) return;
    form = flip(form, key);
    draw();
    el.querySelector(`[data-switch="${key}"]`)?.focus({ preventScroll: true });
  });
  el.addEventListener('input', (event) => {
    if (event.target.matches('[data-prompt]')) form.prompt = event.target.value;
    if (event.target.matches('[data-lyrics]')) form.lyrics = event.target.value;
    if (event.target.matches('[data-seconds]')) {
      form.seconds = Number(event.target.value);
      el.querySelector('[data-length]').textContent = musicLength(form.seconds);
    }
  });

  (async () => {
    try {
      defaults = await getJson('/api/music/defaults');
      form = startForm(defaults);
      if (open) draw();
    } catch (error) {
      el.innerHTML = `<div class="sound-card"><section class="sound-form"><div class="badbox" role="alert">${esc(error.message)}</div></section></div>`;
    }
  })();

  return { element: el };
}

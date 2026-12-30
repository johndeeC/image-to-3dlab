// The Sound place: a tab for each kind of sound you can make, its form on the left, its tries on
// the right, and the sounds you kept under them. Each kind draws itself (sound-pane.js,
// music-pane.js, voice-pane.js, layers-pane.js, variations-pane.js); this file holds them
// together. A tab keeps what is in it, so looking at another never loses your tries.

import { esc, icon } from './html.js';
import { openSoundPane, createPlayer, getJson, hush, PLAY, STOP } from './sound-pane.js';
import { openVoicePane } from './voice-pane.js';
import { openMusicPane } from './music-pane.js';
import { openLayersPane } from './layers-pane.js';
import { openVariationsPane } from './variations-pane.js';
import { kindButtons, filterSounds, keptMeta, isSet, isLoop, canVary, nextInOrder, soundsFoot } from './sound.js';
import { canEditLayers } from './layers.js';

/** The tabs: every kind the server offers, then Layers. Effect and Background loop share a form. */
export function soundTabs(defaults) {
  const kinds = kindButtons(defaults).map((kind) => ({ id: kind.id, label: kind.label, disabled: kind.disabled, pane: kind.sheet || 'sound' }));
  return [...kinds, { id: 'layers', label: 'Layers', disabled: false, pane: 'layers' }];
}

/** One sound you kept: play it, take it, or carry on from it. */
export function keptRow(sound, base, playing) {
  // a set plays a different take each click, in a game's order; a single sound just plays
  const files = (isSet(sound) ? sound.files : [sound.file]).map((file) => base + file);
  const on = files.includes(playing);
  const tip = isSet(sound) ? 'Each click plays a different one, like a game would.' : isLoop(sound) ? 'Plays round and round until you stop it.' : '';
  return `<li class="kept-row${on ? ' playing' : ''}">
      <button type="button" class="play" data-hear="${esc(sound.id)}" aria-label="${on ? 'Stop' : 'Play'} ${esc(sound.name)}"${tip ? ` title="${esc(tip)}"` : ''}>${on ? STOP : PLAY}</button>
      <span class="who"><b title="${esc(sound.prompt || sound.name)}">${esc(sound.name)}</b><small class="meta">${esc(keptMeta(sound))}</small></span>
      <span class="row">${canEditLayers(sound) ? `<button type="button" class="ghost small" data-layers="${esc(sound.id)}" data-tip="Open its layers to change the mix. Saving makes a new sound; this one stays.">Edit layers</button>` : ''}
        ${canVary(sound) ? `<button type="button" class="ghost small" data-variations="${esc(sound.id)}" data-tip="Small changes of this sound, so repeats don't sound copied. Takes seconds.">Make variations</button>` : ''}
        ${isSet(sound) ? '' : `<a class="plain icon small" href="${esc(base + sound.file)}" download="${esc(sound.name)}.wav" aria-label="Download ${esc(sound.name)}">${icon('download', 's')}</a>`}</span></li>`;
}

export function keptList(sounds, { base = '/output/', playing = null, query = '' } = {}) {
  if (!sounds.length) return '<p class="hint">Nothing yet. Press Keep on a try you like and it stays here.</p>';
  const found = filterSounds(sounds, query);
  return found.length ? `<ul class="kept-rows">${found.map((sound) => keptRow(sound, base, playing)).join('')}</ul>` : '<p class="hint">Nothing matches.</p>';
}

/** Put the Sound place in `stage`. Answers { quiet } to stop whatever is playing. */
export function openSoundPlace({ stage }) {
  stage.innerHTML = `<div class="sheet sound-place"><header class="place-head"><h1>Sound</h1>
      <div class="seg sound-tabs" role="group" aria-label="What are you making?"></div></header>
    <div class="sound-body"><div class="panes"></div>
      <section class="your-sounds" aria-label="Your sounds"><div class="sound-head"><h2>Your sounds</h2><span class="meta" data-foot></span>
        <input type="search" data-find placeholder="Search" aria-label="Search your sounds" autocomplete="off" hidden></div><div data-kept></div></section></div></div>`;
  const q = (selector) => stage.querySelector(selector);
  let tabs = [], sounds = [], base = '/output/', query = '', tab = null, last = 'effect';
  const panes = {}, plays = new Map();   // plays: how many times each set was heard, so clicks follow its order
  const player = createPlayer(() => drawKept());

  function drawKept() {
    q('[data-kept]').innerHTML = keptList(sounds, { base, playing: player.playing, query });
    q('[data-foot]').textContent = sounds.length ? soundsFoot(sounds) : '';
    q('[data-find]').hidden = sounds.length < 9;
  }

  async function refresh() {
    try {
      const answer = await getJson('/api/sound/kept');
      sounds = answer.sounds || [];
      base = answer.base || base;
    } catch { /* an older server without sounds: the list stays as it is */ }
    drawKept();
  }

  const host = (name) => {
    let el = q(`[data-pane="${name}"]`);
    if (!el) { el = document.createElement('div'); el.className = 'pane'; el.dataset.pane = name; q('.panes').append(el); }
    return el;
  };
  const on = { kept: refresh, saved: refresh, variations: ({ id }) => vary(id), layers: ({ description }) => stack({ description }), back: () => show(last) };

  /** Bring one pane forward. The others stay as they are, out of sight. */
  function front(name) {
    hush();
    stage.querySelectorAll('[data-pane]').forEach((el) => { el.hidden = el.dataset.pane !== name; });
    q('.sound-body').dataset.showing = name;
    q('.sound-body').scrollTop = 0;
    q('.sound-tabs').innerHTML = tabs.map((t) => `<button type="button" data-tab="${esc(t.id)}" aria-pressed="${t.id === tab}" ${t.disabled ? 'disabled' : ''}>${esc(t.label)}</button>`).join('');
  }

  function show(id) {
    const wanted = tabs.find((t) => t.id === id) || tabs[0];
    tab = wanted.id;
    if (tab !== 'layers') last = tab;
    const make = { sound: openSoundPane, music: openMusicPane, voice: openVoicePane, layers: openLayersPane }[wanted.pane];
    panes[wanted.pane] ??= make({ stage: host(wanted.pane), on, kind: tab });
    panes[wanted.pane].setKind?.(tab);
    front(wanted.pane);
  }

  function stack(start) {
    panes.layers = openLayersPane({ stage: host('layers'), on, ...start });
    tab = 'layers';
    front('layers');
  }

  function vary(id) {
    const sound = sounds.find((item) => item.id === id) || { id, name: 'Sound' };
    openVariationsPane({ stage: host('variations'), sound, on });
    tab = null;
    front('variations');
  }

  function hear(sound) {
    if (!isSet(sound)) return player.toggle(base + sound.file, { loop: isLoop(sound) });
    const next = nextInOrder(sound.play_order, plays.get(sound.id) || 0);
    plays.set(sound.id, next.played);
    return player.toggle(base + (sound.files[next.index] || sound.file));
  }

  stage.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    const { tab: picked, hear: heard, layers, variations } = button.dataset;
    if (picked) show(picked);
    // bring the tries up when they are asked for: below the form on a phone, and on a wide page
    // above your kept sounds, which may be scrolled a long way down
    if (button.matches('[data-make]')) button.closest('.pane').querySelector('.sound-results')?.scrollIntoView({ block: 'start' });
    if (!button.closest('.your-sounds')) return;   // the panes answer their own buttons
    if (heard) hear(sounds.find((item) => item.id === heard)).catch(() => {});
    if (layers) stack({ sound: sounds.find((item) => item.id === layers) });
    if (variations) vary(variations);
  });
  q('[data-find]').addEventListener('input', (event) => { query = event.target.value; drawKept(); });

  (async () => {
    refresh();
    const defaults = await getJson('/api/sound/defaults').catch(() => null);
    tabs = soundTabs(defaults);
    if (tabs.length === 1) tabs.unshift({ id: 'effect', label: 'Effect', disabled: false, pane: 'sound' });
    show('effect');
  })();

  return { quiet: hush };
}

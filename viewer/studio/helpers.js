// --- Helper machine: the words on screen ---------------------------------------------------
// A second computer on your Wi-Fi that does jobs for this studio (docs/helper.md). The words
// and the small choices live here, with no page code, so Setup, Create and the run card say
// the same thing and the tests can read them under Node.
//
// What the server tells us (GET /api/helpers, and `helpers` in /api/catalog) never holds a
// key. The one time a key is shown is the answer to "Add a helper", passed in as `added`.

const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** What this machine is called on screen. */
export function hereWords(hostId) {
  return hostId === 'apple-silicon' || hostId == null ? 'This Mac' : 'This computer';
}

/** The helpers a job can be sent to: paired ones. One still waiting for its key is not a choice. */
export function pairedHelpers(told) {
  return (told?.helpers || []).filter((h) => h.paired);
}

const lowerFirst = (text) => text.charAt(0).toLowerCase() + text.slice(1);

/** Create's "Run on", for the picture. Nothing at all until a helper is paired. */
export function runOnField(helpers, runOn, here = 'This Mac') {
  if (!helpers?.length) return '';
  const choices = [['mac', here], ...helpers.map((h) => [h.id, h.name]), ['any', 'Whichever is free']];
  return `<label class="field">Run on<select data-k="runon">${choices.map(([value, label]) => `<option value="${esc(value)}" ${value === runOn ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select><span class="hint">Where the picture is drawn. A helper sends it back signed, but on plain Wi-Fi others on the network could read it.</span></label>`;
}

/** The choice that is still there: a helper that was forgotten falls back to this machine. */
export function runOnChoice(helpers, runOn) {
  return runOn === 'any' && helpers?.length ? 'any' : helpers?.some((h) => h.id === runOn) ? runOn : 'mac';
}

/** Create's last line: where the picture will be drawn. */
export function runOnNote(helpers, runOn) {
  if (runOn === 'any' && helpers?.length) return 'run on whichever is free';
  const helper = helpers?.find((h) => h.id === runOn);
  return helper ? `run on ${helper.name}` : 'run on this machine';
}

/**
 * The picture engine to ask for. This machine's pick is sent as it is, except to a helper that
 * does not have it: then none is named, and the helper draws with the one it has.
 */
export function pictureEngineFor(runOn, picEngine, helpers) {
  const helper = helpers?.find((h) => h.id === runOn);
  return helper && !helper.engines?.includes(picEngine) ? null : picEngine;
}

/** A run that lost its helper is never run again by itself: these two buttons are the question. */
export function lostHelperButtons(name, here = 'This Mac') {
  return `<button class="primary" data-lost="again">Try again on ${esc(name)}</button><button class="ghost" data-lost="here">Run on ${esc(lowerFirst(here))}</button>`;
}

/** One helper's state, in a line. `labels`: picture engine id -> its name. */
export function helperState(helper, labels = {}) {
  if (!helper.paired) return 'Waiting for its key to be typed in';
  if (helper.state !== 'connected') return 'Not connected. On that computer, run: lab helper';
  const draws = (helper.engines || []).filter((id) => id !== 'test').map((id) => labels[id] || id);
  const can = draws.length ? `draws with ${draws.join(', ')}` : 'no picture engine installed there yet';
  return `Connected · ${helper.busy ? 'busy · ' : ''}${can}`;
}

/**
 * The Helper machine card on Setup & Status. `told` is GET /api/helpers; `added` is the answer
 * to "Add a helper" (its address and one-time key, shown this once); `note` is the last result.
 */
export function helperCardHtml(told, { added = null, note = '', labels = {} } = {}) {
  const on = Boolean(told?.listening);
  const helpers = told?.helpers || [];
  const rows = helpers.map((h) => `<li data-helper="${esc(h.id)}">
      <span class="setup-dot ${h.paired && h.state === 'connected' ? 'ok' : 'off'}">${h.paired && h.state === 'connected' ? '●' : '○'}</span>
      <span class="setup-helper-name"><strong>${esc(h.name)}</strong><span class="setup-card-state">${esc(helperState(h, labels))}</span></span>
      <span class="setup-helper-actions">${h.paired ? '<button data-helper-test title="Sends a small file there and back.">Test</button>' : ''}<button class="ghost" data-helper-forget title="Its key stops working at once.">Forget this helper</button></span>
    </li>`).join('');
  const pairing = added ? `<div class="setup-card-caveat setup-helper-pair">
      <p>On the helper, run <code>lab helper pair</code> and type these in:</p>
      <p>Address <code>${esc(added.address)}</code></p>
      <p>One-time key <code>${esc(added.key)}</code></p>
      <p>Shown once. It stops working in 10 minutes if nobody types it in.</p>
    </div>` : '';
  return `
    <div class="setup-card-head">
      <span class="setup-dot ${on ? 'ok' : 'off'}">${on ? '●' : '○'}</span>
      <div class="setup-card-title">
        <strong>Helper machine</strong>
        <div class="setup-card-state">${on ? `Listening on ${esc(told.address)}` : 'Off'}</div>
      </div>
      <div class="setup-card-action">${on ? '<button data-helper-add>Add a helper</button>' : ''}</div>
    </div>
    <p class="setup-card-trade">A second computer on your Wi-Fi that does jobs for this studio.</p>
    <label class="setup-helper-switch"><input type="checkbox" data-helper-listen ${on ? 'checked' : ''}>
      <span><strong>Listen for helpers</strong> <span class="setup-card-state">Lets a paired helper ask this Mac for work. Off: nothing listens.</span></span></label>
    <p class="setup-card-trade">On plain Wi-Fi, the prompts and pictures sent to a helper are signed but not hidden: others on the network could read them.</p>
    ${pairing}
    ${rows ? `<ul class="setup-helper-list">${rows}</ul>
    <p class="setup-card-trade"><strong>Test</strong> Sends a small file there and back. <strong>Forget this helper</strong> Its key stops working at once.</p>` : ''}
    <p class="setup-card-trade" data-helper-note aria-live="polite">${esc(note || told?.error || '')}</p>`;
}

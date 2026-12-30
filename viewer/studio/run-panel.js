// A run on its own page: the steps, the one that is going, its log, and what to do if it stops.
// Markup only, so Node tests import this exact file; app.js follows the run and fills it in.

import { esc, icon } from './html.js';
import { duration } from './library.js';
import { runLine, runSteps } from './run-words.js';

const MARK = { done: icon('check', 's'), now: '<span class="spin"></span>', stopped: icon('stop', 's'), later: '' };

/** The line of steps over the panel, in the same place as a finished asset's. */
export function runStrip(run) {
  return runSteps(run).map((step, i) => `<li class="tab ${step.state === 'now' ? 'now' : step.state}" ${step.state === 'now' ? 'aria-current="step"' : ''}>
      <span class="n">${MARK[step.state] || i + 1}</span><span>${esc(step.label)}</span></li>`).join('');
}

const STUCK = '<p class="stallnote">No news from this step for a few minutes. It may be stuck: keep waiting, or cancel.</p>';

/** What the panel says. `message` and `log` are filled in as they change (see app.js). */
export function runBody(run) {
  const line = runLine(run);
  const took = runSteps(run).filter((step) => step.state === 'done')
    .map((step) => `<li>${icon('check', 's')}<span class="grow">${esc(step.label)}</span><span class="num">${esc(duration(step.seconds))}</span></li>`).join('');
  const head = `<header class="step-head"><h2>${esc(line.step)}</h2><p class="hint">${line.going ? esc(line.count) : ''}</p></header>`;
  const state = line.state === 'failed' ? `<div class="badbox" role="alert">${esc(run.why)}</div>`
    : line.state === 'cancelled' ? `<p>${esc(run.why)}</p>`
    : line.state === 'finished' ? '<p>All done. It is in your Library.</p>'
    : `<div class="bigbar"><span class="${line.percent == null ? 'busy' : ''}" style="width:${line.percent ?? 0}%"></span></div>
       <p class="job-msg" aria-live="polite"></p><div data-stuck>${run.stalled ? STUCK : ''}</div>`;
  return `${head}<div class="body">${state}
      ${took ? `<ul class="took">${took}</ul>` : ''}
      ${line.going ? '<p class="hint">You can close this page. It carries on, and shows up here again when you come back.</p>' : ''}
      ${line.state === 'cancelled' || line.state === 'finished' ? '' : `<details class="fold" data-runlog${line.state === 'failed' ? ' open' : ''}><summary>Log</summary><pre class="log" aria-label="Live log"></pre></details>`}</div>`;
}

/**
 * The buttons at the bottom. `kept` is the asset to go to: the one holding what was finished before
 * it stopped, or with nothing finished the one the run started from;
 * `again` is true when the same run can be started over; `lost` is the two buttons for a run
 * that lost its helper machine.
 */
export function runFoot(run, { kept = null, again = false, lost = '' } = {}) {
  const state = runLine(run).state;
  if (state === 'run' || state === 'stalled') return '<button type="button" class="ghost" data-x>Cancel</button>';
  const open = kept ? `<button type="button" class="${again && !lost ? 'ghost' : 'primary'}" data-close>${run.done.length ? 'Open what is done' : 'Back to it'}</button>` : '<button type="button" class="ghost" data-close>Close</button>';
  if (state !== 'failed') return open;
  return `${lost || (again ? '<button type="button" class="primary" data-again>Try again</button>' : '')}${open}
    <button type="button" class="ghost" data-report>Report this</button><button type="button" class="plain" data-copy>Copy details</button>`;
}

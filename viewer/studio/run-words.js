// What a run says about itself, the same everywhere it shows: the card on the rail, the tab's
// title, its page and its place in the Library. No DOM here, so Node tests import this file.

import { STEP_LABELS, stoppedLine } from './plan.js';
import { PLACE_NAMES } from './router.js';

/** "0:07", "12:40", "1:02:03". */
export function clock(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  const two = (n) => String(n).padStart(2, '0');
  return s < 3600 ? `${Math.floor(s / 60)}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor((s % 3600) / 60))}:${two(s % 60)}`;
}

/** 'run', 'stalled', 'failed', 'cancelled' or 'finished'. */
export function runState(run) {
  if (run.cancelled) return 'cancelled';
  if (run.failed) return 'failed';
  if (run.finished) return 'finished';
  return run.stalled ? 'stalled' : 'run';
}

/** The run in a few words: what it is doing, how long this step has taken, how far along it is. */
export function runLine(run, now = Date.now()) {
  const state = runState(run), total = run.plan.steps.length;
  const step = STEP_LABELS[run.current] || 'Starting';
  const going = state === 'run' || state === 'stalled';
  return {
    state, going,
    step: state === 'cancelled' ? 'Cancelled' : state === 'failed' ? stoppedLine(run.current) : state === 'finished' ? 'Done' : step,
    time: going ? clock(now - run.stepStarted) : '',
    count: `Step ${Math.min(run.done.length + 1, total)} of ${total}`,
    percent: state === 'finished' ? 100 : run.percent ?? null,
  };
}

/** The browser tab while something runs, so it can be read from another tab. */
export function tabTitle(run, now = Date.now()) {
  if (!run) return 'AssetFurnace';
  const { going, step, time } = runLine(run, now);
  return going ? `${time} ${step} · AssetFurnace` : `${step} · AssetFurnace`;
}

/** The browser tab for the place on screen. `name` is what it shows (an asset, a kit, a file). A run
 *  that is going takes the tab on every place but an asset's page; one that ended only on its own. */
export function pageTitle(place, { name = '', run = null } = {}, now = Date.now()) {
  if (run && place !== 'asset' && (place === 'making' || runLine(run, now).going)) return tabTitle(run, now);
  return `${name || PLACE_NAMES[place]} · AssetFurnace`;
}

/** Each step of a run with where it stands: 'done', 'now', 'stopped' or 'later'. */
export function runSteps(run) {
  const state = runState(run);
  return run.plan.steps.map((id) => ({
    id, label: STEP_LABELS[id] || id, seconds: run.seconds?.[id] ?? null,
    state: run.done.includes(id) ? 'done' : id !== run.current ? 'later' : ['failed', 'cancelled'].includes(state) ? 'stopped' : 'now',
  }));
}

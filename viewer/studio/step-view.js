// An asset's page: which step it opens on, what each step shows in the 3D view, what the button
// at the bottom offers. No DOM here, so Node tests import this exact file.

import { STEPS, stepCount, stepDone, stepState } from './library.js';

const EXTRA_WORDS = { finished: { 'prop set': 'Split' } };

/** The steps this asset goes through, for the strip: {id, label, state}. A prop sheet is split
 *  where a single model is finished. */
export function stripSteps(asset) {
  return STEPS.slice(0, stepCount(asset)).map((step) => ({
    id: step.id, label: EXTRA_WORDS[step.id]?.[asset.kind] || step.label, state: stepState(asset, step.id),
  }));
}

/** The step an asset opens on: the furthest one it has reached. */
export function openingStep(asset) {
  const made = (id) => (id === 'picture' ? !!asset.picture : stepDone(asset, id));
  return STEPS.slice(0, stepCount(asset)).map((step) => step.id).filter(made).at(-1) || 'model';
}

/**
 * What the 3D view shows while a step is open: {show: 'moves' | 'props' | 'model' | 'picture' |
 * 'nothing', step, file}. A step that has made nothing yet shows the newest thing before it, so
 * you see what it would start from.
 */
export function stepView(asset, stepId) {
  const own = {
    animated: () => asset.clips?.length && { show: 'moves', file: asset.rigged },
    rigged: () => asset.rigged && { show: 'model', file: asset.rigged },
    finished: () => (asset.kind === 'prop set' ? asset.props?.length && { show: 'props', file: asset.props[0].file }
      : asset.finished && { show: 'model', file: asset.finished }),
    model: () => asset.model && { show: 'model', file: asset.model },
    picture: () => asset.picture && { show: 'picture', file: asset.picture },
  };
  const order = STEPS.map((step) => step.id);
  for (let i = order.indexOf(stepId); i >= 0; i -= 1) {
    const found = own[order[i]]();
    if (found) return { ...found, step: order[i] };
  }
  // nothing up to here (an uploaded model has no picture): the first thing it does have
  for (const id of order) {
    const found = own[id]();
    if (found) return { ...found, step: id };
  }
  return { show: 'nothing', step: null, file: null };
}

/** The asset a run began from: the one holding every file its plan starts with, `current` first.
 *  null for a run that started from words or from a file of your own. */
export function startedFrom(plan, assets, current = null) {
  const files = Object.entries(plan?.made || {}).filter(([, file]) => file);
  if (!files.length) return null;
  const holds = (asset) => !!asset && files.every(([kind, file]) => asset[kind] === file);
  return holds(current) ? current : (assets || []).find(holds) || null;
}

/** The step after `stepId` that is not done and can run now, or null. */
export function nextAfter(asset, stepId) {
  const steps = stripSteps(asset);
  const from = steps.findIndex((step) => step.id === stepId);
  return steps.slice(from + 1).find((step) => step.state === 'now') || null;
}

/** What Download gives for a step: the file on show, and the words on the button. */
export function downloadFor(view) {
  if (!view?.file) return null;
  return { file: view.file, label: view.show === 'picture' ? 'Download picture' : 'Download GLB' };
}

/** One quiet line about a finished step: what came out of it. */
export function fileSummary(stats, sizeText) {
  if (!stats) return '';
  return [`${Number(stats.triangles).toLocaleString('en-US')} triangles`, sizeText(stats.bytes)].filter(Boolean).join(' · ');
}

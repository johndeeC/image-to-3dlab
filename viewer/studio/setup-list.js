// What Setup says and in which order: the groups, each thing's plain name, and the questions it
// asks before anything is downloaded, built or deleted. No DOM here, so Node tests import it.

import { ENGINE_WORDS, PICTURE_ENGINE_WORDS, modelName } from './canvas-settings.js';
import { alsoFetchesLines } from '../components/also-fetches.js';

/** Setup's groups. A thing lands in the first group that lists its kind; the last takes the rest. */
export const GROUPS = [
  { id: 'image', title: 'Pictures', hint: 'Draws a picture from your words. You need one, unless you always bring your own.', kinds: ['image'] },
  { id: '3d', title: '3D models', hint: 'Turns a picture into a 3D model. One is enough.', kinds: ['3d'] },
  { id: 'tool', title: 'Finish, rig and move', hint: 'Makes a model ready for a game, and makes it move.', kinds: ['tool'] },
  { id: 'sound', title: 'Sound', hint: 'Effects, music and voices.', kinds: ['sound'] },
];

/** Catalog id -> [what it does, its one line]. Engines share the words the menus use. */
const WORDS = {
  ...ENGINE_WORDS,
  'flux-image': PICTURE_ENGINE_WORDS.flux,
  'flux-image-light': PICTURE_ENGINE_WORDS['flux-light'],
  'qwen-image': PICTURE_ENGINE_WORDS.qwen,
  autorig: ['Rig', 'Gives a humanoid model a skeleton, so it can move.'],
  matte: ['Background remover', 'Cuts the subject out of its picture. Comes with every engine that needs it.'],
  'front-back': ['Front + back', 'Draws the back too, so the back of the model is not a guess.'],
  upscaler: ['Hero face', 'Sharpens a close-up of the head, for faces that matter.'],
  'move-maker': ['Describe a move', 'Makes a new move from your words: a wave, a jump, a sword swing.'],
  'copy-video': ['Copy a video', 'Makes a model move the way a video does. Research and learning use only, never for money.'],
  'sound-effects': ['Sound effects', 'Footsteps, hits, doors and background loops, from a description.'],
  music: ['Music', 'A tune from a description, sung or not. It can loop.'],
  'voice-kokoro': ['Voices, clear and quick', 'Reads a line plainly in about a second. English only.'],
  'voice-qwen': ['Voices, with feeling', 'Says a line the way you ask: angry, sad, a whisper. Ten languages.'],
};

const firstSentence = (text) => String(text || '').match(/^.*?[.!?](?=\s|$)/)?.[0] ?? String(text || '');

/** How one thing reads in the list: { name, model, line }. An unknown one keeps the catalog's words. */
export function setupWords(backend) {
  const model = modelName(backend.label), known = WORDS[backend.id];
  return known ? { name: known[0], model, line: known[1] } : { name: model, model: '', line: firstSentence(backend.best_for) };
}

/** The list in Setup's order: [{ id, title, hint, items }], without the empty groups. */
export function setupGroups(backends) {
  const groups = GROUPS.map((group) => ({ ...group, items: [] }));
  for (const backend of backends || []) (groups.find((g) => g.kinds.includes(backend.kind)) || groups.find((g) => g.id === 'tool')).items.push(backend);
  return groups.filter((group) => group.items.length);
}

export function formatBytes(value) {
  if (!(value > 0)) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = value, unit = 0;
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
  return `${size.toFixed(unit >= 3 ? 1 : 0)} ${units[unit]}`;
}

/** The one size a row shows: measured bytes when this machine has any of the download, the
 *  advertised total when it has none. Another machine's list stays on the advertised total,
 *  because this disk is not that machine. */
export function cardSize(backend, { readOnly = false } = {}) {
  if (!readOnly && (backend.bytes_present || 0) > 0) return backend.human_present;
  return backend.human_expected;
}

/** The size on a row, in words: what it takes up, or what is still to come. */
export function sizeWords(backend, { readOnly = false } = {}) {
  if (readOnly || backend.state === 'ready') return cardSize(backend, { readOnly });
  const left = backend.bytes_expected - (backend.bytes_present || 0);
  return left > 0 ? `${formatBytes(left)} to download` : 'its files are here';
}

/** Something that was set up here and lost a piece, rather than one never installed: the
 *  catalog gives both a build_hint. */
export const partGone = (backend) => backend.action === 'build' && /is no longer/.test(backend.build_hint || '');

const fetches = (backend) => backend.setup_fetches_weights || backend.action === 'download' || backend.action === 'resume';

/** The question before a download or a build: what comes, how big, from where, under which
 *  licence. Nothing starts until it is answered. */
export function downloadQuestion(backend) {
  const { name, model } = setupWords(backend);
  const going = fetches(backend);
  const built = backend.build_present || backend.action === 'download' || backend.action === 'resume';
  const left = backend.bytes_expected - backend.bytes_present;
  const lines = going ? [
    ...(built ? [] : ['This builds the code for this machine first.']),
    left > 0 ? `About ${formatBytes(left)} will be downloaded from Hugging Face into ${backend.weights[0].path.replace(/\/[^/]*$/, '/')}` : 'Its model files are already here.',
    ...(left > 0 ? ['Some need you to sign in to Hugging Face first. It says so here if one is refused.'] : []),
  ] : [
    'This builds the code for this machine and downloads no model files.',
    `The ${backend.human_expected} of model files are a separate download, once the build has finished.`,
  ];
  return {
    title: `${going ? 'Download' : 'Build'} ${name}?`,
    text: [...(model && model !== name ? [backend.label, ''] : []), ...lines, ...alsoFetchesLines(backend), '',
      `Licence: ${backend.license.name}`, ...(backend.caveat ? ['', backend.caveat] : [])].join('\n'),
    yes: going ? 'Start the download' : 'Start the build',
  };
}

/** The question before a rebuild: a recompile, or a swap for our newer download. */
export function rebuildQuestion(backend) {
  const { name } = setupWords(backend);
  return backend.rebuild_downloads ? {
    title: `Update ${name}?`, yes: 'Update',
    text: `This replaces the copy you have with our newer build, made for your card. Your models stay.\n\nIt downloads ${backend.rebuild_downloads} and takes a minute or two.`,
  } : {
    title: `Rebuild ${name}?`, yes: 'Rebuild',
    text: 'This builds the copy you have again, with the latest fixes.\n\nIt downloads nothing and takes a few minutes.',
  };
}

/** The question before the files are deleted. It asks for the id to be typed: several gigabytes
 *  that take hours to fetch again should not go on one stray click. */
export function removeQuestion(backend) {
  const size = formatBytes(backend.bytes_removable ?? backend.bytes_present);
  const here = backend.weights.filter((w) => w.present).map((w) => w.path);
  const shared = backend.weights.some((w) => w.path.includes('huggingface'));
  return {
    title: `Delete ${setupWords(backend).name}?`, yes: `Delete ${size}`, danger: true,
    text: [...here, '', shared ? 'Other tools on this machine may be using these files too.' : 'This cannot be undone from here.',
      'You can download them again.', '', `Type ${backend.id} to confirm.`].join('\n'),
    input: { label: `Type ${backend.id} to confirm`, placeholder: backend.id },
  };
}

/** The line at the top: what this machine has, or the first thing to do. Plain text. */
export function setupSummary(catalog, tab = catalog.host.id) {
  if (tab !== catalog.host.id) {
    const shown = (catalog.platforms || []).find((p) => p.id === tab);
    return `This is what runs on ${shown ? shown.label : tab}. This machine is ${catalog.host.label}.`;
  }
  const mine = catalog.views?.[catalog.host.id] || catalog.backends;
  if (!catalog.host.any_backend_runs_here) {
    return `This machine is ${catalog.host.label}. Everything here needs ${catalog.host.supported.join(' or ')}, so there is nothing to install yet. The buttons above show what those machines get.`;
  }
  const ready = mine.filter((b) => b.state === 'ready'), partial = mine.filter((b) => b.state === 'partial');
  if (!ready.length && partial.length) {
    return `Nearly ready. ${partial.map((b) => setupWords(b).name).join(', ')} ${partial.length === 1 ? 'is' : 'are'} partly downloaded. Press Resume download to finish.`;
  }
  if (!ready.length) return 'Nothing is installed yet. Start with the two marked Start here: one draws pictures, one makes 3D models.';
  return `${ready.length} of ${mine.length} installed. ${formatBytes(mine.reduce((sum, b) => sum + b.bytes_present, 0))} on this machine.`;
}

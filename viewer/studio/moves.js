// Moves in the Animate step: the two lists ("Ready-made moves" and "Your moves") and the form that
// brings your own clip in. Pure: it builds the markup and checks the form; steps.js wires it up.

const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
// One of your moves is saved as <name>__<the time it was saved>; that id is also its clip's name.
const STAMP = /__\d{8}-\d{6}(?:-\d+)?$/;

/** A clip's name as the studio shows it: "run_b" is "run b", and one of your moves drops the time. */
export function clipName(name) {
  const text = String(name ?? '');
  return STAMP.test(text) ? text.replace(STAMP, '').replace(/-/g, ' ') : text.replace(/_/g, ' ');
}

/** The moves each list shows. A second take of a ready-made move stays out, as it always has. */
export function moveLists(presets, yours) {
  return { ready: (presets || []).filter((p) => !p.take), yours: (yours || []).filter((m) => m && m.id) };
}

/** What a chip says when you hover it, or '' for nothing to say. */
export function moveTip(move, made) {
  const lines = [];
  if (move.list === 'yours') {
    lines.push(move.checked === false
      ? 'Licence not checked. A character given this move is marked not checked too.'
      : `Licence: ${move.licence || 'not checked'}.`);
  }
  if (made) lines.push('Already made: making it again replaces it');
  return lines.join(' ');
}

function chips(list, have, picked) {
  const pace = (p) => Number(p.speed) || 1;   // strikes ship faster: Hook and Jab 1.3x, One-two 1.5x
  return list.map((p) => {
    const made = have.has(p.id), tip = moveTip(p, made);
    return `<button class="chip" data-preset="${esc(p.id)}" data-in-place="${p.in_place ? 1 : 0}" data-speed="${pace(p)}" aria-pressed="${p.id === picked}" ${tip ? `data-tip="${esc(tip)}"` : ''}>${esc(p.label)}${made ? ' ✓' : ''}</button>`;
  }).join('');
}

/** The move that starts picked: the first ready-made one, else the first of yours. */
export function firstMove(lists) {
  return lists.ready[0] ?? lists.yours[0] ?? null;
}

/** Both lists as chips. `have` is the set of move ids this character already has. "Your moves"
 *  is left out while it is empty; with nothing in either list this is ''. */
export function moveListsHtml(lists, have = new Set()) {
  const picked = firstMove(lists)?.id;
  const group = (title, list) => (list.length
    ? `<div class="move-list"><h4 class="move-title">${title}</h4><div class="moves" role="group" aria-label="${title}">${chips(list, have, picked)}</div></div>`
    : '');
  return group('Ready-made moves', lists.ready) + group('Your moves', lists.yours);
}

/** The licence choice for a clip you bring: its hint, and whether it needs "Where it's from". */
export function moveLicence(options, id) {
  const list = options?.licences || [];
  const found = list.find((item) => item.id === (id ?? options?.default_licence)) || list[0] || {};
  return { id: found.id, label: found.label || '', hint: found.hint || '', needsLink: !!found.needs_link };
}

/** Why the clip can't be added yet, in words, or null. */
export function moveFileProblem(file, options) {
  if (!file) return 'Pick a move file first.';
  if (!/\.npz$/i.test(file.name || '')) return 'Bring a move file (its name ends in .npz).';
  const most = options?.upload_mb;
  if (most && file.size > most * 1024 * 1024) return `That file is larger than ${most} MB.`;
  return null;
}

/** What the form sends, as [field, value] pairs: the file, and only what was filled in. */
export function moveImportFields({ file, name, licence, link, loop, inPlace }) {
  const fields = [['file', file]];
  if ((name || '').trim()) fields.push(['name', name.trim()]);
  if (licence) fields.push(['licence', licence]);
  if ((link || '').trim()) fields.push(['link', link.trim()]);
  fields.push(['loop', loop ? 'true' : 'false'], ['in_place', inPlace ? 'true' : 'false']);
  return fields;
}

/** "Add your own move": the form, closed until asked for. '' when the server did not say what it allows. */
export function moveImportHtml(options) {
  if (!options?.licences?.length) return '';
  const choice = moveLicence(options);
  return `<details class="adv" data-mv="form"><summary>Add your own move</summary><div class="move-form">
      <label class="field"><span>Move file</span><input type="file" data-mv="file" accept=".npz">
        <small class="hint">A move clip from NVIDIA Kimodo (a .npz file), up to ${esc(options.max_seconds)} seconds and ${esc(options.upload_mb)} MB.</small></label>
      <label class="field"><span>Name</span><input type="text" data-mv="name" maxlength="80" placeholder="The file's name, unless you type one"></label>
      <label class="field"><span>Licence</span><select data-mv="licence">${options.licences.map((item) => `<option value="${esc(item.id)}" ${item.id === choice.id ? 'selected' : ''}>${esc(item.label)}</option>`).join('')}</select>
        <small class="hint" data-mv="licence-hint">${esc(choice.hint)}</small></label>
      <label class="field"><span>Where it's from</span><input type="url" data-mv="link" placeholder="https://">
        <small class="hint">The page you got it from, so its licence can be checked later.</small></label>
      <label class="check"><input type="checkbox" data-mv="loop"><span>Repeats <span class="hint">a cycle, such as a walk or an idle. It is trimmed to one clean loop.</span></span></label>
      <label class="check"><input type="checkbox" data-mv="inplace"><span>In place <span class="hint">stays on the spot instead of moving forward.</span></span></label>
      <p class="hint" data-mv="say" role="status"></p>
      <button type="button" class="ghost" data-mv="add">Add move</button></div></details>`;
}

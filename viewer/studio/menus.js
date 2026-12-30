// Small boxes that open from a button: the ⋯ menu, Help, Filter, the versions of an asset. One
// at a time, closed by Escape or a click outside (the browser does that), a sheet from the
// bottom on a phone (base.css). And the studio's own questions, in place of the browser's.

/** Where a menu goes: under its button, or over it when there is no room, never off the screen. */
export function menuPlace(anchor, size, screen, gap = 6) {
  const below = anchor.bottom + gap, above = anchor.top - gap - size.height;
  const top = below + size.height <= screen.height - 8 || above < 8 ? Math.min(below, Math.max(8, screen.height - 8 - size.height)) : above;
  const right = anchor.left + size.width > screen.width - 8;
  const left = right ? anchor.right - size.width : anchor.left;
  return { top, left: Math.max(8, Math.min(left, screen.width - 8 - size.width)) };
}

/** The item the arrow keys go to next, round and round. */
export function nextItem(index, count, key) {
  if (!count) return -1;
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  return key === 'ArrowUp' ? (index <= 0 ? count - 1 : index - 1) : (index + 1) % count;
}

/** Join a menu element (popover) to the button that opens it. `before` fills it each time. */
export function attachMenu(button, menu, { before = null, side = null } = {}) {
  menu.popover = 'auto';
  button.setAttribute('aria-haspopup', 'true');
  button.setAttribute('aria-expanded', 'false');
  const place = () => {
    const rect = button.getBoundingClientRect(), size = menu.getBoundingClientRect();
    const screen = { width: window.innerWidth, height: window.innerHeight };
    const at = side === 'right' && rect.right + size.width + 14 < screen.width
      ? { left: rect.right + 8, top: Math.max(8, Math.min(rect.top, screen.height - 8 - size.height)) }
      : menuPlace(rect, size, screen);
    menu.style.left = `${at.left}px`;
    menu.style.top = `${at.top}px`;
  };
  let closedAt = 0;
  button.addEventListener('click', () => {
    if (menu.matches(':popover-open')) { menu.hidePopover(); return; }
    if (performance.now() - closedAt < 200) return;   // this same click just closed it
    before?.(menu);
    menu.showPopover();
    place();
    menu.querySelector('.item, input, select, button, a')?.focus({ preventScroll: true });
  });
  menu.addEventListener('toggle', (event) => {
    button.setAttribute('aria-expanded', String(event.newState === 'open'));
    if (event.newState === 'closed') closedAt = performance.now();
  });
  menu.addEventListener('keydown', (event) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) || event.target.matches('input, select, textarea')) return;
    const items = [...menu.querySelectorAll('.item:not(:disabled)')].filter((item) => item.offsetParent);
    if (!items.length) return;
    event.preventDefault();
    items[nextItem(items.indexOf(document.activeElement), items.length, event.key)].focus();
  });
  return { close: () => { if (menu.matches(':popover-open')) menu.hidePopover(); }, place };
}

/**
 * Ask before something that cannot be undone, or ask for a few words. Answers true or false, or
 * the text when `input` is given (null when they back out).
 */
export function ask({ title, text = '', yes = 'OK', no = 'Cancel', danger = false, input = null }) {
  return new Promise((resolve) => {
    const box = document.createElement('dialog');
    box.className = 'ask';
    const form = document.createElement('form');
    form.method = 'dialog';
    const add = (tag, props = {}, parent = form) => { const el = Object.assign(document.createElement(tag), props); parent.append(el); return el; };
    const heading = add('h2', { textContent: title, id: 'askTitle' });
    box.setAttribute('aria-labelledby', heading.id);
    if (text) add('p', { textContent: text });
    const field = input ? add('input', { type: input.type || 'text', value: input.value || '', placeholder: input.placeholder || '', maxLength: input.maxLength || 200, autocomplete: 'off' }) : null;
    field?.setAttribute('aria-label', input.label || title);
    const row = add('div', { className: 'row end' });
    if (no) add('button', { type: 'button', className: 'ghost', textContent: no }, row).addEventListener('click', () => box.close('no'));
    const go = add('button', { type: 'submit', className: danger ? 'danger' : 'primary', textContent: yes, value: 'yes' }, row);
    box.append(form);
    document.body.append(box);
    box.addEventListener('close', () => {
      box.remove();
      const agreed = box.returnValue === 'yes';
      resolve(field ? (agreed ? field.value : null) : agreed);
    });
    box.showModal();
    (field || (danger ? row.firstElementChild : go)).focus();
    field?.select();
  });
}

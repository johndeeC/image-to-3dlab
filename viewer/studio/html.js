// The two things every screen's markup needs: safe text, and an icon from icons.svg.

export const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** One icon from the shared sheet. It is decoration: the button around it carries the name. */
export const icon = (name, size = '') => `<svg class="i${size ? ` ${size}` : ''}" aria-hidden="true"><use href="./studio/icons.svg#${name}"></use></svg>`;

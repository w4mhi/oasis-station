// WINLINK's tab tag: the inbox's unread messages, so MESSAGES on the rail is
// marked. Read once at load; after that Pat's own page says (its mailbox
// message, the one the panel reads), so nothing polls: mail only arrives in a
// session an operator starts, and that page is open then.

import { accepts } from './model.js';

const PAT_PORT = 8082;

export function prime(tagEl) {
  const show = (unread) => { tagEl.textContent = unread ? String(unread) : ''; };
  fetch('/api/winlink/mailbox', { cache: 'no-store' }).then((r) => r.json())
    .then((d) => { if (d.ok) show(d.unread); }, () => {});
  const pat = `${location.protocol}//${location.hostname}:${PAT_PORT}`;
  window.addEventListener('message', (ev) => {
    const d = accepts(ev, pat);
    if (d && d.type === 'oasis-winlink-mailbox') show(d.unread);
  });
}

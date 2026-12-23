// The NET LOGGER tab's count, shown before the panel is ever opened: a
// dashboard reloaded mid-net must not show a silent tab over twenty check-ins.

import { tagText } from './model.js';

export function prime(tagEl) {
  try {
    const data = JSON.parse(localStorage.getItem('net-log') || '{}');
    tagEl.textContent = tagText((data.rows || []).length);
  } catch (_) { /* no tag rather than a wrong one */ }
}

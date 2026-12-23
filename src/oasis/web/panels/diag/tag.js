// DIAG's tab tag: how many services are at fault (down, or running with nothing
// in their stream), shown before the panel is ever opened, so STATION's button
// on the rail is marked. Red while one is down, amber when they only run silent.

import { follow } from './feed.js';
import { faults } from './model.js';

export function prime(tagEl) {
  follow((d) => {
    const { n, level } = faults(d.rows || []);
    tagEl.textContent = n ? String(n) : '';
    if (level) tagEl.dataset.level = level; else delete tagEl.dataset.level;
  });
}

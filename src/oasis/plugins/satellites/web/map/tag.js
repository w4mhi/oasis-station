// SATELLITES' tab tag, so MAPS on the rail is marked: green while a monitored
// satellite is overhead, amber when one rises within ten minutes. An orbit is
// computed, not heard: the passes are asked for as the page asks (every ten
// minutes), and the clock says when one rises.

import { t } from '/js/texts.js';
import * as D from './data.js';
import { nameOf } from './roster-model.js';
import { nextUp } from './tag-model.js';

const TICK_MS = 15 * 1000;

export function prime(tagEl) {
  let passes = {};
  let monitored = [];
  let names = new Map();
  const tick = () => {
    const now = Date.now() / 1000;
    const n = nextUp(passes, monitored, now);
    const name = n ? names.get(Number(n.norad)) || String(n.norad) : '';
    tagEl.textContent = !n ? '' : n.state === 'up' ? t('satellites.tag.up', { name })
      : t('satellites.tag.soon', { name, n: Math.max(1, Math.ceil((n.aos - now) / 60)) });
    if (n) tagEl.dataset.level = n.state === 'up' ? 'up' : 'warn'; else delete tagEl.dataset.level;
  };
  const refresh = async () => {
    try {
      const [p, s, roster] = await Promise.all([D.passes(1), D.settings(), D.roster()]);
      passes = p.passes || {};
      monitored = (s.monitored || []).map(Number);
      names = new Map((roster || []).map((x) => [Number(x.norad), nameOf(x)]));
    } catch (_) { /* the predictor is away: the last ones */ }
    tick();
  };
  refresh();
  setInterval(refresh, D.PASSES_EVERY_MS);
  setInterval(tick, TICK_MS);
}

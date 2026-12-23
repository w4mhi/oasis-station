// BENCH's tab tag: the live run (SWEEP 0:12, TUNE 34/50, TUNE, CALIBRATE 0:08), from bench.run,
// shown before the panel is ever opened. A sweep publishes only its start and
// end, so its clock (now − started_at) ticks here once a second while it runs.

import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { sinceView, tagText } from './model.js';

export function prime(tagEl) {
  let view = null;
  let tick = null;
  const names = () => ({ sweep: t('bench.tag.sweep'), tune: t('bench.tool.tune'), cal: t('bench.tool.cal') });
  const draw = () => { tagEl.textContent = tagText(sinceView(view, Date.now()), names()); };
  subscribe('bench.run', (env) => {
    view = env.data || null;
    const sweeping = !!view && (view.state === 'sweeping' || view.state === 'calibrating');
    if (sweeping && !tick) tick = setInterval(draw, 1000);
    else if (!sweeping && tick) { clearInterval(tick); tick = null; }
    draw();
  });
}

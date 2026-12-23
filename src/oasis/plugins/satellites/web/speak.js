// Pass alerts (the speech plugin's player, manifest "speaks"), for each
// satellite this browser announces (alerts.js); on the kiosk, which has nobody to
// choose, the station's monitored satellites (satellites.settings, followed live). When and what is the plugin's
// announcements.json: pass.ten and pass.five before AOS, pass.aos and pass.los
// at the horizon (shipped off). Once per pass (keyed on its rise minute); a
// page opened late says only the latest moment, and a moment at the horizon
// only within LATE_S of it: never for a pass already up.

import { armed } from './alerts.js';
import * as D from './map/data.js';
import { nameOf } from './map/roster-model.js';

export const TICK_MS = 2000;
export const WARM_S = 60;            // the speech is fetched this long before it is said
export const LATE_S = 30;
const IDS = ['pass.ten', 'pass.five', 'pass.aos', 'pass.los'];

/** The pass's moments in time order: [{id, rule, t}], t in seconds. */
export function moments(pass, rule) {
  return IDS.map((id) => ({ id, rule: rule(id) })).filter((m) => m.rule && (m.rule.at !== 'los' || pass.los))
    .map((m) => ({ ...m, t: (m.rule.at === 'los' ? pass.los : pass.aos) - (m.rule.lead_s || 0) }))
    .sort((a, b) => a.t - b.t);
}

/** The index of the moment it is time for, or -1: the latest reached, until the
 *  next one (a moment at the horizon itself: for LATE_S). */
export function current(list, now) {
  let i = -1;
  list.forEach((m, k) => { if (m.t <= now) i = k; });
  if (i < 0) return -1;
  const next = i + 1 < list.length ? list[i + 1].t : Infinity;
  const end = Math.min(next, list[i].rule.lead_s > 0 ? Infinity : list[i].t + LATE_S);
  return now < end ? i : -1;
}

// "[LEO]"-style tags are for the eye, not the voice.
export const spoken = (name) => String(name).replace(/\s*\[[^\]]*\]\s*$/, '').trim();

export function values(voice, name, pass, rule) {
  return { name: spoken(name), el: voice.words.counted(Math.round(pass.max_el), 'degrees'),
    minutes: voice.words.counted(Math.round((rule.lead_s || 0) / 60), 'minutes') };
}

const ids = (list) => (Array.isArray(list) ? list.map(Number).filter(Number.isInteger) : []);

// satellites.settings on the page's one state stream: MON changed anywhere is followed at once.
const followSettings = (fn) => import('/js/events.js')
  .then(({ subscribe }) => subscribe('satellites.settings', (env) => fn(env.data?.monitored))).catch(() => {});

export function start(voice, { now = () => Date.now() / 1000, every = (fn, ms) => setInterval(fn, ms),
  load = async () => ({ passes: (await D.passes(1)).passes, roster: await D.roster(),
    monitored: voice.kiosk ? (await D.settings().catch(() => null))?.monitored : undefined }),
  chosen = null, follow = followSettings } = {}) {
  let passes = {};
  let names = new Map();
  let monitored = [];
  const pick = chosen || (() => (voice.kiosk ? monitored : armed()));
  const done = new Map();
  const refresh = async () => {
    try {
      const d = await load();
      passes = d.passes || {};
      names = new Map((d.roster || []).map((s) => [s.norad, nameOf(s)]));
      if (d.monitored) monitored = ids(d.monitored);
    } catch (_) { /* the last ones */ }
  };
  if (voice.kiosk) follow((list) => { monitored = ids(list); });
  const tick = () => {
    const t = now();
    for (const norad of pick()) {
      for (const pass of passes[norad] || []) {
        const list = moments(pass, voice.rule);
        const key = `${norad}:${Math.round(pass.aos / 60)}`;
        const fired = done.get(key) || new Set();
        done.set(key, fired);
        const vars = (m) => values(voice, names.get(norad) || String(norad), pass, m.rule);
        list.filter((m) => m.t - WARM_S <= t && t < m.t && !fired.has(`warm:${m.id}`)).forEach((m) => {
          voice.warm(m.id, vars(m));
          fired.add(`warm:${m.id}`);
        });
        const i = current(list, t);
        if (i < 0 || fired.has(list[i].id)) continue;
        list.slice(0, i + 1).forEach((m) => fired.add(m.id));        // opened late: only the latest
        voice.say(list[i].id, vars(list[i]));
      }
    }
  };
  const ready = refresh().then(tick);
  every(refresh, D.PASSES_EVERY_MS);
  every(tick, TICK_MS);
  return { tick, refresh, ready };
}

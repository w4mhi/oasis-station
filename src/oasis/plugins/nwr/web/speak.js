// What NWR says aloud (the speech plugin's player, manifest "speaks"): a new
// alert for the watched areas, heard while this page is open and still fresh
// (its announcement's fresh_s). The picture the bus replays on connect, and an alert published
// again (an ACK, a restart), are never spoken. "<Event>. <Areas>. Until <time> UTC."

import { traffic } from '/plugins/traffic/bus.js';      // nwr requires traffic
import { watched } from './watch.js';

export const AREAS_SAID = 4;

/** [announcement, values]: "alert" with its end time, "alert.open" when it has none to trust. */
export function message(voice, a) {
  const names = (a.areas || []).map((x) => x.name);
  const more = names.length - AREAS_SAID;
  const list = names.slice(0, AREAS_SAID).join(', ');
  const areas = more > 0 ? voice.t('nwr.say.more', { list, n: more }) : list;
  const event = a.event_name || a.event;
  if (a.clock_suspect || !a.expires) return ['alert.open', { event, areas }];
  const end = new Date(a.expires * 1000);
  return ['alert', { event, areas, time: voice.words.clock(end.getUTCHours(), end.getUTCMinutes()) }];
}

// fresh: heard after this page started listening, and no longer ago than the announcement allows.
export const fresh = (a, since, now, freshS) => a.heard_at * 1000 >= since && now - a.heard_at * 1000 < freshS * 1000;

export function start(voice, { bus = traffic, now = () => Date.now(),
  watch = async () => ((await (await fetch('/api/nwr/settings', { cache: 'no-store' })).json()).watch || []) } = {}) {
  const since = now();
  const seen = new Set();
  bus.subscribe('traffic.nwr', async (env) => {
    const a = env.data || {};
    if (!a.id || a.gone || seen.has(a.id)) return;
    seen.add(a.id);
    const [id, vars] = message(voice, a);
    const rule = voice.rule(id);
    if (!rule || !fresh(a, since, now(), rule.fresh_s)) return;
    if (!watched(a, await watch().catch(() => []))) return;
    voice.say(id, vars);
  });
}

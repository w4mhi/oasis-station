// What TRAFFIC says aloud (the speech plugin's player, manifest "speaks"): the
// tracked stations' news, while the station's ANNOUNCE is on (alerts.py; one
// switch for the whole tracked list). News, never every beacon: a station
// heard for the first time or back after a silence, one that started or
// stopped moving, one still moving at most every so often, an emergency at
// once. When and what is announcements.json. The picture the bus replays on
// connect is remembered, never said.

import { latLonToGrid } from '/js/maidenhead.js';
import { traffic } from './bus.js';
import { EMERGENCY_SQUAWKS, bearing, callOf, compass, trackedBy } from './list/list-model.js';

export const MOVING_KT = 3;                 // under this a GPS standing still is not moving
const ALERTS = 'traffic.alerts.';
const TRACKED = `${ALERTS}tracked`;
const R_KM = 6371;
const APRS_EMERGENCY = '\\!';               // APRS's emergency symbol (hazards.json's too)
const IDS = { emergency: 'tracked.emergency', heard: 'tracked.heard', started: 'tracked.started',
  stopped: 'tracked.stopped', moving: 'tracked.moving' };

const COMPASS_SAY = { n: 'traffic.say.compass.n', ne: 'traffic.say.compass.ne', e: 'traffic.say.compass.e', se: 'traffic.say.compass.se',
  s: 'traffic.say.compass.s', sw: 'traffic.say.compass.sw', w: 'traffic.say.compass.w', nw: 'traffic.say.compass.nw' };
// By the station's units: a distance, one under 1, a speed.
const UNIT_SAY = { imperial: { noun: 'mi', far: 'traffic.say.mi', near: 'traffic.say.near_mi', speed: 'traffic.say.mph', per_km: 1 / 1.609344, per_kt: 1.150779 },
  metric: { noun: 'km', far: 'traffic.say.km', near: 'traffic.say.near_km', speed: 'traffic.say.kmh', per_km: 1, per_kt: 1.852 } };

export const moving = (r) => r.speed_kt >= MOVING_KT;
export const emergency = (r) => (r.type === 'aircraft' ? !!r.emergency || EMERGENCY_SQUAWKS.includes(String(r.squawk)) : r.symbol === APRS_EMERGENCY);

/** The announcement this report is, or null. mem: what this page knows of the
 *  station ({heard_at, said_at, moving, emergency_at}; undefined: never heard);
 *  since: when the page started listening; rule(id): its announcement, null when
 *  there is none or it is off. Times in seconds. Pure. */
export function news(mem, r, now, since, rule) {
  const on = (id) => { const x = rule(id); return x && x.on ? x : null; };
  const heard = rule(IDS.heard) || {};
  if (mem && r.heard_at <= mem.heard_at) return null;                         // the same report again
  if (r.heard_at < since || now - r.heard_at >= (heard.fresh_s ?? 120)) return null;   // the replay, or stale
  if (typeof r.lat !== 'number' || typeof r.lon !== 'number') return null;    // nothing to say of it
  const said = mem ? mem.said_at ?? since : since;
  const urgent = on(IDS.emergency);
  if (urgent && emergency(r) && (!mem || !mem.emergency_at || now - mem.emergency_at >= (urgent.every_s || 0))) return IDS.emergency;
  const back = on(IDS.heard);
  if (back && (!mem || r.heard_at - mem.heard_at >= (back.after_s || 0))) return IDS.heard;
  if (!mem) return null;
  const turn = on(moving(r) ? IDS.started : IDS.stopped);
  if (turn && mem.moving !== moving(r) && now - said >= (turn.every_s || 0)) return turn === on(IDS.started) ? IDS.started : IDS.stopped;
  const still = on(IDS.moving);
  if (still && moving(r) && now - said >= (still.every_s || 0)) return IDS.moving;
  return null;
}

/** What this page knows of the station after the report (and after saying id, if any). */
export function remember(mem, r, now, since, id) {
  const next = { heard_at: Math.max(r.heard_at, mem ? mem.heard_at : 0), moving: moving(r),
    said_at: mem ? mem.said_at ?? since : since, emergency_at: mem ? mem.emergency_at : null };
  if (id) next.said_at = now;
  if (id === IDS.emergency) next.emergency_at = now;
  return next;
}

function kmBetween(a, b) {
  const rad = (d) => (d * Math.PI) / 180;
  const h = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lon - a.lon) / 2) ** 2;
  return 2 * R_KM * Math.asin(Math.sqrt(h));
}

/** The message's values, in the voice's words and the station's units. place:
 *  {units, lat, lon}; with no position of its own the station says no distance. */
export function values(voice, r, place) {
  const { t, words } = voice;
  const unit = UNIT_SAY[place.units] || UNIT_SAY.imperial;
  const count = (n, key) => t(key, { n, count: words.number(n, unit.noun) });      // the number agrees with its unit
  const out = { callsign: words.spell(callOf(r)), grid: words.spell(latLonToGrid(r.lat, r.lon, 6)),
    distance: '', bearing: '', where: '', course: '', speed: '', movement: t('traffic.say.stopped') };
  if (typeof place.lat === 'number' && typeof place.lon === 'number') {
    const km = kmBetween(place, r);
    const n = Math.round(km * unit.per_km);
    out.bearing = t(COMPASS_SAY[compass(bearing(place.lat, place.lon, r.lat, r.lon))]);
    out.distance = n < 1 ? t(unit.near) : count(n, unit.far);
    out.where = km < 0.15 ? t('traffic.say.here') : t('traffic.say.where', { distance: out.distance, bearing: out.bearing });
  }
  if (moving(r)) {
    out.speed = count(Math.round(r.speed_kt * unit.per_kt), unit.speed);
    out.course = typeof r.course === 'number' ? t(COMPASS_SAY[compass(r.course)]) : '';
    out.movement = out.course ? t('traffic.say.heading', { course: out.course, speed: out.speed }) : t('traffic.say.moving', { speed: out.speed });
  }
  return out;
}

async function station() {
  try {
    const v = (await (await fetch('/api/station', { cache: 'no-store' })).json()).values || {};
    return { units: v.units || 'imperial', lat: v.latitude, lon: v.longitude };
  } catch (_) { return { units: 'imperial' }; }
}

export function start(voice, { bus = traffic, now = () => Date.now() / 1000, place = station } = {}) {
  const since = now();
  const known = new Map();           // station key -> what this page knows of it
  let tracked = { patterns: [], excluded: [], announce: false };
  bus.subscribe('traffic', async (env) => {
    const r = env.data || {};
    if (env.topic === TRACKED) { tracked = { patterns: r.patterns || [], excluded: r.excluded || [], announce: r.announce === true }; return; }
    if (env.topic.startsWith(ALERTS) || r.gone || typeof r.heard_at !== 'number') return;
    const call = callOf(r);
    if (!call) return;
    const t = now();
    const mem = known.get(env.topic);
    const id = tracked.announce && trackedBy(call, tracked.patterns, tracked.excluded) ? news(mem, r, t, since, voice.rule) : null;
    known.set(env.topic, remember(mem, r, t, since, id));
    if (id) voice.say(id, values(voice, r, await place()), env.topic);
  });
}

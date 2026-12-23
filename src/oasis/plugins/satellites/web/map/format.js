// How the console writes times, distances and labels. Times are 24 hours
// always (decided 2026-10-07); a countdown is mm:ss, h:mm:ss past the hour;
// a pass's length is 10m 24s.

import { t, formatDate } from '/js/texts.js';
import * as R from './roster-model.js';

const KM_PER_MI = 1.609344;

export const hhmm = (s, utc = false) => formatDate(new Date(s * 1000), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', ...(utc ? { timeZone: 'UTC' } : {}) });
export const hhmmss = (s) => formatDate(new Date(s * 1000), { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });

const pad = (n) => String(n).padStart(2, '0');
/** 4:07 as "04:07", past the hour "1:04:07". */
export function mmss(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

/** A length of time: 10m 24s, past the hour 1h 05m. */
export function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s >= 3600) return t('satellites.map.dur_hm', { h: Math.floor(s / 3600), m: pad(Math.floor(s / 60) % 60) });
  return t('satellites.map.dur_ms', { m: Math.floor(s / 60), s: pad(s % 60) });
}

/** A distance in the station's units, the number alone and its unit's key. */
export const distance = (km, metric) => (metric ? t('satellites.map.km', { n: Math.round(km) }) : t('satellites.map.mi', { n: Math.round(km / KM_PER_MI) }));
export const speed = (kms, metric) => (metric ? t('satellites.map.kms', { n: kms.toFixed(2) }) : t('satellites.map.mis', { n: (kms / KM_PER_MI).toFixed(2) }));

/** The time before AOS, short: T−04:12 inside the hour, else 2h05. */
export function countdown(seconds) {
  if (seconds < 3600) return t('satellites.map.t_minus', { t: mmss(seconds) });
  const m = Math.floor(seconds / 60);
  return t('satellites.map.in_hm', { h: Math.floor(m / 60), m: pad(m % 60) });
}

export function h(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

const NS = 'http://www.w3.org/2000/svg';
export function svg(name, attrs = {}, parent = null, text = null) {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  if (parent) parent.appendChild(n);
  return n;
}

/** A label as a chip in its kind's colour. */
export const chip = (label) => h('span', `sm-label k-${R.kindOfLabel(label)}`, label);

// SYSLOG's warnings and errors not seen on this screen: STATION's mark on the
// rail (SYSLOG's tag) and the kiosk's SYSLOG button read it. Seen means SYSLOG
// was open when it came, or opened since; the mark is this browser's
// (localStorage), shared by its pages. With no mark yet, the last day counts.

import { subscribe } from '/js/events.js';
import { seenMark, unseen } from '/js/unseen-model.js';

const KEY = 'oasis.syslog.seen';
const FIRST_LOOK_MS = 24 * 3600 * 1000;
const KEEP = 500;
const st = { events: [], keys: new Set(), listeners: [], started: false };

function mark() {
  try {
    const v = Number(localStorage.getItem(KEY));
    if (v) return v;
  } catch (_) { /* no storage: the last day */ }
  return Date.now() - FIRST_LOOK_MS;
}

function tell() {
  const u = unseen(st.events, mark());
  st.listeners.forEach((fn) => fn(u));
}

function add(env) {
  if (!env || !env.logged || !env.at) return false;
  const k = `${env.at}|${env.topic}|${JSON.stringify(env.data)}`;
  if (st.keys.has(k)) return false;
  st.keys.add(k);
  st.events.push({ at: env.at, level: env.level });
  if (st.events.length > KEEP) st.events.splice(0, st.events.length - KEEP);
  return true;
}

function start() {
  st.started = true;
  subscribe('*', (env) => { if (add(env)) tell(); });
  fetch('/api/events?limit=200', { cache: 'no-store' }).then((r) => r.json())
    .then((d) => { if (d.ok) { d.events.forEach(add); tell(); } }, () => {});
  window.addEventListener('storage', (ev) => { if (ev.key === KEY) tell(); });   // looked at on another page
}

/** fn({n, level}) now and after every change. */
export function follow(fn) {
  st.listeners.push(fn);
  if (!st.started) start();
  fn(unseen(st.events, mark()));
}

/** SYSLOG is being looked at: everything so far is seen. */
export function seen() {
  try { localStorage.setItem(KEY, String(seenMark(st.events, Date.now()))); } catch (_) { /* this page only */ }
  tell();
}

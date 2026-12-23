// The TIME card.

import { formatDate, language } from '/js/texts.js';
import { COLOURS, KEYS, stored, wear } from '/js/clock-colour.js';
import { store } from './api.js';

const z = (v) => String(v).padStart(2, '0');

function text(id, s) {
  const el = document.getElementById(id);
  if (el) el.textContent = s;
}

// The abbreviations without their trailing dot (Romanian writes "mie." and
// "sept."): the card has room for the letters, not the punctuation.
const part = (n, opts) => formatDate(n, opts).replace(/\.$/, '');

const cap = (s) => s.charAt(0).toLocaleUpperCase(language()) + s.slice(1);

function day(n, timeZone, weekday = true) {
  const dm = `${formatDate(n, { day: 'numeric', timeZone })} ${part(n, { month: 'short', timeZone })}`;
  return weekday ? `${cap(part(n, { weekday: 'short', timeZone }))} ${dm}` : dm;
}

function tick() {
  const n = new Date();
  const local = `${z(n.getHours())}:${z(n.getMinutes())}`;
  const utc = `${z(n.getUTCHours())}:${z(n.getUTCMinutes())}`;
  const t = document.getElementById('clk-loc-t');
  if (t) {
    t.textContent = local;
    const s = document.createElement('span');
    s.className = 's';
    s.textContent = `:${z(n.getSeconds())}`;
    t.append(s);
  }
  text('clk-loc-d', day(n, undefined));
  text('compact-time', local);
  text('compact-utc', utc);
  text('clk-utcx-t', utc);
  text('clk-utcx-d', day(n, 'UTC', false));
}

function colourable(el, which) {
  let colour = stored(which);
  wear(el, colour);
  return () => {
    colour = COLOURS[(COLOURS.indexOf(colour) + 1) % COLOURS.length];
    wear(el, colour);
    store(KEYS[which], colour);
  };
}

export function start() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (tz) text('clk-loc-tz', tz.split('/').pop().replace(/_/g, ' '));
  } catch (_) { /* no zone name: LOCAL alone says it */ }
  tick();
  setInterval(tick, 1000);

  const card = document.getElementById('clk-card');
  const utc = document.getElementById('clk-utcx');
  const cycleLocal = colourable(card, 'local');
  const cycleUtc = colourable(utc, 'utc');
  utc.addEventListener('click', (e) => { e.stopPropagation(); cycleUtc(); });
  card.addEventListener('click', cycleLocal);
}

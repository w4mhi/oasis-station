// SURVEY's SCRIBE view: what MONITOR's SCRIBE (the receiver.scribe option, oasis-scribe on 8086)
// has written, read-only, so net control and the EOC see the words beside the log. Its stream is
// read only while the view is chosen and the panel shown. Matching lines to teams is P2.
// Text from the air is set as text, never markup.

import { t } from '/js/texts.js';

const PORT = 8086;
const st = { es: null, state: 'idle', on: false, lines: new Map(), growing: new Map(), redraw: () => {} };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;');

function take(e) {
  if (e.kind === 'hello') {
    st.on = Boolean(e.on);
    st.lines = new Map((e.lines || []).map((l) => [l.id, l]));
    st.growing = new Map((e.growing || []).map((g) => [g.id, g]));
  } else if (e.kind === 'state') st.on = Boolean(e.on);
  else if (e.kind === 'piece') st.growing.set(e.line.id, e.line);
  else if (e.kind === 'line') {
    const id = e.line ? e.line.id : e.id;
    st.growing.delete(id);
    if (e.line) st.lines.set(id, e.line);
  } else if (e.kind === 'fix') st.lines.set(e.line.id, e.line);
  else if (e.kind === 'gone') st.lines.delete(e.id);
  else if (e.kind === 'clear') { st.lines.clear(); st.growing.clear(); } else return;
  st.state = 'up';
  st.redraw();
}

/** Follow SCRIBE (once); redraw is called on every change. */
export function follow(redraw) {
  st.redraw = redraw;
  if (st.es) return;
  st.state = 'connecting';
  const es = new EventSource(`${location.protocol}//${location.hostname}:${PORT}/events`);
  st.es = es;
  es.onmessage = (m) => { try { take(JSON.parse(m.data)); } catch { /* a bad event: the next one */ } };
  es.onerror = () => { if (st.state !== 'up') { st.state = 'absent'; st.redraw(); } };
}

export function stop() {
  if (st.es) st.es.close();
  st.es = null;
  st.state = 'idle';
}

/** The view's lines newest first, or the word why there are none ({n, html}). */
export function view() {
  const why = st.state === 'absent' ? 'survey.scribe.absent' : st.state !== 'up' ? 'survey.scribe.connecting'
    : !st.on ? 'survey.scribe.off' : null;
  const all = [...st.lines.values(), ...[...st.growing.values()].filter((g) => !st.lines.has(g.id)).map((g) => ({ ...g, more: true }))]
    .sort((a, b) => (a.id < b.id ? 1 : -1));
  if (why && !all.length) return { n: 0, html: `<div class="sv-empty">${esc(t(why))}</div>` };
  const head = why ? `<div class="sv-empty">${esc(t(why))}</div>` : '';
  const rows = all.map((l) => `<div class="sv-lr sv-sc${l.more ? ' more' : ''}"><span class="sv-m">${esc(String(l.t || '').slice(0, 5))}</span>`
    + `<span class="sv-m">${l.hz ? esc(Number(l.hz).toFixed(3)) : ''}</span><span class="sv-tx">${esc(l.text)}${l.more ? ' …' : ''}</span></div>`).join('');
  return { n: all.length, html: head + (rows || `<div class="sv-empty">${esc(t('survey.scribe.none'))}</div>`) };
}

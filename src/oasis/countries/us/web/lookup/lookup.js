// The FCC lookup page: a callsign (or prefix with *), a name, or a grid square,
// against the US pack's API (/api/lookup*). US licensees only: a Canadian or DX
// callsign is simply not found.

// English throughout: the US pack is not translated.
import { ready as textsReady } from '/js/texts.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

function say(text, err = false) {
  $('lk-msg').textContent = text;
  $('lk-msg').className = `lk-msg${err ? ' err' : ''}`;
}

function show(results) {
  $('lk-rows').innerHTML = results.map((r) => `<tr><td class="lk-call">${esc(r.callsign)}</td>`
    + `<td>${esc(r.name)}</td><td>${esc(r.city)}</td><td>${esc(r.state)}</td><td>${esc(r.grid)}</td></tr>`).join('');
}

async function ask(url) {
  say('Looking\u2026');
  let d;
  try {
    d = await (await fetch(url, { cache: 'no-store' })).json();
  } catch (_) { say('The station did not answer.', true); return; }
  if (!d.ok) { show([]); say(d.error || 'The station did not answer.', true); return; }
  const results = d.results || (d.found ? [d.result] : []);
  show(results);
  say(results.length ? `${results.length} ${results.length === 1 ? 'licence' : 'licences'}.` : 'Not found (US licences only).');
}

function on(form, build) {
  $(form).addEventListener('submit', (ev) => {
    ev.preventDefault();
    const url = build();
    if (url) ask(url);
  });
}

textsReady().then(() => {
  on('lk-call', () => {
    const c = $('lk-call-in').value.trim().toUpperCase();
    return c ? `/api/lookup?callsign=${encodeURIComponent(c)}` : null;
  });
  on('lk-name', () => {
    const last = $('lk-last').value.trim();
    const first = $('lk-first').value.trim();
    return last ? `/api/lookup/name?last=${encodeURIComponent(last)}${first ? `&first=${encodeURIComponent(first)}` : ''}` : null;
  });
  on('lk-grid', () => {
    const g = $('lk-grid-in').value.trim();
    return g ? `/api/lookup/grid?grid=${encodeURIComponent(g)}` : null;
  });
  $('lk-call-in').focus();
});

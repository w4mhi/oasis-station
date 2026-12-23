// TRACKED, under the scope in the TRAFFIC panel's side column: a box to track a
// callsign or a pattern (N0CALL-* is every SSID; it may name a station not heard
// yet), what is tracked as chips (its x stops it), and a card for each tracked
// station heard: when and where it was last heard, its x to stop tracking that
// one (a callsign left out of a pattern is a dim chip: its + tracks it again). Station-wide.
// The card of the station being announced is amber while it is said.

import { t } from '/js/texts.js';
import { NOW_S, callOf, sectionOf } from '../list/list-model.js';
import { SOURCES, ago, altHtml, callHtml, dir, distText, esc, gridOf, speed } from '../list/format.js';
import { mark, onSpoken } from '../list/spoken.js';
import { announce, track, untrack } from '../list/track.js';

const HTML = `<div class="tr-side-h con-card-h tr-side-rule"><b data-text="traffic.track.title"></b><span class="tr-track-count"></span></div>
<form class="tr-track-add"><input type="text" class="tr-track-in" maxlength="12" spellcheck="false" autocapitalize="characters"
  data-placeholder="traffic.track.placeholder" data-title="traffic.track.add_tip" data-aria-label="traffic.track.add_tip">
  <button type="submit" class="sbtn ok" data-text="traffic.track.add"></button>
  <button type="button" class="sbtn ok tr-track-ann" aria-pressed="false" data-text="traffic.track.announce"
    data-title="traffic.track.announce_tip"></button></form>
<p class="tr-track-msg" hidden></p>
<div class="tr-track-pats"></div>
<div class="tr-track-cards"></div>`;

export function createTracked(el, { onPick }) {
  el.insertAdjacentHTML('beforeend', HTML);
  const at = (cls) => el.querySelector(`.${cls}`);
  const msg = at('tr-track-msg');
  at('tr-track-add').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const input = at('tr-track-in');
    if (!input.value.trim()) return;
    const out = await track(input.value);
    msg.hidden = !!out.ok;
    msg.textContent = out.ok ? '' : out.error || t('traffic.track.failed');
    if (out.ok) input.value = '';
  });
  // One switch for the whole list, station-wide; the bus brings back what it is now.
  at('tr-track-ann').addEventListener('click', async () => {
    const out = await announce(at('tr-track-ann').getAttribute('aria-pressed') !== 'true');
    msg.hidden = !!out.ok;
    msg.textContent = out.ok ? '' : out.error || t('traffic.track.failed');
  });
  // An x stops tracking (a pattern's chip, or one card's callsign); a + tracks an excluded callsign again.
  const change = (ev) => {
    const b = ev.target.closest('[data-untrack], [data-retrack]');
    if (b) (b.dataset.untrack ? untrack(b.dataset.untrack) : track(b.dataset.retrack));
    return !!b;
  };
  at('tr-track-pats').addEventListener('click', change);
  const pick = (ev) => {
    if (change(ev)) return;
    const c = ev.target.closest('[data-key]');
    if (c) onPick(c.dataset.key);
  };
  at('tr-track-cards').addEventListener('click', pick);
  at('tr-track-cards').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') pick(ev); });
  let sig = '';

  const xHtml = (call) => `<button type="button" class="tr-pat-x tr-tcard-x" data-untrack="${esc(call)}"`
    + ` aria-label="${esc(t('traffic.track.remove', { pattern: call }))}" title="${esc(t('traffic.track.remove', { pattern: call }))}">&#10005;</button>`;
  const cell = (label, value) => `<div class="tr-tcell"><div class="tr-tcell-l">${esc(label)}</div><div class="tr-tcell-v">${value}</div></div>`;
  function card(r, now) {
    const ageS = Math.max(0, now - r.heard_at), sec = sectionOf(ageS);
    const air = r.type === 'aircraft';
    return `<div class="tr-tcard" data-key="${esc(r.key)}" tabindex="0" style="--src:${(SOURCES[r.via] || {}).color || 'var(--text)'}">`
      + `<div class="tr-tcard-h"><span class="tr-tcard-name">${callHtml(r)}</span>${xHtml(callOf(r))}</div>`
      + `<div class="tr-tgrid">${cell(t('traffic.track.last'), `<span class="tr-age-${sec}">${esc(ago(ageS))}</span>`)}`
      + cell(t('traffic.track.from'), esc(distText(r))) + cell(t('traffic.col.speed'), esc(r.speed_kt > 0 && typeof r.course === 'number' ? `${speed(r.speed_kt)} ${dir(r.course)}` : speed(r.speed_kt)))
      + (air ? cell(t('traffic.col.alt'), altHtml(r, r.alt_ft)) : cell(t('traffic.col.grid'), esc(gridOf(r)))) + '</div></div>';
  }

  // tracking: {rows, unheard, patterns, announce} from the list.
  function draw(tracking, now) {
    const { rows, unheard, patterns } = tracking;
    at('tr-track-ann').setAttribute('aria-pressed', String(!!tracking.announce));
    at('tr-track-count').textContent = patterns.length
      ? t('traffic.track.n', { n: rows.length, now: rows.filter((r) => now - r.heard_at <= NOW_S).length }) : '';
    const excluded = tracking.excluded || [];
    const pats = `${patterns.join(' ')}|${excluded.join(' ')}`;
    if (pats !== sig) {
      sig = pats;
      at('tr-track-pats').innerHTML = excluded.map((c) => `<span class="tr-pat tr-pat-out">${esc(c)}`
        + `<button type="button" class="tr-pat-x tr-pat-in" data-retrack="${esc(c)}" aria-label="${esc(t('traffic.track.again', { call: c }))}"`
        + ` title="${esc(t('traffic.track.again', { call: c }))}">+</button></span>`).join('');
      at('tr-track-pats').insertAdjacentHTML('afterbegin', patterns.map((p) => `<span class="tr-pat">${esc(p)}`
        + `<button type="button" class="tr-pat-x" data-untrack="${esc(p)}" aria-label="${esc(t('traffic.track.remove', { pattern: p }))}"`
        + ` title="${esc(t('traffic.track.remove', { pattern: p }))}">&#10005;</button></span>`).join(''));
    }
    at('tr-track-cards').innerHTML = rows.map((r) => card(r, now)).join('')
      + unheard.map((p) => `<div class="tr-tcard tr-tcard-none"><div class="tr-tcard-h"><span class="tr-tcard-name">${esc(p)}</span>`
        + `<span class="tr-tcard-st">${esc(t('traffic.track.state.never'))}</span></div></div>`).join('')
      || `<p class="tr-side-note">${esc(t('traffic.track.none'))}</p>`;
    mark(at('tr-track-cards'));
  }
  onSpoken(() => mark(at('tr-track-cards')));

  return { draw };
}

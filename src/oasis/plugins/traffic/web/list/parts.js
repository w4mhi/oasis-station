// TRAFFIC's list, its markup: the bar (what the list holds, and its filters),
// the column heads, a station's line, an alert's tile and a hazard type's line.

import { formatDate, t } from '/js/texts.js';
import { EMERGENCY_SQUAWKS, callOf, hazardFacts, sectionOf } from './list-model.js';
import { hazardIcon } from './hazard-icons.js';
import { HAZARD_TEXT, SOURCES, ago, alt, altHtml, callHtml, commentOf, distText, esc, gridOf, kindText, speed, speedHtml,
  symbolHtml } from './format.js';

// label: its data-text attribute, written out where it is used (the texts test reads the keys there).
export const cell = (label, value, cls = '') => `<div class="tr-cell con-cell${cls}"><div class="tr-cell-l con-cell-l" ${label}></div>`
  + `<div class="tr-cell-v con-cell-v con-cell-ctl">${value}</div></div>`;
const WINDOWS = '<button type="button" data-min="15" aria-pressed="false" data-text="traffic.win.15"></button>'
  + '<button type="button" data-min="60" aria-pressed="false" data-text="traffic.win.60"></button>'
  + '<button type="button" data-min="1440" aria-pressed="true" data-text="traffic.win.1440"></button>'
  + '<button type="button" data-min="4320" aria-pressed="false" data-text="traffic.win.4320"></button>';

// The bar: a label over each value. The callsign filter is a prefix or K7*9.
export const BAR = `<div class="tr-bar con-bar">${cell('data-text="traffic.bar.bus"', '<span class="tr-badge con-dot con-badge"></span>')}`
  + cell('data-text="traffic.bar.now"', '<span class="tr-now"></span>')
  + cell('data-text="traffic.bar.show"', '<span class="seg con-seg tr-view" role="group">'
    + '<button type="button" data-view="all" aria-pressed="true" data-text="traffic.show.all" data-title="traffic.show.all_tip"></button>'
    + '<button type="button" data-view="tracked" aria-pressed="false" data-text="traffic.show.tracked" data-title="traffic.show.tracked_tip"></button></span>')
  + cell('data-text="traffic.bar.sources"', '<span class="src-pills tr-pills"></span>')
  + cell('data-text="traffic.bar.window"', `<span class="seg con-seg tr-win" role="group">${WINDOWS}</span>`)
  + cell('data-text="traffic.bar.call"', '<input type="search" class="tr-call-in" maxlength="20" spellcheck="false" autocapitalize="characters"'
    + ' placeholder="K7*9" data-title="traffic.filter.call_tip" data-aria-label="traffic.filter.call">', ' tr-grow')
  + cell('data-text="traffic.bar.safety"', '<button type="button" class="tr-emerg" aria-pressed="false"></button>', ' tr-cell-safety')
  + '</div>';

// The alerts, the column heads (the type and the grid square have a filter), the lines.
export const BODY = `<div class="tr-alerts"></div>
<div class="tr-cols"><span data-text="traffic.col.call"></span>
  <span class="tr-c-type tr-h"><span data-text="traffic.col.type"></span><button type="button" class="tr-flt" data-f="kind" data-aria-label="traffic.filter.kind">&#9660;</button></span>
  <span class="tr-c-heard tr-num" data-text="traffic.col.heard_short"></span><span class="tr-num" data-text="traffic.col.age"></span>
  <span class="tr-c-speed tr-num" data-text="traffic.col.speed"></span><span class="tr-c-alt tr-num" data-text="traffic.col.alt"></span>
  <span class="tr-c-dist tr-num" data-text="traffic.col.dist"></span>
  <span class="tr-c-grid tr-h"><span data-text="traffic.col.grid"></span><button type="button" class="tr-flt" data-f="grid" data-aria-label="traffic.filter.grid">&#9660;</button></span>
  <span class="tr-c-rec tr-num" data-text="traffic.col.rec"></span><span class="tr-c-cmt" data-text="traffic.col.comment"></span></div>
<div class="tr-rows"></div>
<div class="tr-flt-pop" hidden></div>`;

const SECTION_TEXT = { tracked: 'traffic.sec.tracked', now: 'traffic.sec.now', hour: 'traffic.sec.hour', old: 'traffic.sec.old' };
export const sectionHtml = (sec, n) => `<div class="tr-sec con-sec tr-sec-${sec}"><span>${esc(t(SECTION_TEXT[sec]))}</span><span>${n}</span></div>`;

const srcOf = (r) => (SOURCES[r.via] || {}).color || 'var(--text)';
const viaText = (r) => (SOURCES[r.via] ? t(SOURCES[r.via].key) : r.via || '');

// Last heard: the local date and time to the minute (AGE has the seconds).
const WHEN = { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false };
const when = (s) => (Number.isFinite(s) ? formatDate(new Date(s * 1000), WHEN) : '—');

// TRACK (a checkbox, drawn as a ring: list.css). pattern: what tracks this call (its own callsign, or a wildcard:
// unticked, this one callsign is left out of it), or null. said: the voice announces the
// tracked (the satellites roster's ring: css/common.css .ring-box.said).
function boxHtml(call, pattern, said = false) {
  const wild = !!pattern && pattern.includes('*');
  const tip = said && pattern ? t('traffic.track.box_tip_said') : wild ? t('traffic.track.by_pattern', { pattern }) : t('traffic.track.box_tip');
  return `<input type="checkbox" class="tr-track ring-box${said && pattern ? ' said' : ''}" data-track="${esc(call)}"${pattern ? ' checked' : ''} title="${esc(tip)}">`;
}

// A tracked callsign or pattern nothing has matched yet: its box stops tracking it.
export const unheardHtml = (pattern, said = false) => `<div class="tr-row tr-unheard"><span class="tr-c-call">`
  + `<input type="checkbox" class="tr-track ring-box${said ? ' said' : ''}" data-track="${esc(pattern)}" checked title="${esc(t('traffic.track.box_tip'))}">`
  + `<span class="tr-call">${esc(pattern)}</span></span><span class="tr-rest">${esc(t('traffic.track.never'))}</span></div>`;

// A station's line: its left edge in its source's colour, the TRACK box, then old
// oasis's columns. tracked: the pattern that tracks it, or null.
export function rowHtml(r, now, stale, tracked = null, said = false) {
  const ageS = Math.max(0, now - r.heard_at);
  const cls = ['tr-row', r.emergency ? 'tr-emergency' : stale ? 'tr-stale' : '',
    r.lat == null || r.lon == null ? 'tr-unlocated' : ''].filter(Boolean).join(' ');
  return `<div class="${cls}" data-key="${esc(r.key)}" tabindex="0" style="--src:${srcOf(r)}" title="${esc(viaText(r))}">`
    + `<span class="tr-c-call">${boxHtml(callOf(r), tracked, said)}${symbolHtml(r)}${callHtml(r)}</span>`
    + `<span class="tr-c-type">${esc(kindText(r))}</span>`
    + `<span class="tr-c-heard tr-num">${esc(when(r.heard_at))}</span>`
    + `<span class="tr-num tr-age-${sectionOf(ageS)}">${esc(ago(ageS))}</span>`
    + `<span class="tr-c-speed tr-num">${speedHtml(r)}</span><span class="tr-c-alt tr-num">${altHtml(r, r.alt_ft)}</span>`
    + `<span class="tr-c-dist tr-num">${esc(distText(r))}</span><span class="tr-c-grid">${esc(gridOf(r))}</span>`
    + `<span class="tr-c-rec tr-num">${esc(r.records ?? '—')}</span><span class="tr-c-cmt">${esc(commentOf(r))}</span></div>`;
}

export const hazardLabel = (h) => (HAZARD_TEXT[h.key] ? t(HAZARD_TEXT[h.key]) : h.label || h.key);
const clock = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

// A tile. An aircraft in an emergency: a clock since it was last heard. A new
// hazard: how far it is (it is posted once, a clock would say nothing) and,
// beside that, its size and containment (a one-line foot cut them); its source
// in the head; the rest of its comment in the foot, then when it was first heard.
export function tileHtml(x, hazard, now) {
  const r = x.r;
  const head = (state, via) => `<div class="tr-tile-h"><span class="tr-tile-name">${esc(r.call || r.hex || r.key)}</span>`
    + `<span class="tr-tile-st">${esc(state)}${via ? ` · <b>${esc(via)}</b>` : ''}</span></div>`;
  const foot = (text) => `<div class="tr-tile-f"><span>${esc(text)}</span><b>${esc(viaText(r))}</b></div>`;
  const open = (colour) => `<div class="tr-tile" data-key="${esc(r.key)}" tabindex="0" style="--a:${colour};--src:${srcOf(r)}">`;
  if (x.live) {
    const state = EMERGENCY_SQUAWKS.includes(r.squawk) ? t('traffic.alert.squawk', { code: r.squawk }) : t('traffic.alert.emergency');
    return `${open('var(--red)')}${head(state)}<div class="tr-tile-m"><span class="tr-tile-big">${clock(Math.max(0, now - r.heard_at))}</span>`
      + `<span class="tr-tile-geo">${esc(distText(r))} · ${esc(gridOf(r))}</span></div>${foot(`${alt(r.alt_ft)} · ${speed(r.speed_kt)}`)}</div>`;
  }
  const first = ago(Math.max(0, now - (r.first_heard ?? r.heard_at)));
  const parts = hazardFacts(commentOf(r));
  return `${open(esc(hazard.color || 'var(--red)'))}${head(t('traffic.alert.new', { label: hazardLabel(hazard).toUpperCase() }), viaText(r))}`
    + `<div class="tr-tile-m"><span class="tr-tile-big">${esc(distText(r))}</span>`
    + `<span class="tr-tile-cmt">${esc(parts.facts)}</span></div>`
    + `<div class="tr-tile-f"><span>${esc(parts.rest)}</span><i>${esc(first)}</i></div></div>`;
}

// A hazard type's standing incidents on one line; a click lists them alone.
export function lineHtml(line, hazard, on, now) {
  const label = hazardLabel(hazard);
  const newest = ago(Math.max(0, now - line.newest));
  const what = line.near ? t('traffic.alert.line', { near: distText(line.near.r), age: newest }) : t('traffic.alert.line_nofix', { age: newest });
  const tip = on ? t('traffic.hazard.tip_clear') : t('traffic.hazard.tip_show', { n: line.n, label });
  return `<div class="tr-hz" data-hazard="${esc(hazard.key)}" role="button" tabindex="0" aria-pressed="${on}" style="--a:${esc(hazard.color || 'var(--red)')}"`
    + ` title="${esc(tip)}"><span class="tr-hz-bar"></span><span class="tr-hz-name">${hazardIcon(hazard.key)} ${esc(label.toUpperCase())}</span>`
    + `<span class="tr-hz-n">${line.n}</span><span class="tr-hz-d">${esc(what)}</span>`
    + `<span class="tr-hz-act">${esc(t(on ? 'traffic.alert.back' : 'traffic.alert.list'))}</span></div>`;
}

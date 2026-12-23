// SATELLITES in the display area (the maintainer, 2026-10-25: the old kiosk's pass cards,
// given the board's right). Each satellite once, at its pass under way or its next in the
// day; within 10 minutes amber, "get ready", overhead green.
// MON: the monitored ones in time order, a scrolling column, and beside it one pass: the
// chosen card's for a minute, else the first. Its tile (the satellites page's: AOS, the
// countdown, rise → max → set, the elevation curve, downlink and length) over, while it
// is 10 minutes off or up, its track on the sky (where to point), else the next 6 hours'
// timeline (when the next good one is). ALL: every satellite with a pass, by name, two
// columns; a tap turns its monitoring on or off (the station's, every screen follows).
// From the station's predictor (:8091), read as the satellites page reads it; the monitored
// list follows satellites.settings at once. Every open starts on MON.
import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { bars, focusOf, label, mmss, nextPasses, phaseOf, posAt, skyXY, tapped, until } from './model.js';

export const id = 'satellites';

const SOON_MIN = 10;
const VIEW_TEXT = { mon: 'kiosk.sats.mon', all: 'kiosk.sats.all' };
const TICK_MS = 1000;                  // the countdown, the NOW line, the satellite on the sky
const LIST_MS = 30 * 1000;             // the cards' countdowns
const NOTE_MS = 5000;
const CHOSEN_MS = 60 * 1000;           // a chosen pass, then the first again
const TIMELINE_S = 6 * 3600;
const TIMELINE_BACK_S = 30 * 60;       // the timeline starts this far back, NOW inside it
const PH = 40;                         // the elevation curve's box: 100 by PH, stretched
const SKY_R = 100;
const MASK_STEP = 2;
const LABEL_EL = 16;                   // the AOS and LOS times this far in from the horizon
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const hhmm = (s) => { const d = new Date(s * 1000); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const f1 = (v) => v.toFixed(1);

let box;
let D = null;                          // the satellites page's data.js and roster-model.js
let R = null;
let G = null;                          // its geo.js: the skyline, the floor
let on = false;
let view = 'mon';
const st = { passes: {}, monitored: [], byNorad: new Map(), loaded: false, note: null, noteTimer: null, minEl: 10, mask: null };
const focus = { chosen: null, until: 0, key: '', path: null, pathKey: '' };
const $ = (sel) => box.querySelector(sel);
const satOf = (norad) => st.byNorad.get(norad) || { norad, name: String(norad) };
// What a pass must clear at az: the skyline or the minimum elevation, the higher.
const floorOf = (az) => G.floorAt(st.mask, az, st.minEl);
// A closed line round the sky at the elevation fn(az) gives, every MASK_STEP degrees.
function ring(fn) {
  const pts = [];
  for (let az = 0; az < 360; az += MASK_STEP) pts.push(skyXY(az, fn(az), SKY_R).map(f1).join(' '));
  return `M${pts.join('L')}Z`;
}

export function mount(body, head) {
  box = body;
  head.innerHTML = `${ICONS.rf}<span class="n">${esc(t('kiosk.sat.title'))}</span><span class="panel-meta" id="ks-n"></span>`;
  body.classList.add('k-sv');
  body.innerHTML = '<div class="k-head"><span class="seg con-seg" id="ks-view">'
    + '<button type="button" data-view="mon"></button><button type="button" data-view="all"></button></span></div>'
    + '<div class="ks-main"><div class="k-passes" id="ks-passes"></div><div class="ks-focus" id="ks-focus"></div></div>';
  $('#ks-view').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-view]');
    if (!b) return;
    view = b.dataset.view;
    paint();
  });
  $('#ks-passes').addEventListener('click', (ev) => {
    const c = ev.target.closest('[data-norad]');
    if (!c) return;
    if (view === 'all') { choose(Number(c.dataset.norad)); return; }
    focus.chosen = Number(c.dataset.norad);                          // MON: this pass on the right, a minute
    focus.until = Date.now() + CHOSEN_MS;
    paint();
  });
  // Another screen's MONITOR (the dashboard, another kiosk): oasis-state says it at once.
  subscribe('satellites.settings', (env) => {
    const mon = env.data && env.data.monitored;
    if (!Array.isArray(mon)) return;
    st.monitored = mon.map(Number);
    if (on) paint();
  });
  setInterval(() => { if (on && view === 'mon') tick(); }, TICK_MS);
  setInterval(() => { if (on) paint(); }, LIST_MS);
}

export async function show() {
  on = true;
  view = 'mon';
  focus.chosen = null;
  if (!D) {
    try {
      [D, R, G] = await Promise.all([import('/plugins/satellites/map/data.js'), import('/plugins/satellites/map/roster-model.js'),
        import('/plugins/satellites/map/geo.js')]);
      // The kinds' colours, the satellites page's own sheet.
      document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: '/plugins/satellites/map/kinds.css' }));
      setInterval(() => { if (on) load(); }, D.PASSES_EVERY_MS);
    } catch (_) {
      $('#ks-passes').innerHTML = `<div class="k-empty">${esc(t('kiosk.sats.none'))}</div>`;
      return;
    }
  }
  paint();
  await load();
}

export function hide() { on = false; }

async function load() {
  try {
    const [s, roster, p, hz] = await Promise.all([D.settings(), D.roster(), D.passes(24), D.horizon().catch(() => null)]);
    st.monitored = (s.monitored || []).map(Number);
    st.minEl = Number(s.min_elev) || 0;
    // The horizon mask (Setup builds it, MASK turns it on): only one built for here, and on.
    st.mask = hz && hz.horizon && !hz.stale && s.use_mask !== false ? hz.horizon : null;
    st.byNorad = new Map(roster.map((x) => [Number(x.norad), x]));
    st.passes = p.passes || {};
    st.loaded = true;
  } catch (_) { /* the last ones */ }
  paint();
}

// ALL's tap: at once on the screen, put back if the station refuses.
async function choose(norad) {
  const next = tapped(st.monitored, norad);
  const before = st.monitored;
  st.monitored = next;
  paint();
  try {
    st.monitored = ((await D.saveSettings({ monitored: next })).monitored || next).map(Number);
  } catch (err) {
    st.monitored = before;
    note(err.text || t('kiosk.sats.refused'));                     // the station's words for why
  }
  paint();
}

// Why a tap was refused, in the title line for a few seconds.
function note(text) {
  st.note = text;
  clearTimeout(st.noteTimer);
  st.noteTimer = setTimeout(() => { st.note = null; paint(); }, NOTE_MS);
}

function card(it, sat, chosen) {
  const kind = R.kindOf(sat);
  const chips = (sat.labels || []).slice(0, 3).map((l) => `<span class="k-lbl">${esc(l)}</span>`).join('');
  const off = view === 'all' && !it.mon ? ' off' : '';
  const sel = chosen ? ' chosen' : '';
  const head = `<div class="k-pass-top">${it.up || it.mins <= SOON_MIN ? '<span class="k-pulse"></span>' : ''}`
    + `<span class="k-pass-name">${esc(label(sat))}</span>`;
  if (it.up) {
    return `<div class="k-pass k-${kind} now${off}${sel}" role="button" tabindex="0" data-norad="${it.norad}">${head}`
      + `<span class="k-pass-in">${esc(t('kiosk.sats.now'))}</span></div><div class="k-pass-sub">${chips}</div>`
      + `<div class="k-pass-sub">${esc(t('kiosk.sats.over', { from: R.compass(it.pass.aos_az), to: R.compass(it.pass.los_az), los: hhmm(it.pass.los) }))}</div></div>`;
  }
  const soon = it.mins <= SOON_MIN;
  return `<div class="k-pass k-${kind}${soon ? ' soon' : ''}${off}${sel}" role="button" tabindex="0" data-norad="${it.norad}">${head}`
    + `<span class="k-pass-at">${hhmm(it.pass.aos)}</span></div><div class="k-pass-sub">${chips}</div>`
    + `<div class="k-pass-sub">${esc(t('kiosk.sats.rise', { dir: R.compass(it.pass.aos_az), el: Math.round(it.pass.max_el) }))}`
    + `${soon ? ` · ${esc(t('kiosk.sats.ready'))}` : ''} · <b class="k-cd">${esc(t('kiosk.sats.in', { t: until(it.mins) }))}</b></div></div>`;
}

function paint() {
  if (!on || !D) return;
  const now = Date.now() / 1000;
  const mon = nextPasses(st.passes, st.monitored, 'mon', now);
  const all = nextPasses(st.passes, st.monitored, 'all', now);
  // MON in time order; ALL by name, A to Z (the maintainer, 2026-10-25).
  const name = (it) => label(satOf(it.norad));
  const list = view === 'mon' ? mon : [...all].sort((a, b) => name(a).localeCompare(name(b), undefined, { sensitivity: 'base', numeric: true }));
  const n = box.parentElement.querySelector('#ks-n');
  n.textContent = st.note || t('kiosk.sats.head', { n: st.monitored.length, k: mon.filter((x) => x.mins <= 60).length });
  n.classList.toggle('k-refused', !!st.note);
  box.parentElement.classList.toggle('up', st.loaded);             // the predictor answers, as the SATELLITES card
  box.classList.toggle('mon', view === 'mon');
  box.querySelectorAll('#ks-view [data-view]').forEach((b) => {
    b.textContent = t(VIEW_TEXT[b.dataset.view], { n: (b.dataset.view === 'mon' ? mon : all).length });
    b.setAttribute('aria-pressed', String(b.dataset.view === view));
  });
  if (focus.chosen != null && Date.now() > focus.until) focus.chosen = null;
  const f = view === 'mon' ? focusOf(mon, focus.chosen) : null;
  const top = $('#ks-passes').scrollTop;
  $('#ks-passes').innerHTML = !st.loaded ? '' : list.map((it) => card(it, satOf(it.norad), focus.chosen != null && f && it.norad === f.norad)).join('')
    || `<div class="k-empty">${esc(t('kiosk.sats.empty'))}</div>`;
  $('#ks-passes').scrollTop = top;
  paintFocus(f, now);
}

// The right column, drawn again when its pass or its phase changes; tick() moves the rest.
async function paintFocus(f, now) {
  const el = $('#ks-focus');
  if (!f) { el.innerHTML = ''; focus.key = ''; return; }
  const phase = phaseOf(f.pass, now);
  const point = phase !== 'later';
  const key = `${f.norad}:${f.pass.aos}:${phase}:${point ? '' : Math.floor(now / 60)}:${st.monitored.join(',')}`;
  if (key === focus.key) { tick(); return; }
  focus.key = key;
  const pk = `${f.norad}:${f.pass.aos}`;
  if (focus.pathKey !== pk) {
    focus.pathKey = pk;
    focus.path = null;
    try { focus.path = await D.sky(f.norad, f.pass.aos, f.pass.los); } catch (_) { /* the curve and track wait */ }
    if (focus.pathKey !== pk) return;
  }
  const sat = satOf(f.norad);
  el.className = `ks-focus k-${R.kindOf(sat)} ${phase}`;
  el.innerHTML = tileHtml(f, sat) + (point ? skyHtml(f) : timelineHtml(now));
  el.dataset.norad = f.norad;
  tick();
}

function tileHtml(f, sat) {
  const p = f.pass;
  const dl = (sat.downlinks || [])[0];
  const X = (k) => ((k - p.aos) / (p.los - p.aos)) * 100;
  const Y = (e) => PH - 2 - (Math.max(0, e) / 90) * (PH - 4);
  const curve = focus.path ? `<path class="ks-prof-fill" d="M0 ${PH - 2}L${focus.path.map(([k, , e]) => `${f1(X(k))} ${f1(Y(e))}`).join('L')}L100 ${PH - 2}Z"/>` : '';
  // The floor under the curve: the skyline where the satellite is at each moment, or the minimum elevation.
  const floor = focus.path ? `<path class="ks-prof-min" d="M${focus.path.map(([k, az]) => `${f1(X(k))} ${f1(Y(floorOf(az)))}`).join('L')}"/>`
    : `<line class="ks-prof-min" x1="0" x2="100" y1="${f1(Y(st.minEl))}" y2="${f1(Y(st.minEl))}"/>`;
  return `<div class="ks-tile"><div class="ks-tile-h"><b>${esc(label(sat))}</b><span class="ks-st"></span></div>`
    + `<div class="ks-tile-m"><span class="ks-cd"></span><span class="ks-geo">${esc(t('kiosk.sats.path', { from: R.compass(p.aos_az), el: Math.round(p.max_el), to: R.compass(p.los_az) }))}</span></div>`
    + `<svg class="ks-prof" viewBox="0 0 100 ${PH}" preserveAspectRatio="none" aria-hidden="true">${curve}`
    + `${floor}<line class="ks-prof-now" y1="0" y2="${PH}"/></svg>`
    + `<div class="ks-tile-f"><span>${dl ? esc(`${dl.freq_mhz.toFixed(3)} ${dl.mode || ''}`) : ''}</span><span class="ks-len"></span></div></div>`;
}

// Where to point: the pass on the sky, dashed until AOS; AOS amber, LOS grey; the terrain shaded, the floor dashed.
function skyHtml(f) {
  const p = f.pass;
  const xy = (az, el) => skyXY(az, el, SKY_R).map(f1).join(' ');
  const rim = [0, 90, 180, 270].map((az) => {
    const [x, y] = skyXY(az, 0, SKY_R + 11);
    return `<text x="${f1(x)}" y="${f1(y)}">${esc(R.compass(az))}</text>`;
  }).join('');
  const track = focus.path ? `<path class="ks-track" d="M${focus.path.map(([, az, el]) => xy(az, el)).join('L')}"/>` : '';
  const [ax, ay] = skyXY(p.aos_az, 0, SKY_R);
  const [lx, ly] = skyXY(p.los_az, 0, SKY_R);
  // The terrain shaded in from the rim, as the satellites page's STATION SKY.
  const terrain = st.mask ? `<path class="ks-terrain" fill-rule="evenodd" d="M${-SKY_R} 0A${SKY_R} ${SKY_R} 0 1 0 ${SKY_R} 0`
    + `A${SKY_R} ${SKY_R} 0 1 0 ${-SKY_R} 0Z${ring((az) => G.skyline(st.mask, az))}"/>` : '';
  // AOS and LOS times inside the rim, clear of the compass letters outside it.
  const tx = (az) => skyXY(az, LABEL_EL, SKY_R)[0];
  const ty = (az) => skyXY(az, LABEL_EL, SKY_R)[1];
  return '<div class="ks-below ks-sky"><svg viewBox="-118 -118 236 236" aria-hidden="true">'
    + [0, 30, 60].map((e) => `<circle class="ks-ring" r="${f1((SKY_R * (90 - e)) / 90)}"/>`).join('')
    + `<line class="ks-ring" x1="0" y1="${-SKY_R}" x2="0" y2="${SKY_R}"/><line class="ks-ring" x1="${-SKY_R}" y1="0" x2="${SKY_R}" y2="0"/>`
    + `${terrain}<path class="ks-floor" d="${ring(floorOf)}"/>${rim}${track}`
    + `<circle class="ks-aos" cx="${f1(ax)}" cy="${f1(ay)}" r="4"/><circle class="ks-los" cx="${f1(lx)}" cy="${f1(ly)}" r="3"/>`
    + `<text class="ks-aos-t" x="${f1(tx(p.aos_az))}" y="${f1(ty(p.aos_az))}">${esc(t('kiosk.sats.aos_at', { time: hhmm(p.aos) }))}</text>`
    + `<text x="${f1(tx(p.los_az))}" y="${f1(ty(p.los_az))}">${esc(t('kiosk.sats.los_at', { time: hhmm(p.los) }))}</text>`
    + '<circle class="ks-bird" r="5" style="display:none"/></svg></div>';
}

// When the next good one is: the monitored satellites' passes over the next 6 hours, a row each.
function timelineHtml(now) {
  const order = nextPasses(st.passes, st.monitored, 'mon', now).map((x) => x.norad);
  // As the satellites page's timeline: from half an hour back, NOW a green line, the passes sliding past it.
  const from = now - TIMELINE_BACK_S;
  const span = TIMELINE_S + TIMELINE_BACK_S;
  const rows = bars(st.passes, order, from, span);
  const at = f1((TIMELINE_BACK_S / span) * 100);
  const nowLine = `<s class="ks-time-now" style="left:${at}%"></s>`;
  const ticks = [];
  // Every second hour (an hour apart, labels at the cards' size touch); each label whole inside.
  for (let h = Math.ceil(from / 3600) * 3600; h < from + span * 0.93; h += 7200) if (h >= from + span * 0.06) ticks.push(h);
  return `<div class="ks-below ks-time"><div class="ks-time-h">${esc(t('kiosk.sats.next6h'))}</div><div class="ks-time-rows">`
    + `<div class="ks-time-row ks-time-ticks"><span></span><span class="ks-time-bar">${ticks.map((h) => `<i style="left:${f1(((h - from) / span) * 100)}%">${hhmm(h)}</i>`).join('')}${nowLine}</span></div>`
    + rows.map((r) => {
      const sat = satOf(r.norad);
      return `<div class="ks-time-row k-${R.kindOf(sat)}"><span class="ks-time-name">${esc(label(sat))}</span><span class="ks-time-bar">`
        + r.items.map((b) => `<b style="left:${f1(b.x0 * 100)}%;width:${f1(Math.max(0.6, (b.x1 - b.x0) * 100))}%"></b>`
          + `<em style="left:${f1(b.x1 * 100)}%">${Math.round(b.el)}°</em>`).join('')
        + `${nowLine}</span></div>`;
    }).join('') + '</div></div>';
}

// Every second, the right column only: the countdown, its length, NOW on the curve, the satellite on the sky.
function tick() {
  const el = $('#ks-focus');
  const norad = Number(el.dataset.norad);
  const now = Date.now() / 1000;
  const f = nextPasses(st.passes, st.monitored, 'mon', now).find((x) => x.norad === norad);
  if (!f || !el.querySelector('.ks-tile')) return;
  const p = f.pass;
  const phase = phaseOf(p, now);
  if (!el.classList.contains(phase)) { paint(); return; }            // AOS, LOS, 10 minutes before: drawn again
  const up = phase === 'up';
  el.querySelector('.ks-st').textContent = t('kiosk.sats.aos_at', { time: hhmm(p.aos) });
  el.querySelector('.ks-cd').textContent = up ? t('kiosk.sats.los_cd', { t: mmss(p.los - now) })
    : phase === 'soon' ? t('kiosk.sats.t_minus', { t: mmss(p.aos - now) }) : t('kiosk.sats.in', { t: until(Math.ceil((p.aos - now) / 60)) });
  const len = up ? p.los - now : p.los - p.aos;
  el.querySelector('.ks-len').textContent = t(up ? 'kiosk.sats.left' : 'kiosk.sats.len', { m: Math.floor(len / 60), s: Math.floor(len % 60) });
  const line = el.querySelector('.ks-prof-now');
  const x = f1(((now - p.aos) / (p.los - p.aos)) * 100);
  line.style.display = up ? '' : 'none';
  line.setAttribute('x1', x);
  line.setAttribute('x2', x);
  const bird = el.querySelector('.ks-bird');
  const at = up ? posAt(focus.path, now) : null;
  if (bird) {
    bird.style.display = at ? '' : 'none';
    if (at) { const [bx, by] = skyXY(at[0], at[1], SKY_R); bird.setAttribute('cx', f1(bx)); bird.setAttribute('cy', f1(by)); }
  }
}

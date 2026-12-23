// The bench's decoder cards, one shown at a time (bench.js picks it):
// PACKETS (direwolf's, in the daemon) and SSTV (sstv.py, in the daemon).
// Each has LIVE ON | OFF in its bar: off, the audio still goes into REC and
// DECODE makes the same from the recording. A card for another downlink
// says so instead.

import { latLonToGrid } from '/js/maidenhead.js';
import { t } from '/js/texts.js';
import * as D from './data.js';
import { distance, h, hhmmss } from './format.js';
import * as P from './packets-model.js';
import { compass } from './roster-model.js';

const PACKETS_SHOWN = 40;
const COLS = ['satellites.bench.col.time', 'satellites.bench.col.call', 'satellites.bench.col.via', 'satellites.bench.col.grid',
  'satellites.bench.col.from', 'satellites.bench.col.said'];
const FOOT = { stations: 'satellites.bench.foot.stations', packets: 'satellites.bench.foot.packets', digi: 'satellites.bench.foot.digi',
  farthest: 'satellites.bench.foot.farthest' };
const SSTV_KEYS = { mode: 'satellites.bench.sstv.mode', vis: 'satellites.bench.sstv.vis', line: 'satellites.bench.sstv.line',
  slant: 'satellites.bench.sstv.slant' };

/** A blue ON | OFF segment; set(on, enabled). */
export function liveSeg(onChange) {
  const el = h('span', 'seg con-seg sb-live');
  const on = h('button', null, t('satellites.bench.on'));
  const off = h('button', null, t('satellites.bench.off'));
  for (const [b, v] of [[on, true], [off, false]]) {
    b.type = 'button';
    b.addEventListener('click', () => { if (b.getAttribute('aria-pressed') !== 'true') onChange(v); });
    el.appendChild(b);
  }
  el.title = t('satellites.bench.live_tip');
  return { el, set(v, enabled) {
    on.setAttribute('aria-pressed', String(!!v));
    off.setAttribute('aria-pressed', String(!v));
    on.disabled = off.disabled = !enabled;
  } };
}

const key = (k) => h('span', 'sb-k', t(k));

/** Ten lamps of direwolf's level: about 50 is right. */
function levelLamps() {
  const el = h('span', 'sb-lamps');
  const lamps = Array.from({ length: 10 }, (_, i) => el.appendChild(h('i', i >= 8 ? 'r' : i >= 6 ? 'a' : null)));
  return { el, set(level) { lamps.forEach((l, i) => l.classList.toggle('on', level != null && level >= (i + 1) * 10 - 5)); } };
}

export function createPackets(el, { onLive }) {
  el.classList.add('con-card', 'sb-card');
  const head = h('div', 'con-card-h sb-card-h');
  const seg = liveSeg((on) => onLive('packets', on));
  const lamps = levelLamps();
  const level = h('span', 'sb-v');
  head.append(h('b', null, t('satellites.map.listen.packets')), h('span', null, t('satellites.bench.packets_sub')), h('span', 'sm-sp'),
    key('satellites.bench.live'), seg.el, key('satellites.map.listen.dw_level'), lamps.el, level);
  head.title = t('satellites.map.listen.packets_tip');
  const cols = h('div', 'sb-pk sb-pk-head');
  for (const k of COLS) cols.appendChild(h('span', null, t(k)));
  const list = h('div', 'sb-pk-list');
  const note = h('p', 'sb-note');
  const foot = h('div', 'sb-pk-foot');
  el.append(head, cols, list, note, foot);
  let sig = '';

  function row(p, home, metric) {
    const pos = P.position(p.dest, p.payload);
    const digi = String(p.path || '').split(',').find((x) => x.includes('*'));
    const r = h('div', 'sb-pk');
    r.title = `${p.src}>${p.dest}${p.path ? `,${p.path}` : ''}:${p.payload}`;
    r.append(h('span', 'sb-dim', hhmmss(p.at)), h('span', 'sb-call', p.src), h('span', `sb-via${digi ? '' : ' no'}`, digi || '—'),
      h('span', null, pos ? latLonToGrid(pos.lat, pos.lon, 6) : '—'),
      h('span', null, pos && home ? `${distance(P.km(home, pos), metric)} ${compass(P.bearing(home, pos))}` : '—'),
      h('span', 'sb-dim sb-said', p.payload));
    return r;
  }

  /** ctx: {listening, decoders, live, decode, home, metric}. */
  function update(ctx) {
    const here = ctx.listening && ctx.decoders.includes('packets');
    const on = here && ctx.live.includes('packets');
    seg.set(on, here);
    el.classList.toggle('off', !here);
    const d = on ? ctx.decode : null;
    lamps.set(d ? d.level : null);
    level.textContent = d && d.level != null ? String(d.level) : '';
    const why = !ctx.listening ? 'satellites.bench.not_listening' : !here ? 'satellites.bench.not_this.packets'
      : !on ? 'satellites.bench.live_off.packets' : d && d.error ? 'satellites.map.listen.no_direwolf'
        : d && !d.packets.length ? 'satellites.map.listen.no_packets' : null;
    note.hidden = !why;
    note.textContent = why ? t(why) : '';
    cols.hidden = list.hidden = foot.hidden = !!why;
    const s = [why, d && d.count, ctx.metric, ctx.home && `${ctx.home.lat},${ctx.home.lon}`].join('|');
    if (why || s === sig) return;
    sig = s;
    const shown = d.packets.slice(0, PACKETS_SHOWN).map((p) => ({ ...p, pos: P.position(p.dest, p.payload) }));
    list.replaceChildren(...shown.map((p) => row(p, ctx.home, ctx.metric)));
    const c = P.counts(shown, ctx.home);
    foot.replaceChildren(...[['stations', c.stations], ['packets', d.count], ['digi', c.digipeated],
      ['farthest', c.farthest == null ? '—' : distance(c.farthest, ctx.metric)]].map(([k, v]) => {
      const s2 = h('span', null, `${t(FOOT[k])} `);
      s2.appendChild(h('b', null, String(v)));
      return s2;
    }));
  }

  return { update };
}

export function createSstv(el, { onLive }) {
  el.classList.add('con-card', 'sb-card');
  const head = h('div', 'con-card-h sb-card-h');
  const seg = liveSeg((on) => onLive('sstv', on));
  const vals = { mode: h('span', 'sb-v'), vis: h('span', 'sb-v'), line: h('span', 'sb-v'), slant: h('span', 'sb-v', t('satellites.bench.sstv.auto')) };
  head.append(h('b', null, t('satellites.bench.dec.sstv')));
  for (const k of ['mode', 'vis', 'line', 'slant']) head.append(key(SSTV_KEYS[k]), vals[k]);
  head.append(h('span', 'sm-sp'), key('satellites.bench.live'), seg.el);
  const pic = h('div', 'sb-pic');
  const img = h('img');
  img.alt = '';
  const note = h('p', 'sb-note sb-pic-note');
  pic.append(img, note);
  el.append(head, pic);
  let seq = null, shownUrl = null;

  // Fetched, then shown as a blob: the page's policy takes images from itself only, and the daemon is :8092.
  async function load(want) {
    try {
      const r = await fetch(D.sstvUrl(want), { cache: 'no-store' });
      if (!r.ok || want !== seq) return;
      const url = URL.createObjectURL(await r.blob());
      img.src = url;
      if (shownUrl) URL.revokeObjectURL(shownUrl);
      shownUrl = url;
    } catch (_) { /* the next line drawn asks again */ }
  }

  /** ctx: {listening, decoders, live, sstv}. */
  function update(ctx) {
    const here = ctx.listening && ctx.decoders.includes('sstv');
    const on = here && ctx.live.includes('sstv');
    seg.set(on, here);
    el.classList.toggle('off', !here);
    const s = on ? ctx.sstv : null;
    vals.mode.textContent = (s && s.mode) || '—';
    vals.vis.textContent = s && s.vis != null ? String(s.vis) : '—';
    vals.line.textContent = s && s.line ? (s.height ? t('satellites.bench.sstv.of', { n: s.line, of: s.height }) : String(s.line)) : '—';
    const why = !ctx.listening ? 'satellites.bench.not_listening' : !here ? 'satellites.bench.not_this.sstv'
      : !on ? 'satellites.bench.live_off.sstv' : !(s && s.mode) ? 'satellites.bench.sstv.waiting' : null;
    note.hidden = !why;
    note.textContent = why ? t(why) : '';
    img.hidden = !!why;
    if (!why && s.seq !== seq) { seq = s.seq; load(seq); }
  }

  return { update };
}

/** LRPT: no LIVE (SatDump decodes the IQ after the pass); what the recording is doing. */
export function createLrpt(el) {
  el.classList.add('con-card', 'sb-card');
  const head = h('div', 'con-card-h sb-card-h');
  const iq = h('span', 'sb-v');
  head.append(h('b', null, t('satellites.bench.dec.lrpt')), key('satellites.bench.lrpt.iq'), iq);
  const note = h('p', 'sb-note');
  el.append(head, note);

  /** ctx: {listening, decoders, recording: {seconds, iq} or null, rate}. */
  function update(ctx) {
    const here = ctx.listening && ctx.decoders.includes('lrpt');
    el.classList.toggle('off', !here);
    const rec = here && ctx.recording && ctx.recording.iq ? ctx.recording : null;
    iq.textContent = rec ? t('satellites.map.recs.mb', { n: ((rec.seconds * ctx.rate * 2) / (1024 * 1024)).toFixed(0) }) : '—';
    note.textContent = t(!ctx.listening ? 'satellites.bench.not_listening' : !here ? 'satellites.bench.not_this.lrpt'
      : rec ? 'satellites.bench.lrpt.recording' : 'satellites.bench.lrpt.waiting');
  }
  return { update };
}

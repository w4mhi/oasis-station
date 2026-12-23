// An aircraft's track in the records overlay: a scope centred on the station
// (north up, range rings in the station's unit, mi or km; the mouse wheel zooms), the path
// in the flight-level colours with chevrons along the course, where each
// phase began, the gaps in reception dashed; the selected record as a target
// with a one-minute vector and an ATC data block; and beside it the readout
// and the vertical profile. Climb is green, descent amber: the status colours
// (decided 2026-10-02). Hover the scope, the profile or a row to select.
// Sized to the overlay: the scope is the largest square the body allows.

import { altColor } from '/js/adsb.js';
import { t } from '/js/texts.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { flText, KM_PER, phases, rangeFor, ranges, ringStep } from './track-model.js';

const KM_PER_KT = 1.852;           // ADS-B reports knots; shown in the station's unit

const PICK_PX = 20;            // a record further than this from the pointer is not picked
const CHEVRON_PX = 70;         // one chevron per this much path on screen
const TAG_PX = 40;             // a phase tag nearer than this to one already drawn is left out
const REPLAY_MS = 20000;       // a replay runs the whole track in this long
const STACK_PX = 720;          // narrower than this, the scope goes above the side column
const PHASE_TEXT = { climb: 'traffic.phase.climb', descent: 'traffic.phase.descent', level: 'traffic.phase.level' };
const PHASE_TAG = { climb: 'traffic.scope.climb', descent: 'traffic.scope.descent', level: 'traffic.scope.level' };
const PHASE_COLOUR = { climb: '--green', descent: '--amber', level: '--text-dim' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const has = (v) => typeof v === 'number' && Number.isFinite(v);
const trend = (vs) => (!has(vs) ? '' : vs > 300 ? '↑' : vs < -300 ? '↓' : '');

function fit(cv) {
  const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
  }
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  return { g, w, h };
}

export class Track {
  constructor(root) {
    this.root = root;
    this.q = (id) => root.querySelector(`#tr-${id}`);
    this.opt = { labels: true, vector: true };
    this.pts = [];
    this.replay = null;
    this.ro = new ResizeObserver(() => this.layout());
    this.q('scope').addEventListener('mousemove', (ev) => this.pickScope(ev));
    this.q('scope').addEventListener('wheel', (ev) => this.zoom(ev), { passive: false });
    this.q('prof').addEventListener('mousemove', (ev) => this.pickProfile(ev));
    this.q('ov-rows').addEventListener('mouseover', (ev) => {
      const tr = ev.target.closest('tr[data-i]');
      if (tr && this.on && !this.replay) this.select(Number(tr.dataset.i), false);
    });
    for (const k of ['labels', 'vector']) {
      const b = this.q(`tk-${k}`);
      b.addEventListener('click', () => {
        this.opt[k] = !this.opt[k];
        b.setAttribute('aria-pressed', String(this.opt[k]));
        this.drawScope();
      });
    }
    this.q('tk-replay').addEventListener('click', () => (this.replay ? this.stop() : this.play()));
  }

  // ctx: { station: {lat, lon} | null, unit ('mi'|'km'), call, live, alt(ft), speed(kt), when(t), age(s) }
  show(pts, ctx) {
    this.ctx = ctx;
    this.pts = pts;
    this.geo = pts.filter((p) => has(p.x));
    this.runs = phases(pts);
    this.range = rangeFor(Math.max(1, ...this.geo.map((p) => p.dist)));
    this.cur = pts.length - 1;
    this.on = pts.length > 0;
    this.q('tk-body').classList.toggle('tk-none', !this.on);
    this.q('tk-ramp').style.background = `linear-gradient(90deg, ${altColor('ground')} 0 4%, ${
      [0, 3000, 6000, 10000, 14000, 18000, 23000, 28000, 33000, 38000, 43000]
        .map((a, i) => `${altColor(a)} ${4 + i * 8.6}% ${4 + (i + 1) * 8.6}%`).join(', ')}, ${altColor(44000)} 98.6%)`;
    this.ro.observe(this.q('tk-body'));
    this.layout();
  }

  // Not an aircraft, or nothing kept: the table alone.
  none() {
    this.hide();
    this.on = false;
    this.q('tk-body').classList.add('tk-none');
  }

  hide() {
    this.stop();
    this.ro.disconnect();
  }

  layout() {
    if (!this.on) return;
    const body = this.q('tk-body');
    const cs = getComputedStyle(body);
    const w = body.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const h = body.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const stack = w < STACK_PX;
    const legend = this.q('tk-legend').offsetHeight + 6;
    const size = Math.floor(stack ? w : Math.max(200, Math.min(h - legend, w * 0.58)));
    body.classList.toggle('tk-stack', stack);
    body.style.setProperty('--tk-size', `${size}px`);
    this.drawAll();
  }

  drawAll() {
    this.readout();
    this.drawScope();
    this.drawProfile();
  }

  select(i, scroll) {
    this.cur = Math.max(0, Math.min(this.pts.length - 1, i));
    this.drawAll();
    if (scroll) this.q('ov-rows').querySelector(`tr[data-i="${this.cur}"]`)?.scrollIntoView({ block: 'nearest' });
  }

  token(name) {
    return getComputedStyle(this.root).getPropertyValue(name).trim();
  }

  toScreen(p) {
    return { X: this.sc.cx + (p.x / this.range) * this.sc.r, Y: this.sc.cy - (p.y / this.range) * this.sc.r };
  }

  // The last record a replay has reached, or the whole track.
  upto() {
    return this.replay ? this.cur : this.pts.length - 1;
  }

  tag(g, X, Y, lines, colour, dx, dy) {
    g.font = `600 11px ${this.token('--mono')}`;
    const w = Math.max(...lines.map((l) => g.measureText(l).width)) + 8, h = lines.length * 13 + 4;
    const bx = X + dx, by = Y + dy - h;
    g.strokeStyle = colour;
    g.globalAlpha = 0.6;
    g.beginPath(); g.moveTo(X, Y); g.lineTo(bx, by + h); g.stroke();
    g.globalAlpha = 0.85;
    g.fillStyle = this.token('--bg');
    g.fillRect(bx, by, w, h);
    g.globalAlpha = 1;
    g.fillStyle = colour;
    lines.forEach((l, i) => g.fillText(l, bx + 4, by + 13 + i * 13));
  }

  drawScope() {
    if (!this.on) return;
    const { g, w, h } = fit(this.q('scope'));
    const r = Math.min(w, h) / 2 - 24;
    this.sc = { cx: w / 2, cy: h / 2, r };
    const { cx, cy } = this.sc;
    const acc = this.token('--accent'), dim = this.token('--text-dim'), text = this.token('--text'), mono = this.token('--mono');
    g.fillStyle = this.token('--bg');
    g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.fill();
    // range rings, in the station's unit
    const step = ringStep(this.range);
    g.lineWidth = 1;
    g.font = `10px ${mono}`;
    for (let d = step; d <= this.range + 1e-9; d += step) {
      const p = (d / this.range) * r;
      g.strokeStyle = acc;
      g.globalAlpha = d >= this.range ? 0.45 : 0.22;
      g.beginPath(); g.arc(cx, cy, p, 0, Math.PI * 2); g.stroke();
      g.globalAlpha = 0.6;
      g.fillStyle = acc;
      g.fillText(`${d} ${this.ctx.unit}`, cx + p * 0.707 + 3, cy - p * 0.707 - 3);
    }
    // bearings: a tick every 5 degrees, a spoke and a label every 30
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    for (let b = 0; b < 360; b += 5) {
      const a = ((b - 90) * Math.PI) / 180, len = b % 30 === 0 ? 10 : b % 10 === 0 ? 6 : 3;
      g.strokeStyle = acc;
      g.globalAlpha = 0.45;
      g.beginPath();
      g.moveTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r);
      g.lineTo(cx + Math.cos(a) * (r - len), cy + Math.sin(a) * (r - len));
      g.stroke();
      if (b % 30) continue;
      g.globalAlpha = 0.1;
      g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r); g.stroke();
      g.globalAlpha = b === 0 ? 1 : 0.7;
      g.fillStyle = acc;
      g.fillText(b === 0 ? t('traffic.scope.north') : String(b).padStart(3, '0'), cx + Math.cos(a) * (r + 12), cy + Math.sin(a) * (r + 12));
    }
    g.globalAlpha = 1;
    g.textAlign = 'left';
    g.textBaseline = 'alphabetic';
    // the station, when it has a position
    if (this.ctx.station) {
      g.strokeStyle = acc;
      g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(cx - 7, cy); g.lineTo(cx + 7, cy); g.moveTo(cx, cy - 7); g.lineTo(cx, cy + 7); g.stroke();
      g.beginPath(); g.arc(cx, cy, 3.5, 0, Math.PI * 2); g.stroke();
      g.fillStyle = acc;
      g.font = `600 10px ${mono}`;
      g.fillText(t('traffic.scope.station'), cx + 7, cy + 14);
    }
    g.save();
    g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.clip();
    const upto = this.upto();
    const geo = this.geo.filter((p) => p.i <= upto);
    const P = geo.map((p) => this.toScreen(p));
    this.drawPath(g, geo, P, dim);
    if (this.opt.labels) this.drawTags(g, geo, P, dim, text);
    g.restore();
    this.drawTarget(g, text);
  }

  // The path: runs of one colour stroked together; a gap dashed and dim.
  drawPath(g, geo, P, dim) {
    g.lineCap = 'round';
    g.lineJoin = 'round';
    let i = 1;
    while (i < geo.length) {
      const gap = geo[i].pgap, colour = gap ? dim : altColor(geo[i].on_ground ? 'ground' : geo[i].alt_ft);
      g.setLineDash(gap ? [3, 5] : []);
      g.lineWidth = gap ? 1.2 : 2.4;
      g.strokeStyle = colour;
      g.beginPath();
      g.moveTo(P[i - 1].X, P[i - 1].Y);
      do { g.lineTo(P[i].X, P[i].Y); i++; } while (!gap && i < geo.length && !geo[i].pgap
        && altColor(geo[i].on_ground ? 'ground' : geo[i].alt_ft) === colour);
      g.stroke();
    }
    g.setLineDash([]);
    // chevrons along the course, spaced on screen so a zoom keeps them readable
    let run = 0;
    for (let k = 1; k < geo.length; k++) {
      run += Math.hypot(P[k].X - P[k - 1].X, P[k].Y - P[k - 1].Y);
      if (run < CHEVRON_PX || geo[k].pgap) continue;
      run = 0;
      const deg = has(geo[k].course) ? geo[k].course
        : (Math.atan2(P[k].X - P[k - 1].X, P[k - 1].Y - P[k].Y) * 180) / Math.PI;
      g.save();
      g.translate(P[k].X, P[k].Y);
      g.rotate((deg * Math.PI) / 180);
      g.beginPath(); g.moveTo(0, -6); g.lineTo(4.5, 4.2); g.lineTo(0, 1.5); g.lineTo(-4.5, 4.2); g.closePath();
      g.fillStyle = altColor(geo[k].alt_ft);
      g.fill();
      g.restore();
    }
  }

  // Where each phase began, the gaps and the first and last contact.
  drawTags(g, geo, P, dim, text) {
    const at = new Map(geo.map((p, k) => [p.i, k]));
    const drawn = [];
    const room = (p) => drawn.every((d) => Math.hypot(d.X - p.X, d.Y - p.Y) >= TAG_PX);
    const put = (k, label, colour, dx, dy) => {
      const p = P[k];
      if (!room(p)) return;
      drawn.push(p);
      g.fillStyle = text;
      g.beginPath(); g.arc(p.X, p.Y, 3, 0, Math.PI * 2); g.fill();
      this.tag(g, p.X, p.Y, [label], colour, dx, dy);
    };
    if (geo.length) put(0, t('traffic.scope.first', { alt: flText(geo[0].alt_ft ?? 0) }), dim, 12, -10);
    this.runs.forEach((s, n) => {
      if (n === 0) return;
      const k = at.get(this.pts.slice(s.a).find((p) => has(p.x))?.i);
      if (k == null) return;
      put(k, t(PHASE_TAG[s.phase], { alt: flText(geo[k].alt_ft ?? 0) }), this.token(PHASE_COLOUR[s.phase]),
        n % 2 ? -84 : 12, n % 2 ? 24 : -10);
    });
    geo.forEach((p, k) => {
      if (!p.pgap || k === 0) return;
      const m = { X: (P[k - 1].X + P[k].X) / 2, Y: (P[k - 1].Y + P[k].Y) / 2 };
      if (!room(m)) return;
      drawn.push(m);
      this.tag(g, m.X, m.Y, [t('traffic.scope.gap', { time: this.ctx.age(p.t - geo[k - 1].t) })], dim, -40, 40);
    });
    if (!this.ctx.live && geo.length > 1 && !this.replay) put(geo.length - 1, t('traffic.scope.last'), dim, -110, 30);
  }

  // The selected record: target, one-minute vector, data block (call;
  // altitude in hundreds of feet, trend, speed in the station's unit per hour).
  drawTarget(g, text) {
    const p = this.pts[this.cur];
    if (!has(p.x)) return;
    const s = this.toScreen(p), colour = altColor(p.on_ground ? 'ground' : p.alt_ft);
    if (this.opt.vector && has(p.speed_kt) && has(p.course)) {
      const d = (p.speed_kt * KM_PER_KT) / KM_PER[this.ctx.unit] / 60, a = (p.course * Math.PI) / 180;   // one minute's travel
      const e = this.toScreen({ x: p.x + d * Math.sin(a), y: p.y + d * Math.cos(a) });
      g.strokeStyle = colour;
      g.lineWidth = 1.4;
      g.beginPath(); g.moveTo(s.X, s.Y); g.lineTo(e.X, e.Y); g.stroke();
    }
    g.strokeStyle = text;
    g.lineWidth = 1.6;
    g.strokeRect(s.X - 5, s.Y - 5, 10, 10);
    g.fillStyle = colour;
    g.fillRect(s.X - 2.5, s.Y - 2.5, 5, 5);
    const alt = p.on_ground ? t('traffic.scope.ground') : has(p.alt_ft) ? flText(p.alt_ft) : '—';
    const gs = has(p.speed_kt) ? String(Math.round((p.speed_kt * KM_PER_KT) / KM_PER[this.ctx.unit])) : '';
    this.tag(g, s.X, s.Y, [this.ctx.call, `${alt}${trend(p.vs) || ' '} ${gs}`], text, 18, -18);
  }

  drawProfile() {
    if (!this.on) return;
    const { g, w, h } = fit(this.q('prof'));
    const L = 40, R = 10, T = 10, B = 34, mono = this.token('--mono'), dim = this.token('--text-dim');
    const pts = this.pts, t0 = pts[0].t, dur = Math.max(1, pts[pts.length - 1].t - t0);
    const top = Math.max(5000, Math.ceil(Math.max(0, ...pts.map((p) => p.alt_ft || 0)) / 5000) * 5000);
    const tx = (s) => L + ((s - t0) / dur) * (w - L - R), ty = (a) => T + (1 - a / top) * (h - T - B);
    this.pr = { tx };
    g.font = `10px ${mono}`;
    g.lineWidth = 1;
    for (let a = 0; a <= top; a += top > 20000 ? 10000 : 5000) {
      g.strokeStyle = dim;
      g.globalAlpha = 0.2;
      g.beginPath(); g.moveTo(L, ty(a)); g.lineTo(w - R, ty(a)); g.stroke();
      g.globalAlpha = 1;
      g.fillStyle = dim;
      g.fillText(a ? flText(a) : t('traffic.scope.ground'), 4, ty(a) + 3);
    }
    const minutes = dur / 60, step = [1, 2, 5, 10, 15, 30, 60, 120].find((m) => minutes / m <= 8) || 240;
    for (let m = 0; m <= minutes; m += step) g.fillText(t('traffic.scope.minutes', { n: m }), tx(t0 + m * 60) - 8, h - 3);
    const upto = this.upto(), alt = (p) => (has(p.alt_ft) ? p.alt_ft : null);
    for (let i = 1; i <= upto; i++) {
      const a = pts[i - 1], b = pts[i];
      if (alt(a) == null || alt(b) == null) continue;
      const colour = altColor(b.alt_ft);
      if (!b.gap) {
        g.fillStyle = colour;
        g.globalAlpha = 0.1;
        g.beginPath();
        g.moveTo(tx(a.t), ty(0)); g.lineTo(tx(a.t), ty(a.alt_ft)); g.lineTo(tx(b.t), ty(b.alt_ft)); g.lineTo(tx(b.t), ty(0));
        g.fill();
        g.globalAlpha = 1;
      }
      g.setLineDash(b.gap ? [3, 4] : []);
      g.strokeStyle = b.gap ? dim : colour;
      g.lineWidth = b.gap ? 1 : 2;
      g.beginPath(); g.moveTo(tx(a.t), ty(a.alt_ft)); g.lineTo(tx(b.t), ty(b.alt_ft)); g.stroke();
    }
    g.setLineDash([]);
    // the phase strip under the profile
    this.runs.forEach((s) => {
      const x0 = tx(pts[s.a].t), x1 = tx(pts[Math.min(s.b + 1, pts.length - 1)].t), colour = this.token(PHASE_COLOUR[s.phase]);
      g.fillStyle = colour;
      g.globalAlpha = s.phase === 'level' ? 0.5 : 0.8;
      g.fillRect(x0, h - B + 7, Math.max(2, x1 - x0), 6);
      g.globalAlpha = 1;
      const word = t(PHASE_TEXT[s.phase]);
      if (x1 - x0 > g.measureText(word).width + 6) g.fillText(word, x0 + 2, h - B + 24);
    });
    const p = pts[this.cur], X = tx(p.t), text = this.token('--text');
    g.strokeStyle = text;
    g.globalAlpha = 0.5;
    g.beginPath(); g.moveTo(X, T); g.lineTo(X, h - B + 14); g.stroke();
    g.globalAlpha = 1;
    if (has(p.alt_ft)) {
      g.fillStyle = altColor(p.alt_ft);
      g.beginPath(); g.arc(X, ty(p.alt_ft), 4, 0, Math.PI * 2); g.fill();
      g.strokeStyle = text;
      g.stroke();
    }
  }

  readout() {
    const p = this.pts[this.cur], c = this.ctx;
    const arrow = !has(p.vs) || Math.abs(p.vs) <= 300 ? ''
      : `<span style="color:var(${p.vs > 0 ? '--green' : '--amber'})">${p.vs > 0 ? '▲' : '▼'}</span> `;
    const from = has(p.dist) && c.station
      ? `${p.dist.toFixed(1)} ${c.unit} · ${String(Math.round(p.brg) % 360).padStart(3, '0')}°` : '—';
    const cells = [
      ['traffic.rec.time', esc(c.when(p.t))],
      ['traffic.col.alt', `<span style="color:${altColor(p.on_ground ? 'ground' : p.alt_ft)}">${esc(c.alt(p.alt_ft))}</span>`],
      ['traffic.rec.vrate', has(p.vs) ? `${arrow}${esc(t('traffic.scope.fpm', { n: `${p.vs > 0 ? '+' : ''}${p.vs}` }))}` : '—'],
      ['traffic.rec.phase', `<span style="color:var(${PHASE_COLOUR[p.phase || 'level']})">${esc(t(PHASE_TEXT[p.phase || 'level']))}</span>`],
      ['traffic.col.speed', esc(c.speed(p.speed_kt))],
      ['traffic.rec.course', has(p.course) ? `${String(Math.round(p.course)).padStart(3, '0')}°` : '—'],
      ['traffic.rec.from', esc(from)],
      ['traffic.col.grid', has(p.lat) && has(p.lon) ? esc(latLonToGrid(p.lat, p.lon, 6)) : '—'],
    ];
    this.q('tk-read').innerHTML = cells.map(([k, v]) => `<div><dt>${esc(t(k))}</dt><dd>${v}</dd></div>`).join('');
    this.q('ov-rows').querySelectorAll('tr.tk-cur').forEach((tr) => tr.classList.remove('tk-cur'));
    this.q('ov-rows').querySelector(`tr[data-i="${this.cur}"]`)?.classList.add('tk-cur');
  }

  pickScope(ev) {
    if (!this.on || this.replay || !this.sc) return;
    const b = ev.currentTarget.getBoundingClientRect(), mx = ev.clientX - b.left, my = ev.clientY - b.top;
    let best = -1, bd = PICK_PX * PICK_PX;
    for (const p of this.geo) {
      const s = this.toScreen(p), d = (s.X - mx) ** 2 + (s.Y - my) ** 2;
      if (d < bd) { bd = d; best = p.i; }
    }
    if (best >= 0 && best !== this.cur) this.select(best, true);
  }

  pickProfile(ev) {
    if (!this.on || this.replay || !this.pr) return;
    const mx = ev.clientX - ev.currentTarget.getBoundingClientRect().left;
    let best = 0, bd = Infinity;
    this.pts.forEach((p, i) => { const d = Math.abs(this.pr.tx(p.t) - mx); if (d < bd) { bd = d; best = i; } });
    if (best !== this.cur) this.select(best, true);
  }

  zoom(ev) {
    if (!this.on) return;
    ev.preventDefault();
    const all = ranges(), i = all.indexOf(this.range) + (ev.deltaY > 0 ? 1 : -1);
    if (i >= 0 && i < all.length) { this.range = all[i]; this.drawScope(); }
  }

  play() {
    if (!this.on) return;
    const b = this.q('tk-replay'), t0 = this.pts[0].t, dur = Math.max(1, this.pts[this.pts.length - 1].t - t0);
    b.textContent = t('traffic.scope.stop');
    b.classList.replace('ok', 'cancel');
    const start = performance.now();
    const step = (now) => {
      const at = t0 + Math.min(1, (now - start) / REPLAY_MS) * dur;
      let i = this.cur;
      while (i + 1 < this.pts.length && this.pts[i + 1].t <= at) i++;
      if (i !== this.cur) this.select(i, true);
      if (at >= t0 + dur) { this.stop(); return; }
      this.replay = requestAnimationFrame(step);
    };
    this.cur = 0;
    this.replay = requestAnimationFrame(step);
    this.select(0, true);
  }

  stop() {
    if (!this.replay) return;
    cancelAnimationFrame(this.replay);
    this.replay = null;
    const b = this.q('tk-replay');
    b.textContent = t('traffic.scope.replay');
    b.classList.replace('cancel', 'ok');
    if (this.on) this.select(this.pts.length - 1, true);
  }
}

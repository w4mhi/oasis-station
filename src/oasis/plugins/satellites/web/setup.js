// Satellites' section of the Setup page: how many satellites the roster holds
// and how old their elements are, and REFRESH (the install job again, asked to
// download SatNOGS and CelesTrak; a minute or so). Then the horizon mask
// (station-wide): what it says, its skyline drawn with the minimum elevation
// (the satellites page sets that), and BUILD from elevation data.

import { t, formatDate } from '/js/texts.js';
import { compass, STALE_DAYS } from './map/roster-model.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const JOB_POLL_MS = 2000;          // only while a refresh or a build runs
const SVG = 'http://www.w3.org/2000/svg';
const SKY_MIN_DEG = 10;            // the drawing's height: the skyline's highest, at least this

const FAIL_TEXT = { fetch: 'satellites.map.horizon.fail_fetch', store: 'satellites.map.horizon.fail_store',
  data: 'satellites.map.horizon.fail_data' };
const PHASE_TEXT = { fetch: 'satellites.map.horizon.fetching', compute: 'satellites.map.horizon.computing' };

/** What the mask says, in a line: {doc, stale, job} from /api/satellites/horizon. */
function maskLine({ doc, stale, job }, minEl) {
  if (job.state === 'building') return { text: t(PHASE_TEXT[job.phase] || PHASE_TEXT.fetch, { done: job.done, total: job.total || '…' }) };
  if (job.state === 'failed') return { text: t(FAIL_TEXT[job.error] || FAIL_TEXT.data), cls: 'err' };
  if (!doc) return { text: t('satellites.map.horizon.none') };
  if (stale) return { text: t('satellites.map.horizon.stale'), cls: 'warn' };
  const hi = Math.max(...doc.mask), lo = Math.min(...doc.mask);
  const i = doc.mask.indexOf(hi);
  const lines = [t('satellites.map.horizon.ready', { lo: Math.max(0, lo).toFixed(1), hi: hi.toFixed(1), dir: compass(i * doc.step), km: doc.dist_km[i] })];
  if (minEl != null && minEl >= hi) lines.push(t('satellites.map.horizon.under', { el: Math.round(minEl) }));
  return { text: lines.join(' '), cls: minEl != null && minEl >= hi ? 'warn' : '' };
}

/** The skyline round the compass (N at both ends), the minimum elevation dashed over it. */
function drawSky(svg, doc, minEl) {
  const top = Math.max(SKY_MIN_DEG, ...doc.mask, minEl || 0) * 1.15;
  const y = (deg) => 60 - (Math.max(0, deg) / top) * 60;
  const pts = doc.mask.map((v, i) => `${i * doc.step},${y(v).toFixed(2)}`);
  pts.push(`360,${y(doc.mask[0]).toFixed(2)}`);
  const el = (tag, attrs) => { const e = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  svg.replaceChildren(el('polygon', { class: 'sa-sky-land', points: `0,60 ${pts.join(' ')} 360,60` }));
  if (minEl != null) svg.appendChild(el('line', { class: 'sa-sky-min', x1: 0, x2: 360, y1: y(minEl), y2: y(minEl) }));
}

export async function mount(root) {
  const $ = (id) => root.querySelector(`#sa-set-${id}`);
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `sa-set-msg ${cls}`; };

  async function show() {
    let d;
    try { d = await (await fetch('/api/satellites/status', { cache: 'no-store' })).json(); } catch (_) { return; }
    const el = $('state');
    if (!d.present) {
      el.textContent = t('satellites.setup.none');
      el.className = 'stale';
      return;
    }
    el.textContent = t('satellites.setup.state', { n: d.count, date: formatDate(new Date(d.built_at), { year: 'numeric', month: 'short', day: 'numeric' }),
      age: d.tle_age_days == null ? '?' : d.tle_age_days.toFixed(1) });
    el.className = d.tle_age_days != null && d.tle_age_days > STALE_DAYS ? 'stale' : '';
  }

  $('refresh').addEventListener('click', async () => {
    $('refresh').disabled = true;
    note(t('satellites.setup.refreshing'));
    try {
      const r = await fetch('/api/satellites/refresh', { method: 'POST', headers: HEADERS, body: '{}' });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error || `HTTP ${r.status}`);
      for (;;) {
        await new Promise((res) => setTimeout(res, JOB_POLL_MS));
        const j = await (await fetch(`/api/setup/jobs/${encodeURIComponent(d.job)}`, { cache: 'no-store' })).json();
        if (j.state === 'done') {
          if (j.result.ok) note(t('satellites.setup.refreshed'), 'ok');
          else note(t('satellites.setup.refresh_failed', { error: j.result.error }), 'err');
          break;
        }
      }
    } catch (e) { note(t('satellites.setup.refresh_failed', { error: e.message }), 'err'); }
    $('refresh').disabled = false;
    show();
  });
  async function horizon() {
    let hz, minEl = null, used = true;
    try {
      const [h, st] = await Promise.all([
        fetch('/api/satellites/horizon', { cache: 'no-store' }).then((r) => r.json()),
        fetch('/api/satellites/settings', { cache: 'no-store' }).then((r) => r.json()).catch(() => ({})),
      ]);
      hz = { doc: h.horizon, stale: h.stale, job: h.job };
      if (typeof st.min_elev === 'number') minEl = st.min_elev;
      used = st.use_mask !== false;
    } catch (_) { return; }
    const line = maskLine(hz, minEl);
    $('mask').textContent = hz.doc && !hz.stale && !used && hz.job.state !== 'building' ? `${line.text} ${t('satellites.setup.mask_off')}` : line.text;
    $('mask').className = `sa-set-mask ${line.cls || ''}`;
    const drawn = !!hz.doc && !hz.stale;
    $('sky').hidden = $('axis').hidden = !drawn;
    if (drawn) drawSky($('sky'), hz.doc, minEl);
    $('build').textContent = t(hz.doc ? 'satellites.map.horizon.rebuild' : 'satellites.map.horizon.build');
    $('build').disabled = hz.job.state === 'building';
    if (hz.job.state === 'building') setTimeout(horizon, JOB_POLL_MS);
  }

  $('build').addEventListener('click', async () => {
    $('build').disabled = true;
    let d = {};
    try { d = await (await fetch('/api/satellites/horizon', { method: 'POST', headers: HEADERS })).json(); } catch (_) { d = {}; }
    await horizon();
    if (d.ok === false) { $('mask').textContent = d.error || ''; $('mask').className = 'sa-set-mask err'; $('build').disabled = false; }
  });
  show();
  horizon();
}

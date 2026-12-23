// TUNE's reading, the pure part: the SNR and level lamps, each why as a filter, the
// packets' rows and direwolf's lines. No DOM: tests/js/bench-packets.test.mjs runs it in node.

import { esc } from './model.js';

export const PORT = 8093;
export const audioUrl = (loc) => `${loc.protocol}//${loc.hostname}:${PORT}/audio`;

// Each why's short name and its full reading, spelled out for test_texts (attempts.py's keys).
const WHY = {
  'bench.why.decoded': ['bench.why.short.decoded', 'bench.why.tip.decoded', 'ok'],
  'bench.why.marginal': ['bench.why.short.marginal', 'bench.why.tip.marginal', 'ok'],
  'bench.why.noise': ['bench.why.short.noise', 'bench.why.tip.noise', 'dim'],
  'bench.why.clipped': ['bench.why.short.clipped', 'bench.why.tip.clipped', 'fail'],
  'bench.why.faded': ['bench.why.short.faded', 'bench.why.tip.faded', 'fail'],
  'bench.why.jumped': ['bench.why.short.jumped', 'bench.why.tip.jumped', 'fail'],
  'bench.why.low_snr': ['bench.why.short.low_snr', 'bench.why.tip.low_snr', 'fail'],
  'bench.why.noisy': ['bench.why.short.noisy', 'bench.why.tip.noisy', 'fail'],
  'bench.why.clean_failed': ['bench.why.short.clean_failed', 'bench.why.tip.clean_failed', 'fail'],
  'bench.why.unread': ['bench.why.short.unread', 'bench.why.tip.unread', 'fail'],
};
const why = (key) => WHY[key] || WHY['bench.why.unread'];

export function whyItems(summary, t) {
  const rows = Object.entries(summary || {}).filter(([key]) => WHY[key]).sort((a, b) => b[1] - a[1]);
  const all = rows.reduce((n, [, c]) => n + c, 0);
  return [{ key: 'all', label: `${t('bench.why.all')} ${all}` },
    ...rows.map(([key, n]) => ({ key, label: `${t(WHY[key][0])} ${n}` }))];
}

const lamps = (n, on, zone, peak) => Array.from({ length: n }, (_, i) => ({ on: i < on, zone: zone(i), peak: i === peak }));
export const snrLamps = (snr, peak) => lamps(30, typeof snr === 'number' ? Math.max(0, Math.round(snr)) : 0,
  (i) => (i < 6 ? 'r' : i < 12 ? 'a' : 'g'), typeof peak === 'number' ? Math.max(0, Math.min(29, Math.round(peak) - 1)) : -1);
// tune.level_band: under 20 low, over 80 high
export const levelLamps = (level) => lamps(20, typeof level === 'number' ? Math.round(level / 5) : 0,
  (i) => (i < 4 ? 'a' : i < 16 ? 'g' : 'r'), -1);
export const lampsHtml = (cells, cls = '') => `<span class="bench-lamps ${cls}">${cells.map((c) =>
  `<i class="${c.on ? 'on ' : ''}${c.zone}${c.peak ? ' pk' : ''}"></i>`).join('')}</span>`;

const dash = '<span class="bench-dim">—</span>';
const vars = (e) => Object.fromEntries(Object.entries(e.vars || {}).map(([n, v]) => [n, v ?? '—']));

// A view from another version (an older oasis-bench) may hold other shapes: read only lists.
const list = (v) => (Array.isArray(v) ? v : []);

export function packetRows(rows, filter, sel, t, time) {
  return list(rows).filter((e) => filter === 'all' || e.why === filter).map((e) => {
    const [short, tip, cls] = why(e.why);
    const snr = typeof e.snr === 'number'
      ? `${lampsHtml(lamps(10, Math.round(e.snr / 3), (i) => (i < 2 ? 'r' : i < 4 ? 'a' : 'g'), -1), 'sm')} ${esc(e.snr)}` : dash;
    const dec = e.decoders != null && e.of ? lampsHtml(lamps(e.of, e.decoders, () => 'g', -1), 'dec') : dash;
    return `<tr data-id="${esc(e.id)}"${e.id === sel ? ' class="sel"' : ''}><td>${esc(time(e.at))}</td>`
      + `<td><span class="bench-chip ${cls}">${esc(t(short))}</span></td>`
      + `<td class="bench-why" title="${esc(t(tip))}">${esc(t(e.why, vars(e)))}</td>`
      + `<td title="${esc(e.path || '')}">${e.src ? esc(e.src) : dash}</td><td>${snr}</td><td>${dec}</td></tr>`;
  }).join('');
}

export function logHtml(log, sel, t, time) {
  return list(log).map((l) => {
    const text = l.kind === 'fail' ? t('bench.dw.no_frame', { ms: l.ms }) : l.text;
    return `<span${l.id != null && l.id === sel ? ' class="hl"' : ''}><span class="bench-dim">${esc(time(l.t))}</span>`
      + ` <span class="bench-lg-${esc(l.kind || 'x')}">${esc(text)}</span></span>`;
  }).join('\n');
}

export function perMin(decoded, since, nowMs) {
  if (since == null) return '—';
  return (decoded / Math.max(1 / 60, (nowMs / 1000 - since) / 60)).toFixed(1);
}

export function sinceText(since, nowMs, t, time) {
  if (since == null) return '';
  const s = Math.max(0, Math.floor(nowMs / 1000 - since));
  const two = (n) => String(n).padStart(2, '0');
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return t('bench.since', { at: time(since), t: h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}` });
}

export const volCells = (vol) => Array.from({ length: 10 }, (_, i) => ({ on: vol > i * 10, zone: 'g' }));
export const nudgeVol = (vol, dir) => Math.max(0, Math.min(100, vol + 5 * dir));

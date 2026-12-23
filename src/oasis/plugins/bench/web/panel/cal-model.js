// CALIBRATE's pure decisions: no DOM, no fetch (tests/js/bench-model.test.mjs).
// The view is runner.py's bench.run with tool "cal".

import { mhz, signed } from './model.js';

export const CUSTOM = 'custom';
const RANGE = { hz: [24e6, 6e9], bw: [300, 25000] };

// The references to choose from: the station's presets, then one typed.
export function refChoices(refs, t) {
  return [...(refs || []).map((r) => ({ label: `${r.name} ${mhz(r.hz, 3)}`, value: String(r.hz) })),
    { label: t('bench.cal.custom'), value: CUSTOM }];
}

// What a start measures: a preset, or the typed MHz and kHz; null when not a number in range.
export function reference(choice, refs, typed) {
  if (choice !== CUSTOM) {
    const r = (refs || []).find((x) => String(x.hz) === String(choice));
    return r ? { name: r.name, hz: r.hz, bw_hz: r.bw_hz } : null;
  }
  const hz = Math.round(Number((typed || {}).mhz) * 1e6);
  const bw = Math.round(Number((typed || {}).khz) * 1000);
  if (!(hz >= RANGE.hz[0] && hz <= RANGE.hz[1]) || !(bw >= RANGE.bw[0] && bw <= RANGE.bw[1])) return null;
  return { name: '', hz, bw_hz: bw };
}

// The SDR's gain as stored (what its services run with): AUTO, or its number.
export function storedGain(params) {
  const g = String((params || {}).gain ?? '').trim().toLowerCase();
  return g === '' || g === 'auto' || !Number.isFinite(Number(g)) ? 'auto' : Number(g);
}

// A finished calibration's readings, [label key, text]; none before one.
export function calRows(c, t) {
  if (!c || typeof c.offset_hz !== 'number') return [];
  return [
    ['bench.cal.offset', t('bench.cal.hz', { v: (c.offset_hz > 0 ? '+' : '') + c.offset_hz.toFixed(1) })],
    ['bench.cal.error', t('bench.cal.ppm', { v: (c.error_ppm > 0 ? '+' : '') + c.error_ppm.toFixed(2) })],
    ['bench.cal.suggested', t('bench.cal.ppm', { v: signed(c.suggested_ppm) })],
    ['bench.cal.current', t('bench.cal.ppm', { v: signed(c.current_ppm) })],
    ['bench.cal.snr', t('bench.unit.db', { v: c.snr_db.toFixed(1) })],
  ];
}

// APPLY: the measured correction, with the SDR's gain as stored (an RTL-SDR's FIR and
// volume are left as they are).
export const applyBody = (serial, params, ppm) => ({ serial, gain: storedGain(params), ppm });

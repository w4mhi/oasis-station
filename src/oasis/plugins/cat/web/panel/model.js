// RADIO's arithmetic: what a radio can do (its cat.json model, from /api/cat/radios),
// who holds it, its meters and its words. No DOM here: panel.js paints, this decides.

export const MODES = ['FM', 'AM', 'USB', 'LSB', 'CW', 'RTTY', 'WFM', 'DV'];

// A radio's capability: sets (OASIS can change it) and reads (the radio tells it).
export const hasCat = (radio) => !!radio && radio.hamlib != null;
export const sets = (radio, what) => !!radio && (radio.sets || []).includes(what);
export const reads = (radio, what) => !!radio && (radio.reads || []).includes(what);
export const extra = (radio, what) => !!radio && (radio.extras || []).includes(what);
export const knows = (radio, what) => sets(radio, what) || reads(radio, what);

/** What a value shows: the radio's own reading, else what OASIS last sent (marked
 *  set: a Yaesu sets its duplex and never reads it back), else nothing. */
export function shown(radio, what, read, sent) {
  if (reads(radio, what)) return { v: read ?? null, set: false };
  if (sets(radio, what) && sent !== undefined) return { v: sent, set: true };
  return { v: null, set: false };
}

// -- the S-meter: 30 lamps, S0..S9 in 18, then +60 dB in 12 ----------------------------
export const SIG_LAMPS = 30;
export function sLamps(db) {
  if (!Number.isFinite(db)) return 0;
  return db <= 0 ? Math.max(0, Math.min(18, Math.round((db + 54) / 3))) : 18 + Math.max(0, Math.min(12, Math.round(db / 5)));
}
export const sZone = (i) => (i < 18 ? 'g' : i < 24 ? 'a' : 'r');
export const sWord = (db) => (!Number.isFinite(db) ? '' : db <= 0 ? `S${Math.max(0, Math.min(9, Math.round((db + 54) / 6)))}` : `S9+${Math.round(db / 10) * 10}`);

// -- the IC-705's filters (its CI-V; three per mode, none in WFM and DV) ----------------
export const FILTERS = { FM: [15e3, 10e3, 7e3], AM: [9e3, 6e3, 3e3], USB: [3e3, 2.4e3, 1.8e3], LSB: [3e3, 2.4e3, 1.8e3],
  CW: [1.2e3, 500, 250], RTTY: [2.4e3, 500, 250] };
export const widthLabel = (hz) => (hz >= 1000 ? `${(hz / 1000).toFixed(hz % 1000 ? 1 : 0)} kHz` : `${hz} Hz`);
/** The three widths of a mode, the chosen one's as the radio reads it (its passband); null where it has none. */
export function filters(mode, chosen, widthHz) {
  const w = FILTERS[mode];
  if (!w) return null;
  return w.map((hz, i) => (i + 1 === chosen && widthHz && mode !== 'FM' ? widthHz : hz));     // FM's are fixed
}
export const DATA_MODES = ['FM', 'AM', 'USB', 'LSB'];

// -- tuning and the knobs ---------------------------------------------------------------
export const RANGE = [30e3, 470e6];
export const clampHz = (hz) => Math.max(RANGE[0], Math.min(RANGE[1], Math.round(hz)));
export const TAPE_HZ = 400e3, TAPE_STEP = 5e3, DIAL_MS = 150;
export const snap = (hz, step = TAPE_STEP) => Math.round(hz / step) * step;
export const mhz = (hz, dp = 3) => (hz / 1e6).toFixed(dp);
export function digits(hz) {
  const s = String(Math.max(0, Math.round(hz || 0))).padStart(9, '0');
  return [...s].map((d, i) => ({ d, place: 8 - i, lead: i < s.search(/[1-9]/) && i < 2 }));
}
export const stepLevel = (v, by) => Math.max(0, Math.min(1, Math.round(((v || 0) + by * 0.05) * 20) / 20));   // 5 %: a lamp a press (of 20)
// The squelch finer: 20 lamps, 5 % a press (the maintainer, 2026-10-18).
export const KNOB_LAMPS = 20;
export const stepSql = (v, by) => Math.max(0, Math.min(1, Math.round(((v || 0) + by * 0.05) * 20) / 20));
export const OFFSET_STEP = 100e3;
export const CTCSS = [670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188, 1230, 1273,
  1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899, 1928,
  1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541];
export function stepTone(dhz, by) {
  const i = CTCSS.indexOf(dhz);
  return CTCSS[Math.max(0, Math.min(CTCSS.length - 1, (i < 0 ? 13 : i) + by))];       // unknown: from 103.5
}
export const toneMode = (r) => (r.tsql_on ? 'TSQL' : r.tone_on ? 'TONE' : 'OFF');

// -- power: what powers it, and a watt of the power setting ------------------------------
// The IC-705's BP-272 is 7.4 V (8.4 full), an external supply 13.8 V +/- 15 %: 10 V tells them apart.
export const supply = (vd) => (Number.isFinite(vd) && vd > 0 ? (vd < 10 ? 'battery' : 'external') : null);
// RF POWER in watts: the model's full power on the dial's band (cat.json watts), halved on a battery
// (the IC-705's BP-272); null off its bands or with no table, and the panel says percent.
export function watts(rfPower, vd, bands, hz) {
  const b = (bands || []).find(([lo, hi]) => hz >= lo * 1e6 && hz <= hi * 1e6);
  if (!b) return null;
  return Math.round((rfPower || 0) * b[2] * (supply(vd) === 'battery' ? 0.5 : 1) * 10) / 10;
}
export const GAIN_DB = 6;                      // its USB audio comes at half level
// The audio's strength for its one strip: the player's level, -60..-27 dB as 0..1 (SIGINT's audio lamps' scale).
export const LEVEL_FLOOR_DB = -60, LEVEL_CEIL_DB = -27;
export const audioLevel = (db) => (Number.isFinite(db) ? Math.max(0, Math.min(1, (db - LEVEL_FLOOR_DB) / (LEVEL_CEIL_DB - LEVEL_FLOOR_DB))) : 0);

// -- transmit: TX TIME against safety's 180 s warning -----------------------------------
export const TX_LAMPS = 20, TX_WARN_S = 180;
export const txLamps = (secs) => Math.max(0, Math.min(TX_LAMPS, Math.ceil((secs || 0) / (TX_WARN_S / TX_LAMPS))));
export const txZone = (i) => (i < 13 ? 'g' : i < 19 ? 'a' : 'r');

// -- its GPS (the IC-705's, by its device name) -------------------------------------------
export const RADIO_GPS = '/dev/oasis-cat-gps';
// From gps.fix's each: a fix ACTIVE, none SEARCHING, nothing sent or not there OFF.
export function gpsState(fix) {
  const v = fix && fix.each ? fix.each[RADIO_GPS] : undefined;
  if (v === '3d' || v === '2d') return 'active';
  return v === 'none' ? 'searching' : 'off';
}

// -- who holds it --------------------------------------------------------------------------
/** {who: free|winlink|gateway|satellites, tune, mode}: what is locked and by whom. The gateway
 *  in a session keeps the dial on its frequency; Winlink connected holds FM-D (mode, data,
 *  filters); satellites listening holds both, the Doppler tracker tuning. */
export function holder(r) {
  const busy = !!(r && r.gateway && r.gateway.busy), held = !!(r && r.held);
  if (r && r.held_by === 'satellites') return { who: 'satellites', tune: true, mode: true };
  return { who: busy ? 'gateway' : held ? 'winlink' : 'free', tune: busy, mode: held };
}

/** The radio's word in its box: audio_only, stopped, nodevice, noanswer, active, waiting.
 *  Held by Winlink is still ACTIVE: the hold is HELD BY's word (the maintainer). */
export function state(radio, svc, link) {
  if (!hasCat(radio)) return 'audio_only';
  if (!svc || svc.state === 'no_device' || svc.present === false) return 'nodevice';
  if (svc.running === false || svc.state === 'stopped') return 'stopped';
  if (!link || link.answering == null) return 'waiting';
  if (link.answering === false) return 'noanswer';
  return 'active';
}

// -- the memories --------------------------------------------------------------------------
export const MATCH_HZ = 1000;
export const at = (list, hz) => (list || []).find((m) => Math.abs(m.f - hz) < MATCH_HZ) || null;
/** The list with the dial stored (one memory per frequency: the same frequency is replaced). */
export function store(list, entry) {
  const rest = (list || []).filter((m) => Math.abs(m.f - entry.f) >= MATCH_HZ);
  return [...rest, entry].sort((a, b) => a.f - b.f);
}
export const remove = (list, hz) => (list || []).filter((m) => Math.abs(m.f - hz) >= MATCH_HZ);
export function matches(m, q) {
  const s = String(q || '').trim().toLowerCase();
  return !s || mhz(m.f).includes(s) || String(m.name || '').toLowerCase().includes(s);
}
export const repWord = (shift, offset) => (shift === '+' || shift === '-' ? `${shift}${mhz(offset || 0)}` : null);

/** The PTT box: TX red, RX green, and "—" uncoloured while the radio is not answering
 *  (absent, stopped): its last RX was not a reading. [text key, class]. */
export function pttView(answering, ptt) {
  if (!answering) return ['cat.radio.ptt_unknown', ''];
  return ptt ? ['cat.radio.tx', 'down'] : ['cat.radio.rx', 'up'];
}

/** The radio shown: the chosen one while it is there, else the first that is, else the first. */
export function pick(radios, sel, absent) {
  const here = radios.filter((r) => !absent(r));
  return (here.find((r) => r.device === sel) || here[0] || radios[0] || {}).device || null;
}

/** The port of this radio Winlink (or its gateway) is connected to: {device, port}, or null. */
export function winlinkFeed(services, device) {
  const s = (services || []).find((x) => (x.id === 'winlink' || x.id === 'winlink-gw') && x.feeder && x.feeder.device === device);
  return s ? { device, port: s.feeder.port } : null;
}

// RX GAIN in dB: a sound card's step and the catalogue's [dB at 0, dB per step] (a CM108: -12 + n).
export function gainDb(step, db) {
  if (!Number.isFinite(step) || !Array.isArray(db)) return null;
  const v = db[0] + step * db[1];
  return `${v > 0 ? '+' : ''}${Math.round(v * 10) / 10}`;
}

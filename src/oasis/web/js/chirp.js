// chirp.js: a CHIRP frequency plan, read and written (core: a file format, as adif.js).
// `Frequency` is the receive frequency; Duplex and Offset give the transmit side
// ("split": Offset is the literal TX frequency); only `Tone` says whether a tone is
// used (rToneFreq and cToneFreq hold 88.5 on every row). RADIO reads and writes it;
// SIGINT and the ICS forms still carry their own copies of the reader. Pure: the words
// come from the caller (texts.js's t), so it runs under node --test.

// Quoted fields with embedded commas and "" escapes: CHIRP writes them for a Name or
// Comment holding a comma.
export function parseCSVLine(line) {
  const cols = [];
  let cur = '', inQ = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i++; } else inQ = !inQ;
    } else if (c === ',' && !inQ) { cols.push(cur); cur = ''; } else cur += c;
  }
  cols.push(cur);
  return cols;
}

const REQUIRED = ['Location', 'Name', 'Frequency', 'Duplex', 'Offset', 'Tone', 'rToneFreq', 'cToneFreq', 'Mode'];

/** {channels: [...]} or {error}: never a silent empty list ("nothing in it" and "not a
 *  CHIRP file" must read differently). tr: the words (texts.js's t). */
export function parse(text, tr = (key) => key) {
  if (typeof text !== 'string' || !text.length) return { error: tr('chirp.empty') };
  if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);        // a UTF-8 BOM would poison the first header
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return { error: tr('chirp.empty') };
  const hdr = parseCSVLine(lines[0]).map((h) => h.trim());
  const missing = REQUIRED.filter((r) => !hdr.includes(r));
  if (missing.length) return { error: tr('chirp.missing_columns', { columns: missing.join(', ') }) };
  const idx = Object.fromEntries(hdr.map((h, i) => [h, i]));
  const at = (cols, name, d = '') => (cols[idx[name]] === undefined ? d : cols[idx[name]]).trim();
  const channels = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = parseCSVLine(lines[i]);
    const name = at(cols, 'Name');
    if (!name) continue;                                             // CHIRP pads plans with blank rows
    channels.push({ location: at(cols, 'Location'), name, frequency: at(cols, 'Frequency'), duplex: at(cols, 'Duplex'),
      offset: at(cols, 'Offset', '0'), tone: at(cols, 'Tone'), rToneFreq: at(cols, 'rToneFreq'),
      cToneFreq: at(cols, 'cToneFreq'), mode: at(cols, 'Mode'), comment: at(cols, 'Comment') });
  }
  if (!channels.length) return { error: tr('chirp.no_channels') };
  return { channels };
}

// The radios' modes from CHIRP's (NFM is FM on a radio; a digital mode not known here is FM).
const MODES = { FM: 'FM', NFM: 'FM', WFM: 'WFM', AM: 'AM', USB: 'USB', LSB: 'LSB', CW: 'CW', RTTY: 'RTTY', DV: 'DV' };
const CTCSS = new Set([670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188,
  1230, 1273, 1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899,
  1928, 1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541]);
const NAME_MAX = 40;
const LOCATION_MAX = 9999;

/** A radio's memories from a plan's channels: {f, mode, name, shift, offset, tone_mode, tone, ch}
 *  (offset Hz, tone in tenths of a hertz, ch CHIRP's Location when it has one); a row that has
 *  no frequency is skipped. */
export function toMemories(channels) {
  const out = [];
  for (const ch of channels || []) {
    const mhz = parseFloat(ch.frequency);
    if (!Number.isFinite(mhz) || mhz <= 0) continue;
    const dup = String(ch.duplex || '').trim();
    const shift = dup === '+' || dup === '-' ? dup : 'S';             // "split" and "off" are not a shift
    const offset = shift === 'S' ? 0 : Math.round(Math.abs(parseFloat(ch.offset) || 0) * 1e6);
    const kind = String(ch.tone || '').trim().toUpperCase();
    const hz = kind === 'TONE' ? parseFloat(ch.rToneFreq) : kind === 'TSQL' ? parseFloat(ch.cToneFreq) : NaN;
    const dhz = Math.round(hz * 10);
    const toned = (kind === 'TONE' || kind === 'TSQL') && CTCSS.has(dhz);   // DTCS and the rest: no tone here
    const loc = parseInt(ch.location, 10);                             // CHIRP's Location: the channel's number on the radio
    out.push({ f: Math.round(mhz * 1e6), mode: MODES[String(ch.mode || '').toUpperCase()] || 'FM',
      name: String(ch.name || '').slice(0, NAME_MAX), shift, offset, tone_mode: toned ? kind : 'OFF', tone: toned ? dhz : 1000,
      ...(Number.isInteger(loc) && loc >= 0 && loc <= LOCATION_MAX ? { ch: loc } : {}) });
  }
  return out;
}

const HEADER = ['Location', 'Name', 'Frequency', 'Duplex', 'Offset', 'Tone', 'rToneFreq', 'cToneFreq', 'DtcsCode',
  'DtcsPolarity', 'Mode', 'TStep', 'Skip', 'Comment', 'URCALL', 'RPT1CALL', 'RPT2CALL'];
const quote = (v) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);

/** A CHIRP plan of a radio's memories, CHIRP's own columns: each at its Location, else its place from 0. */
export function exportCsv(memories) {
  const rows = (memories || []).map((m, i) => {
    const tone = m.tone_mode === 'TONE' ? 'Tone' : m.tone_mode === 'TSQL' ? 'TSQL' : '';
    const hz = ((m.tone || 885) / 10).toFixed(1);
    return [String(Number.isInteger(m.ch) ? m.ch : i), m.name || '', (m.f / 1e6).toFixed(6), m.shift === '+' || m.shift === '-' ? m.shift : '',
      ((m.offset || 0) / 1e6).toFixed(6), tone, m.tone_mode === 'TONE' ? hz : '88.5', m.tone_mode === 'TSQL' ? hz : '88.5',
      '023', 'NN', m.mode === 'WFM' ? 'WFM' : m.mode || 'FM', '5.00', '', '', '', '', ''].map(quote).join(',');
  });
  return `${HEADER.join(',')}\n${rows.join('\n')}${rows.length ? '\n' : ''}`;
}

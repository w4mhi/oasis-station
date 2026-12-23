// Radio cards: what the index and the card page share. The CSV is transposed:
// rows are operations, columns are radios. Three metadata rows (Brand, Color,
// FormFactor) describe each radio; every other row is an operation.
//
// The CSV comes from /api/radio-cards/csv: the operator's own copy when there is
// one (data/user/radio-cards/), otherwise the one shipped with oasis.

export const METADATA_KEYS = ['Brand', 'Color', 'FormFactor'];
const TAG_OPS = ['Dual Watch', 'GPS/APRS', 'Bluetooth'];
const TXPOWER_OP = 'TX Power';

// Brand -> accent: the colour tokens live in cards.css (--brand-<make>), with
// the station accent as the fallback for a make with no colour of its own. A
// Color row, when present, still wins.
export function brandAccent(brand) {
  const key = (brand || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-');
  return key ? `var(--brand-${key}, var(--accent))` : 'var(--accent)';
}

// N/A ("the radio cannot do it") and TBD ("not established yet") are not
// content: the summary never lists them as features. A cell the radio cannot
// do is "N/A" and nothing else (the UV-9G read "GPS/APRS" from "- no GPS
// receiver", 2026-10-09).
export function isPresent(v) {
  const s = (v || '').trim();
  return Boolean(s) && !/^N\/A\b/i.test(s) && s.toUpperCase() !== 'TBD' && s !== '—';
}

const FREQ_MAP = [
  { min: 1.8, max: 30, label: 'HF' },
  { min: 50, max: 54, label: '6m' },
  { min: 70, max: 70.5, label: '4m' },
  { min: 144, max: 148, label: '2m' },
  { min: 222, max: 226, label: '1.25m' },
  { min: 420, max: 450, label: '70cm' },
  { min: 902, max: 928, label: '33cm' },
  { min: 1240, max: 1300, label: '23cm' },
];
const BAND_NAME_RES = [
  { re: /\b(HF|160m|80m|60m|40m|30m|20m|17m|15m|12m|10m)\b/i, label: 'HF' },
  { re: /\b6m\b/i, label: '6m' },
  { re: /\b4m\b/i, label: '4m' },
  { re: /\b2m\b/i, label: '2m' },
  { re: /\b1\.25m\b/i, label: '1.25m' },
  { re: /\b70cm\b/i, label: '70cm' },
  { re: /\b33cm\b/i, label: '33cm' },
  { re: /\b23cm\b/i, label: '23cm' },
];
const BAND_ORDER = ['HF', '6m', '4m', '2m', '1.25m', '70cm', '33cm', '23cm'];

// A run of numbers ending in MHz ("1.8, 3.5 and 50-54 MHz"): every one is read.
const MHZ_RUN = /((?:\d+(?:\.\d+)?\s*(?:,|\/|-|–|and)\s*)*\d+(?:\.\d+)?)\s*mhz/gi;

function freqToLabel(mhz) {
  const f = parseFloat(mhz);
  const hit = FREQ_MAP.find((b) => f >= b.min && f <= b.max);
  return hit ? hit.label : null;
}

function scanBands(text, seen) {
  BAND_NAME_RES.forEach((b) => { if (b.re.test(text)) seen.add(b.label); });
  for (const run of text.matchAll(MHZ_RUN)) {
    for (const n of run[1].match(/\d+(?:\.\d+)?/g)) {
      const lbl = freqToLabel(n);
      if (lbl) seen.add(lbl);
    }
  }
}

function addSlashList(list, seen) {
  list.split('/').forEach((n) => { const l = freqToLabel(n); if (l) seen.add(l); });
}

// The transmit bands as a compact string, e.g. "2m/70cm" or "HF/6m/2m/70cm".
// TX sections ("TX [bands] (MHz)") are read first; without them the whole cell
// is scanned for "144/430 MHz" or named bands.
export function parseBand(bandOp) {
  if (!isPresent(bandOp)) return '';
  const seen = new Set();
  const txRe = /TX\s*\[([^\]]*)\]([^;]*)/gi;
  let m;
  let hasTx = false;
  while ((m = txRe.exec(bandOp)) !== null) {
    hasTx = true;
    scanBands(m[1], seen);
    const paren = m[2].match(/\((\d[^)]+)\)/);
    if (paren) {
      if (/^[\d/]+$/.test(paren[1])) addSlashList(paren[1], seen);
      else scanBands(paren[1], seen);
    }
  }
  if (!hasTx) {
    const slash = bandOp.match(/(\d+(?:\/\d+)+)\s*mhz/i);
    if (slash) addSlashList(slash[1], seen);
    else scanBands(bandOp, seen);
  }
  return BAND_ORDER.filter((b) => seen.has(b)).join('/');
}

// FormFactor · bands · digital modes · max TX power · feature tags.
export function subtitle(meta, data) {
  const parts = [];
  if (meta.FormFactor) parts.push(meta.FormFactor);
  const band = parseBand(data['Band Operation']);
  if (band) parts.push(band);
  if (isPresent(data['Digital Modes'])) parts.push(data['Digital Modes'].trim());
  const tx = (data[TXPOWER_OP] || '').match(/(\d+(?:\.\d+)?)\s*W/i);
  if (tx) parts.push(`${tx[1]}W`);
  TAG_OPS.forEach((op) => { if (isPresent(data[op])) parts.push(op); });
  return parts.join(' · ');
}

// CSV with quoted fields that may hold commas and newlines.
export function parseCSV(text) {
  const rows = [];
  const src = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  let cur = '';
  let inQ = false;
  let fields = [];
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (inQ) {
      if (c === '"' && src[i + 1] === '"') { cur += '"'; i++; } else if (c === '"') inQ = false; else cur += c;
    } else if (c === '"') inQ = true;
    else if (c === ',') { fields.push(cur); cur = ''; } else if (c === '\n') {
      fields.push(cur);
      cur = '';
      if (fields.some((f) => f.trim())) rows.push(fields);
      fields = [];
    } else cur += c;
  }
  fields.push(cur);
  if (fields.some((f) => f.trim())) rows.push(fields);
  return rows;
}

export function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// One radio's metadata and operations, by column index.
export function radioColumn(rows, col) {
  const meta = Object.create(null);
  const data = Object.create(null);
  for (const row of rows.slice(1)) {
    const op = (row[0] || '').trim();
    if (!op) continue;
    const v = (row[col] || '').trim();
    if (METADATA_KEYS.includes(op)) meta[op] = v; else data[op] = v;
  }
  return { meta, data };
}

export async function loadRows() {
  const res = await fetch('/api/radio-cards/csv', { cache: 'no-cache' });
  const text = await res.text();
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return parseCSV(text);
}

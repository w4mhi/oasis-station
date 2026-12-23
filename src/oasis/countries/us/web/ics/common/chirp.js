// A CHIRP frequency plan, read for the ICS-205. Pure: imports under node --test.
// CHIRP's Frequency is what the radio RECEIVES; transmitMHz() derives the other side.

// Quoted fields with embedded commas and "" escapes: CHIRP writes them for
// any Name or Comment containing a comma, which repeater names do.
export function parseCSVLine(line) {
  const cols = [];
  let cur = '', inQ = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i++; }
      else inQ = !inQ;
    } else if (c === ',' && !inQ) { cols.push(cur); cur = ''; }
    else cur += c;
  }
  cols.push(cur);
  return cols;
}

const REQUIRED = ['Location', 'Name', 'Frequency', 'Duplex', 'Offset',
  'Tone', 'rToneFreq', 'cToneFreq', 'Mode'];

// { channels: [...] } or { error: 'why' }. An ERROR, never a thrown string and
// never a silent empty list: "nothing imported" and "that was not a CHIRP
// file" look identical to an operator, and only one of them is worth acting on.
export function parse(text) {
  if (typeof text !== 'string' || !text.length) return { error: 'Empty file' };
  // Some CHIRP builds emit a UTF-8 BOM, which would otherwise poison the very
  // first header name and make every column look missing.
  if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return { error: 'Empty file' };
  const hdr = parseCSVLine(lines[0]).map((h) => h.trim());
  const missing = REQUIRED.filter((r) => hdr.indexOf(r) < 0);
  if (missing.length) {
    return { error: `Not a CHIRP file: missing columns ${missing.join(', ')}` };
  }
  const idx = {};
  hdr.forEach((h, i) => { idx[h] = i; });
  const at = (cols, name, dflt) => (cols[idx[name]] === undefined ? (dflt || '') : cols[idx[name]]).trim();
  const channels = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = parseCSVLine(lines[i]);
    const name = at(cols, 'Name');
    if (!name) continue;                 // CHIRP pads plans with blank rows
    channels.push({
      location: at(cols, 'Location'), name,
      frequency: at(cols, 'Frequency'), duplex: at(cols, 'Duplex'),
      offset: at(cols, 'Offset', '0'), tone: at(cols, 'Tone'),
      rToneFreq: at(cols, 'rToneFreq'), cToneFreq: at(cols, 'cToneFreq'),
      // CHIRP writes either spelling, by version; a plan may have neither.
      dtcsCode: at(cols, 'DtcsCode') || at(cols, 'DTCS Code'),
      dtcsPolarity: at(cols, 'DtcsPolarity') || at(cols, 'DTCS Pol'),
      chirpMode: at(cols, 'Mode'), comment: at(cols, 'Comment'),
    });
  }
  if (!channels.length) return { error: 'No named channels in that file' };
  return { channels };
}

/** The transmit frequency in MHz as text, '' for a channel that does not transmit. */
export function transmitMHz(ch) {
  const f = parseFloat(ch.frequency);
  const o = parseFloat(ch.offset);
  if (!Number.isFinite(f) || ch.duplex === 'off') return '';
  if (ch.duplex === 'split') return Number.isFinite(o) ? o.toFixed(4) : '';
  const shift = ch.duplex === '+' ? o || 0 : ch.duplex === '-' ? -(o || 0) : 0;
  return (f + shift).toFixed(4);
}

/** { tx, rx }: the tone (or DCS code) sent and the one listened for, '' for none. The Tone
 *  column decides: CHIRP keeps rToneFreq and cToneFreq on every row, used or not. */
export function tones(ch) {
  const pol = (ch.dtcsPolarity || 'NN').toUpperCase();          // transmit, then receive
  const dcs = (p) => (ch.dtcsCode ? `D${ch.dtcsCode.padStart(3, '0')}${p === 'R' ? 'I' : 'N'}` : '');
  if (ch.tone === 'Tone') return { tx: ch.rToneFreq, rx: '' };
  if (ch.tone === 'TSQL') return { tx: ch.cToneFreq, rx: ch.cToneFreq };
  if (ch.tone === 'DTCS') return { tx: dcs(pol[0]), rx: dcs(pol[1]) };
  return { tx: '', rx: '' };                                    // none, or Cross: typed by hand
}

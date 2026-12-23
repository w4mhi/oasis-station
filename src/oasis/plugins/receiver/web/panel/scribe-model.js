// What MONITOR's SCRIBE card says (decided 2026-10-22, the mock-up's D): pure, for a test.
// A line's text marks ~unsure~ words (Whistle's), ^corrected^ ones and the glossary's
// (=Term|heard=, "_" for spaces: scribe_glossary.py); its callsigns come found by
// oasis-scribe (scribe_words.py), as the station's words say.

const GLOSS = /^=([^=|]+)\|([^=]*)=(.*)$/;

export const plain = (text) => String(text || '').replace(/=([^=|]+)\|[^=]*=/g, (_, t) => t.replace(/_/g, ' '))
  .replace(/[~^]/g, '');

/** The words of a line: [{word, unsure, fixed, heard?}] (punctuation kept on the word);
 *  a glossary word has heard, what Whistle wrote. */
export function words(text) {
  return String(text || '').split(/\s+/).filter(Boolean).map((tok) => {
    const g = GLOSS.exec(tok);
    if (g) return { word: g[1].replace(/_/g, ' ') + g[3], unsure: false, fixed: false, heard: g[2].replace(/_/g, ' ') };
    if (/^~.*~$/.test(tok)) return { word: tok.slice(1, -1), unsure: true, fixed: false };
    if (/^\^.*\^$/.test(tok)) return { word: tok.slice(1, -1), unsure: false, fixed: true };
    return { word: tok, unsure: false, fixed: false };
  });
}

/** A typed word that is a callsign, upper case, or ''. */
export const callOf = (w) => (/^[A-Z]{1,2}\d[A-Z]{1,4}$/i.test(String(w || '').trim()) ? String(w).trim().toUpperCase() : '');

/** A licence lookup's answer (a country pack's /api/lookup) as the pop-up's line:
 *  {key, vars}; a station with no database says so (decided 2026-10-23). */
export function licence(call, status, answer) {
  if (status !== 200 || !answer || !answer.ok) return { key: 'receiver.scribe.licence_nodb', vars: {} };
  if (!answer.found) return { key: 'receiver.scribe.licence_none', vars: { call } };
  const r = answer.result || {};
  const place = [r.city, r.state].filter(Boolean).join(', ');
  return { key: 'receiver.scribe.licence_found', vars: { call, who: [r.name, place].filter(Boolean).join(' · '),
                                                         src: answer.source || '' } };
}

function dist(a, b) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
  }
  return d[a.length][b.length];
}

/** Phonetics a heard word may have been, from the station's words (oasis-scribe's
 *  hello: {phonetics, heard_as}, configuration/receiver/scribe-words.json): the
 *  sound-alike first, at most 4. */
export function suggest(word, words) {
  const w = String(word || '').toLowerCase().replace(/[^a-z]/g, '');
  if (!w || !words) return [];
  const score = (p) => {
    const q = p.toLowerCase().replace('-', '');
    if (q.length >= 4 && w.includes(q.slice(0, 4))) return 0.3;          // "rectangle" holds "tang"
    return dist(w, q) / Math.max(w.length, q.length);
  };
  const near = (words.phonetics || []).map((p) => [p, score(p)]).filter(([, d]) => d <= 0.55)
    .sort((x, y) => x[1] - y[1]).map(([p]) => p);
  return [...new Set([(words.heard_as || {})[w], ...near].filter(Boolean))].slice(0, 4);
}

/** 12.4 -> '12.4 s', 134 -> '2:14'. */
export const dur = (s) => {
  const n = Number(s) || 0;
  return n >= 60 ? `${Math.floor(n / 60)}:${String(Math.round(n % 60)).padStart(2, '0')}` : `${n.toFixed(1)} s`;
};

/** The window's state word: off, paused (not here: DMR), hearing (an over going on: first,
 *  the ear never waits for Whistle), writing (an ended over still with Whistle), listening. */
export function state(on, writing, hearing, transcribing = false) {
  if (!on) return 'off';
  if (!writing) return 'paused';
  if (hearing) return 'hearing';
  return transcribing ? 'writing' : 'listening';
}

/** Lines newest first, a growing one in place of its finished self (same id). */
export function merged(lines, growing) {
  const byId = new Map(lines.map((l) => [l.id, l]));
  (growing || []).forEach((g) => { if (!byId.has(g.id)) byId.set(g.id, { ...g, more: true }); });
  return [...byId.values()].sort((a, b) => (a.id < b.id ? 1 : -1));
}

// Numbers, spelled callsigns and clock times as Romanian words, for a Romanian
// voice (words-en.js is the English one). A number agrees with what it counts:
// "doi kilometri", "două minute", "douăzeci și una de mile"; number(n, noun)
// takes the noun's name (NOUNS), masculine without one. From 20 a counted noun
// takes "de" ("treizeci de minute"): counted() adds it, for a sentence whose
// text has no plural forms of its own.

// What is counted, by its gender: m, f, or n (neuter: "un grad", "două grade").
export const NOUNS = { km: 'm', mi: 'f', minutes: 'f', degrees: 'n' };

const ONES = ['zero', 'unu', 'doi', 'trei', 'patru', 'cinci', 'șase', 'șapte', 'opt', 'nouă', 'zece',
  'unsprezece', 'doisprezece', 'treisprezece', 'paisprezece', 'cincisprezece', 'șaisprezece', 'șaptesprezece',
  'optsprezece', 'nouăsprezece'];
const TENS = ['', '', 'douăzeci', 'treizeci', 'patruzeci', 'cincizeci', 'șaizeci', 'șaptezeci', 'optzeci', 'nouăzeci'];

// 1, 2 and 12 by gender; a lone 1 before its noun is "un" / "o", at the end of a number "unu" / "una".
function small(n, g, lone) {
  if (n === 1) return g === 'f' ? (lone ? 'o' : 'una') : (lone ? 'un' : 'unu');
  if (n === 2) return g === 'm' ? 'doi' : 'două';
  if (n === 12) return g === 'm' ? 'doisprezece' : 'douăsprezece';
  return ONES[n];
}

function words(n, g, lone) {
  if (n < 20) return small(n, g, lone);
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? ` și ${small(n % 10, g, false)}` : '');
  if (n < 1000) {
    const h = Math.floor(n / 100);
    return `${h === 1 ? 'o sută' : `${small(h, 'f', false)} sute`}${n % 100 ? ` ${words(n % 100, g, false)}` : ''}`;
  }
  const k = Math.floor(n / 1000);
  const thousands = k === 1 ? 'o mie' : `${words(k, 'f', false)}${needsDe(k) ? ' de' : ''} mii`;
  return `${thousands}${n % 1000 ? ` ${words(n % 1000, g, false)}` : ''}`;
}

/** Whether a noun counted by n takes "de": 20 and up, by the last two digits (101 to 119 do not). */
export function needsDe(n) {
  const r = n % 100;
  return n >= 20 && (r === 0 || r >= 20);
}

export const number = (n, noun) => words(n, NOUNS[noun] || 'm', true);
export const counted = (n, noun) => `${number(n, noun)}${needsDe(n) ? ' de' : ''}`;

// A callsign or a grid, character by character: letters as they are, digits as
// words, the dash of an SSID said; anything else is left out.
export function spell(text) {
  return [...String(text).toUpperCase()].map((ch) => (/[A-Z]/.test(ch) ? ch : /\d/.test(ch) ? ONES[Number(ch)] : ch === '-' ? 'liniuță' : ''))
    .filter(Boolean).join(' ');
}

// The hour as it is said after "ora": unu, două, douăsprezece, douăzeci și două.
const hour = (n) => words(n, 'f', false).replace(/una$/, 'unu');

/** 18:00 "optsprezece", 18:30 "optsprezece și treizeci", 00:05 "zero și cinci". */
export function clock(h, m) {
  return m === 0 ? hour(h) : `${hour(h)} și ${hour(m)}`;
}

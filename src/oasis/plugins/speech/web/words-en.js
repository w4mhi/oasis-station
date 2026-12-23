// Numbers, spelled callsigns and clock times as English words for the voice: Piper reads "18:00" as
// "eighteen colon zero zero". 18:00 "eighteen hundred", 01:00 "oh one
// hundred", 00:00 "midnight", 00:30 "zero zero thirty", 05:45 "oh five
// forty-five". The voice's language, not the station's: one file per voice language.

const ONES = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
  'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'];
const TENS = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];

/** noun: what is counted (words-ro.js agrees with it; English does not). */
export function number(n) {
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? `-${ONES[n % 10]}` : '');
  if (n < 1000) return `${ONES[Math.floor(n / 100)]} hundred${n % 100 ? ` and ${number(n % 100)}` : ''}`;
  return `${number(Math.floor(n / 1000))} thousand${n % 1000 ? ` ${number(n % 1000)}` : ''}`;
}

/** A number before the noun it counts: English adds nothing (Romanian adds "de" from 20). */
export const counted = (n) => number(n);

// A callsign or a grid, character by character: letters as they are, digits as
// words, the dash of an SSID said; anything else is left out.
export function spell(text) {
  return [...String(text).toUpperCase()].map((ch) => (/[A-Z]/.test(ch) ? ch : /\d/.test(ch) ? ONES[Number(ch)] : ch === '-' ? 'dash' : ''))
    .filter(Boolean).join(' ');
}

const two = (n) => (n < 10 ? `oh ${ONES[n]}` : number(n));

export function clock(h, m) {
  if (h === 0 && m === 0) return 'midnight';
  const hh = h === 0 ? 'zero zero' : two(h);
  return m === 0 ? `${hh} hundred` : `${hh} ${two(m)}`;
}

// A message as its language file writes it, into the player's parts. Words are
// spoken; three tags are sounds: <morse hz=620>VVV</morse> (hz optional),
// <chime/>, <pause ms=1000/>. Any other tag is dropped, never read aloud.

const TAG = /<(\/?)([a-z]+)((?:\s+[a-z]+=[\w.]+)*)\s*(\/?)>/g;
const DEFAULT_HZ = 620;
const DEFAULT_PAUSE_MS = 500;

function attrs(text) {
  const out = {};
  String(text || '').trim().split(/\s+/).filter(Boolean).forEach((pair) => {
    const [k, v] = pair.split('=');
    out[k] = v;
  });
  return out;
}

/** [{text} | {tone, args} | {pause}], in order; nothing for an empty message. */
export function parse(message) {
  const parts = [];
  const words = (s) => { const text = s.replace(/\s+/g, ' ').trim(); if (text) parts.push({ text }); };
  let at = 0;
  let morse = null;                   // {hz, from} while inside <morse>
  for (const m of String(message || '').matchAll(TAG)) {
    const [whole, closing, name, rest] = m;
    const a = attrs(rest);
    if (morse) {
      if (closing && name === 'morse') {
        const text = message.slice(morse.from, m.index).trim();
        if (text) parts.push({ tone: 'morse', args: [text, morse.hz] });
        morse = null;
        at = m.index + whole.length;
      }
      continue;
    }
    words(message.slice(at, m.index));
    at = m.index + whole.length;
    if (closing) continue;
    if (name === 'morse') morse = { hz: Number(a.hz) || DEFAULT_HZ, from: at };
    else if (name === 'chime') parts.push({ tone: 'chime' });
    else if (name === 'pause') parts.push({ pause: Number(a.ms) || DEFAULT_PAUSE_MS });
  }
  if (!morse) words(String(message || '').slice(at));
  return parts;
}

/** A text with its {fields} filled; one the values do not have stays as written. */
export const fill = (text, vars = {}) => String(text).replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));

/** A rule's message for these values, each sentence under the rule's cache tag.
 *  rule.text: the station's own words for it (Setup), in place of the language key's. */
export function partsOf(rule, say, vars = {}) {
  return parse(rule.text ? fill(rule.text, vars) : say(rule.say, vars)).map((p) => (p.text && rule.tag ? { ...p, tag: rule.tag } : p));
}

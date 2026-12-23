// The System Health tile's face, for every screen that shows it (the dashboard's
// tile, layout/safety.js; the kiosk's card 2). Pure: what it says and its colour,
// from oasis-safety's safety.status and the battery's face (battery-model.js).
// The words are said by the caller with guardian.js's reading().

import { armedKey, trippedKey } from '../js/safety-words.js';

/** {state, tone, says: [{key, reason, value, n}], cancel, mark, line}
 *  d: safety.status's data, or null before any report; bf: battery-model face(). */
export function health(d, bf, left = null) {
  const s = d || {};
  const says = [];
  let tone = '';
  if (s.mode === 'armed') {
    tone = 'armed';
    says.push({ key: armedKey(s.reason), reason: s.reason, value: s.value, n: left ?? s.seconds_left ?? 0 });
  } else if (s.mode === 'cooldown') {
    tone = 'armed';
    says.push({ key: 'safety.cooldown', reason: s.reason, value: s.value });
  } else if (s.mode === 'tripped') {
    tone = 'tripped';
    says.push({ key: trippedKey(s.reason, s.hard), reason: s.reason, value: s.value });
  } else if (bf.word) {
    tone = bf.card === 'down' ? 'tripped' : 'warn';               // BATTERY LOW / CRITICAL
    says.push({ key: bf.word });
  } else if ((s.warnings || []).length) {
    tone = 'warn';
    s.warnings.forEach((w) => says.push({ key: 'safety.warning', reason: w }));
  }
  if (!says.length && d) says.push({ key: 'safety.ok' });
  const warned = s.mode === 'armed' || s.mode === 'cooldown' || (s.warnings || []).length > 0 || bf.card === 'warn';
  const down = s.mode === 'tripped' || bf.card === 'down';
  return {
    state: !d && !bf.card ? null : down ? 'down' : warned ? 'warn' : 'up',
    tone, says,
    cancel: s.mode === 'armed',
    // The marker: the battery's, else how many warnings it holds (disk filling, undervoltage).
    mark: bf.mark || (d ? { lamps: null, key: 'layout.health.mark', vars: { n: (s.warnings || []).length } } : null),
    line: bf.line || 'layout.health.watching',
  };
}

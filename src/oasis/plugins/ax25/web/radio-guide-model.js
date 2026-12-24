// The RT-950's checklist, from the link's retained state (ax25.radio): what is
// right, what to change and in which of the radio's menus. Pure.

const OLDEST = [0, 9, 17];                              // the first Ferrite with Hybrid mode
const HEARD_S = 600;
export const older = (version) => {
  const v = String(version || '').replace(/^v/, '').split('.').map((n) => Number.parseInt(n, 10));
  if (v.length < 3 || v.some(Number.isNaN)) return false;
  const i = OLDEST.findIndex((n, k) => n !== v[k]);
  return i >= 0 && v[i] < OLDEST[i];
};
const mhz = (hz) => (hz / 1e6).toFixed(3);
const twoMetres = (s) => s && s.on && s.hz < 300e6;

// The head: one sentence on the mode. { key, tone, vars, retune }
export function head(d) {
  if (!d || !d.cable) return { key: 'ax25.guide.no_cable', tone: 'down' };
  if (d.mode === 'asking') return { key: 'ax25.guide.asking', tone: '' };
  if (d.mode === 'old') return { key: 'ax25.guide.old', tone: 'warn', vars: { version: d.version || '?' } };
  if (d.mode === 'kiss') return { key: d.kiss_seen ? 'ax25.guide.kiss_sure' : 'ax25.guide.kiss', tone: 'warn' };
  const vars = { mhz: d.hz ? mhz(d.hz) : '?' };
  if (d.by_hand) return { key: 'ax25.guide.by_hand', tone: 'warn', vars, retune: true };
  if (!d.sure) return { key: 'ax25.guide.tuning', tone: '', vars };
  return { key: d.owner === 'winlink' ? 'ax25.guide.winlink' : 'ax25.guide.aprs', tone: 'up', vars };
}

// The lines: [{ id, key, menu, tone, vars }]; tone up (right), warn (change it), or '' (OASIS cannot read it).
export function lines(d, now) {
  const on = !!(d && d.cable && d.mode === 'hybrid');
  const answers = on || !!(d && d.cable && d.mode === 'old');
  const slots = (on && d.slots) || {};
  const shared = ['A', 'B'].filter((n) => twoMetres(slots[n]));
  const c = slots.C || {};
  const recent = d && d.heard && now - d.heard < HEARD_S;
  return [
    { id: 'kiss', key: 'ax25.guide.line.kiss', menu: '0 5 3', tone: answers ? 'up' : d && d.cable && d.mode === 'kiss' ? 'warn' : '' },
    { id: 'version', key: 'ax25.guide.line.version', menu: '', tone: !answers || !d.version ? '' : d.mode === 'old' || older(d.version) ? 'warn' : 'up',
      value: answers ? d.version : null },
    { id: 'dry', key: 'ax25.guide.line.dry', menu: '0 8 8 5', tone: !on || d.dry == null ? '' : d.dry ? 'warn' : 'up' },
    { id: 'slots', key: 'ax25.guide.line.slots', menu: '', tone: !on || !slots.A ? '' : shared.length ? 'warn' : 'up',
      value: shared.length ? shared.map((n) => `${n} ${mhz(slots[n].hz)}`).join(', ') : null },
    { id: 'battery', key: 'ax25.guide.line.battery', menu: '', tone: !on || d.battery == null ? '' : d.battery < 20 ? 'warn' : 'up',
      value: on && d.battery != null ? `${d.battery} %` : null },
    { id: 'heard', key: 'ax25.guide.line.heard', menu: '', tone: recent ? 'up' : '', at: (d && d.heard) || null,
      value: c.dbm != null ? `${c.dbm} dBm` : null },
    { id: 'callsign', key: 'ax25.guide.line.callsign', menu: '0 8 6 1', tone: '' },
    { id: 'region', key: 'ax25.guide.line.region', menu: '0 9 4', tone: '' },
    { id: 'low_power', key: 'ax25.guide.line.low_power', menu: '0 7 7 2', tone: '' },
    { id: 'power', key: 'ax25.guide.line.power', menu: '0 5 6 3', tone: '' },
    { id: 'squelch', key: 'ax25.guide.line.squelch', menu: '1', tone: '' },
  ];
}

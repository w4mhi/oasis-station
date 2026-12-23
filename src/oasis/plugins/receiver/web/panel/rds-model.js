// What MONITOR's RDS line says (decided 2026-10-19, mock-up A): pure, for a test.
// Only on the FM broadcast band (and an NWR channel's alert); one line under the dial:
//   the programme type · the RadioText (2026-10-20: both hold still; a name scrolled word by
//   word through PS does not, so the name, RT+ and the rest are the tooltip's);
//   an alert in amber: PTY 31 (Alarm), from whichever station sent it (its frequency named), its
//   RadioText the message, wrapped, never cut (9A is not read: unused here, 2026-10-20);
//   RDS WHEN AVAILABLE (dim) on the band while nothing is decoded;
//   outside the band, nothing.
// Everything else the station sends goes to the tooltip.

export const FM_BAND = [87_500_000, 108_000_000];
export const NWR_BAND = [162_387_500, 162_562_500];          // 162.400..162.550 MHz, half a channel either side
const RBDS_COUNTRIES = new Set(['US', 'CA', 'MX']);          // North America: RBDS's programme types

export const inFm = (hz) => hz >= FM_BAND[0] && hz <= FM_BAND[1];
/** 100700000 -> '100.7' (two decimals at most: Europe's 50 kHz steps). */
export const mhz = (hz) => String(Number((hz / 1e6).toFixed(2)));
export const inNwr = (hz) => hz >= NWR_BAND[0] && hz <= NWR_BAND[1];
export const ptyTable = (country) => (RBDS_COUNTRIES.has(String(country || '').toUpperCase()) ? 'rbds' : 'rds');

/** {kind: 'none' | 'wait' | 'rds' | 'alert' | 'nwr', ...}: what the line shows. */
export function line({ hz, mode, rds, nwrAlert }) {
  if (inNwr(hz)) return nwrAlert ? { kind: 'nwr', alert: nwrAlert } : { kind: 'none' };
  if (!inFm(hz)) return { kind: 'none' };
  if (mode !== 'WFM' || !rds || rds.state !== 'decoding') return { kind: 'wait' };
  const text = rds.rt || '';
  if (rds.pty === 31) return { kind: 'alert', mhz: mhz(rds.from_hz || hz), text };
  return { kind: 'rds', pty: rds.pty ? rds.pty : null, text };          // PTY 0 is "none": not shown
}

/** A key that changes only when what the line shows changes: the DOM is touched then only. */
export const lineKey = (l) => JSON.stringify(l);

/** The newest NWR alert in force from WEATHER's records (traffic.nwr.<id>), or null. */
export function nwrInForce(records, nowS) {
  let best = null;
  for (const r of records) {
    if (!r || r.gone || r.informational) continue;
    if (r.expires != null && r.expires < nowS) continue;
    if (!best || (r.issued || 0) > (best.issued || 0)) best = r;
  }
  return best;
}

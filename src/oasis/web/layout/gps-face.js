// The GPS tile's face, as words to say and a state: one set of rules for every
// screen that shows the GPS (the dashboard's tile, layout/gps.js; the kiosk's
// TIME card). Pure: keys and values, no DOM, no texts.

const FIX_TEXT = { '3d': 'layout.gps.fix.3d', '2d': 'layout.gps.fix.2d', none: 'layout.gps.fix.none' };
// From old oasis docs/cockpit-colour.md: 3D green; 2D amber (a position and
// time, no altitude); NO FIX red (nothing the station can use: no position,
// no time for chrony), searching included; gpsd not answering red.
const FIX_STATE = { '3d': 'up', '2d': 'warn', none: 'down' };
// What syncs the clock, on the source line: a GPS green, the internet blue,
// running free amber, never set red.
const SYNC = { pps: ['ok', 'layout.gps.sync.pps'], gps: ['ok', 'layout.gps.sync.gps'], ntp: ['net', 'layout.gps.sync.ntp'],
  holdover: ['warn', 'layout.gps.sync.holdover'], none: ['crit', 'layout.gps.sync.none'] };
// Which receiver the card shows, by the device gpsd reads it on.
const IFACE = [[/^\/dev\/ttySC/, 'layout.gps.iface.draws'], [/^\/dev\/tty(ACM|USB)/, 'layout.gps.iface.usb'],
  [/^\/dev\/(serial0|ttyAMA|ttyS0)/, 'layout.gps.iface.l76x'], [/^\/dev\/oasis-cat-gps$/, 'layout.gps.iface.radio']];
export const iface = (path) => (IFACE.find(([rx]) => rx.test(path || '')) || [])[1];

/** {state, badge, iface, sync: [class, key] | null, mark: {key, vars} | null, fixed}
 *  f: gps.fix's data; installed: the gps plugin is; present: a gps- device is plugged in. */
export function face(f, installed, present) {
  f = f || {};
  let state = null;
  let badge = null;
  if (!installed) { state = 'absent'; badge = 'state.not_installed'; }
  else if (!present && !(f.receivers > 0)) { state = 'absent'; badge = 'state.no_device'; }
  else if (f.gpsd === false) { state = 'down'; badge = 'layout.gps.no_gpsd'; }
  else if (FIX_TEXT[f.fix]) { state = FIX_STATE[f.fix]; badge = FIX_TEXT[f.fix]; }
  else if (f.gpsd === true) { state = 'down'; badge = FIX_TEXT.none; }       // no receiver, or silent
  // A receiver gpsd has counts too: a radio's GPS is no gps- kind.
  const live = installed && (present || f.receivers > 0);
  const sats = live && f.sats_used != null && f.sats_seen != null;
  const hdop = live && f.hdop != null ? f.hdop.toFixed(1) : null;
  const mark = sats ? { key: hdop ? 'layout.gps.mark' : 'layout.gps.mark_sats', vars: { used: f.sats_used, seen: f.sats_seen, hdop } }
    : hdop ? { key: 'layout.gps.mark_hdop', vars: { hdop } } : null;
  return {
    state, badge, mark,
    iface: live ? iface(f.device) || null : null,
    sync: installed ? SYNC[f.time_source] || null : null,
    // The grid square it is in, while it has a position (2D or 3D).
    fixed: live && (f.fix === '3d' || f.fix === '2d') && f.lat != null && f.lon != null,
  };
}

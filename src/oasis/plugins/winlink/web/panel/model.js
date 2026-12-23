// WINLINK's pure half: what the panel takes from Pat's frame, and the log's lines.

export const MAX_LINES = 400;
export const MAX_FLASHES = 5;
const MAX_TEXT = 500;
const TYPES = ['oasis-winlink-console', 'oasis-winlink-mailbox', 'oasis-winlink-flash', 'oasis-winlink-state', 'oasis-winlink-session'];

// The message's data when it comes from Pat's origin and has the right shape, else null.
// Origin first: nothing from anywhere else is looked at.
export function accepts(ev, origin) {
  if (!ev || ev.origin !== origin) return null;
  const d = ev.data;
  if (!d || typeof d !== 'object' || !TYPES.includes(d.type)) return null;
  if (d.type === 'oasis-winlink-console') return typeof d.text === 'string' ? d : null;
  if (d.type === 'oasis-winlink-session') return d;
  if (d.type === 'oasis-winlink-flash' || d.type === 'oasis-winlink-state') {
    return typeof d.text === 'string' && d.text.length <= MAX_TEXT ? d : null;
  }
  return Number.isInteger(d.total) && Number.isInteger(d.unread) && d.total >= 0 && d.unread >= 0 ? d : null;
}

// Pat's console as lines: no blank lead or tail, the last MAX_LINES.
export function logLines(text) {
  const all = String(text || '').replace(/\s+$/, '').split('\n');
  while (all.length && all[0].trim() === '') all.shift();
  return all.length > MAX_LINES ? all.slice(all.length - MAX_LINES) : all;
}

// Pat's flashes as the STATUS card keeps them: the newest first, at most MAX_FLASHES.
export function flashes(list, text, at) {
  return [{ text, at }, ...(list || [])].slice(0, MAX_FLASHES);
}

/** The bar's path: [key, AX.25 port] from the winlink service row and the internet (true, false, null).
 *  The mode Winlink is in: the radio while one is connected, else telnet. */
export function pathKey(service, internet) {
  const port = service && service.chain ? service.chain.ax25_port : null;
  if (port) return ['winlink.path.radio', port];
  return [internet === false ? 'winlink.path.none' : 'winlink.path.telnet', null];
}

/** The radio Winlink is on, as STATION names it; null when it is not on a radio. */
export function radioOf(service, rows, feederName) {
  return service && service.feeder && service.chain ? feederName(rows || [], service.feeder) : null;
}

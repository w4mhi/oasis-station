// Where an APRS packet heard through a satellite says its sender is, and how
// far that is from the station. Pure. Three forms: plain (DDMM.mmN/DDDMM.mmW,
// after ! = / @, a timestamp first for / and @), compressed (base 91), and
// Mic-E (' and `: the latitude in the destination), the Kenwood handhelds'.

const KM_R = 6371;
const rad = (d) => (d * Math.PI) / 180;

function plain(s) {
  const m = /^(\d{2})([\d ]{2}\.[\d ]{2})([NS]).(\d{3})([\d ]{2}\.[\d ]{2})([EW])/.exec(s);
  if (!m) return null;
  const lat = (Number(m[1]) + Number(m[2].replace(/ /g, '0')) / 60) * (m[3] === 'S' ? -1 : 1);
  const lon = (Number(m[4]) + Number(m[5].replace(/ /g, '0')) / 60) * (m[6] === 'W' ? -1 : 1);
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { lat, lon } : null;
}

const b91 = (s) => [...s].reduce((v, c) => v * 91 + (c.charCodeAt(0) - 33), 0);

function compressed(s) {
  if (s.length < 10 || !/^[/\\A-Za-j]/.test(s)) return null;
  const body = s.slice(1, 9);
  if ([...body].some((c) => c.charCodeAt(0) < 33 || c.charCodeAt(0) > 123)) return null;
  return { lat: 90 - b91(body.slice(0, 4)) / 380926, lon: -180 + b91(body.slice(4, 8)) / 190463 };
}

function micE(dest, info) {
  const d = String(dest).split('-')[0];
  if (d.length !== 6 || info.length < 4) return null;
  const digit = (c) => {
    if (c >= '0' && c <= '9') return Number(c);
    if (c >= 'A' && c <= 'J') return c.charCodeAt(0) - 65;
    if (c >= 'P' && c <= 'Y') return c.charCodeAt(0) - 80;
    if (c === 'K' || c === 'L' || c === 'Z') return 0;
    return null;
  };
  const ds = [...d].map(digit);
  if (ds.some((x) => x === null)) return null;
  const north = d[3] >= 'P', plus100 = d[4] >= 'P', west = d[5] >= 'P';
  const lat = (ds[0] * 10 + ds[1] + (ds[2] * 10 + ds[3] + (ds[4] * 10 + ds[5]) / 100) / 60) * (north ? 1 : -1);
  let deg = info.charCodeAt(1) - 28 + (plus100 ? 100 : 0);
  if (deg >= 180 && deg <= 189) deg -= 80;
  else if (deg >= 190 && deg <= 199) deg -= 190;
  let min = info.charCodeAt(2) - 28;
  if (min >= 60) min -= 60;
  const hund = info.charCodeAt(3) - 28;
  const lon = (deg + (min + hund / 100) / 60) * (west ? -1 : 1);
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { lat, lon } : null;
}

/** {lat, lon} from a packet's destination and payload, or null. */
export function position(dest, payload) {
  const s = String(payload || '');
  const type = s[0];
  if (type === '`' || type === "'") return micE(dest, s);
  if (!'!=/@'.includes(type) || !type) return null;
  const rest = s.slice(type === '/' || type === '@' ? 8 : 1);
  return plain(rest) || compressed(rest);
}

/** Great-circle km. */
export function km(a, b) {
  const h = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lon - a.lon) / 2) ** 2;
  return 2 * KM_R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Degrees from north, a to b. */
export function bearing(a, b) {
  const y = Math.sin(rad(b.lon - a.lon)) * Math.cos(rad(b.lat));
  const x = Math.cos(rad(a.lat)) * Math.sin(rad(b.lat)) - Math.sin(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.cos(rad(b.lon - a.lon));
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

/** Whether a satellite digipeated it: a path entry with the H bit (*). */
export const digipeated = (path) => /\*/.test(String(path || ''));

/** The foot's counts: stations, packets, digipeated, farthest km (null without a position). */
export function counts(list, home) {
  const far = list.map((p) => (p.pos && home ? km(home, p.pos) : null)).filter((k) => k != null);
  return { stations: new Set(list.map((p) => p.src)).size, packets: list.length,
    digipeated: list.filter((p) => digipeated(p.path)).length, farthest: far.length ? Math.max(...far) : null };
}

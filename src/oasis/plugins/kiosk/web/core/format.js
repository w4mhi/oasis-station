// The kiosk's shared formatting: plain functions, no DOM, no bus (tested in Node).

export const two = (n) => String(n).padStart(2, '0');
export const hhmm = (d) => `${two(d.getHours())}:${two(d.getMinutes())}`;

/** A meter of `of` LEDs: the first n lit, `peak` (an index) outlined. */
export function leds(n, of = 10, peak = null) {
  return Array.from({ length: of }, (_, i) => ({ on: i < n, peak: i >= n && i === peak }));
}

export function ledsHtml(list, cls = 's') {
  return `<span class="leds">${list.map((l) => (l.on ? `<i class="${cls}"></i>` : l.peak ? '<i class="pk"></i>' : '<i></i>')).join('')}</span>`;
}

// Wi-Fi signal (spec card 2): high is good, the other way from the load meters.
export const signalLeds = (dbm) => Math.max(0, Math.min(5, Math.ceil((dbm + 90) / 8)));
export const signalState = (dbm) => (dbm >= -67 ? 'g' : dbm >= -75 ? 'a' : 'r');

const rad = (d) => (d * Math.PI) / 180;
export function distanceKm(lat1, lon1, lat2, lon2) {
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2
    + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(a));
}
export function bearing(lat1, lon1, lat2, lon2) {
  const y = Math.sin(rad(lon2 - lon1)) * Math.cos(rad(lat2));
  const x = Math.cos(rad(lat1)) * Math.sin(rad(lat2)) - Math.sin(rad(lat1)) * Math.cos(rad(lat2)) * Math.cos(rad(lon2 - lon1));
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}
const POINTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
export const compass = (deg) => POINTS[Math.round((((deg % 360) + 360) % 360) / 45) % 8];

export function ago(s) {
  if (s < 60) return { n: Math.max(0, Math.round(s)), unit: 's' };
  if (s < 3600) return { n: Math.round(s / 60), unit: 'min' };
  return { n: Math.round(s / 3600), unit: 'h' };
}

// The satellites map's geometry, pure: the equirectangular world (one degree
// per unit, 360 by 180), lines and areas that cross the date line, a
// satellite's footprint, the sky plot, a position between two computed ones,
// the range rate and its Doppler shift, and the horizon mask's skyline.
//
// Across the date line: a line's longitudes are unwrapped into one continuous
// run, and the page draws it three times (shifted by -360, 0, +360); the SVG's
// box cuts what falls outside. No splitting, no edge cases at 180.

export const W = 360;
export const H = 180;
export const EARTH_R_KM = 6371;
const RAD = Math.PI / 180;

export const x = (lon) => lon + 180;
export const y = (lat) => 90 - lat;

/** The part of the world a box of this shape (width / height) shows, as
 *  [x, y, width, height]. The whole world (span 360): the full width, the
 *  latitudes cut to fit and centred on the station's (never past a pole);
 *  taller than 2:1, the whole world. Zoomed (span < 360): that many degrees
 *  of longitude centred on the station, past the date line if need be. */
export function fitView(aspect, centerLat = 0, centerLon = 0, span = W) {
  const w = Math.min(W, span);
  const h = aspect > 0 ? Math.min(H, w / aspect) : H;
  const y0 = Math.max(0, Math.min(H - h, y(centerLat) - h / 2));
  return [w >= W ? 0 : x(centerLon) - w / 2, y0, w, h];
}

/** The x of a longitude in the copy (-360, 0, +360) nearest to cx. */
export function nearX(lon, cx) {
  const v = x(lon);
  return [v - W, v, v + W].reduce((best, c) => (Math.abs(c - cx) < Math.abs(best - cx) ? c : best));
}

/** [[lat, lon]] with each longitude moved by whole turns to follow the one before. */
export function unwrap(points) {
  const out = [];
  let prev = null;
  for (const [lat, lon] of points) {
    let l = lon;
    if (prev !== null) {
      while (l - prev > 180) l -= 360;
      while (l - prev < -180) l += 360;
    }
    out.push([lat, l]);
    prev = l;
  }
  return out;
}

/** An SVG path through [[lat, lon]], shifted by dx degrees; closed when asked. */
export function path(points, dx = 0, close = false) {
  if (!points.length) return '';
  const d = points.map(([lat, lon], i) => `${i ? 'L' : 'M'}${(x(lon) + dx).toFixed(2)} ${y(lat).toFixed(2)}`).join('');
  return close ? `${d}Z` : d;
}

/** The angular radius (radians) of the ground that sees a satellite at altKm above minEl degrees. */
export function footprintRadius(altKm, minEl = 0) {
  const e = minEl * RAD;
  return Math.acos((EARTH_R_KM * Math.cos(e)) / (EARTH_R_KM + altKm)) - e;
}

/** The point at angular distance d (radians) from (lat, lon) along bearing b (radians). */
function destination(lat, lon, d, b) {
  const p1 = lat * RAD, l1 = lon * RAD;
  const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
  const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
  return [p2 / RAD, ((((l2 / RAD) + 540) % 360) - 180)];
}

/** The footprint's edge, [[lat, lon]] going round, unwrapped. */
export function footprintRing(lat, lon, altKm, minEl = 0, n = 96) {
  const d = footprintRadius(altKm, minEl);
  const ring = [];
  for (let k = 0; k <= n; k += 1) ring.push(destination(lat, lon, d, (2 * Math.PI * k) / n));
  return unwrap(ring);
}

/** The pole a footprint covers (90 or -90), or 0 when it covers none. */
export function poleInside(lat, altKm, minEl = 0) {
  const d = footprintRadius(altKm, minEl) / RAD;
  if (90 - lat < d) return 90;
  if (90 + lat < d) return -90;
  return 0;
}

/** The footprint as an area to fill: its ring, closed over the pole it covers
 *  (the ring then runs once round the world and the area is everything poleward). */
export function footprintArea(lat, lon, altKm, minEl = 0, n = 96) {
  const ring = footprintRing(lat, lon, altKm, minEl, n);
  const pole = poleInside(lat, altKm, minEl);
  if (!pole) return ring;
  const sorted = [...ring].sort((a, b) => a[1] - b[1]);
  const lo = sorted[0][1], hi = sorted[sorted.length - 1][1];
  return [[pole, lo], ...sorted, [pole, hi]];
}

/** Where (az, el) falls on a sky plot of radius r centred on (0, 0): the
 *  horizon the rim, the zenith the centre, north up, east right. */
export function skyXY(az, el, r) {
  const rho = (r * (90 - Math.max(0, Math.min(90, el)))) / 90;
  return [rho * Math.sin(az * RAD), -rho * Math.cos(az * RAD)];
}

/** The position at time t between computed points ({t0, step, points:
 *  [[lat, lon, ...]]}), longitude across the date line; null outside them. */
export function between(track, t) {
  const { t0, step, points } = track;
  const k = (t - t0) / step;
  if (!points || !points.length || k < 0 || k > points.length - 1) return null;
  const i = Math.min(points.length - 2, Math.floor(k));
  if (points.length === 1) return points[0].slice();
  const f = k - i;
  const a = points[i], b = points[i + 1];
  let dl = b[1] - a[1];
  if (dl > 180) dl -= 360;
  if (dl < -180) dl += 360;
  const out = a.map((v, j) => v + (b[j] - v) * f);
  out[1] = ((((a[1] + dl * f) + 540) % 360) - 180);
  if (a.length > 3) {                    // azimuth: the short way round too
    let da = b[3] - a[3];
    if (da > 180) da -= 360;
    if (da < -180) da += 360;
    out[3] = (a[3] + da * f + 360) % 360;
  }
  return out;
}

/** Range rate (km/s, + going away) at t from computed points ({t0, step,
 *  points: [[lat, lon, alt, az, el, range]]}); null outside them. */
export function rangeRate(track, t) {
  const { t0, step, points } = track;
  if (!points || points.length < 2) return null;
  const k = (t - t0) / step;
  if (k < 0 || k > points.length - 1) return null;
  const i = Math.min(points.length - 2, Math.floor(k));
  return (points[i + 1][5] - points[i][5]) / step;
}

export const C_KMS = 299792.458;

/** The Doppler shift heard on a downlink of fMHz, kHz (+ when it comes closer). */
export const doppler = (fMHz, rateKms) => (-fMHz * 1e3 * rateKms) / C_KMS;

/** The skyline's elevation at azimuth az from a horizon mask ({step, mask}), 0 without one (horizon.py at()). */
export function skyline(doc, az) {
  if (!doc || !doc.mask || !doc.mask.length) return 0;
  const k = (((az % 360) + 360) % 360) / doc.step;
  const i = Math.floor(k);
  const a = doc.mask[i % doc.mask.length], b = doc.mask[(i + 1) % doc.mask.length];
  return a + (b - a) * (k - i);
}

/** What a pass must clear at az: the skyline or the minimum elevation, the higher. */
export const floorAt = (doc, az, minEl) => Math.max(minEl, skyline(doc, az));


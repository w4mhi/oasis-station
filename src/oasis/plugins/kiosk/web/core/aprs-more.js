// The APRS card's source, RF or APRS-IS, and the tall card's extra lines (spec §4 G1): the path the last station came by, the
// digipeaters that carried the last hour's stations, the last weather station's values.
const ALIAS = /^(WIDE|RELAY|TRACE|TCPIP|TCPXX|QA[A-Z]|NOGATE|RFONLY)/i;
const POINTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];

/** {direct, via: the digipeaters that relayed it}; null when the path is not known. */
export function pathText(path) {
  if (!Array.isArray(path)) return null;
  const via = path.filter((h) => h.endsWith('*')).map((h) => h.slice(0, -1)).filter((h) => !ALIAS.test(h));
  return { direct: via.length === 0, via };
}

/** [[call, stations carried]] in the last windowS, most first, at most n. */
export function digipeaters(rows, nowS, windowS = 3600, n = 3) {
  const count = new Map();
  rows.filter((r) => nowS - (r.heard_at || 0) <= windowS).forEach((r) => {
    (pathText(r.path)?.via || []).forEach((c) => count.set(c, (count.get(c) || 0) + 1));
  });
  return [...count].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, n);
}

export const lastWx = (rows) => rows.filter((r) => r.wx).sort((a, b) => b.heard_at - a.heard_at)[0] || null;

const num = (v) => typeof v === 'number';

/** Two lines in the station's units: temperature and wind; humidity, pressure, rain. */
export function wxLines(wx, metric) {
  const main = [];
  if (num(wx.temp_f)) main.push(metric ? `${Math.round((wx.temp_f - 32) * 5 / 9)} °C` : `${Math.round(wx.temp_f)} °F`);
  if (num(wx.wind_mph)) {
    const dir = num(wx.wind_dir) ? `${POINTS[Math.round(wx.wind_dir / 45) % 8]} ` : '';
    main.push(`${dir}${metric ? `${Math.round(wx.wind_mph * 1.609344)} km/h` : `${Math.round(wx.wind_mph)} mph`}`);
  }
  const more = [];
  if (num(wx.humidity)) more.push(`${wx.humidity} %`);
  if (num(wx.pressure_hpa)) more.push(`${Math.round(wx.pressure_hpa)} hPa`);
  const rain = num(wx.rain_1h_in) ? wx.rain_1h_in : wx.rain_24h_in;
  if (num(rain)) more.push(`rain ${metric ? `${(rain * 25.4).toFixed(1)} mm` : `${rain.toFixed(2)} in`}`);
  return { main: main.join(' · '), more: more.join(' · ') };
}

/** The card's stations: 'is' (APRS-IS) while the APRS feed has no RF device, or none is installed,
 *  and GrayWolf is there to bring them; else 'rf' (the maintainer, 2026-10-28). */
export function sourceOf(gw, feed) {
  if (!gw || !gw.installed) return 'rf';
  return !feed || !feed.installed || feed.state === 'no_device' ? 'is' : 'rf';
}

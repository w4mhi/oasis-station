import * as maidenhead from '/js/maidenhead.js';
import * as OasisSolar from '/js/solar-data.js';
import { language, ready as textsReady, t } from '/js/texts.js';

// A canvas cannot read var(--x): the palette's tokens, read from the page when
// drawn (css/common.css is the one source of the colours).
const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();


const PRESET_KEY = 'grayline-preset';

// ── Solar propagation feed (reads solar.html's latest HAMQSL report) ───────────
// Optional enhancement: if a propagation report exists (/js/solar-data.js),
// show current band conditions + a path band suggestion. Everything below the
// gray-line/grid-to-grid math degrades to nothing when no report is present.
const SOLAR_BANDS = [
  ['80m-40m', '80m / 40m'], ['60m', '60m'], ['30m-20m', '30m / 20m'],
  ['17m-15m', '17m / 15m'], ['12m-10m', '12m / 10m'],
];
// HAMQSL's condition words are data; the operator reads them translated.
const COND_TEXT = { good: 'tools.solar.cond.good', fair: 'tools.solar.cond.fair', poor: 'tools.solar.cond.poor' };
const condText = (c) => (COND_TEXT[(c || '').toLowerCase()] ? t(COND_TEXT[(c || '').toLowerCase()]) : c || '—');
// Whole numbers grouped the station language's way only when its decimal mark
// is the dot every computed value here uses: Romanian groups with a dot, and
// "7.758 km" beside "44.021°" reads as seven point seven.
const DOT_DECIMAL = new Intl.NumberFormat(language()).formatToParts(1.5).find((p) => p.type === 'decimal').value === '.';
const num = (n) => n.toLocaleString(language(), { useGrouping: DOT_DECIMAL });
function solarCondColor(v) {
  const s = (v || '').toLowerCase();
  if (s === 'good') return 'var(--green)';
  if (s === 'fair') return 'var(--amber)';
  if (s === 'poor') return 'var(--red)';
  return 'var(--text-dim)';
}
function solarStaleNote(rep) {
  if (!OasisSolar.isStale(rep, 24)) return '';
  const h = Math.round(OasisSolar.ageHours(rep));
  const age = h >= 48 ? t('tools.solar.age.days', { n: Math.floor(h / 24) }) : t('tools.solar.age.hours', { h });
  return ` <span style="color:var(--amber)">${t('tools.solar.stale', { age })}</span>`;
}
function solarConditionsPanel() {
  const rep = OasisSolar.latestSolar();
  if (!rep) return '';
  const rows = SOLAR_BANDS.map(([g, label]) => {
    const c = OasisSolar.bandCondition(rep, g);
    if (!c.day && !c.night) return '';
    return `<tr><td>${label}</td>` +
      `<td style="color:${solarCondColor(c.day)}">${condText(c.day)}</td>` +
      `<td style="color:${solarCondColor(c.night)}">${condText(c.night)}</td></tr>`;
  }).join('');
  return `<div class="sec-label">${t('tools.grayline.conditions')}${solarStaleNote(rep)}</div>` +
    `<div class="prop-panel">` +
    `<div style="font-size:var(--fs-label);color:var(--text-dim);margin-bottom:.5rem">` +
    `SFI ${rep.solarflux || '—'} · K ${rep.kindex || '—'} · A ${rep.aindex || '—'}` +
    `${rep.geomagfield ? ' · ' + rep.geomagfield : ''} · ${t('tools.grayline.updated', { updated: rep.updated || '—' })}</div>` +
    `<table style="width:100%;border-collapse:collapse;font-size:var(--fs-label)">` +
    `<thead><tr style="color:var(--text-dim);text-align:left"><th>${t('tools.grayline.band')}</th><th>${t('tools.grid.prop.day')}</th><th>${t('tools.grid.prop.night')}</th></tr></thead>` +
    `<tbody>${rows}</tbody></table>` +
    `<div style="font-size:var(--fs-label);color:var(--text-dim);margin-top:.5rem">` +
    `${t('tools.grayline.from_report')}</div></div>`;
}
function pathBandSuggestion(km) {
  const rep = OasisSolar.latestSolar();
  if (!rep) return '';
  const rank = { good: 0, fair: 1, poor: 2, '': 3 };
  const rows = OasisSolar.bandsForDistanceKm(km).map(g => {
    const c = OasisSolar.bandCondition(rep, g);
    const label = (SOLAR_BANDS.find(b => b[0] === g) || [g, g])[1];
    const dayR = rank[(c.day || '').toLowerCase()] != null ? rank[(c.day || '').toLowerCase()] : 3;
    const nightR = rank[(c.night || '').toLowerCase()] != null ? rank[(c.night || '').toLowerCase()] : 3;
    return { label, c, score: Math.min(dayR, nightR) };
  }).sort((a, b) => a.score - b.score);
  if (!rows.length) return '';
  const items = rows.map(r =>
    `<div class="prop-item"><div class="prop-title">${r.label}</div>` +
    `<div class="prop-body">${t('tools.grid.prop.day')}: <span style="color:${solarCondColor(r.c.day)}">${condText(r.c.day)}</span> · ` +
    `${t('tools.grid.prop.night')}: <span style="color:${solarCondColor(r.c.night)}">${condText(r.c.night)}</span></div></div>`
  ).join('');
  return `<div class="sec-label">${t('tools.grayline.suggested')}${solarStaleNote(rep)}</div>` +
    `<div class="prop-panel">` +
    `<div style="font-size:var(--fs-label);color:var(--text-dim);margin-bottom:.4rem">` +
    `${t('tools.grayline.candidates', { km: num(Math.round(km)) })}</div>` +
    `${items}</div>`;
}

// ── Maidenhead → lat/lon ──────────────────────────────────────────────────────
// maidenhead.gridToLatLon returns [lat, lon]. (Old oasis read it backwards here,
// so every sunrise, bearing and distance on this page used the wrong point.)
function gridToLatLon(grid) {
  const result = maidenhead.gridToLatLon(grid);
  return result ? { lat: result[0], lon: result[1] } : null;
}

// ── Solar calculations (NOAA algorithm) ──────────────────────────────────────
// Returns sunrise and sunset in fractional UTC hours for given lat/lon/date
function sunTimes(lat, lon, year, month, day) {
  // Julian day
  const JD = julianDay(year, month, day);

  function sunTimeForZenith(zenith, rising) {
    // Day of year
    const N = JD - julianDay(year, 1, 1) + 1;
    // Approx time
    const lngHour = lon / 15;
    const t = rising
      ? N + (6 - lngHour) / 24
      : N + (18 - lngHour) / 24;

    // Mean anomaly
    const M = (0.9856 * t) - 3.289;
    // Sun's true longitude
    let L = M + (1.916 * sind(M)) + (0.020 * sind(2 * M)) + 282.634;
    L = ((L % 360) + 360) % 360;
    // Right ascension
    let RA = atand(0.91764 * tand(L));
    RA = ((RA % 360) + 360) % 360;
    const Lquadrant  = Math.floor(L  / 90) * 90;
    const RAquadrant = Math.floor(RA / 90) * 90;
    RA = RA + (Lquadrant - RAquadrant);
    RA = RA / 15;
    // Declination
    const sinDec = 0.39782 * sind(L);
    const cosDec = cosd(asind(sinDec));
    // Local hour angle
    const cosH = (cosd(zenith) - (sinDec * sind(lat))) / (cosDec * cosd(lat));
    if (cosH >  1) return null; // never rises
    if (cosH < -1) return null; // never sets
    let H = rising ? 360 - acosd(cosH) : acosd(cosH);
    H = H / 15;
    // Local mean time
    const T = H + RA - (0.06571 * t) - 6.622;
    // UTC
    let UT = T - lngHour;
    UT = ((UT % 24) + 24) % 24;
    return UT;
  }

  const sunrise = sunTimeForZenith(90.833, true);
  const sunset  = sunTimeForZenith(90.833, false);
  // Civil twilight (6° below horizon) — gray line edges
  const civilDawn = sunTimeForZenith(96, true);
  const civilDusk = sunTimeForZenith(96, false);
  // Nautical twilight (12°) — gray line center / deeper darkness boundary
  const nautDawn = sunTimeForZenith(102, true);
  const nautDusk = sunTimeForZenith(102, false);

  return { sunrise, sunset, civilDawn, civilDusk, nautDawn, nautDusk };
}

function julianDay(y, m, d) {
  if (m <= 2) { y -= 1; m += 12; }
  const A = Math.floor(y / 100);
  const B = 2 - A + Math.floor(A / 4);
  return Math.floor(365.25 * (y + 4716)) + Math.floor(30.6001 * (m + 1)) + d + B - 1524.5;
}

// Trig helpers in degrees
function sind(d)  { return Math.sin(d  * Math.PI / 180); }
function cosd(d)  { return Math.cos(d  * Math.PI / 180); }
function tand(d)  { return Math.tan(d  * Math.PI / 180); }
function atand(x) { return Math.atan(x) * 180 / Math.PI; }
function acosd(x) { return Math.acos(x) * 180 / Math.PI; }
function asind(x) { return Math.asin(x) * 180 / Math.PI; }

// ── Formatting helpers ────────────────────────────────────────────────────────
function fmtUTC(fractHours) {
  if (fractHours == null) return '—';
  const total = Math.round(fractHours * 60);           // rounded whole: 05:59:58 is 06:00
  return String(Math.floor(total / 60) % 24).padStart(2, '0') + ':' + String(total % 60).padStart(2, '0') + ' UTC';
}

function fmtDur(hours) {
  if (hours == null || hours < 0) return '—';
  const totalMin = Math.round(hours * 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h === 0) return t('tools.grayline.dur.minutes', { m });
  return m > 0 ? t('tools.grayline.dur.hours_minutes', { h, m }) : t('tools.grayline.dur.hours', { h });
}

// ── Season determination ──────────────────────────────────────────────────────
function getSeason(lat, month) {
  const northern = lat >= 0;
  if (northern) {
    if (month >= 3 && month <= 5)  return 'spring';
    if (month >= 6 && month <= 8)  return 'summer';
    if (month >= 9 && month <= 11) return 'autumn';
    return 'winter';
  } else {
    if (month >= 3 && month <= 5)  return 'autumn';
    if (month >= 6 && month <= 8)  return 'winter';
    if (month >= 9 && month <= 11) return 'spring';
    return 'summer';
  }
}

// ── Day length and daylight fraction ─────────────────────────────────────────
function daylightHours(sunrise, sunset) {
  if (sunrise == null || sunset == null) return null;
  let d = sunset - sunrise;
  if (d < 0) d += 24;
  return d;
}

// ── Great-circle bearing (degrees true) ──────────────────────────────────────
function bearingTo(lat1, lon1, lat2, lon2) {
  const toR = Math.PI / 180;
  const φ1 = lat1 * toR, φ2 = lat2 * toR;
  const Δλ = (lon2 - lon1) * toR;
  const y = Math.sin(Δλ) * Math.cos(φ2);
  const x = Math.cos(φ1) * Math.sin(φ2) - Math.sin(φ1) * Math.cos(φ2) * Math.cos(Δλ);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}

// ── Haversine distance (km) ───────────────────────────────────────────────────
function distanceKm(lat1, lon1, lat2, lon2) {
  const R = 6371;
  const toR = Math.PI / 180;
  const dφ = (lat2 - lat1) * toR;
  const dλ = (lon2 - lon1) * toR;
  const a = Math.sin(dφ/2)**2 + Math.cos(lat1*toR) * Math.cos(lat2*toR) * Math.sin(dλ/2)**2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
}

// ── Gray line width ───────────────────────────────────────────────────────────
// Halfway through the daylight, across midnight UTC too (the Americas).
function solarNoon(times) {
  const d = daylightHours(times.sunrise, times.sunset);
  return d == null ? null : (times.sunrise + d / 2) % 24;
}

// Gray line is the band between civil twilight and sunrise/sunset
// Width in minutes at this latitude
function grayLineWidth(sunrise, civilDawn) {
  if (sunrise == null || civilDawn == null) return null;
  let w = (sunrise - civilDawn) * 60;
  if (w < 0) w += 24 * 60;
  return w; // minutes
}

// ── Propagation guidance ──────────────────────────────────────────────────────
const SEASON_TEXT = {
  spring: 'tools.grayline.season.spring', summer: 'tools.grayline.season.summer',
  autumn: 'tools.grayline.season.autumn', winter: 'tools.grayline.season.winter',
};
const SEASON_NOTE = {
  spring: 'tools.grayline.season.spring.note.html', summer: 'tools.grayline.season.summer.note.html',
  autumn: 'tools.grayline.season.autumn.note.html', winter: 'tools.grayline.season.winter.note.html',
};

function propGuidance(lat, season, times, daylightH) {
  const items = [];

  // Dawn gray line window
  if (times.civilDawn != null && times.sunrise != null) {
    const dur = grayLineWidth(times.sunrise, times.civilDawn);
    items.push({
      title: t('tools.grayline.guide.dawn', { from: fmtUTC(times.civilDawn), to: fmtUTC(times.sunrise) }),
      body: t('tools.grayline.guide.dawn.html', { dur: fmtDur(dur / 60) }),
    });
  }

  // Dusk gray line window
  if (times.civilDusk != null && times.sunset != null) {
    const dur = grayLineWidth(times.civilDusk, times.sunset);
    items.push({
      title: t('tools.grayline.guide.dusk', { from: fmtUTC(times.sunset), to: fmtUTC(times.civilDusk) }),
      body: t('tools.grayline.guide.dusk.html', { dur: fmtDur(dur / 60) }),
    });
  }

  // Daytime HF
  if (daylightH != null) {
    const shortDay = daylightH < 10;
    const longDay  = daylightH > 14;
    items.push({
      title: t('tools.grayline.guide.day', { from: fmtUTC(times.sunrise), to: fmtUTC(times.sunset), dur: fmtDur(daylightH) }),
      body: t('tools.grayline.guide.day.html')
        + (longDay ? `<br>${t('tools.grayline.guide.long_day.html')}` : '')
        + (shortDay ? `<br>${t('tools.grayline.guide.short_day.html')}` : ''),
    });
  }

  // Nighttime HF
  if (times.sunset != null && times.sunrise != null) {
    items.push({
      title: t('tools.grayline.guide.night', { from: fmtUTC(times.civilDusk), to: fmtUTC(times.nautDawn) }),
      body: t('tools.grayline.guide.night.html'),
    });
  }

  // Seasonal note
  items.push({
    title: t('tools.grayline.guide.season', { season_text: SEASON_TEXT[season] }),
    body: t(SEASON_NOTE[season]),
  });

  return items;
}

// ── Timeline canvas ───────────────────────────────────────────────────────────
function drawTimeline(canvas, times) {
  const W = canvas.width;
  const H = canvas.height;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, W, H);

  function xOf(h) { return (((h % 24) + 24) % 24) / 24 * W; }

  // Night background
  ctx.fillStyle = '#0d1117';
  ctx.fillRect(0, 0, W, H);

  // Daytime
  if (times.sunrise != null && times.sunset != null) {
    const x1 = xOf(times.sunrise);
    const x2 = xOf(times.sunset);
    ctx.fillStyle = '#1a2a3a';
    if (x2 > x1) {
      ctx.fillRect(x1, 0, x2 - x1, H);
    } else {
      ctx.fillRect(0, 0, x2, H);
      ctx.fillRect(x1, 0, W - x1, H);
    }
  }

  // Civil twilight zones (gray line)
  const glColor = `${token('--amber')}2e`;   // amber at 18 %
  function drawZone(a, b) {
    if (a == null || b == null) return;
    const x1 = xOf(a), x2 = xOf(b);
    ctx.fillStyle = glColor;
    if (x2 >= x1) ctx.fillRect(x1, 0, x2 - x1, H);
    else { ctx.fillRect(0, 0, x2, H); ctx.fillRect(x1, 0, W - x1, H); }
  }
  drawZone(times.nautDawn,  times.civilDawn);
  drawZone(times.civilDusk, times.nautDusk);
  drawZone(times.civilDawn, times.sunrise);
  drawZone(times.sunset,    times.civilDusk);

  // Hour grid lines
  ctx.strokeStyle = '#2a3441';
  ctx.lineWidth = 1;
  for (let h = 0; h < 24; h += 2) {
    const x = xOf(h);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
  }

  // Key time markers
  const markers = [
    { t: times.nautDawn,  color: '#4a5a6a', label: t('tools.grayline.mark.naut_dawn') },
    { t: times.civilDawn, color: token('--amber'), label: t('tools.grayline.civil_dawn') },
    { t: times.sunrise,   color: token('--green'), label: t('tools.grayline.sunrise') },
    { t: times.sunset,    color: token('--green'), label: t('tools.grayline.sunset') },
    { t: times.civilDusk, color: token('--amber'), label: t('tools.grayline.civil_dusk') },
    { t: times.nautDusk,  color: '#4a5a6a', label: t('tools.grayline.mark.naut_dusk') },
  ];

  markers.forEach(m => {
    if (m.t == null) return;
    const x = xOf(m.t);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H);
    ctx.strokeStyle = m.color; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = m.color;
    ctx.font = '9px monospace';
    ctx.textAlign = x > W - 50 ? 'right' : 'left';
    ctx.fillText(m.label, x + (x > W - 50 ? -3 : 3), 10);
  });

  // Current UTC time indicator
  const now = new Date();
  const nowH = now.getUTCHours() + now.getUTCMinutes() / 60;
  const nx = xOf(nowH);
  ctx.beginPath(); ctx.moveTo(nx, 0); ctx.lineTo(nx, H);
  ctx.strokeStyle = '#ffffff44'; ctx.lineWidth = 2; ctx.setLineDash([4, 3]);
  ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = '#ffffff88';
  ctx.font = 'bold 9px monospace';
  ctx.textAlign = nx > W - 40 ? 'right' : 'left';
  ctx.fillText(t('tools.grayline.now'), nx + (nx > W - 40 ? -3 : 3), H - 4);
}

// ── Main calculate ────────────────────────────────────────────────────────────
function calculate() {
  const gridVal = document.getElementById('gridIn').value.trim().toUpperCase();
  const dateVal = document.getElementById('dateIn').value;
  const out     = document.getElementById('output');

  if (!gridVal || gridVal.length < 4) {
    out.innerHTML = `<div class="empty" style="color:var(--red)">${t('tools.grayline.need_grid')}</div>`;
    return;
  }
  if (!dateVal) {
    out.innerHTML = `<div class="empty" style="color:var(--red)">${t('tools.grayline.need_date')}</div>`;
    return;
  }

  const ll = gridToLatLon(gridVal);
  if (!ll) {
    out.innerHTML = `<div class="empty" style="color:var(--red)">${t('tools.grayline.bad_grid')}</div>`;
    return;
  }

  const [year, month, day] = dateVal.split('-').map(Number);
  const times   = sunTimes(ll.lat, ll.lon, year, month, day);
  const daylightH = daylightHours(times.sunrise, times.sunset);
  const season  = getSeason(ll.lat, month);
  const dawnGL  = grayLineWidth(times.sunrise, times.civilDawn);
  const duskGL  = grayLineWidth(times.civilDusk, times.sunset);
  const propItems = propGuidance(ll.lat, season, times, daylightH);

  // DX path bearings
  const dxVal = document.getElementById('dxGridIn').value.trim().toUpperCase();
  let dxInfo = null;
  if (dxVal.length >= 4) {
    const dxLL = gridToLatLon(dxVal);
    if (dxLL) {
      const sp = bearingTo(ll.lat, ll.lon, dxLL.lat, dxLL.lon);
      const lp = (sp + 180) % 360;
      const km = distanceKm(ll.lat, ll.lon, dxLL.lat, dxLL.lon);
      dxInfo = { sp, lp, km, mi: km * 0.621371, grid: dxVal };
    }
  }

  let html = '<div class="results">';

  // Current band conditions from the latest solar report (empty string if none).
  html += solarConditionsPanel();

  // Stat cards
  html += `<div class="sec-label">${t('tools.grayline.key_times')}</div><div class="stat-grid">`;
  const POINTS = t('tools.compass.points').split(' ');
  const stats = [
    { label: t('tools.grayline.civil_dawn'), val: fmtUTC(times.civilDawn), sub: t('tools.grayline.gl_begins') },
    { label: t('tools.grayline.sunrise'), val: fmtUTC(times.sunrise), sub: t('tools.grayline.gl_ends') },
    { label: t('tools.grayline.sunset'), val: fmtUTC(times.sunset), sub: t('tools.grayline.gl_begins') },
    { label: t('tools.grayline.civil_dusk'), val: fmtUTC(times.civilDusk), sub: t('tools.grayline.gl_ends') },
    { label: t('tools.grayline.daylight'), val: daylightH != null ? fmtDur(daylightH) : '—', sub: t(SEASON_TEXT[season]), amber: false },
    { label: t('tools.grayline.dawn_width'), val: dawnGL != null ? fmtDur(dawnGL / 60) : '—', sub: t('tools.grayline.twilight_window'), amber: true },
    { label: t('tools.grayline.dusk_width'), val: duskGL != null ? fmtDur(duskGL / 60) : '—', sub: t('tools.grayline.twilight_window'), amber: true },
    { label: t('tools.grayline.grid_lat'), val: gridVal, sub: ll.lat.toFixed(3) + '° ' + (ll.lat >= 0 ? POINTS[0] : POINTS[8]) },
  ];
  stats.forEach(s => {
    html += `<div class="stat">
      <div class="stat-label">${s.label}</div>
      <div class="stat-val${s.amber ? ' amber' : ''}">${s.val}</div>
      <div class="stat-sub">${s.sub}</div>
    </div>`;
  });
  html += '</div>'; // /stat-grid

  // DX path stat cards
  if (dxInfo) {
    html += `<div class="sec-label">${t('tools.grayline.path_to', { grid: dxInfo.grid })}</div><div class="stat-grid">`;
    html += `<div class="stat">
      <div class="stat-label">${t('tools.grayline.short_path')}</div>
      <div class="stat-val">${dxInfo.sp.toFixed(1)}&deg;</div>
      <div class="stat-sub">${t('tools.grayline.true_bearing')}</div>
    </div>
    <div class="stat">
      <div class="stat-label">${t('tools.grayline.long_path')}</div>
      <div class="stat-val">${dxInfo.lp.toFixed(1)}&deg;</div>
      <div class="stat-sub">${t('tools.grayline.sp_plus')}</div>
    </div>
    <div class="stat">
      <div class="stat-label">${t('tools.grid.distance')}</div>
      <div class="stat-val">${num(Math.round(dxInfo.km))} km</div>
      <div class="stat-sub">${num(Math.round(dxInfo.mi))} mi</div>
    </div>`;
    html += '</div>';
    // Path-specific band suggestion from current conditions (empty if no report).
    html += pathBandSuggestion(dxInfo.km);
  }
  html += `<div class="timeline-panel">
    <div class="sec-label">${t('tools.grayline.timeline')}</div>
    <div class="timeline-wrap">
      <canvas id="timeline" height="60"></canvas>
    </div>
    <div class="tl-labels">
      <span>00:00</span><span>03:00</span><span>06:00</span><span>09:00</span>
      <span>12:00</span><span>15:00</span><span>18:00</span><span>21:00</span><span>24:00</span>
    </div>
    <div class="utc-note">${t('tools.grayline.legend.html')}</div>
  </div>`;

  // Windows table
  html += `<div class="windows-panel">
    <div class="sec-label">${t('tools.grayline.windows')}</div>
    <table>
      <thead><tr><th>${t('tools.grayline.col.window')}</th><th>${t('tools.grayline.col.start')}</th><th>${t('tools.grayline.col.end')}</th><th>${t('tools.grayline.col.duration')}</th><th>${t('tools.grayline.col.bands')}</th></tr></thead>
      <tbody>`;

  const windows = [
    { name: t('tools.grayline.win.naut_dawn'), start: times.nautDawn, end: times.civilDawn, bands: '160m, 80m' },
    { name: t('tools.grayline.win.dawn'), start: times.civilDawn, end: times.sunrise, bands: '80m, 40m, 20m' },
    { name: t('tools.grayline.win.morning'), start: times.sunrise, end: null, bands: '40m, 20m, 17m', note: t('tools.grayline.win.morning.note') },
    { name: t('tools.grayline.win.afternoon'), start: null, end: times.sunset, bands: '20m, 17m, 15m', note: t('tools.grayline.win.afternoon.note') },
    { name: t('tools.grayline.win.dusk'), start: times.sunset, end: times.civilDusk, bands: '40m, 20m, 80m' },
    { name: t('tools.grayline.win.naut_dusk'), start: times.civilDusk, end: times.nautDusk, bands: '80m, 40m, 30m' },
    { name: t('tools.grayline.win.night'), start: times.nautDusk, end: times.nautDawn, bands: '160m, 80m, 40m', note: t('tools.grayline.win.night.note') },
  ];

  const noon = solarNoon(times);
  if (noon != null) {
    windows[2].end   = { val: noon, label: fmtUTC(noon) };
    windows[3].start = { val: noon, label: fmtUTC(noon) };
  }

  windows.forEach(w => {
    const s = w.start && w.start.label ? w.start.label : fmtUTC(w.start);
    const e = w.end   && w.end.label   ? w.end.label   : fmtUTC(w.end);
    const sV = w.start && w.start.val  ? w.start.val   : w.start;
    const eV = w.end   && w.end.val    ? w.end.val     : w.end;
    let dur = '—';
    if (sV != null && eV != null) {
      let d = eV - sV;
      if (d < 0) d += 24;
      dur = fmtDur(d);
    }
    html += `<tr>
      <td><span class="win-time">${w.name}</span>${w.note ? '<br><span class="win-note">'+w.note+'</span>' : ''}</td>
      <td>${s}</td><td>${e}</td>
      <td class="win-dur">${dur}</td>
      <td class="win-bands">${w.bands}</td>
    </tr>`;
  });

  html += `</tbody></table></div>`;

  // Propagation guidance
  html += `<div class="prop-panel"><div class="sec-label">${t('tools.grayline.guidance')}</div>`;
  propItems.forEach(p => {
    html += `<div class="prop-item">
      <div class="prop-title">${p.title}</div>
      <div class="prop-body">${p.body}</div>
    </div>`;
  });
  html += `</div>`;

  html += '</div>'; // /results
  out.innerHTML = html;

  // Draw timeline after DOM update
  requestAnimationFrame(() => {
    const canvas = document.getElementById('timeline');
    if (canvas) {
      canvas.width = canvas.offsetWidth || 800;
      drawTimeline(canvas, times);
    }
  });
}

// ── Input handlers ────────────────────────────────────────────────────────────
function onGridInput() {
  const el = document.getElementById('gridIn');
  el.value = el.value.toUpperCase();
  el.classList.remove('filled', 'error');
  if (el.value.length >= 4) {
    const ll = gridToLatLon(el.value);
    el.classList.add(ll ? 'filled' : 'error');
  }
}

function onDxGridInput() {
  const el = document.getElementById('dxGridIn');
  el.value = el.value.toUpperCase();
  el.classList.remove('filled', 'error');
  if (el.value.length >= 4) {
    const ll = gridToLatLon(el.value);
    el.classList.add(ll ? 'filled' : 'error');
  }
  // Re-run calculate if main grid is already filled
  if (document.getElementById('gridIn').value.length >= 4 && document.getElementById('dateIn').value) {
    calculate();
  }
}

document.getElementById('gridIn').addEventListener('keydown', e => {
  if (e.key === 'Enter') calculate();
});
document.getElementById('dateIn').addEventListener('change', () => {
  if (document.getElementById('gridIn').value.length >= 4) calculate();
});

function setToday() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  document.getElementById('dateIn').value = `${y}-${m}-${d}`;
  if (document.getElementById('gridIn').value.length >= 4) calculate();
}

// ── Preset ────────────────────────────────────────────────────────────────────
function savePreset() {
  const grid = document.getElementById('gridIn').value.trim().toUpperCase();
  if (!grid || grid.length < 4) return;
  localStorage.setItem(PRESET_KEY, grid);
  const el = document.getElementById('presetSaved');
  el.style.display = 'inline';
  setTimeout(() => el.style.display = 'none', 2000);
}

function loadPreset() {
  const grid = localStorage.getItem(PRESET_KEY);
  if (!grid) return;
  const el = document.getElementById('gridIn');
  el.value = grid;
  el.classList.add('filled');
  if (document.getElementById('dateIn').value) calculate();
}

// ── Init ──────────────────────────────────────────────────────────────────────
setToday();
loadPreset();

document.getElementById('gridIn').addEventListener('input', onGridInput);
document.getElementById('dxGridIn').addEventListener('input', onDxGridInput);
document.getElementById('todayBtn').addEventListener('click', () => setToday());
document.getElementById('calcBtn').addEventListener('click', () => calculate());
document.getElementById('savePresetBtn').addEventListener('click', () => savePreset());
document.getElementById('loadPresetBtn').addEventListener('click', () => loadPreset());

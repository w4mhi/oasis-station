import * as maidenhead from '/js/maidenhead.js';
import * as OasisSolar from '/js/solar-data.js';
import { ready as textsReady, t } from '/js/texts.js';

// A canvas cannot read var(--x): the palette's tokens, read from the page when
// drawn (css/common.css is the one source of the colours).
const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();
// The station's units (Setup): the band advice says its distance in them.
let metric = false;
try { metric = ((await (await fetch('/api/station', { cache: 'no-store' })).json()).values || {}).units === 'metric'; } catch (_) { /* miles */ }


const HOST = location.hostname;
const STORAGE_KEY = 'grid-calc-preset';

// ── Station state ─────────────────────────────────────────────────────────────
const state = {
  A: { call: '', grid: '', lat: null, lon: null, name: '', city: '', state: '' },
  B: { call: '', grid: '', lat: null, lon: null, name: '', city: '', state: '' },
};

// ── Maidenhead → lat/lon ──────────────────────────────────────────────────────
function gridToLatLon(grid) {
  const result = maidenhead.gridToLatLon(grid);
  return result ? [result[0], result[1]] : null;
}

// ── Haversine distance ────────────────────────────────────────────────────────
function haversine(lat1, lon1, lat2, lon2) {
  const R = 6371.0; // km
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat/2)**2 +
            Math.cos(lat1*Math.PI/180) * Math.cos(lat2*Math.PI/180) * Math.sin(dLon/2)**2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
}

// ── Initial bearing ───────────────────────────────────────────────────────────
function bearing(lat1, lon1, lat2, lon2) {
  const φ1 = lat1 * Math.PI / 180;
  const φ2 = lat2 * Math.PI / 180;
  const dL  = (lon2 - lon1) * Math.PI / 180;
  const y = Math.sin(dL) * Math.cos(φ2);
  const x = Math.cos(φ1) * Math.sin(φ2) - Math.sin(φ1) * Math.cos(φ2) * Math.cos(dL);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}

// ── Cardinal direction ────────────────────────────────────────────────────────
// The sixteen compass points, N first and clockwise, in the station's language
// (Romanian writes V for west: SSV, NV).
const POINTS = t('tools.compass.points').split(' ');
function cardinal(deg) {
  return POINTS[Math.round(deg / 22.5) % 16];
}

// HAMQSL's condition words are data; the operator reads them translated.
const COND_TEXT = { Good: 'tools.solar.cond.good', Fair: 'tools.solar.cond.fair', Poor: 'tools.solar.cond.poor' };
const condText = (c) => (COND_TEXT[c] ? t(COND_TEXT[c]) : c || '—');

// ── Draw compass ──────────────────────────────────────────────────────────────
function drawCompass(canvasId, bearingDeg, label) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width;
  const cx = W/2, cy = W/2, r = W/2 - 3;

  ctx.clearRect(0, 0, W, W);

  // Background
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, 2*Math.PI);
  ctx.fillStyle = '#1c2330';
  ctx.fill();
  ctx.strokeStyle = '#2a3441';
  ctx.lineWidth = 1;
  ctx.stroke();

  // Cardinal tick marks
  const cardinals = [[POINTS[0], 0], [POINTS[4], 90], [POINTS[8], 180], [POINTS[12], 270]];
  cardinals.forEach(([lbl, deg]) => {
    const rad = (deg - 90) * Math.PI / 180;
    const x1 = cx + (r-2) * Math.cos(rad);
    const y1 = cy + (r-2) * Math.sin(rad);
    const x2 = cx + (r-7) * Math.cos(rad);
    const y2 = cy + (r-7) * Math.sin(rad);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = deg === 0 ? token('--green') : token('--border');
    ctx.lineWidth = deg === 0 ? 2 : 1;
    ctx.stroke();
    // Label
    const xl = cx + (r-14) * Math.cos(rad);
    const yl = cy + (r-14) * Math.sin(rad);
    ctx.fillStyle = deg === 0 ? token('--green') : token('--text-dim');
    ctx.font = `bold ${deg === 0 ? 9 : 8}px monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(lbl, xl, yl);
  });

  // Intercardinal ticks
  [45,135,225,315].forEach(deg => {
    const rad = (deg - 90) * Math.PI / 180;
    const x1 = cx + (r-2) * Math.cos(rad);
    const y1 = cy + (r-2) * Math.sin(rad);
    const x2 = cx + (r-5) * Math.cos(rad);
    const y2 = cy + (r-5) * Math.sin(rad);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = '#2a3441';
    ctx.lineWidth = 1;
    ctx.stroke();
  });

  // Bearing arrow
  const bRad = (bearingDeg - 90) * Math.PI / 180;
  const arrowLen = r - 10;
  const tailLen  = 10;
  const headX = cx + arrowLen * Math.cos(bRad);
  const headY = cy + arrowLen * Math.sin(bRad);
  const tailX = cx - tailLen * Math.cos(bRad);
  const tailY = cy - tailLen * Math.sin(bRad);

  ctx.beginPath();
  ctx.moveTo(tailX, tailY);
  ctx.lineTo(headX, headY);
  ctx.strokeStyle = token('--amber');
  ctx.lineWidth = 2;
  ctx.stroke();

  // Arrowhead
  const aw = 5, al = 8;
  const perpRad = bRad + Math.PI/2;
  ctx.beginPath();
  ctx.moveTo(headX, headY);
  ctx.lineTo(headX - al*Math.cos(bRad) + aw*Math.cos(perpRad),
             headY - al*Math.sin(bRad) + aw*Math.sin(perpRad));
  ctx.lineTo(headX - al*Math.cos(bRad) - aw*Math.cos(perpRad),
             headY - al*Math.sin(bRad) - aw*Math.sin(perpRad));
  ctx.closePath();
  ctx.fillStyle = token('--amber');
  ctx.fill();

  // Center dot
  ctx.beginPath();
  ctx.arc(cx, cy, 3, 0, 2*Math.PI);
  ctx.fillStyle = '#8b97a6';
  ctx.fill();

  // Degree label
  ctx.fillStyle = token('--amber');
  ctx.font = 'bold 10px monospace';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(Math.round(bearingDeg) + '°', cx, cy + r - 16);
}

// ── Load solar data from localStorage ────────────────────────────────────────
// Uses the shared reader (/js/solar-data.js), which reads the current
// 'solar-history' key that solar.js writes. Not the legacy 'solar-data' key:
// solar.js migrates away from it and deletes it.
function loadSolarData() {
  return OasisSolar.latestSolar() || null;
}

// Get band condition string for a given distance from solar data
function solarBandCond(solar, distKm, time) {
  // Pick most relevant band group for this distance
  let bandKey;
  if (distKm < 500)       bandKey = '80m-40m';
  else if (distKm < 1500) bandKey = '30m-20m';
  else if (distKm < 5000) bandKey = '17m-15m';
  else                    bandKey = '12m-10m';

  const conds = solar.bands && solar.bands[bandKey];
  if (!conds) return null;
  return { band: bandKey, day: conds.day, night: conds.night };
}

// ── Propagation note (solar-aware) ───────────────────────────────────────────
function propNote(distKm) {
  const distMi  = distKm * 0.621371;
  const solar   = loadSolarData();

  const dist = metric ? t('tools.grid.prop.dist_km', { n: Math.round(distKm) }) : t('tools.grid.prop.dist_mi', { n: Math.round(distMi) });
  const baseNote = distKm < 50 ? t('tools.grid.prop.local.html')
    : distKm < 500 ? t('tools.grid.prop.nvis.html', { dist })
      : distKm < 2000 ? t('tools.grid.prop.regional.html', { dist })
        : distKm < 7000 ? t('tools.grid.prop.long.html', { dist })
          : t('tools.grid.prop.dx.html', { dist });

  if (!solar) {
    return baseNote + `<br><span style="color:var(--text-dim);font-size:var(--fs-small);margin-top:.3rem;display:block">${t('tools.grid.prop.no_solar.html')}</span>`;
  }

  // Solar data available — add band condition and space weather context
  const cond = solarBandCond(solar, distKm, 'day');
  let solarNote = '';

  if (cond) {
    const dayColor  = cond.day  === 'Good' ? 'var(--accent)' : cond.day  === 'Fair' ? 'var(--amber)' : 'var(--red)';
    const nightColor= cond.night === 'Good' ? 'var(--accent)' : cond.night === 'Fair' ? 'var(--amber)' : 'var(--red)';
    solarNote += `<br><span style="color:var(--text-dim);font-size:var(--fs-small);margin-top:.35rem;display:block">`;
    solarNote += `<strong style="color:var(--text)">${cond.band.replace('-','/')}</strong>: `;
    solarNote += `${t('tools.grid.prop.day')} <strong style="color:${dayColor}">${condText(cond.day)}</strong> · `;
    solarNote += `${t('tools.grid.prop.night')} <strong style="color:${nightColor}">${condText(cond.night)}</strong>`;
    solarNote += ` &nbsp;·&nbsp; SFI ${solar.solarflux} · K=${solar.kindex.trim()}`;
    if (parseInt(solar.kindex) >= 4) {
      solarNote += ` <strong style="color:var(--red)">${t('tools.grid.prop.k_high')}</strong>`;
    }
    solarNote += `<br><span style="color:var(--text-dim);font-size:var(--fs-micro)">${t('tools.grid.prop.solar_data', { updated: solar.updated })}</span>`;
    solarNote += `</span>`;
  }

  return baseNote + solarNote;
}

// ── Render results ────────────────────────────────────────────────────────────
function renderResults() {
  const sA = state.A;
  const sB = state.B;
  const wrap = document.getElementById('resultsWrap');

  if (!sA.lat || !sB.lat) {
    wrap.innerHTML = `<div class="empty">${t('tools.grid.empty')}</div>`;
    return;
  }

  const distKm  = haversine(sA.lat, sA.lon, sB.lat, sB.lon);
  const distMi  = distKm * 0.621371;
  const bearAB  = bearing(sA.lat, sA.lon, sB.lat, sB.lon);
  const bearBA  = bearing(sB.lat, sB.lon, sA.lat, sA.lon);
  const longAB  = (bearAB + 180) % 360;
  const longBA  = (bearBA + 180) % 360;

  let html = `<div class="results">
    <div class="sec-label">${t('tools.grid.results')}</div>
    <div class="results-grid">
      <div class="stat">
        <div class="stat-label">${t('tools.grid.distance')}</div>
        <div class="stat-val">${distMi.toFixed(1)} mi</div>
        <div class="stat-sub">${distKm.toFixed(1)} km</div>
      </div>
      <div class="stat">
        <div class="stat-label">${t('tools.grid.short_ab')}</div>
        <div class="stat-val">${Math.round(bearAB)}°</div>
        <div class="stat-sub">${cardinal(bearAB)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">${t('tools.grid.short_ba')}</div>
        <div class="stat-val">${Math.round(bearBA)}°</div>
        <div class="stat-sub">${cardinal(bearBA)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">${t('tools.grid.long_ab')}</div>
        <div class="stat-val">${Math.round(longAB)}°</div>
        <div class="stat-sub">${cardinal(longAB)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">${t('tools.grid.long_ba')}</div>
        <div class="stat-val">${Math.round(longBA)}°</div>
        <div class="stat-sub">${cardinal(longBA)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">${t('tools.grid.grids')}</div>
        <div class="stat-val" style="font-size:var(--fs-subtitle)">${sA.grid.toUpperCase()}</div>
        <div class="stat-sub">${sB.grid.toUpperCase()}</div>
      </div>
    </div>

    <div class="compass-row">
      <div class="compass-wrap">
        <div class="compass-label">A → B (${Math.round(bearAB)}° ${cardinal(bearAB)})</div>
        <canvas id="compassAB" class="compass" width="110" height="110"></canvas>
      </div>
      <div class="compass-wrap">
        <div class="compass-label">B → A (${Math.round(bearBA)}° ${cardinal(bearBA)})</div>
        <canvas id="compassBA" class="compass" width="110" height="110"></canvas>
      </div>
    </div>

    <div class="propagation-note">${propNote(distKm)}</div>
  </div>`;

  wrap.innerHTML = html;

  drawCompass('compassAB', bearAB);
  drawCompass('compassBA', bearBA);
}

// ── FCC lookup ────────────────────────────────────────────────────────────────
async function lookupCall(which) {
  const callEl   = document.getElementById('call' + which);
  const gridEl   = document.getElementById('grid' + which);
  const statusEl = document.getElementById('status' + which);
  const btn      = document.getElementById('lookup' + which);
  const call     = callEl.value.trim().toUpperCase();

  if (!call) return;

  btn.disabled = true;
  statusEl.className = 'status-line loading';
  statusEl.textContent = t('tools.grid.lookup.busy', { call });

  try {
    const r = await fetch(`/api/lookup?callsign=${encodeURIComponent(call)}`, { cache: 'no-store' });
    // Drain before giving up: an unread fetch() body pins a 2 MiB /dev/shm data
    // pipe until Chromium collects the Response. Throwing after the drain keeps
    // the error the operator sees exactly what it was.
    if (!r.ok) { await r.text().catch(() => {}); throw new Error('HTTP ' + r.status); }
    const d = await r.json();

    if (!d.ok) throw new Error(d.error || t('tools.grid.lookup.failed'));
    if (!d.found) {
      statusEl.className = 'status-line err';
      statusEl.textContent = t('tools.grid.lookup.not_found', { call });
      btn.disabled = false;
      return;
    }

    const res = d.result;
    state[which].call  = res.callsign;
    state[which].name  = res.name;
    state[which].city  = res.city;
    state[which].state = res.state;

    if (res.grid) {
      gridEl.value = res.grid.toUpperCase();
      gridEl.classList.add('filled');
      setGridState(which, res.grid, res.lat, res.lon);
    } else if (res.lat && res.lon) {
      setGridState(which, '', res.lat, res.lon);
    }

    callEl.classList.add('filled');
    statusEl.className = 'status-line ok';
    statusEl.textContent = res.name + (res.city ? ' · ' + res.city + ', ' + res.state : '');
    updateInfo(which);
    renderResults();

  } catch(e) {
    statusEl.className = 'status-line err';
    statusEl.textContent = t('tools.grid.lookup.error', { error: e.message });
  }
  btn.disabled = false;
}

function setGridState(which, grid, lat, lon) {
  state[which].grid = grid;
  if (lat != null && lon != null) {
    state[which].lat = lat;
    state[which].lon = lon;
  } else if (grid) {
    const ll = gridToLatLon(grid);
    if (ll) { state[which].lat = ll[0]; state[which].lon = ll[1]; }
  }
}

// ── Input handlers ────────────────────────────────────────────────────────────
function onCallInput(which) {
  const el = document.getElementById('call' + which);
  el.value = el.value.toUpperCase();
  el.classList.remove('filled', 'error');
  document.getElementById('status' + which).textContent = '';
}

function onGridInput(which) {
  const el = document.getElementById('grid' + which);
  el.value = el.value.toUpperCase();
  el.classList.remove('filled', 'error');
  const grid = el.value.trim();
  if (grid.length >= 4) {
    const ll = gridToLatLon(grid);
    if (ll) {
      el.classList.add('filled');
      state[which].grid = grid;
      state[which].lat  = ll[0];
      state[which].lon  = ll[1];
      updateInfo(which);
      renderResults();
    } else {
      el.classList.add('error');
      state[which].lat = null;
      state[which].lon = null;
      renderResults();
    }
  } else {
    state[which].lat = null;
    state[which].lon = null;
    renderResults();
  }
}

// Also trigger lookup on Enter in callsign field
['A','B'].forEach(w => {
  document.getElementById('call' + w).addEventListener('keydown', e => {
    if (e.key === 'Enter') lookupCall(w);
  });
  document.getElementById('grid' + w).addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      document.getElementById('grid' + (w === 'A' ? 'B' : 'A')).focus();
    }
  });
});

// ── Info display ──────────────────────────────────────────────────────────────
function updateInfo(which) {
  const s   = state[which];
  const div = document.getElementById('info' + which);
  if (!s.lat) {
    div.innerHTML = `<span style="color:var(--text-dim);font-size:var(--fs-label)">${t('tools.grid.station_empty')}</span>`;
    return;
  }
  let html = '';
  if (s.call) html += `<div class="gd-call">${s.call}</div>`;
  if (s.name) html += `<div class="gd-loc">${s.name}</div>`;
  if (s.city) html += `<div class="gd-loc">${s.city}, ${s.state}</div>`;
  if (s.grid) html += `<div style="color:var(--text-dim);font-size:var(--fs-small)">${t('tools.grid.info', { grid: s.grid.toUpperCase() })} · ${s.lat.toFixed(4)}°, ${s.lon.toFixed(4)}°</div>`;
  else html += `<div style="color:var(--text-dim);font-size:var(--fs-small)">${s.lat.toFixed(4)}°, ${s.lon.toFixed(4)}°</div>`;
  div.innerHTML = html;
}

// ── Swap ──────────────────────────────────────────────────────────────────────
function swapStations() {
  const tmp = {...state.A};
  Object.assign(state.A, state.B);
  Object.assign(state.B, tmp);

  ['call','grid'].forEach(field => {
    const elA = document.getElementById(field + 'A');
    const elB = document.getElementById(field + 'B');
    const valA = elA.value; elA.value = elB.value; elB.value = valA;
    const clsA = elA.className; elA.className = elB.className; elB.className = clsA;
  });

  ['A','B'].forEach(w => {
    document.getElementById('status' + w).textContent = '';
    updateInfo(w);
  });
  renderResults();
}

// ── Preset (my station) ───────────────────────────────────────────────────────
function savePreset(which) {
  const s = state[which];
  if (!s.lat) return;
  localStorage.setItem(STORAGE_KEY, JSON.stringify({
    call: s.call, grid: s.grid, lat: s.lat, lon: s.lon, name: s.name, city: s.city, state: s.state
  }));
  const el = document.getElementById('presetSaved' + which);
  el.style.display = 'inline';
  setTimeout(() => el.style.display = 'none', 2000);
}

// The one saved in this browser, else the station's own (Setup's callsign, grid, position).
async function myStation() {
  try {
    const p = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (p && p.lat) return p;
  } catch (_) { /* none saved */ }
  try {
    const v = (await (await fetch('/api/station', { cache: 'no-store' })).json()).values || {};
    let lat = Number(v.latitude), lon = Number(v.longitude);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || (!lat && !lon)) {
      const ll = v.grid ? gridToLatLon(v.grid) : null;
      if (!ll) return null;
      [lat, lon] = ll;
    }
    return { call: v.callsign || '', grid: v.grid || '', lat, lon, name: '', city: '', state: '' };
  } catch (_) { return null; }
}

async function loadPreset(which) {
  try {
    const p = await myStation();
    if (!p || !p.lat) return;
    Object.assign(state[which], p);
    if (p.call) {
      const el = document.getElementById('call' + which);
      el.value = p.call;
      el.classList.add('filled');
      document.getElementById('status' + which).textContent = (p.name || '') + (p.city ? ' · ' + p.city + ', ' + p.state : '');
      document.getElementById('status' + which).className = 'status-line ok';
    }
    if (p.grid) {
      const el = document.getElementById('grid' + which);
      el.value = p.grid.toUpperCase();
      el.classList.add('filled');
    }
    updateInfo(which);
    renderResults();
  } catch(e) {}
}

// ── Init ──────────────────────────────────────────────────────────────────────
renderResults();

['A', 'B'].forEach(w => {
  document.getElementById('loadPreset' + w).addEventListener('click', () => loadPreset(w));
  document.getElementById('savePreset' + w).addEventListener('click', () => savePreset(w));
  document.getElementById('call' + w).addEventListener('input', () => onCallInput(w));
  document.getElementById('lookup' + w).addEventListener('click', () => lookupCall(w));
  document.getElementById('grid' + w).addEventListener('input', () => onGridInput(w));
});
document.getElementById('swapBtn').addEventListener('click', () => swapStations());

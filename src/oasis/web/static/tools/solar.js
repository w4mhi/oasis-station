import { escaped, parseHAMQSL as parseReport, saveReport } from '/js/solar-data.js';
import { language, ready as textsReady, t } from '/js/texts.js';

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();

const SOLAR_KEY   = 'solar-data';    // legacy key — migrated on first load
const HISTORY_KEY = 'solar-history'; // array of up to 5 records, newest first

// ── History helpers ───────────────────────────────────────────────────────────
function loadHistory() {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (raw) return JSON.parse(raw);
  } catch(e) {}
  return [];
}

function saveWithHistory(data) {
  return saveReport(data, localStorage);
}

function renderHistory(hist) {
  const el = document.getElementById('historyPanel');
  if (!hist || hist.length <= 1) { el.innerHTML = ''; return; }
  let html = `<div class="hist-panel"><div class="sec-label">${t('tools.solar.previous')}</div><div class="hist-list">`;
  hist.slice(1).map(escaped).forEach((d, i) => {
    const idx = i + 1;
    html += `<button class="sbtn nav" style="display:flex;gap:1rem;align-items:center;width:100%;text-align:left;" data-hist-idx="${idx}">
      <span class="hist-date">${d.updated || new Date(d.savedAt).toUTCString()}</span>
      <span class="hist-sfi">SFI ${d.solarflux || '—'}</span>
      <span class="hist-k">K=${d.kindex || '—'}</span>
    </button>`;
  });
  html += '</div></div>';
  el.innerHTML = html;
}

function loadHistoryEntry(idx) {
  const hist = loadHistory();
  const d = hist[idx] ? escaped(hist[idx]) : null;
  if (!d) return;
  // Show viewing-historical banner
  const bar = document.getElementById('histViewingBar');
  bar.style.display = 'flex';
  bar.innerHTML = `<div class="hist-viewing">⏱ ${t('tools.solar.viewing')} <strong>${d.updated}</strong> (SFI ${d.solarflux}, K=${d.kindex}) <button class="hist-back">${t('tools.solar.back')}</button></div>`;
  renderDashboard(hist[idx], true);                // escaped there, once
}

function loadCurrentReport() {
  document.getElementById('histViewingBar').style.display = 'none';
  const hist = loadHistory();
  renderDashboard(hist[0] || null);
}

// ── XML parser ────────────────────────────────────────────────────────────────
function parseHAMQSL(xmlStr) {
  try {
    return parseReport(xmlStr);
  } catch (e) {
    throw new Error(t('tools.solar.invalid_xml'));
  }
}

// ── Import from file ──────────────────────────────────────────────────────────
// Shared parse → save → render, used by manual paste and file load.
// Throws on bad XML (callers report it).
function importXMLString(xml, label) {
  const data = parseHAMQSL(xml);
  const hist = saveWithHistory(data);
  const statusEl = document.getElementById('importStatus');
  if (statusEl) {
    statusEl.className = 'import-status ok';
    statusEl.textContent = t('tools.solar.saved', { label: label || t('tools.solar.saved_label'), updated: data.updated });
  }
  const vb = document.getElementById('histViewingBar');
  if (vb) vb.style.display = 'none';
  renderDashboard(data);
  renderHistory(hist);
  return data;
}

function importFile(input) {
  const file = input.files[0];
  if (!file) return;
  const statusEl = document.getElementById('importStatus');
  statusEl.className = 'import-status';
  statusEl.textContent = t('tools.solar.reading', { file: file.name });
  const reader = new FileReader();
  reader.onload = function(e) {
    try {
      importXMLString(e.target.result, t('tools.solar.loaded', { file: file.name }));
      input.value = ''; // reset so same file can be reloaded
    } catch(err) {
      statusEl.className = 'import-status err';
      statusEl.textContent = t('tools.solar.parse_error', { error: err.message });
    }
  };
  reader.onerror = function() {
    statusEl.className = 'import-status err';
    statusEl.textContent = t('tools.solar.read_failed');
  };
  reader.readAsText(file);
}

function importXML() {
  const xml = document.getElementById('xmlInput').value.trim();
  const statusEl = document.getElementById('importStatus');
  if (!xml) { statusEl.className = 'import-status err'; statusEl.textContent = t('tools.solar.paste_first'); return; }
  try {
    importXMLString(xml, t('tools.solar.saved_label'));
    document.getElementById('xmlInput').value = '';
  } catch(e) {
    statusEl.className = 'import-status err';
    statusEl.textContent = t('tools.solar.parse_error', { error: e.message });
  }
}

function clearData() {
  localStorage.removeItem(HISTORY_KEY);
  localStorage.removeItem(SOLAR_KEY);
  document.getElementById('importStatus').className = 'import-status ok';
  document.getElementById('importStatus').textContent = t('tools.solar.cleared');
  document.getElementById('histViewingBar').style.display = 'none';
  document.getElementById('historyPanel').innerHTML = '';
  renderDashboard(null);
}

// HAMQSL's own words, read in the station's language when they are known ones;
// anything else is shown as it came.
const REPORT_WORDS = {
  quiet: 'tools.solar.kp.quiet', unsettled: 'tools.solar.kp.unsettled', active: 'tools.solar.kp.active',
  'minor storm': 'tools.solar.kp.minor', 'major storm': 'tools.solar.kp.major', 'band closed': 'tools.solar.vhf.closed',
};
const reportWord = (v) => (REPORT_WORDS[(v || '').trim().toLowerCase()] ? t(REPORT_WORDS[(v || '').trim().toLowerCase()]) : v || '');

// ── Condition badge ───────────────────────────────────────────────────────────
function condBadge(val) {
  if (!val) return '<span class="cond cond-unknown">—</span>';
  const v = val.toLowerCase();
  if (v === 'good')      return `<span class="cond cond-good">${t('tools.solar.cond.good')}</span>`;
  if (v === 'fair')      return `<span class="cond cond-fair">${t('tools.solar.cond.fair')}</span>`;
  if (v === 'poor')      return `<span class="cond cond-poor">${t('tools.solar.cond.poor')}</span>`;
  return `<span class="cond cond-unknown">${val}</span>`;
}

// ── Stat interpretation ───────────────────────────────────────────────────────
function sfiClass(v) {
  const n = parseFloat(v);
  if (n >= 150) return '';
  if (n >= 100) return '';
  return 'warn';
}
function sfiTip(v) {
  const n = parseFloat(v);
  if (n >= 200) return t('tools.solar.sfi.excellent');
  if (n >= 150) return t('tools.solar.sfi.high');
  if (n >= 120) return t('tools.solar.sfi.elevated');
  if (n >= 100) return t('tools.solar.sfi.moderate');
  if (n >= 80)  return t('tools.solar.sfi.low');
  return t('tools.solar.sfi.very_low');
}
function kClass(v) {
  const n = parseFloat(v);
  if (n >= 5) return 'bad';
  if (n >= 3) return 'warn';
  return '';
}
function kTip(v) {
  const n = parseFloat(v);
  if (n >= 5) return t('tools.solar.k.storm');
  if (n >= 4) return t('tools.solar.k.active');
  if (n >= 3) return t('tools.solar.k.unsettled');
  if (n >= 2) return t('tools.solar.k.quiet_unsettled');
  return t('tools.solar.k.quiet');
}
function aClass(v) {
  const n = parseFloat(v);
  if (n >= 50) return 'bad';
  if (n >= 20) return 'warn';
  return '';
}
function xrayClass(v) {
  if (!v) return '';
  if (v.startsWith('X')) return 'bad';
  if (v.startsWith('M')) return 'warn';
  return '';
}
function xrayTip(v) {
  if (!v) return '';
  if (v.startsWith('X')) return t('tools.solar.xray.major');
  if (v.startsWith('M')) return t('tools.solar.xray.moderate');
  if (v.startsWith('C')) return t('tools.solar.xray.minor');
  return t('tools.solar.xray.background');
}

// ── VHF formatting ────────────────────────────────────────────────────────────
function vhfClass(val) {
  if (!val) return 'vhf-closed';
  const v = val.toLowerCase();
  if (v.includes('closed')) return 'vhf-closed';
  if (v.includes('es') || v.includes('aurora') || v.includes('muf') || v.includes('open')) return 'vhf-open';
  return 'vhf-partial';
}

function vhfLabel(name, loc) {
  // HAMQSL's phenomenon and location names are data; the known ones are read
  // in the station's language, anything new as it came.
  const names = {
    'vhf-aurora': 'tools.solar.vhf.aurora',
    'E-Skip':     'tools.solar.vhf.eskip',
  };
  const locs = {
    'northern_hemi': 'tools.solar.vhf.northern_hemi',
    'europe':        'tools.solar.vhf.europe',
    'north_america': 'tools.solar.vhf.north_america',
    'europe_6m':     'tools.solar.vhf.europe_6m',
    'europe_4m':     'tools.solar.vhf.europe_4m',
  };
  return (names[name] ? t(names[name]) : name) + ' — ' + (locs[loc] ? t(locs[loc]) : loc);
}

// ── Stale data warning ────────────────────────────────────────────────────────
function checkStale(data) {
  const warn = document.getElementById('staleWarn');
  if (!data || !data.savedAt) { warn.style.display = 'none'; return; }

  const ageMs  = Date.now() - new Date(data.savedAt).getTime();
  const ageHrs = ageMs / 3600000;

  if (ageHrs < 24) { warn.style.display = 'none'; return; }

  const ageTxt = ageHrs >= 48
    ? t('tools.solar.age.days', { n: Math.floor(ageHrs / 24) })
    : t('tools.solar.age.hours_long', { n: Math.round(ageHrs) });

  warn.style.display = 'flex';
  warn.innerHTML = `
    <div class="stale-warn">
      <div class="stale-warn-icon">⚠</div>
      <div class="stale-warn-body">
        <div class="stale-warn-title">${t('tools.solar.stale.title', { age: ageTxt })}</div>
        <div class="stale-warn-msg">${t('tools.solar.stale.msg')}</div>
      </div>
      <button class="sbtn close stale-dismiss">${t('tools.solar.dismiss')}</button>
    </div>`;
}

// ── Render dashboard ──────────────────────────────────────────────────────────
function renderDashboard(raw) {
  const data = raw ? escaped(raw) : raw;          // every text from the report, escaped before it is markup
  checkStale(data);
  const div = document.getElementById('dashboard');
  if (!data) {
    div.innerHTML = `<div class="no-data">${t('tools.solar.no_data')}<br><span style="font-size:var(--fs-label);margin-top:.3rem;display:block">${t('tools.solar.no_data_hint')}</span></div>`;
    return;
  }

  let html = '';

  // Updated bar
  html += `<div class="updated-bar">
    <div class="updated-dot"></div>
    <div class="updated-text">${t('tools.solar.updated_label')} <span>${data.updated}</span> · ${t('tools.solar.updated_rest', { source: data.source, saved: new Date(data.savedAt).toLocaleString(language()) })}</div>
  </div>`;

  // Stat cards
  html += `<div class="sec-label">${t('tools.solar.space_weather')}</div><div class="stat-grid">`;

  const sfi = parseFloat(data.solarflux);
  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.sfi')}</div>
    <div class="stat-val ${sfiClass(data.solarflux)}">${data.solarflux || '—'}</div>
    <div class="stat-tip">${sfiTip(data.solarflux)}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.k_index')}</div>
    <div class="stat-val ${kClass(data.kindex)}">${data.kindex || '—'}</div>
    <div class="stat-sub">${reportWord(data.geomagfield)}</div>
    <div class="stat-tip">${kTip(data.kindex)}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.a_index')}</div>
    <div class="stat-val ${aClass(data.aindex)}">${data.aindex || '—'}</div>
    <div class="stat-tip">${parseFloat(data.aindex) >= 20 ? t('tools.solar.a.disturbed') : parseFloat(data.aindex) >= 10 ? t('tools.solar.a.slightly') : t('tools.solar.a.quiet')}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.sunspots')}</div>
    <div class="stat-val">${data.sunspots || '—'}</div>
    <div class="stat-tip">${parseFloat(data.sunspots) >= 100 ? t('tools.solar.spots.high') : parseFloat(data.sunspots) >= 50 ? t('tools.solar.spots.moderate') : t('tools.solar.spots.low')}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.xray')}</div>
    <div class="stat-val ${xrayClass(data.xray)}">${data.xray || '—'}</div>
    <div class="stat-tip">${xrayTip(data.xray)}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.wind')}</div>
    <div class="stat-val ${parseFloat(data.solarwind) > 500 ? 'warn' : ''}">${data.solarwind ? parseFloat(data.solarwind).toFixed(0) + ' km/s' : '—'}</div>
    <div class="stat-tip">${parseFloat(data.solarwind) > 600 ? t('tools.solar.wind.high') : parseFloat(data.solarwind) > 450 ? t('tools.solar.wind.elevated') : t('tools.solar.normal')}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.mag')}</div>
    <div class="stat-val ${parseFloat(data.magneticfield) > 10 ? 'warn' : ''}">${data.magneticfield ? parseFloat(data.magneticfield).toFixed(1) + ' nT' : '—'}</div>
    <div class="stat-tip">${parseFloat(data.magneticfield) > 10 ? t('tools.solar.mag.elevated') : t('tools.solar.normal')}</div>
  </div>`;

  html += `<div class="stat">
    <div class="stat-label">${t('tools.solar.noise')}</div>
    <div class="stat-val">${data.signalnoise || '—'}</div>
    <div class="stat-tip">${t('tools.solar.noise.tip')}</div>
  </div>`;

  html += '</div>'; // /stat-grid

  // Band conditions matrix
  const BAND_ORDER  = ['80m-40m','60m','30m-20m','17m-15m','12m-10m'];
  const BAND_LABELS = {
    '80m-40m': '80m / 40m',
    '60m':     `60m (5 MHz)`,
    '30m-20m': '30m / 20m',
    '17m-15m': '17m / 15m',
    '12m-10m': '12m / 10m',
  };
  const BAND_NOTES  = {
    '60m': t('tools.solar.band60.note'),
  };

  html += `<div class="band-panel">
    <div class="sec-label">${t('tools.solar.hf')}</div>
    <table class="band-table">
      <thead><tr><th>${t('tools.grayline.band')}</th><th>${t('tools.grid.prop.day')}</th><th>${t('tools.grid.prop.night')}</th></tr></thead>
      <tbody>`;

  BAND_ORDER.forEach(b => {
    const conds = data.bands[b] || {};
    const note  = BAND_NOTES[b] ? `<div style="font-size:var(--fs-small);color:var(--text-dim);margin-top:1px">${BAND_NOTES[b]}</div>` : '';
    const noData = !conds.day && !conds.night;
    html += `<tr>
      <td class="band-name">${BAND_LABELS[b] || b}${note}</td>
      <td>${noData ? `<span style="color:var(--text-dim);font-size:var(--fs-small)">${t('tools.solar.not_reported')}</span>` : condBadge(conds.day)}</td>
      <td>${noData ? '' : condBadge(conds.night)}</td>
    </tr>`;
  });

  html += `</tbody></table></div>`;

  // KP / geomagnetic conditions interpretation: K 2 is quiet, as HAMQSL and the K card say.
  const kv = parseInt(data.kindex, 10);
  if (!isNaN(kv)) {
    const kpRows = [
      { k:'0–2', g:'G0', cls:'good', label: 'tools.solar.kp.quiet', hf: 'tools.solar.kp.quiet.hf', aurora: 'tools.solar.kp.quiet.aurora' },
      { k:'3',   g:'G0', cls:'good', label: 'tools.solar.kp.unsettled', hf: 'tools.solar.kp.unsettled.hf', aurora: 'tools.solar.kp.unsettled.aurora' },
      { k:'4',   g:'G0', cls:'fair', label: 'tools.solar.kp.active', hf: 'tools.solar.kp.active.hf', aurora: 'tools.solar.kp.active.aurora' },
      { k:'5',   g:'G1', cls:'fair', label: 'tools.solar.kp.minor', hf: 'tools.solar.kp.minor.hf', aurora: 'tools.solar.kp.minor.aurora' },
      { k:'6',   g:'G2', cls:'poor', label: 'tools.solar.kp.moderate', hf: 'tools.solar.kp.moderate.hf', aurora: 'tools.solar.kp.moderate.aurora' },
      { k:'7–9', g:'G3–G5', cls:'poor', label: 'tools.solar.kp.major', hf: 'tools.solar.kp.major.hf', aurora: 'tools.solar.kp.major.aurora' },
    ];
    const row = kpRows.find(r => {
      const parts = r.k.split('–').map(Number);
      return parts.length === 2 ? kv >= parts[0] && kv <= parts[1] : kv === parts[0];
    }) || kpRows[kpRows.length - 1];
    html += `<div class="band-panel">
      <div class="sec-label">${t('tools.solar.geomag', { k: data.kindex })}</div>
      <div style="display:flex;align-items:center;gap:.75rem;margin-bottom:.6rem;flex-wrap:wrap">
        <span class="cond cond-${row.cls}" style="font-size:var(--fs-base);">K=${data.kindex} &mdash; ${t(row.label)}</span>
        <span style="font-size:var(--fs-small);color:var(--text-dim)">NOAA ${row.g}</span>
      </div>
      <div style="display:grid;gap:.4rem">
        <div style="font-size:var(--fs-label);color:var(--text-dim)"><strong style="color:var(--text)">${t('tools.solar.hf_impact')}</strong> ${t(row.hf)}</div>
        <div style="font-size:var(--fs-label);color:var(--text-dim)"><strong style="color:var(--text)">${t('tools.solar.aurora')}</strong> ${t(row.aurora)}</div>
      </div>
    </div>`;
  }
  if (data.vhf && data.vhf.length) {
    html += `<div class="vhf-panel">
      <div class="sec-label">${t('tools.solar.vhf')}</div>
      <div class="vhf-grid">`;
    data.vhf.forEach(v => {
      html += `<div class="vhf-item">
        <div class="vhf-name">${vhfLabel(v.name, v.location)}</div>
        <div class="vhf-val ${vhfClass(v.value)}">${reportWord(v.value)}</div>
      </div>`;
    });
    html += `</div></div>`;
  }

  div.innerHTML = html;
}

// ── Init ──────────────────────────────────────────────────────────────────────
// Load saved data on page load and render. Other pages (grayline, grid-calc) read
// the same localStorage['solar-history'] via /js/solar-data.js.
(function init() {
  let hist = loadHistory();
  // Migrate old single-record format
  if (!hist.length) {
    try {
      const old = localStorage.getItem(SOLAR_KEY);
      if (old) {
        const d = JSON.parse(old);
        hist = [d];
        localStorage.setItem(HISTORY_KEY, JSON.stringify(hist));
        localStorage.removeItem(SOLAR_KEY);
      }
    } catch(e) {}
  }
  renderDashboard(hist[0] || null);
  renderHistory(hist);

})();

document.querySelectorAll('button[data-href]').forEach(btn => {
  btn.addEventListener('click', () => { window.location.href = btn.dataset.href; });
});
document.getElementById('loadFileBtn').addEventListener('click', () => document.getElementById('fileInput').click());
document.getElementById('fileInput').addEventListener('change', e => importFile(e.target));
document.getElementById('importXmlBtn').addEventListener('click', () => importXML());
document.getElementById('clearDataBtn').addEventListener('click', () => clearData());
// The history list, the viewing banner and the stale warning are re-rendered
// with innerHTML, so their buttons are handled by delegation on the container.
document.getElementById('historyPanel').addEventListener('click', e => {
  const btn = e.target.closest('button[data-hist-idx]');
  if (btn) loadHistoryEntry(Number(btn.dataset.histIdx));
});
document.getElementById('histViewingBar').addEventListener('click', e => {
  if (e.target.closest('button.hist-back')) loadCurrentReport();
});
document.getElementById('staleWarn').addEventListener('click', e => {
  if (e.target.closest('button.stale-dismiss')) document.getElementById('staleWarn').style.display = 'none';
});

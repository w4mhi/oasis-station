import '/js/band-plan.js';
import { ready as textsReady, t } from '/js/texts.js';
import { presets } from './antenna-bands.js';

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();

// ── Band presets (MHz): the station's band plan's, else what every region shares ──
async function stationBands() {
  try {
    const r = await fetch('/api/band-plan', { cache: 'no-store' });
    const d = await r.json();                          // an error's body is read too (Chromium pins it)
    return r.ok && d.plan ? window.OasisBandPlan.amateurBands(d.plan) : null;
  } catch (_) { return null; }
}
const BANDS = presets(await stationBands());

// Build band buttons
const bandWrap = document.getElementById('bandBtns');
BANDS.forEach(b => {
  const btn = document.createElement('button');
  btn.className = 'band-btn';
  btn.textContent = b.label;
  btn.addEventListener('click', () => {
    document.getElementById('freq').value = b.f;
    document.getElementById('funit').value = 'MHz';
    document.querySelectorAll('.band-btn').forEach(x => x.classList.remove('active'));
    btn.classList.add('active');
    calculate();
  });
  bandWrap.appendChild(btn);
});

// ── Unit state ────────────────────────────────────────────────────────────────
let unitMode = 'ft'; // 'ft' | 'm' | 'both'
function setUnit(u) {
  unitMode = u;
  document.getElementById('uFt').classList.toggle('active', u === 'ft');
  document.getElementById('uM').classList.toggle('active', u === 'm');
  document.getElementById('uBoth').classList.toggle('active', u === 'both');
  calculate();
}

// ── VF displays ───────────────────────────────────────────────────────────────
document.getElementById('vf').addEventListener('input', function(){
  document.getElementById('vfPct').textContent = Math.round(this.value*100)+'%';
  calculate();
});
document.getElementById('vfc').addEventListener('input', function(){
  document.getElementById('vfcPct').textContent = Math.round(this.value*100)+'%';
  calculate();
});

// ── Formatting helpers ────────────────────────────────────────────────────────
function fmtFt(totalFeet) {
  const ft = Math.floor(totalFeet);
  const inches = Math.round((totalFeet - ft) * 12);
  if (inches === 12) return (ft+1) + "' 0\"";
  return ft + "' " + inches + '"';
}
function fmtM(totalFeet) {
  return (totalFeet * 0.3048).toFixed(3) + ' m';
}
function fmtVal(totalFeet) {
  if (unitMode === 'ft')   return { primary: fmtFt(totalFeet), secondary: '' };
  if (unitMode === 'm')    return { primary: fmtM(totalFeet),  secondary: '' };
  return { primary: fmtFt(totalFeet), secondary: fmtM(totalFeet) };
}

function dimRow(label, feet) {
  const {primary, secondary} = fmtVal(feet);
  return `<div class="dim-row">
    <span class="dim-label">${label}</span>
    <span class="dim-val">${primary}</span>
    ${secondary ? '<span class="dim-val2">'+secondary+'</span>' : '<span class="dim-val2"></span>'}
  </div>`;
}

// ── Antenna formulas (all lengths in feet) ────────────────────────────────────
// f = frequency in MHz, vf = wire velocity factor, vfc = coax velocity factor
function antennas(f, vf, vfc) {
  const c = 984.0;          // speed of light in ft/µs (≈ MHz·ft)
  const hw = (c * vf) / (2 * f);   // half-wave in free space * vf
  const qw = hw / 2;                // quarter-wave

  // Slim Jim gap: 0.25" at 300 MHz reference, scales linearly with wavelength.
  // → ≈0.51" at 146 MHz, ≈0.34" at 222 MHz, ≈0.17" at 446 MHz.
  const SLIM_JIM_GAP_IN = 0.25; // reference gap in inches at 300 MHz
  const slimJimGapFt = (SLIM_JIM_GAP_IN / 12) * (300 / f);

  // Each antenna's name, dimension labels and note are text keys.
  return [
    { title: 'tools.antenna.dipole.title', note: 'tools.antenna.dipole.note.html',
      dims: [['tools.antenna.dipole.total', hw], ['tools.antenna.dipole.leg', hw / 2]] },
    { title: 'tools.antenna.vertical.title', note: 'tools.antenna.vertical.note.html',
      dims: [['tools.antenna.vertical.radiator', qw], ['tools.antenna.vertical.radial', qw]] },
    { title: 'tools.antenna.five_eighths.title', note: 'tools.antenna.five_eighths.note.html',
      dims: [['tools.antenna.five_eighths.radiator', hw * 1.25], ['tools.antenna.five_eighths.coil', null], ['tools.antenna.five_eighths.radial', qw]] },
    { title: 'tools.antenna.efhw.title', note: 'tools.antenna.efhw.note.html',
      dims: [['tools.antenna.efhw.radiator', hw]] },
    { title: 'tools.antenna.loop.title', note: 'tools.antenna.loop.note.html',
      dims: [['tools.antenna.loop.perimeter', hw * 2], ['tools.antenna.loop.square', hw * 2 / 4], ['tools.antenna.loop.triangle', hw * 2 / 3]] },
    // Stub gap ~2 inches, expressed in feet.
    { title: 'tools.antenna.jpole.title', note: 'tools.antenna.jpole.note.html',
      dims: [['tools.antenna.jpole.radiator', hw * 1.5], ['tools.antenna.jpole.stub', qw], ['tools.antenna.jpole.gap', 2 / 12]] },
    { title: 'tools.antenna.slimjim.title', note: 'tools.antenna.slimjim.note.html',
      dims: [['tools.antenna.slimjim.total', hw * 2.5], ['tools.antenna.slimjim.long', hw * 1.5], ['tools.antenna.slimjim.short', hw], ['tools.antenna.slimjim.gap', slimJimGapFt]] },
    { title: 'tools.antenna.stub.title', note: 'tools.antenna.stub.note.html',
      dims: [['tools.antenna.stub.stub', (c * vfc) / (4 * f)], ['tools.antenna.stub.choke', (c * vfc) / (2 * f)]] },
    { title: 'tools.antenna.moxon.title', note: 'tools.antenna.moxon.note.html',
      dims: [['tools.antenna.moxon.a', hw * 0.737], ['tools.antenna.moxon.b', hw * 0.782], ['tools.antenna.moxon.width', hw * 0.48], ['tools.antenna.moxon.height', hw * 0.049]] },
  ];
}

// ── Main calculate function ───────────────────────────────────────────────────
function calculate() {
  const raw = parseFloat(document.getElementById('freq').value);
  const unit = document.getElementById('funit').value;
  const vf  = parseFloat(document.getElementById('vf').value);
  const vfc = parseFloat(document.getElementById('vfc').value);
  const out = document.getElementById('results');

  if (!raw || raw <= 0) {
    out.innerHTML = `<div class="empty">${t('tools.antenna.empty')}</div>`;
    return;
  }

  // Convert to MHz
  let f = raw;
  if (unit === 'kHz') f = raw / 1000;
  if (unit === 'GHz') f = raw * 1000;

  if (f < 0.1 || f > 1300) {
    showToast(t('tools.antenna.out_of_range'), 'err');
    return;
  }

  const list = antennas(f, vf, vfc);
  const fDisp = f < 1 ? (f*1000).toFixed(1)+' kHz' : f >= 1000 ? (f/1000).toFixed(4)+' GHz' : f.toFixed(4)+' MHz';

  let html = '<div class="results">';
  list.forEach(ant => {
    html += `<div class="card">
      <div class="card-title">${t(ant.title)}</div>
      <div class="card-freq">${fDisp}</div>`;
    ant.dims.forEach(([dim, feet]) => {
      const label = t(dim);
      if (feet === null) {
        html += `<div class="dim-row"><span class="dim-label">${label}</span><span class="dim-val" style="color:var(--text-dim)">${t('tools.antenna.see_note')}</span><span class="dim-val2"></span></div>`;
      } else {
        html += dimRow(label, feet);
      }
    });
    html += `<div class="note">${t(ant.note)}</div></div>`;
  });
  html += '</div>';
  out.innerHTML = html;
}

// ── Wire up inputs ────────────────────────────────────────────────────────────
document.getElementById('freq').addEventListener('input', () => {
  document.querySelectorAll('.band-btn').forEach(b => b.classList.remove('active'));
  calculate();
});
document.getElementById('funit').addEventListener('change', calculate);

// Initial state
calculate();

function showToast(msg, type, duration) {
  duration = duration || 3500;
  var t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast show ' + (type || '');
  clearTimeout(t._timer);
  t._timer = setTimeout(function() { t.className = 'toast'; }, duration);
}

document.getElementById('printBtn').addEventListener('click', () => window.print());
document.getElementById('uFt').addEventListener('click', () => setUnit('ft'));
document.getElementById('uM').addEventListener('click', () => setUnit('m'));
document.getElementById('uBoth').addEventListener('click', () => setUnit('both'));

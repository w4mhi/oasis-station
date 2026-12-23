import { language, ready as textsReady, t } from '/js/texts.js';

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const CHEM_SHORT = { lead: 'tools.power.chem.lead.short', lifepo4: 'tools.power.chem.lifepo4.short', liion: 'tools.power.chem.liion.short' };
const CHEM_LONG = { lead: 'tools.power.chem.lead', lifepo4: 'tools.power.chem.lifepo4.short', liion: 'tools.power.chem.liion.short' };

// ── Misc items ────────────────────────────────────────────────────────────────
let miscId = 0;
function addMisc(label, amps) {
  miscId++;
  const id = miscId;
  const li = document.createElement('div');
  li.className = 'misc-item';
  li.id = 'misc-' + id;
  li.innerHTML =
    `<input type="text" placeholder="${esc(t('tools.power.misc.description'))}" value="${esc(label || '')}">` +
    `<input type="number" min="0" step="any" placeholder="A" title="${esc(t('tools.power.misc.amps.title'))}" value="${esc(amps || '')}" style="width:80px">` +
    `<span class="unit">A</span>` +
    `<button class="misc-rm">✕</button>`;
  li.querySelectorAll('input').forEach(inp => inp.addEventListener('input', calculate));
  li.querySelector('.misc-rm').addEventListener('click', () => removeMisc(id));
  document.getElementById('miscList').appendChild(li);
  calculate();
}
function removeMisc(id) {
  const el = document.getElementById('misc-' + id);
  if (el) el.remove();
  calculate();
}
function getMiscLoads() {
  const items = [];
  document.querySelectorAll('.misc-item').forEach(li => {
    const inputs = li.querySelectorAll('input');
    const label = inputs[0].value.trim() || t('tools.power.misc.default');
    const amps  = parseFloat(inputs[1].value);
    if (!isNaN(amps) && amps > 0) items.push({label, amps});
  });
  return items;
}

// ── Range display helpers ─────────────────────────────────────────────────────
function bindRange(id, displayId, fmt) {
  const el = document.getElementById(id);
  const disp = document.getElementById(displayId);
  el.addEventListener('input', () => { disp.textContent = fmt(el.value); calculate(); });
  disp.textContent = fmt(el.value);
}
bindRange('dod',       'dodVal',       v => Math.round(v) + '%');
bindRange('txDuty',    'txDutyVal',    v => Math.round(v) + '%');
bindRange('radioHrs',  'radioHrsVal',  v => parseFloat(v).toFixed(1) + ' h');
bindRange('solDerate', 'solDerateVal', v => Math.round(v) + '%');
bindRange('laptopHrs', 'laptopHrsVal', v => parseFloat(v).toFixed(1) + ' h');

// ── Chemistry — auto-suggest DoD when chemistry changes ─────────────────────────
const CHEM_DOD_DEFAULT = { lead: 50, lifepo4: 85, liion: 80 };
function onChemChange() {
  const chem = document.getElementById('batChem').value;
  const dod  = document.getElementById('dod');
  dod.value  = CHEM_DOD_DEFAULT[chem] || 80;
  document.getElementById('dodVal').textContent = dod.value + '%';
  calculate();
}

function onTempUnitChange() {
  const input = document.getElementById('tempC');
  const unit  = document.getElementById('tempUnit').value;
  const val   = parseFloat(input.value);
  if (!isNaN(val)) {
    if (unit === 'F') {
      input.value = Math.round(val * 9/5 + 32);
    } else {
      input.value = Math.round((val - 32) * 5/9);
    }
  }
  calculate();
}

// Initialise DoD to match default chemistry (LiFePO4)
document.addEventListener('DOMContentLoaded', () => {
  const dod = document.getElementById('dod');
  dod.value = 85;
  document.getElementById('dodVal').textContent = '85%';
});

// ── Rate derating (Peukert-based capacity reduction at high discharge rates) ────────
// Returns a capacity multiplier based on discharge C-rate and chemistry.
// Lead-acid (k≈1.2): meaningful loss above C/5. LiFePO4 (k≈1.05) / Li-ion (k≈1.08): minor.
// Reference: Peukert equation t = H*(C_n/(I*H))^k, normalised to C20 for lead-acid.
const PEUKERT_K = { lead: 1.20, lifepo4: 1.05, liion: 1.08 };
const RATED_HOUR = { lead: 20, lifepo4: 10, liion: 10 };
function rateDerate(chem, batCapAh, avgA) {
  if (avgA <= 0 || batCapAh <= 0) return 1;
  const k  = PEUKERT_K[chem]  || 1.2;
  const H  = RATED_HOUR[chem] || 20;
  const cRate = avgA / batCapAh;          // e.g. 0.05 = C/20
  // Capacity at this rate vs rated capacity
  // Peukert: C_actual = C_n * (1/(H * cRate))^(k-1)
  const factor = Math.pow(1 / (H * cRate), k - 1);
  return Math.min(1.0, Math.max(0.3, factor));
}

// ── Temperature derating ─────────────────────────────────────────────────────
// Returns a capacity multiplier (0–1) for the given chemistry and temp in °C.
// Data points derived from manufacturer datasheets (Peukert-adjusted):
//   Lead-acid: 100%@25, 80%@0, 65%@-10, 50%@-20
//   LiFePO4:   100%@25, 92%@0, 82%@-10, 70%@-20
//   Li-ion:    100%@25, 88%@0, 76%@-10, 62%@-20
const TEMP_CURVES = {
  lead:    [[25,1.00],[0,0.80],[-10,0.65],[-20,0.50],[-30,0.36]],
  lifepo4: [[25,1.00],[0,0.92],[-10,0.82],[-20,0.70],[-30,0.55]],
  liion:   [[25,1.00],[0,0.88],[-10,0.76],[-20,0.62],[-30,0.46]],
};
function tempDerate(chem, tempC) {
  const curve = TEMP_CURVES[chem] || TEMP_CURVES.lead;
  // Above 25°C — slight gain capped at 1.05 (≈ +1% per 5°C)
  if (tempC >= 25) return Math.min(1.05, 1 + (tempC - 25) * 0.002);
  // Linear interpolation between the two surrounding data points
  for (let i = 0; i < curve.length - 1; i++) {
    const [t1, v1] = curve[i];
    const [t2, v2] = curve[i + 1];
    if (tempC <= t1 && tempC >= t2) {
      const frac = (t1 - tempC) / (t1 - t2);
      return v1 + frac * (v2 - v1);
    }
  }
  // Below lowest point — extrapolate from last segment
  const [t1, v1] = curve[curve.length - 2];
  const [t2, v2] = curve[curve.length - 1];
  const frac = (t1 - tempC) / (t1 - t2);
  return Math.max(0.1, v1 + frac * (v2 - v1));
}

// ── Highlight filled inputs ───────────────────────────────────────────────────
document.querySelectorAll('input[type=number]').forEach(el => {
  el.addEventListener('input', function() {
    this.classList.toggle('has-val', this.value !== '');
    calculate();
  });
});
document.querySelectorAll('select').forEach(el => el.addEventListener('change', calculate));

// ── Formatting ────────────────────────────────────────────────────────────────
function fmtHours(h) {
  if (!isFinite(h) || h < 0) return '—';
  const d = Number((h / 24).toFixed(1));
  if (h >= 240) return t('tools.power.days', { n: d, d: d.toFixed(1) });
  if (h >= 48)  return t('tools.power.days_hours', { n: d, d: d.toFixed(1), h: Math.round(h) });
  if (h >= 10)  return h.toFixed(1) + ' h';
  return h.toFixed(2) + ' h';
}
function fmtA(a) { return a.toFixed(2) + ' A'; }
function fmtW(w) { return w.toFixed(1) + ' W'; }

function runtimeClass(h) {
  if (!isFinite(h) || h <= 0) return 'bad';
  if (h < 4) return 'bad';
  if (h < 12) return 'warn';
  return '';
}

function barPct(w, totalW) {
  if (!totalW) return 0;
  return Math.min(100, (w / totalW) * 100);
}

// ── Main calculate ────────────────────────────────────────────────────────────
function calculate() {
  const out = document.getElementById('resultsBody');

  // ── Gather inputs ──
  const batCap  = parseFloat(document.getElementById('batCap').value);
  const batUnit = document.getElementById('batUnit').value;
  const batV    = parseFloat(document.getElementById('batV').value)   || 12.6;
  const dod     = parseFloat(document.getElementById('dod').value)    / 100;
  const batChem = document.getElementById('batChem').value;
  const tempRaw = parseFloat(document.getElementById('tempC').value);
  const tempUnit = document.getElementById('tempUnit').value;
  const tempC   = isNaN(tempRaw) ? 25 : (tempUnit === 'F' ? (tempRaw - 32) * 5/9 : tempRaw);
  const tDerate = tempDerate(batChem, tempC);
  const tempEntered = !isNaN(tempRaw);

  const solW      = parseFloat(document.getElementById('solW').value)     || 0;
  const solDerate = parseFloat(document.getElementById('solDerate').value)/ 100;
  const solHours  = parseFloat(document.getElementById('solHours').value) || 0;

  const radioTx  = parseFloat(document.getElementById('radioTx').value)  || 0;
  const radioRx  = parseFloat(document.getElementById('radioRx').value)  || 0;
  const txDuty   = parseFloat(document.getElementById('txDuty').value)   / 100;
  const radioHrs = parseFloat(document.getElementById('radioHrs').value) || 0;
  const radioV   = parseFloat(document.getElementById('radioV').value)   || 13.8;

  const laptopW  = parseFloat(document.getElementById('laptopW').value)  || 0;
  const laptopH  = parseFloat(document.getElementById('laptopHrs').value)|| 0;

  const misc = getMiscLoads();

  // ── Validate minimum inputs ──
  if (isNaN(batCap) || batCap <= 0) {
    out.innerHTML = `<div class="empty-result">${t('tools.power.empty')}</div>`;
    return;
  }

  // ── Battery usable energy ──
  // Normalize to Wh
  let batWh;
  if (batUnit === 'Ah') {
    batWh = batCap * batV;
  } else {
    batWh = batCap;
  }
  const usableWh = batWh * dod * tDerate;
  const usableAh = usableWh / batV;

  // ── Solar effective input (Wh/day) ──
  const solEffW   = solW * solDerate;           // effective panel watts
  const solWhDay  = solEffW * solHours;         // Wh delivered per day
  const solAh     = solWhDay / batV;            // Ah/day at battery voltage

  // ── Load calculations ──
  // Radio: blended average current scaled by active hours per day
  const radioOnA  = radioTx * txDuty + radioRx * (1 - txDuty);
  const radioOnW  = radioOnA * radioV;
  const radioAvgW = radioHrs > 0 ? radioOnW * (radioHrs / 24) : radioOnW;
  const radioAvgA = radioAvgW / batV;             // drawn from the battery, as every row and the total

  // Laptop: average watts over 24h
  const laptopAvgW = laptopH > 0 ? laptopW * (laptopH / 24) : 0;
  const laptopAvgA = laptopAvgW / batV;

  // Misc: sum
  const miscTotalA = misc.reduce((s, m) => s + m.amps, 0);
  const miscTotalW = miscTotalA * batV;

  // Total load (W and A, average continuous)
  const totalAvgW = radioAvgW + laptopAvgW + miscTotalW;
  const totalAvgA = totalAvgW / batV;

  // ── Rate derating (needs totalAvgA and batCapAh) ──
  const batCapAh  = batUnit === 'Ah' ? batCap : batCap / batV;
  const rDerate   = rateDerate(batChem, batCapAh, totalAvgA);
  const cRate     = totalAvgA > 0 && batCapAh > 0 ? totalAvgA / batCapAh : 0;
  // Re-apply rate derating to usable capacity
  const usableWhR = usableWh * rDerate;
  const usableAhR = usableWhR / batV;

  // ── Net load after solar ──
  const solAvgW   = solWhDay / 24;    // spread over 24h for net calc
  const netAvgW   = Math.max(0, totalAvgW - solAvgW);
  const netAvgA   = netAvgW / batV;

  // ── Runtime ──
  // Without solar
  const runtimeHr      = totalAvgA > 0 ? usableAhR / totalAvgA : Infinity;
  // With solar (net draw from battery)
  const runtimeSolarHr = netAvgA > 0 ? usableAhR / netAvgA : Infinity;
  // Solar fully covers load?
  const solarSufficient = solAvgW >= totalAvgW && solW > 0;

  // ── Build output ──
  let html = '';

  // Stat cards
  html += '<div class="results-grid">';

  // Usable capacity
  const tempDerateLabel = tempEntered ? ` · ${t('tools.power.x_temp', { x: tDerate.toFixed(2) })}` : '';
  const rateDerateLabel = rDerate < 0.99 ? ` · ${t('tools.power.x_rate', { x: rDerate.toFixed(2) })}` : '';
  html += `<div class="stat">
    <div class="stat-label">${t('tools.power.usable')}</div>
    <div class="stat-val">${usableAhR.toFixed(1)} Ah</div>
    <div class="stat-sub">${t('tools.power.usable.sub', { wh: usableWhR.toFixed(0), dod: dod * 100 | 0 })}${tempDerateLabel}${rateDerateLabel}</div>
  </div>`;

  // Temperature derating card (only when a temp was entered)
  if (tempEntered) {
    const pctLoss = ((1 - tDerate) * 100).toFixed(0);
    const tempDisp = tempUnit === 'F' ? tempRaw + ' °F' : tempC.toFixed(1) + ' °C';
    const derateClass = tDerate < 0.7 ? 'bad' : tDerate < 0.85 ? 'warn' : '';
    html += `<div class="stat">
      <div class="stat-label">${t('tools.power.temp_derate')}</div>
      <div class="stat-val ${derateClass}">×${tDerate.toFixed(2)}</div>
      <div class="stat-sub">${t('tools.power.temp_derate.sub', { chem: t(CHEM_SHORT[batChem]), temp: tempDisp, pct: pctLoss })}</div>
    </div>`;
  }

  // Rate derating card (only when meaningful, i.e. > 2% loss)
  if (cRate > 0 && rDerate < 0.98) {
    const rPctLoss = ((1 - rDerate) * 100).toFixed(0);
    const cRateStr = cRate >= 1 ? 'C/' + (1/cRate).toFixed(1) : 'C/' + Math.round(1/cRate);
    const rClass = rDerate < 0.75 ? 'bad' : rDerate < 0.90 ? 'warn' : '';
    html += `<div class="stat">
      <div class="stat-label">${t('tools.power.rate_derate')}</div>
      <div class="stat-val ${rClass}">×${rDerate.toFixed(2)}</div>
      <div class="stat-sub">${t('tools.power.rate_derate.sub', { chem: t(CHEM_SHORT[batChem]), rate: cRateStr, pct: rPctLoss })}</div>
    </div>`;
  }

  // Total load
  html += `<div class="stat">
    <div class="stat-label">${t('tools.power.total_load')}</div>
    <div class="stat-val ${totalAvgW === 0 ? 'warn' : ''}">${fmtW(totalAvgW)}</div>
    <div class="stat-sub">${t('tools.power.avg', { value: fmtA(totalAvgA) })}</div>
  </div>`;

  // Solar input
  if (solW > 0) {
    html += `<div class="stat">
      <div class="stat-label">${t('tools.power.solar_in')}</div>
      <div class="stat-val">${t('tools.power.wh_day', { wh: solWhDay.toFixed(0) })}</div>
      <div class="stat-sub">${t('tools.power.solar_in.sub', { w: solEffW.toFixed(0), ah: solAh.toFixed(1) })}</div>
    </div>`;
  }

  // Runtime without solar
  html += `<div class="stat">
    <div class="stat-label">${t('tools.power.runtime')}</div>
    <div class="stat-val ${runtimeClass(runtimeHr)}">${totalAvgA > 0 ? fmtHours(runtimeHr) : '—'}</div>
    <div class="stat-sub">${totalAvgA > 0 ? t('tools.power.battery_only') : t('tools.power.no_load')}</div>
  </div>`;

  // Runtime with solar
  if (solW > 0) {
    html += `<div class="stat">
      <div class="stat-label">${t('tools.power.runtime_solar')}</div>
      <div class="stat-val ${solarSufficient ? '' : runtimeClass(runtimeSolarHr)}">
        ${solarSufficient ? t('tools.power.indefinite') : (totalAvgA > 0 ? fmtHours(runtimeSolarHr) : '—')}
      </div>
      <div class="stat-sub">${solarSufficient ? t('tools.power.solar_covers') : t('tools.power.net_draw')}</div>
    </div>`;
  }

  // Recharge time (from flat, solar only)
  if (solW > 0 && solEffW > 0) {
    const rechargeH = usableWh / solEffW;
    html += `<div class="stat">
      <div class="stat-label">${t('tools.power.recharge')}</div>
      <div class="stat-val">${fmtHours(rechargeH)}</div>
      <div class="stat-sub">${t('tools.power.recharge.sub')}</div>
    </div>`;
  }

  html += '</div>'; // /results-grid

  // ── Load breakdown table ──
  if (totalAvgA > 0) {
    html += `<div class="sec-label" style="margin-top:.5rem;margin-bottom:.5rem;">${t('tools.power.breakdown')}</div>`;
    html += `<div style="overflow-x:auto"><table class="breakdown">
      <thead><tr><th>${t('tools.power.col.load')}</th><th style="text-align:right">${t('tools.power.col.avg_w')}</th><th style="text-align:right">${t('tools.power.col.avg_a')}</th><th>${t('tools.power.col.pct')}</th><th class="bar-cell"></th></tr></thead>
      <tbody>`;

    const rows = [];
    if (radioAvgW > 0) rows.push({
      label: t('tools.power.row.radio', { tx: Math.round(txDuty * 100), rx: Math.round((1 - txDuty) * 100), h: radioHrs.toFixed(1) }),
      w: radioAvgW, a: radioAvgA
    });
    if (laptopAvgW > 0) rows.push({
      label: t('tools.power.row.laptop', { h: laptopH.toFixed(1) }),
      w: laptopAvgW, a: laptopAvgA
    });
    misc.forEach(m => rows.push({ label: m.label, w: m.amps * batV, a: m.amps }));

    rows.forEach(r => {
      const pct = barPct(r.w, totalAvgW);
      html += `<tr>
        <td>${esc(r.label)}</td>
        <td class="val">${fmtW(r.w)}</td>
        <td class="val">${fmtA(r.a)}</td>
        <td class="pct">${pct.toFixed(1)}%</td>
        <td class="bar-cell"><div class="bar-bg"><div class="bar-fill" style="width:${pct.toFixed(1)}%"></div></div></td>
      </tr>`;
    });

    html += `</tbody>
      <tfoot>
        <tr class="total"><td>${t('tools.power.row.total')}</td><td class="val">${fmtW(totalAvgW)}</td><td class="val">${fmtA(totalAvgA)}</td><td class="pct">100%</td><td></td></tr>`;

    if (solW > 0) {
      html += `<tr class="solar-row"><td>${t('tools.power.row.solar')}</td><td class="val">−${fmtW(solAvgW)}</td><td class="val">−${fmtA(solAvgW/batV)}</td><td class="pct"></td><td></td></tr>`;
      html += `<tr class="net-row"><td>${t('tools.power.row.net')}</td><td class="val">${fmtW(netAvgW)}</td><td class="val">${fmtA(netAvgA)}</td><td class="pct"></td><td></td></tr>`;
    }

    html += `</tfoot></table></div>`;

    // Runtime bar (without solar)
    if (isFinite(runtimeHr) && runtimeHr > 0) {
      const maxBar = Math.max(runtimeHr, 72);
      const pctFill = Math.min(100, (runtimeHr / maxBar) * 100);
      const barColor = runtimeHr < 4 ? 'var(--red)' : runtimeHr < 12 ? 'var(--amber)' : 'var(--accent)';
      html += `<div class="runtime-bar-wrap">
        <div class="runtime-bar-label">${t('tools.power.bar.no_solar', { time: fmtHours(runtimeHr) })}</div>
        <div class="runtime-bar-track">
          <div class="runtime-bar-fill" style="width:${pctFill.toFixed(1)}%;background:${barColor}">
            ${runtimeHr >= 6 ? fmtHours(runtimeHr) : ''}
          </div>
        </div>
      </div>`;
    }

    if (solW > 0 && isFinite(runtimeSolarHr) && !solarSufficient) {
      const maxBar2 = Math.max(runtimeSolarHr, 72);
      const pctFill2 = Math.min(100, (runtimeSolarHr / maxBar2) * 100);
      const barColor2 = runtimeSolarHr < 4 ? 'var(--red)' : runtimeSolarHr < 12 ? 'var(--amber)' : 'var(--accent)';
      html += `<div class="runtime-bar-wrap" style="margin-top:.5rem">
        <div class="runtime-bar-label">${t('tools.power.bar.solar', { time: fmtHours(runtimeSolarHr) })}</div>
        <div class="runtime-bar-track">
          <div class="runtime-bar-fill" style="width:${pctFill2.toFixed(1)}%;background:${barColor2}">
            ${runtimeSolarHr >= 6 ? fmtHours(runtimeSolarHr) : ''}
          </div>
        </div>
      </div>`;
    }
  }

  out.innerHTML = html;
}

// ── Print report ─────────────────────────────────────────────────────────────
function printReport() {
  const batCap   = parseFloat(document.getElementById('batCap').value);
  const batUnit  = document.getElementById('batUnit').value;
  const batV     = parseFloat(document.getElementById('batV').value) || 12.6;
  const dod      = parseFloat(document.getElementById('dod').value) / 100;
  const batChem  = document.getElementById('batChem').value;
  const tempRaw  = parseFloat(document.getElementById('tempC').value);
  const tempUnit = document.getElementById('tempUnit').value;
  const tempC    = isNaN(tempRaw) ? 25 : (tempUnit === 'F' ? (tempRaw - 32) * 5/9 : tempRaw);
  const tDerate  = tempDerate(batChem, tempC);
  const tempEntered = !isNaN(tempRaw);
  const solW     = parseFloat(document.getElementById('solW').value) || 0;
  const solDer   = parseFloat(document.getElementById('solDerate').value) / 100;
  const solHours = parseFloat(document.getElementById('solHours').value) || 0;
  const radioTx  = parseFloat(document.getElementById('radioTx').value) || 0;
  const radioRx  = parseFloat(document.getElementById('radioRx').value) || 0;
  const txDuty   = parseFloat(document.getElementById('txDuty').value) / 100;
  const radioHrs = parseFloat(document.getElementById('radioHrs').value) || 0;
  const radioV   = parseFloat(document.getElementById('radioV').value) || 13.8;
  const laptopW  = parseFloat(document.getElementById('laptopW').value) || 0;
  const laptopH  = parseFloat(document.getElementById('laptopHrs').value) || 0;
  const misc     = getMiscLoads();
  if (isNaN(batCap) || batCap <= 0) {                   // said on the page, never a dialog
    document.getElementById('resultsBody').innerHTML = `<div class="empty-result">${t('tools.power.need_capacity')}</div>`;
    return;
  }

  const batWh      = batUnit === 'Ah' ? batCap * batV : batCap;
  const batCapAh   = batUnit === 'Ah' ? batCap : batCap / batV;
  const usableWh   = batWh * dod * tDerate;
  const solEffW    = solW * solDer;
  const solWhDay   = solEffW * solHours;
  const solAh      = solWhDay / batV;
  const radioAvgW  = radioHrs > 0 ? (radioTx*txDuty + radioRx*(1-txDuty)) * radioV * (radioHrs/24) : (radioTx*txDuty + radioRx*(1-txDuty)) * radioV;
  const laptopAvgW = laptopH > 0 ? laptopW * (laptopH / 24) : 0;
  const miscTotalW = misc.reduce((s, m) => s + m.amps * batV, 0);
  const totalAvgW  = radioAvgW + laptopAvgW + miscTotalW;
  const totalAvgA  = totalAvgW / batV;
  const rDerate    = rateDerate(batChem, batCapAh, totalAvgA);
  const cRate      = totalAvgA > 0 && batCapAh > 0 ? totalAvgA / batCapAh : 0;
  const usableWhR  = usableWh * rDerate;
  const usableAhR  = usableWhR / batV;
  const solAvgW    = solWhDay / 24;
  const netAvgW    = Math.max(0, totalAvgW - solAvgW);
  const netAvgA    = netAvgW / batV;
  const runtimeHr  = totalAvgA > 0 ? usableAhR / totalAvgA : Infinity;
  const runtimeSolHr = netAvgA > 0 ? usableAhR / netAvgA : Infinity;
  const solSuff    = solAvgW >= totalAvgW && solW > 0;
  const chemLabel  = t(CHEM_LONG[batChem]);
  const tempDisp   = !tempEntered ? t('tools.power.report.temp_standard') : (tempUnit === 'F' ? tempRaw + ' °F' : tempC.toFixed(1) + ' °C');

  function row(l, v, n) { return '<tr><td class="rl">' + l + '</td><td class="rv">' + v + '</td><td class="rn">' + (n||'') + '</td></tr>'; }

  const loadRows = [];
  if (radioAvgW > 0) loadRows.push({ label: t('tools.power.report.radio', { tx: Math.round(txDuty * 100), h: radioHrs.toFixed(1) }), w: radioAvgW, a: radioAvgW/batV });
  if (laptopAvgW > 0) loadRows.push({ label: t('tools.power.row.laptop', { h: laptopH.toFixed(1) }), w: laptopAvgW, a: laptopAvgW/batV });
  misc.forEach(m => loadRows.push({ label: m.label, w: m.amps*batV, a: m.amps }));
  const loadTR = loadRows.map(r => '<tr><td class="rl">' + esc(r.label) + '</td><td class="rv">' + r.w.toFixed(1) + ' W</td><td class="rv">' + r.a.toFixed(2) + ' A</td><td class="rn">' + (totalAvgW > 0 ? ((r.w/totalAvgW)*100).toFixed(1) + '%' : '') + '</td></tr>').join('');

  const statCard = (label, val, sub, cls) => '<div class="stat"><div class="stat-label">' + label + '</div><div class="stat-val ' + (cls||'') + '">' + val + '</div><div class="stat-sub">' + sub + '</div></div>';
  const stats = [
    statCard(t('tools.power.usable'), usableAhR.toFixed(1) + ' Ah', t('tools.power.usable.sub', { wh: usableWhR.toFixed(0), dod: dod * 100 | 0 })),
    statCard(t('tools.power.total_load'), totalAvgW.toFixed(1) + ' W', t('tools.power.avg', { value: totalAvgA.toFixed(2) + ' A' })),
    statCard(t('tools.power.runtime'), totalAvgA > 0 ? fmtHours(runtimeHr) : '—', t('tools.power.battery_only'), runtimeHr < 4 ? 'bad' : runtimeHr < 12 ? 'warn' : ''),
    solW > 0 ? statCard(t('tools.power.runtime_solar'), solSuff ? t('tools.power.indefinite') : fmtHours(runtimeSolHr), solSuff ? t('tools.power.solar_covers') : t('tools.power.net_draw')) : '',
    tempEntered ? statCard(t('tools.power.temp_derate'), '×' + tDerate.toFixed(2), t('tools.power.report.loss', { what: tempDisp, pct: ((1 - tDerate) * 100).toFixed(0) }), tDerate < 0.7 ? 'bad' : tDerate < 0.85 ? 'warn' : '') : '',
    rDerate < 0.98 && cRate > 0 ? statCard(t('tools.power.rate_derate'), '×' + rDerate.toFixed(2), t('tools.power.report.loss', { what: cRate >= 1 ? 'C/' + (1 / cRate).toFixed(1) : 'C/' + Math.round(1 / cRate), pct: ((1 - rDerate) * 100).toFixed(0) }), rDerate < 0.75 ? 'bad' : rDerate < 0.90 ? 'warn' : '') : ''
  ].join('');

  const now = new Date().toLocaleString(language());
  const html = '<!DOCTYPE html><html lang="' + language() + '"><head><meta charset="UTF-8"><title>' + esc(t('tools.power.report.title')) + '</title>' +
    '<style>*{box-sizing:border-box;margin:0;padding:0;}' +
    'body{font-family:monospace;font-size:13px;color:#111;background:#fff;padding:20px 28px;}' +
    'h1{font-size:17px;text-transform:uppercase;letter-spacing:.06em;margin-bottom:2px;}' +
    '.meta{color:#888;font-size:11px;margin-bottom:16px;}' +
    '.sec{margin-bottom:16px;}.sec-title{font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:#888;border-bottom:1px solid #ccc;padding-bottom:3px;margin-bottom:8px;}' +
    'table{width:100%;border-collapse:collapse;}.rl{color:#555;width:200px;padding:2px 0;vertical-align:top;}.rv{font-weight:700;padding:2px 12px 2px 0;white-space:nowrap;}.rn{color:#888;font-size:11px;}' +
    '.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:12px;}' +
    '.stat{border:1px solid #ccc;border-radius:5px;padding:7px 10px;}' +
    '.stat-label{font-size:10px;text-transform:uppercase;letter-spacing:.08em;color:#888;margin-bottom:3px;}' +
    '.stat-val{font-size:18px;font-weight:700;}.stat-sub{font-size:11px;color:#888;margin-top:2px;}' +
    '.warn{color:#b45309;}.bad{color:#b91c1c;}' +
    '@media print{body{padding:8px 14px;}}' +
    '</style></head><body>' +
    '<h1>' + esc(t('tools.power.report.title')) + '</h1><div class="meta">' + esc(t('tools.power.report.generated', { time: now })) + '</div>' +
    '<div class="sec"><div class="sec-title">' + t('tools.power.battery') + '</div><table>' +
      row(t('tools.power.capacity'), batCap + ' ' + batUnit, batUnit === 'Ah' ? t('tools.power.report.wh_total', { wh: batWh.toFixed(0) }) : '') +
      row(t('tools.power.report.voltage'), batV + ' V', '') +
      row(t('tools.power.report.chemistry'), chemLabel, '') +
      row(t('tools.power.report.dod'), (dod*100|0) + '%', '') +
      row(t('tools.power.report.temperature'), tempDisp, tempEntered ? t('tools.power.report.factor', { x: tDerate.toFixed(2) }) : '') +
    '</table></div>' +
    (solW > 0 ? '<div class="sec"><div class="sec-title">' + t('tools.power.report.solar') + '</div><table>' +
      row(t('tools.power.report.panel'), t('tools.power.report.rated', { w: solW }), t('tools.power.report.effective', { w: solEffW.toFixed(0) })) +
      row(t('tools.power.report.derate_hours'), (solDer*100|0) + '% / ' + t('tools.power.report.h_day', { h: solHours }), '') +
      row(t('tools.power.report.yield'), t('tools.power.wh_day', { wh: solWhDay.toFixed(0) }), t('tools.power.report.ah_day', { ah: solAh.toFixed(1) })) +
    '</table></div>' : '') +
    '<div class="sec"><div class="sec-title">' + t('tools.power.report.loads') + '</div><table>' +
    '<thead><tr>' +
    '<th style="text-align:left;font-weight:normal;color:#888;font-size:11px" class="rl">' + t('tools.power.col.load') + '</th>' +
    '<th style="text-align:left;font-weight:normal;color:#888;font-size:11px" class="rv">' + t('tools.power.col.avg_w') + '</th>' +
    '<th style="text-align:left;font-weight:normal;color:#888;font-size:11px" class="rv">' + t('tools.power.col.avg_a') + '</th>' +
    '<th style="text-align:left;font-weight:normal;color:#888;font-size:11px" class="rn">%</th>' +
    '</tr></thead><tbody>' + loadTR + '</tbody>' +
    '<tfoot><tr style="border-top:1px solid #ccc;font-weight:700"><td class="rl">' + t('tools.power.report.total') + '</td>' +
    '<td class="rv">' + totalAvgW.toFixed(1) + ' W</td><td class="rv">' + totalAvgA.toFixed(2) + ' A</td><td></td></tr></tfoot>' +
    '</table></div>' +
    '<div class="sec"><div class="sec-title">' + t('tools.grid.results') + '</div><div class="grid">' + stats + '</div></div>' +
    '</body></html>';

  // The report window is about:blank and inherits this page's CSP, which forbids
  // inline script, so the print is started from here instead of from the report.
  const w = window.open('', '_blank');
  w.document.write(html);
  w.document.close();
  w.focus();
  w.print();
}

// ── Initial state ─────────────────────────────────────────────────────────────
calculate();

document.getElementById('printBtn').addEventListener('click', () => printReport());
document.getElementById('batChem').addEventListener('change', () => onChemChange());
document.getElementById('tempUnit').addEventListener('change', () => onTempUnitChange());
document.getElementById('addMiscBtn').addEventListener('click', () => addMisc());

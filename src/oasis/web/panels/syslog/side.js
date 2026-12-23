// SYSLOG's right-hand column: DIAG's reading of what the chosen event is about,
// as it is NOW (the rows are /api/diag's, read when the bus says something
// changed); with nothing chosen, the station at a glance. Markup only: the
// panel wires the clicks (data-key, data-open, data-only, data-all, data-back).

import { deviceName } from '/js/event-words.js';
import { t } from '/js/texts.js';
import { OWNERS, gateLamps, rowClass, stateKey, unitClass } from '/panels/diag/model.js';
import { answer, name, say } from '/panels/diag/reading.js';
import { GATE_TEXT, OWNER_TEXT } from '/panels/diag/words.js';
import { awaited, counts, notRunning } from './about.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const OWNER_CLASS = { service: 'down', system: 'warn', operator: 'plain', running: 'up', nothing: 'none' };
const seg = (inner) => `<span class="seg con-seg">${inner}</span>`;

// The station: DIAG's counts, a lamp each, then every service not running.
function station(rows, devices) {
  const n = counts(rows);
  const tally = OWNERS.map((o) => `<div class="sl-line ${OWNER_CLASS[o]}${n[o] ? ' on' : ''}"><span class="sl-lamp"></span>`
    + `<span class="sl-lab">${esc(t(o === 'service' ? 'diag.section.fault' : OWNER_TEXT[o]))}</span><b>${n[o]}</b></div>`).join('');
  const out = notRunning(rows);
  const list = out.map((r) => {
    // gpsd has no feeder (automatic): reading r.feeder here took the whole panel down.
    const gone = gateLamps(r).some((g) => g.gone) ? awaited(r) : null;
    return `<div class="sl-row ${rowClass(r)}" role="button" tabindex="0" data-key="${esc(r.key)}"><b>${esc(name(r))}</b>`
      + `<i>${esc(t(stateKey(r)))}</i>${gone ? `<span class="sl-gone">${esc(t('syslog.dx.gone', {
        device: deviceName(devices, gone) }))}</span>` : ''}</div>`;
  }).join('');
  const fault = n.service + n.system;
  return `<div class="sl-tally">${tally}</div>`
    + `<div class="con-sec sl-sec"><span>${esc(t('syslog.dx.not_running'))}</span><span>${out.length}</span></div>${list}`
    + `<div class="sl-note">${esc(t(fault ? 'syslog.dx.faults' : out.length ? 'syslog.dx.no_fault' : 'syslog.dx.all_running'))}</div>`;
}

// One service: its state word, who holds it, the gates one a line, its units.
function service(r, rows, devices, about) {
  const cls = rowClass(r);
  const fed = about && about.keys.length > 1
    ? `<div class="sl-chips"><span class="sl-lab">${esc(t('syslog.dx.feeds', { device: deviceName(devices, about.device) }))}</span>`
      + seg(about.keys.map((k) => rows.find((x) => x.key === k)).filter(Boolean).map((x) =>
        `<button type="button" data-key="${esc(x.key)}" aria-pressed="${x.key === r.key}">${esc(name(x))}</button>`).join(''))
      + '</div>' : '';
  const gates = gateLamps(r).map((g) => `<div class="sl-line sl-gate ${g.lamp} ${g.gone ? 'warn' : cls}"><span class="sl-lamp"></span>`
    + `<span class="sl-lab">${esc(t(GATE_TEXT[g.gate]))}</span><span class="sl-ans">${g.lamp === 'off' && g.answer === 'off' ? '' : esc(answer(r, g, devices))}</span></div>`).join('');
  const units = r.units.map((u) => `<div class="sl-unit ${unitClass(u)}"><b title="${esc(u.unit)}">${esc(u.unit)}</b>`
    + `<i>${esc(u.active || t('diag.state.unknown'))}</i></div>`).join('');
  return `<div class="sl-who ${cls}"><div class="sl-name"><b>${esc(name(r))}</b><i>${esc(t(stateKey(r)))}</i></div><p>${say(r, devices)}</p></div>${fed}`
    + `<div class="con-sec sl-sec"><span>${esc(t('diag.why'))}</span><span>${esc(t('syslog.dx.first_no'))}</span></div><div class="sl-gates">${gates}</div>`
    + `<div class="con-sec sl-sec"><span>${esc(t('diag.chain'))}</span><span>${esc(t('syslog.dx.units', { n: r.units.length }))}</span></div>`
    + `<div class="sl-units">${units}</div>`;
}

/** {html, act} for the column. choice: null (the station), {key} (a service), {about, key} (an event's). */
export function render({ choice, rows, devices, only }) {
  if (!choice) return { html: station(rows, devices), act: '' };
  const back = seg(`<button type="button" data-back>${esc(t('syslog.dx.back'))}</button>`);
  const about = choice.about || null;
  if (about && about.kind === 'disk') {
    return { html: `<div class="sl-note">${esc(t('syslog.dx.disk'))}</div>`,
      act: back + seg(`<button type="button" data-storage>${esc(t('syslog.dx.storage'))}</button>`) };
  }
  const r = choice.key ? rows.find((x) => x.key === choice.key) : null;
  if (!r) return { html: `<div class="sl-note">${esc(t('syslog.dx.station'))}</div>`, act: back };
  const mine = only && only.key === r.key;
  return {
    html: service(r, rows, devices, about),
    act: back + seg(`<button type="button" data-open="${esc(r.key)}">${esc(t('syslog.dx.open'))}</button>`)
      + seg(`<button type="button" data-only="${esc(r.key)}" aria-pressed="${mine}">${esc(t('syslog.dx.only'))}</button>`
        + `<button type="button" data-all aria-pressed="${!only}">${esc(t('syslog.dx.all'))}</button>`),
  };
}

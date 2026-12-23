// DIAG's HOST view: the machine OASIS runs on (/api/diag/host, read on a look
// and on REFRESH, never polled). What OASIS uses is named from oasis-state's
// hardware.devices and hardware.services.

import { subscribe } from '/js/events.js';
import { formatDate, t, serviceName } from '/js/texts.js';
import { size } from './station-model.js';
import { DISK_TEXT, FLAGS, FLAG_TEXT, PIN_TEXT, VOLT_TEXT, bootChips, budgetClass, flagWord, ghz, lit, oasisUse, partName, powerWord, shortBoard, tunerText, upWords,
  usbCount }
  from './host-model.js';

const st = { el: null, d: null, busy: false, devices: [], services: [] };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const q = (id) => st.el.querySelector(`#dg-${id}`);
const note = (key) => `<div class="dg-note">${esc(t(key))}</div>`;
const lamps = (n, count, cls = 'on') => Array.from({ length: count }, (_, i) => `<i${i < n ? ` class="${cls}"` : ''}></i>`).join('');
const sec = (key, right = '', vars = {}) => `<div class="dg-sec con-sec"><span>${esc(t(key, vars))}</span><span>${esc(right)}</span></div>`;
const kv = (rows) => `<dl class="dg-kv">${rows.map(([k, v]) => (k === '#' ? `<div class="dg-kv-h">${esc(t(v))}</div>`
  : `<dt>${esc(t(k))}</dt><dd title="${esc(v)}">${esc(v ?? '—')}</dd>`)).join('')}</dl>`;
const find = (cls, name, small, tag, sub, extra = '') => `<div class="dg-find dg-ltr ${cls}${extra}"><b>${esc(name)}`
  + `${small ? ` <small>${esc(small)}</small>` : ''}</b><i>${esc(tag)}</i>${sub == null ? '' : `<span title="${esc(sub)}">${esc(sub)}</span>`}</div>`;

/** "RTL-SDR · ADS-B": the kind and what it feeds; FREE when it feeds nothing. */
function useTag(use) {
  const kind = t(`hardware.${use.kind}`);
  return `${kind} · ${use.services.length ? use.services.map((s) => serviceName(s)).join(', ') : t('diag.host.free')}`;
}

// -- the bar ----------------------------------------------------------------------------

function renderBar() {
  const d = st.d;
  const set = (id, html, cls = '') => { q(id).innerHTML = html; q(id).className = `con-cell-v dg-k ${cls}`; };
  if (!d) { ['h-board', 'h-cpu', 'h-ram', 'h-disk', 'h-usb', 'h-power'].forEach((id) => set(id, '&mdash;')); return; }
  const c = d.cpu, u = d.usb, disk = (d.disks || []).find((x) => x.parts.some((p) => p.mount === '/')) || (d.disks || [])[0];
  set('h-board', esc(shortBoard(d.board.model) || '—'));
  set('h-cpu', c ? `${c.cores.length} × ${esc((c.model || c.arch || '').replace('Cortex-', ''))} <small>${esc(t('diag.host.ghz', { n: ghz(c.max) }))}</small>` : '&mdash;');
  set('h-ram', d.memory ? esc(size(d.memory.ram)) : '&mdash;');
  set('h-disk', disk ? `${esc(DISK_TEXT[disk.kind] ? t(DISK_TEXT[disk.kind]) : disk.name)} <small>${esc(size(disk.size))}</small>` : '&mdash;');
  set('h-usb', u ? `${usbCount(u)} <small>${esc(u.budget_ma ? t('diag.host.ma_of', { n: u.declared_ma, of: u.budget_ma }) : t('diag.host.ma', { n: u.declared_ma }))}</small>` : '&mdash;',
    u ? budgetClass(u.declared_ma, u.budget_ma) : '');
  const p = powerWord(d.power);
  set('h-power', p.key ? esc(t(p.key)) : '&mdash;', p.cls);
}

// -- the cards --------------------------------------------------------------------------

function renderMachine() {
  const { board: b, cpu: c, memory: m, system: s } = st.d;
  const clock = c && c.max ? (c.min === c.max ? t('diag.host.clock.fixed', { max: ghz(c.max), gov: c.governor || '—' })
    : t('diag.host.clock.range', { min: ghz(c.min), max: ghz(c.max), gov: c.governor || '—' })) : null;
  const cores = c ? `<div class="dg-cores">${c.cores.map((k, i) => `<div><div class="dg-cl">${lamps(lit(k.mhz, c.max, 10), 10)}</div>`
    + `<div class="dg-lab">${esc(t('diag.host.core', { n: i }))}</div><div>${esc(k.mhz ? t('diag.host.ghz', { n: ghz(k.mhz) }) : '—')}</div></div>`).join('')}</div>` : '';
  const swap = !m ? null : !m.swap ? t('diag.host.swap.none') : m.swap === m.swap_free
    ? t('diag.host.swap.unused', { size: size(m.swap), kind: m.swap_kind || '' })
    : t('diag.host.swap.used', { size: size(m.swap), kind: m.swap_kind || '', used: size(m.swap - m.swap_free) });
  const up = s && upWords(s.up_s);
  q('h-machine').innerHTML = kv([['diag.host.board', b.model], ['diag.host.revision', b.revision], ['diag.host.serial', b.serial],
    ['#', 'diag.host.sec.processor'],
    ['diag.host.cpu', c ? t('diag.host.cpu.value', { n: c.cores.length, model: c.model || '—', arch: c.arch || '' }) : null],
    ['diag.host.clock', clock]])
    + cores
    + kv([['#', 'diag.host.sec.memory'],
      ['diag.host.ram', m ? t('diag.host.ram.value', { size: size(m.ram), pct: Math.round(100 * (1 - m.available / m.ram)) }) : null],
      ['diag.host.swap', swap],
      ['#', 'diag.host.sec.system'], ['diag.host.os', s && s.os], ['diag.host.kernel', s && s.kernel],
      ['diag.host.python', s && s.python], ['diag.host.firmware', s && s.firmware], ['diag.host.up', up ? t(up.key, up.vars) : null]]);
}

function renderPower() {
  const p = st.d.power;
  if (!p) { q('h-pwr').innerHTML = note('diag.host.power.not_pi'); return; }
  const flags = FLAGS.map((f) => {
    const w = flagWord(p.flags, f);
    return `<div class="${w.cls} on"><div class="dg-lamp"></div><div class="dg-lab">${esc(t(FLAG_TEXT[f]))}</div>`
      + `<div class="dg-say">${esc(t(w.key))}</div></div>`;
  }).join('');
  const volts = (p.supply_v != null ? [['supply', p.supply_v]] : []).concat(Object.entries(p.volts))
    .filter(([k]) => VOLT_TEXT[k])
    .map(([k, v]) => [VOLT_TEXT[k], t('diag.host.volts', { n: v.toFixed(k === 'supply' ? 2 : 3) })]);
  q('h-pwr').innerHTML = `<div class="dg-tally">${flags}</div>${kv(volts)}<div class="dg-help">${esc(t('diag.host.power.help'))}</div>`;
}

function usbRow(d) {
  const use = oasisUse(d, st.devices, st.services);
  const name = [d.maker, d.product].filter(Boolean).join(' ') || `${d.vid}:${d.pid}`;
  const tag = use ? useTag(use) : d.part_of ? t('diag.host.part_of', { kind: t(`hardware.${d.part_of}`) })
    : d.hub ? t('diag.host.hub') : t('diag.host.not_oasis');
  const sub = [d.port, `${d.vid}:${d.pid}`, d.serial ? t('diag.host.serial.value', { serial: d.serial }) : t('diag.host.serial.none'),
    tunerText(d, st.devices, t) || null,
    d.speed ? t('diag.host.mbps', { n: d.speed }) : null, d.ma != null ? t('diag.host.ma', { n: d.ma }) : null,
    d.from_pi ? null : t('diag.host.hub_supply')].filter(Boolean).join(' · ');
  return find(use ? use.cls : d.part_of ? 'none' : 'plain', name, null, tag, sub, d.port.includes('.') ? ' dg-sub' : '');
}

function renderUsb() {
  const u = st.d.usb;
  q('h-usb-n').textContent = u ? t('diag.host.devices', { n: usbCount(u) }) : '';
  if (!u) { q('h-usbs').innerHTML = note('diag.host.unreadable'); q('h-budget').innerHTML = ''; return; }
  const cls = budgetClass(u.declared_ma, u.budget_ma);
  q('h-budget').className = `dg-budget ${cls}`;
  q('h-budget').innerHTML = `<div class="dg-bt"><b>${esc(t('diag.host.ma', { n: u.declared_ma }))}</b>`
    + `<span>${esc(u.budget_ma ? t('diag.host.usb.of', { n: u.budget_ma }) : t('diag.host.usb.no_budget'))}</span></div>`
    + (u.budget_ma ? `<div class="dg-bl">${lamps(lit(u.declared_ma, u.budget_ma, 20), 20)}</div>` : '')
    + `<div class="dg-help">${esc(t('diag.host.usb.help'))}</div>`;
  q('h-usbs').innerHTML = u.buses.map((b) => sec(b.usb ? 'diag.host.bus' : 'diag.host.bus_plain', b.devices.length || '', { n: b.bus, usb: b.usb })
    + (b.devices.length ? b.devices.map(usbRow).join('') : note('diag.host.usb.empty'))).join('');
}

function renderBoards() {
  const { sound, boot_config: boot, header } = st.d;
  const cards = (sound || []).map((c) => {
    const use = oasisUse(c, st.devices, st.services);
    return find(use ? 'up' : 'plain', c.id, c.name !== c.id ? c.name : null, use ? t(`hardware.${use.kind}`) : '', null);
  }).join('');
  const chips = bootChips(boot).map((c) => `<span>${esc(c.key ? t(c.key, { n: c.n }) : c.text)}</span>`).join('');
  q('h-boards').innerHTML = sec('diag.host.sec.sound', sound ? sound.length : '') + (sound ? cards || note('diag.host.none') : note('diag.host.unreadable'))
    + sec('diag.host.sec.boot') + (boot ? `<div class="dg-chips">${chips}</div>` : note('diag.host.no_boot'))
    + sec('diag.host.sec.header') + (header ? kv(['i2c', 'spi', 'uart', 'bluetooth']
      .map((k) => [PIN_TEXT[k], header[k].length ? header[k].join(', ') : t('diag.host.none')])) : note('diag.host.unreadable'));
}

function renderDisks() {
  const disks = st.d.disks;
  q('h-disks').innerHTML = !disks ? note('diag.host.unreadable') : disks.map((d) => find('plain', d.name, d.model,
    DISK_TEXT[d.kind] ? t(DISK_TEXT[d.kind]) : (d.kind || ''), [size(d.size), d.removable ? t('diag.host.removable') : null].filter(Boolean).join(' · '))
    + d.parts.map((p) => `<div class="dg-part"><b>${esc(partName(d.name, p.name))}</b><span title="${esc(p.mount || '')}">`
      + `${esc([p.mount, p.fstype].filter(Boolean).join(' · ') || '—')}</span><span>${esc(size(p.size))}</span></div>`).join('')).join('');
}

function renderNet() {
  const nets = st.d.network;
  q('h-net').innerHTML = !nets ? note('diag.host.unreadable') : nets.map((n) => {
    const link = n.mbps ? t('diag.host.mbps', { n: n.mbps }) : n.wireless ? t('diag.host.net.wifi') : n.up ? null : t('diag.host.net.no_link');
    const ips = n.ipv4.map((ip) => (ip.startsWith('169.254.') ? t('diag.host.net.link_local', { ip }) : ip));
    return find(n.up ? 'up' : 'none', n.name, n.driver, t(n.up ? 'diag.host.net.up' : 'diag.host.net.down'),
      [link, ...ips, n.mac].filter(Boolean).join(' · '));
  }).join('');
}

function render() {
  q('h-refresh').disabled = st.busy;
  q('h-read').textContent = st.d ? formatDate(new Date(st.d.at * 1000), { hour: '2-digit', minute: '2-digit', hour12: false }) : '—';
  renderBar();
  if (!st.d) return;
  renderMachine(); renderPower(); renderUsb(); renderBoards(); renderDisks(); renderNet();
}

/** Read the machine now. */
export async function load() {
  if (st.busy) return;
  st.busy = true;
  render();
  try {
    const r = await fetch('/api/diag/host', { cache: 'no-store' });
    const d = await r.json();
    if (d.ok) st.d = d;
  } catch (_) { /* the last reading stays */ }
  st.busy = false;
  render();
}

export function mount(el) {
  st.el = el;
  q('h-refresh').addEventListener('click', load);
  subscribe('hardware.devices', (env) => { st.devices = env.data || []; if (st.d) render(); });
  subscribe('hardware.services', (env) => { st.services = env.data || []; if (st.d) render(); });
}

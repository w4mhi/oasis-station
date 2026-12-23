// The status cards, the masthead's tiles (decided 2026-10-08, from the mockup the
// maintainer chose): four lines, the name (its icon blinks when the tile's data
// arrives), the state, the marker (counts or an LED meter), the source (device,
// port, serial); the rest opens in a drawer under it (tiles.js). Markup only;
// status.js, gps.js, data.js, services.js and safety.js paint them by id.

import { t } from '/js/texts.js';
import { FAN_SVG } from './fan.js';
import { ICONS } from './icons.js';

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const gpsCell = (id, key) => `<div class="gps-cell"><span class="gps-lbl">${esc(t(key))}</span>`
  + `<span class="gps-val" id="gps-${id}">—</span></div>`;
const SERVICE_ICON = { webssh: 'console', wlrf: 'net', rmsgw: 'rf', nwr: 'weather', gw: 'rf', feed: 'rf', adsb: 'plane' };
const leds = (id) => `<span class="leds" id="${id}" aria-hidden="true"></span>`;

// A tile: the face's four lines (a button at the end of the first, `act`), then the
// drawer, when it has one. No dot: the tile wears its state.
const tile = ({ cls, id, title, icon, name, act = '', value, mark, line, more }) => `<div class="card tile ${cls}" id="${id}"`
  + `${more ? ' role="button" tabindex="0" aria-expanded="false"' : ''}${title ? ` title="${esc(title)}"` : ''}>`
  + `<div class="tile-face"><span class="tile-top">${ICONS[icon]}<span class="tile-name">${name}</span>${act}</span>`
  + `${value}<span class="tile-mark">${mark}</span>${line}</div>${more ? `<div class="tile-more">${more}</div>` : ''}</div>`;

const gps = () => tile({ cls: 'gps-card absent', id: 'gps-card', title: t('layout.gps.title'), icon: 'gps', name: 'GPS',
  value: `<span class="card-badge tile-val" id="gps-badge">${esc(t('state.no_device'))}</span>`,
  mark: '<span id="gps-mark">—</span>',
  // The source, and at the bottom right the grid it puts the station in.
  line: `<span class="tile-line gps-line"><span class="gps-iface" id="gps-iface"></span>`
    + `<span class="gps-grid" id="gps-grid" title="${esc(t('layout.gps.grid_tip'))}"></span></span>`,
  more: `<div class="gps-card-grid">${gpsCell('sats', 'layout.gps.sats')}${gpsCell('hdop', 'layout.gps.hdop')}${gpsCell('alt', 'layout.gps.alt')}
  ${gpsCell('lat', 'layout.gps.lat')}${gpsCell('lon', 'layout.gps.lon')}${gpsCell('clock', 'layout.gps.clock')}</div>
  <div class="card-status gps-rtc" id="gps-rtc" title="${esc(t('layout.gps.rtc.title'))}"><span class="pwr-lbl">${esc(t('layout.gps.rtc'))}</span>
  <span class="pwr-val" id="gps-rtc-val">—</span></div>
  <div class="card-status gps-status" id="gps-status"><span class="pwr-lbl">${esc(t('layout.gps.status'))}</span>
  <span class="pwr-val" id="gps-status-val">—</span></div>` });

const coreRow = (id, key) => `<span class="core-name core-row-${id}"><span class="svc-dot" id="core-dot-${id}"></span>`
  + `<span class="svc-name">${esc(t(key))}</span></span><span class="svc-engine core-row-${id}" id="core-${id}-engine"></span>`
  + `<span class="svc-sub core-row-${id}" id="core-sub-${id}">—</span>`;

// CORE: how many of its rows are up, which they are, then the station's units (its
// drawer changes them) and the uptime.
const core = () => tile({ cls: 'clk-placeholder', id: 'clk-placeholder', icon: 'server', name: esc(t('layout.core')),
  value: '<span class="card-badge tile-val" id="core-face">—</span>',
  mark: '<span id="core-mark">—</span>',
  line: `<span class="tile-line"><span id="units-face">—</span> · <span class="core-uptime" id="core-uptime" title="${esc(t('layout.core.uptime.title'))}">—</span></span>`,
  more: `<div class="core-grid">${coreRow('flask', 'layout.core.flask')}${coreRow('wsgi', 'layout.core.wsgi')}
  ${coreRow('gpsd', 'layout.core.gpsd')}${coreRow('aprs', 'layout.core.aprs')}</div>
  <p class="core-hint" id="core-hint" hidden></p>
  <button type="button" class="core-units mast-pill" id="core-units" title="${esc(t('layout.core.units.title'))}">
  <span class="core-units-lbl">${esc(t('layout.core.units'))}</span><span class="core-units-val" id="units-val">—</span></button>` });

// DATA: the station's datasets and their age (layout/data.js fills it).
const data = () => tile({ cls: 'spare-card absent', id: 'spare-card', icon: 'data', name: esc(t('layout.data')),
  value: '<span class="card-badge tile-val" id="data-face">—</span>',
  mark: '<span id="data-mark">—</span>', line: '<span class="tile-line" id="data-line"></span>',
  more: `<div class="data-act"><button type="button" class="sbtn ok" id="data-update" hidden>${esc(t('layout.data.update'))}</button></div>
  <div class="data-rows" id="data-rows"><div class="svc-sub">${esc(t('layout.data.not_installed'))}</div></div>` });

// A service: its state and what it hears (the flow's reading); its meter, ten
// LEDs and the lead; its source (kind, serial, frequency; its page's port;
// INTERNET). START / STOP at the top right, OPEN at the bottom right, on the face:
// no drawer (the maintainer, 2026-10-17, B of the mock-up: STOP was hidden in it).
// OPEN goes to its page, or to its panel (layout.json "panel": Winlink RF, WEATHER).
function serviceCard(c) {
  const open = c.open_port || c.page || c.panel ? `<button type="button" class="sbtn nav svc-open" id="open-${c.id}" disabled>${esc(t('layout.service.open'))}</button>` : '';
  const power = c.service ? `<button type="button" class="sbtn ok svc-power" id="power-${c.id}" hidden>${esc(t('layout.service.start'))}</button>` : '';
  return tile({ cls: 'svc-card absent', id: `card-${c.id}`, icon: SERVICE_ICON[c.id] || 'rf', name: esc(c.title), act: power,
    value: `<span class="card-badge tile-val" id="badge-${c.id}">${esc(t('state.not_installed'))}</span>`,
    mark: `<span class="svc-meter" id="meter-${c.id}" hidden>${leds(`leds-${c.id}`)}<span class="svc-reading" id="reading-${c.id}"></span></span>`,
    line: `<span class="tile-foot"><span class="svc-sub tile-line" id="sub-${c.id}">—</span>${open}</span>` });
}

// CPU: load, temperature and RAM, the load as LEDs, the power as OK or WARN; the
// power's message, the cores, SYSTEM (RAM, disk, temperature, uptime: the maintainer,
// 2026-11-06, "a system status info") and the processes in the drawer.
const cpu = () => tile({ cls: 'cpu-card', id: 'cpu-card', title: t('layout.cpu.title'), icon: 'cpu', name: 'CPU',
  value: '<span class="tile-val cpu-vals"><span class="val" id="cpu-pct">—</span><span class="sep">·</span>'
    + '<span class="val" id="cpu-temp">—</span><span class="sep">·</span><span class="val" id="cpu-ram">—</span></span>',
  mark: `${leds('cpu-leds')}<span class="mark-k">${esc(t('layout.cpu.load'))}</span><span id="cpu-loadavg"></span>`,
  line: '<span class="tile-line pwr-face" id="cpu-power-face">—</span>',
  more: `<div class="cpu-power" id="cpu-power" title="${esc(t('layout.cpu.power.title'))}"><span class="pwr-lbl">${esc(t('layout.cpu.power'))}</span>
  <span class="pwr-val" id="pwr-val">—</span></div>
  <div id="cpu-cores"></div>
  <div class="proc-hdr"><span class="card-name">${esc(t('layout.cpu.system'))}</span></div>
  <div class="mem-row"><span class="core-lbl">${esc(t('layout.cpu.ram'))}</span><span><span class="sys-of" id="sys-ram-of">—</span> <span class="val" id="cpu-ram-pct">—</span></span></div>
  <div class="mem-row"><span class="core-lbl">${esc(t('layout.cpu.disk'))}</span><span><span class="sys-of" id="sys-disk-of">—</span> <span class="val" id="cpu-disk">—</span></span></div>
  <div class="mem-row"><span class="core-lbl">${esc(t('layout.cpu.what.temp'))}</span><span class="val" id="sys-temp">—</span></div>
  <div class="mem-row"><span class="core-lbl">${esc(t('layout.cpu.uptime'))}</span><span class="val" id="sys-uptime">—</span></div>
  <div class="proc-hdr"><span class="card-name">${esc(t('layout.procs'))}</span><span class="proc-load" id="proc-load"></span></div>
  <div class="proc proc-head"><span></span><span>CPU</span><span>${esc(t('layout.cpu.ram'))}</span></div><div id="proc-list"></div>` })
  .replace('<div class="tile-more">', `${FAN_SVG}<div class="tile-more">`);   // the fan in the tile's corner

// The services hardware is assigned to, by their short names (the same in every
// language): how many have a device (or reach out alone), a pip each, the first
// without; the rows and STATION in the drawer.
const ASSIGN_ROWS = ['APRS', 'ADS-B', 'WINLINK', 'SAT', 'NWR', 'RX', 'CAT'];
const assign = () => tile({ cls: 'side-card absent', id: 'side-card', icon: 'usb', name: esc(t('layout.assign.short')),
  value: '<span class="card-badge tile-val" id="asg-face">—</span>',
  mark: `<span class="pips" id="asg-pips" aria-hidden="true">${'<i class="o"></i>'.repeat(ASSIGN_ROWS.length)}</span>`,
  // STATION at the bottom right, on the face (as a service tile's OPEN), the rows in the drawer.
  line: `<span class="tile-foot"><span class="tile-line" id="asg-line"></span><button type="button" class="sbtn nav svc-open"`
    + ` id="asg-station">${esc(t('layout.assign.station'))}</button></span>`,
  more: `<div class="asg-grid">${ASSIGN_ROWS.map((r) => `<span class="asg-svc">${r}</span>`
    + '<span class="asg-dev none">—</span>').join('')}</div>` });

// The network: its name, the Wi-Fi plugin's pill (the network, coloured by signal,
// the picker on a click) on the state line, this host's address and name (station.js).
const network = () => `<div class="card tile net-card" id="net-card" title="${esc(t('layout.host_pill.title'))}">`
  + `<div class="tile-face"><span class="tile-top">${ICONS.wifi}<span class="tile-name">${esc(t('layout.network'))}</span></span>`
  + '<span class="tile-val net-val"><span class="masthead-items" id="masthead-items"></span></span>'
  + '<span class="tile-mark host-ip" id="host-ip">—</span><span class="tile-line host-name" id="host-name"></span></div></div>';

// System Health: the safety service's report (layout/safety.js paints #masthead-warnings
// and the card's state), the first row's last but one, before DATA (the maintainer, 2026-10-12).
const warnings = () => `<div class="card tile warn-card" id="warn-card"><div class="tile-face">`
  + `<span class="tile-top">${ICONS.health}<span class="tile-name">${esc(t('layout.health'))}</span></span>`
  + `<span class="masthead-warnings" id="masthead-warnings">${esc(t('layout.warnings.placeholder'))}</span>`
  + `<span class="tile-mark" id="health-mark">—</span><span class="tile-line">${esc(t('layout.health.watching'))}</span></div></div>`;

export function render(serviceCards) {
  // Two rows of seven: the station's own, then its services. The last of each row
  // (DATA; Web SSH, layout.json's order) is the slowest to change: the corner an
  // announcement may cover for a few seconds.
  document.getElementById('tiles').insertAdjacentHTML('beforeend',
    gps() + cpu() + core() + assign() + network() + warnings() + data() + serviceCards.map(serviceCard).join(''));
}

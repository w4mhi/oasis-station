// STATION: every device the station supports, by lane; each port's connection
// to a service; and what each service runs, in one colour from the device
// line to the page while it runs. Click a port to connect or drop it, a
// service to follow its path and start or stop it.
//
// Fed by oasis-state's retained hardware.devices and hardware.services and the
// catalogue (GET /api/hardware). Connect, drop and start/stop go to
// /api/hardware/*; the result comes back on the stream, never from the reply.

import * as accessCell from '/js/access-cell.js';
import { onStatus, subscribe } from '/js/events.js';
import { linkBox } from '/js/link-box.js';
import * as featurePlan from '/js/feature-plan.js';
import { t, serviceName } from '/js/texts.js';
import { deviceName as named } from '/js/devices.js';
import { flowText } from '/js/flow.js';
import { getJson, sendJson } from '/layout/api.js';
import * as renameUi from './rename.js';
import { BENCH_SET, automaticOnly, displaced, lanes, pathClass, routeFor, routesOf, settingsLine, targetOf, waitsOn, wires } from './model.js';

const NS = 'http://www.w3.org/2000/svg';
const DX = 12, DW = 400, RH = 28, RG = 4, SX = 640, SW = 310, SH = 50, SP = 60, CX = SX + SW + 26, CW = 118;
// Drawn 1:1 in CSS pixels (the viewBox is the drawing's own size), so 12 is
// 12 px like the rest of the page; scaled to the panel's width it was 25 %
// too big (.46, 1920 wide). Text cannot be measured here (getComputedTextLength
// reads 0 in a hidden panel), so it is fitted by the mono face's advance:
// 0.6 em a character plus its letter-spacing.
const WIDTH = CX + 2 * CW + 16 + 12;
const ADV = { name: 12 * 0.66, id: 11 * 0.6, sname: 13 * 0.66, word: 11 * 0.7 };
function fit(text, px, adv) {
  const max = Math.floor(px / adv);
  return text.length <= max ? text : `${text.slice(0, Math.max(1, max - 1))}…`;
}
const STATE_TEXT = { active: 'station.view.state.active', stopped: 'station.view.state.stopped',
  no_device: 'station.view.state.no_device', not_installed: 'station.view.state.not_installed',
  unknown: 'station.view.state.unknown', paused: 'station.view.state.paused', waiting: 'station.view.state.waiting', renaming: 'station.view.state.renaming',
  updating: 'station.view.state.updating',
  starting: 'station.view.state.starting', silent: 'station.view.state.silent',
  retrying: 'station.view.state.retrying' };
// WAITING FOR CAT: the service a waiting one needs, by its name.
const needing = (s) => ({ service: s.needs ? svcName(s.needs.service) : '' });
const LANE_TEXT = { sdr: 'station.view.lane.sdr', tnc: 'station.view.lane.tnc', gps: 'station.view.lane.gps' };
const DISPLACED_TEXT = { loses: 'station.view.displaced.loses', moves: 'station.view.displaced.moves',
  excluded: 'station.view.displaced.excluded' };

const st = { cat: null, rows: [], services: [], flows: {}, topics: new Set(), gps: null, hide: true, sel: null, focus: null, pending: null, error: null, el: null,
  installed: null, offer: null, note: null, links: {} };
const $ = (id) => st.el.querySelector(`#${id}`);

function el(tag, attrs, parent, text) {
  const n = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
  if (text != null) n.textContent = text;
  if (parent) parent.append(n);
  return n;
}
const curve = (x1, y1, x2, y2) => { const m = (x1 + x2) / 2; return `M${x1} ${y1} C${m} ${y1} ${m} ${y2} ${x2} ${y2}`; };
function clickable(node, label, fn) {
  node.setAttribute('class', 'st-hit');
  node.setAttribute('tabindex', '0');
  node.setAttribute('role', 'button');
  node.setAttribute('aria-label', label);
  node.addEventListener('click', (e) => { e.stopPropagation(); fn(); });
  node.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(); } });
}

// -- names -------------------------------------------------------------------
const row = (id) => st.rows.find((r) => r.id === id);
// A route names catalogue services; a per-device one (CAT) is this device's own row (cat@<device>).
const svcOf = (id, device) => st.services.find((s) => s.id === id)
  || st.services.find((s) => s.of === id && s.feeder && s.feeder.device === device)
  || st.services.find((s) => s.of === id);
const idOf = (id, device) => (svcOf(id, device) || {}).id || id;
const svcName = (id) => serviceName(id);
const deviceName = (r, kind) => (r ? named(r) : t(`hardware.${kind}`));
function portName(p) {
  if (p.single) return t(`hardware.${p.kind}`);
  return (st.cat.kinds[p.kind].ports || []).length > 1 ? t(`hardware.${p.kind}.port.${p.port}`) : null;
}
function portLabel(device, port) {
  const r = row(device);
  if (!r) return device;
  const parent = r.parent ? row(r.parent) : null;
  const p = { device, port, kind: r.kind, single: parent && (st.cat.kinds[r.kind].ports || []).length === 1 };
  const own = portName(p);
  if (parent) return p.single ? own : `${deviceName(parent)} ${own}`;   // DRAWS GPS names its board already
  return own ? `${deviceName(r)} ${own}` : deviceName(r);
}
// The port with its device's identity (three RTL-SDRs read alike by name): the strip's WHAT.
function portWho(device, port) {
  const r = row(device);
  const id = r && (r.identity || (r.parent && (row(r.parent) || {}).identity));
  return id ? `${portLabel(device, port)} ${id}` : portLabel(device, port);
}

function lineStatus(r) {
  if (!r) return { cls: 'st-ghost', id: t('station.view.dev.not_detected') };
  if (!r.enabled) return { cls: 'st-off', id: t('station.view.dev.disabled') };
  const connected = st.rows.some((x) => (x.id === r.id || x.parent === r.id) && Object.keys(x.assignments || {}).length);
  if (r.present === false) return { cls: 'st-gone', id: t(connected ? 'station.view.dev.gone_kept' : 'station.view.dev.gone') };
  if (r.present == null) return { cls: '', id: t('station.view.dev.unknown') };
  return { cls: 'st-present', id: r.identity || '' };
}

// -- drawing -----------------------------------------------------------------
function draw() {
  const svg = $('st-svg');
  svg.replaceChildren();
  if (!st.cat) return;
  el('text', { x: DX, y: 16, class: 'st-colhd' }, svg, t('station.view.devices'));
  el('text', { x: SX, y: 16, class: 'st-colhd' }, svg, t('station.view.services'));
  el('text', { x: CX, y: 16, class: 'st-colhd' }, svg, t('station.view.runs'));
  const edges = el('g', {}, svg);
  const anchor = drawServices(svg);
  st.portAt = {};
  let y = 30;
  lanes(st.cat, st.rows, st.hide).forEach((lane) => {
    const head = t(LANE_TEXT[lane.lane]);
    el('text', { x: DX, y: y + 10, class: 'st-lanehd' }, svg, head);
    el('line', { class: 'st-rule', x1: DX + head.length * 7.4 + 10, y1: y + 6, x2: DX + DW, y2: y + 6 }, svg);
    y += 20;
    lane.lines.forEach((line) => { y = drawLine(svg, edges, anchor, line, y); });
    y += 8;
  });
  drawAutomatic(edges, anchor);
  const height = Math.max(y, 30 + st.services.length * SP) + 6;
  svg.setAttribute('viewBox', `0 0 ${WIDTH} ${height}`);
  svg.setAttribute('width', WIDTH);
  svg.setAttribute('height', height);
  paintStrip();
}

function drawLine(svg, edges, anchor, line, y) {
  const r = line.row;
  const status = lineStatus(r);
  const single = line.ports.length === 1 && !line.ports[0].single ? line.ports[0] : null;
  const g = el('g', { class: `st-row ${status.cls}${single ? portClasses(single) : ''}` }, svg);
  const bg = el('rect', { class: 'st-bg', x: DX, y, width: DW, height: RH, rx: 5 }, g);
  el('circle', { class: 'st-dot', cx: DX + 13, cy: y + RH / 2, r: 4 }, g);
  const name = fit(deviceName(r, line.kind), DW / 2, ADV.name);
  const feature = (st.cat.kinds[line.kind] || {}).plugin;
  if (!r && missing(feature)) {                          // not detected, its feature not installed: offered
    clickable(bg, `${t('station.view.btn.install')}: ${t(`${feature}.title`)}`, () => offer(feature));
  }
  el('text', { x: DX + 26, y: y + 18, class: 'st-name' }, g, name);
  const idX = DX + 36 + name.length * ADV.name;
  const feedW = single ? feedText(single).length * ADV.id + 24 : 12;
  el('text', { x: idX, y: y + 18, class: 'st-id' }, g, fit(status.id, DX + DW - feedW - idX, ADV.id));
  if (single) drawPort(g, edges, anchor, single, y, DX);
  y += RH + RG;
  if (!single && line.ports.length) {
    const top = y - RG;
    line.ports.forEach((p) => {
      const pg = el('g', { class: `st-row st-sub ${status.cls}${portClasses(p)}` }, svg);
      el('rect', { class: 'st-bg', x: DX + 22, y, width: DW - 22, height: RH - 4, rx: 4 }, pg);
      el('text', { x: DX + 34, y: y + 16, class: 'st-id' }, pg, portName(p) || p.port);
      drawPort(pg, edges, anchor, p, y - 2, DX + 22);
      y += RH;
    });
    el('line', { class: 'st-board', x1: DX + 12, y1: top, x2: DX + 12, y2: y - RH / 2 - 2 }, svg);
    y += RG;
  }
  return y;
}

// The receiver the GPS card shows (gps.fix's device path): its line to gpsd is
// drawn solid and moves with it; every other GPS present feeds the clock only
// (chrony keeps a source for each) and is drawn thin and dotted.
function inUse(deviceId) {
  const r = row(deviceId);
  const shown = st.gps;
  if (!r || !shown) return false;
  if (r.live && r.live.tty) return r.live.tty === shown;
  if (r.kind === 'gps-draws') return shown.startsWith('/dev/ttySC');
  if (r.kind === 'gps-l76x') return /^\/dev\/(serial0|ttyAMA|ttyS0)/.test(shown);
  return false;
}

// gpsd takes every GPS on its own: such a port has nothing to connect or drop.
const isAuto = (route) => route.every((id) => (svcOf(id) || {}).automatic);
const autoOnly = (p) => automaticOnly(routesOf(st.cat, p.kind, p.port), isAuto);
// No route is offered from a port waiting on another panel (a CAT port before RADIO's SETUP).
const waits = (device, port) => waitsOn(st.cat, (row(device) || {}).kind, port, (row(device) || {}).params);

function drawAutomatic(edges, anchor) {
  st.services.filter((s) => s.automatic).forEach((s) => (s.feeders || []).forEach((f) => {
    const from = st.portAt[`${f.device}:${f.port}`];
    if (!from) return;                                   // not drawn (hidden, or a part of a board not detected)
    const to = anchor.to([s.id]);
    const live = pathClass(s);
    let cls = `st-edge st-${f.present === false ? 'gone' : inUse(f.device) || live !== 'active' ? live : 'clock'}`;
    if (st.sel) cls += ' st-dim';
    if (st.focus === s.id) cls += ' st-focus';
    el('path', { class: cls, d: curve(from.x, from.y, to.x, to.y) }, edges);
  }));
}

function held(p) {
  const r = row(p.device);
  return r && r.assignments ? r.assignments[p.port] || null : null;
}
function portClasses(p) {
  const h = held(p);
  const key = `${p.device}:${p.port}`;
  if (autoOnly(p)) {
    const s = svcOf(targetOf(routesOf(st.cat, p.kind, p.port)[0]));
    if (!s) return '';
    return pathClass(s) === 'active' && !inUse(p.device) ? ' st-clock' : ` st-${pathClass(s)}`;
  }
  return `${st.sel === key ? ' st-sel' : ''}${h ? ` st-${pathClass(svcOf(targetOf(h), p.device))}` : ''}`;
}

// What a port feeds, by name: the first of its co-tenants, and every service with a wire of its own.
const feeds = (p, h) => wires(st.cat, p.kind || row(p.device).kind, h).map((w) => svcName(targetOf(w))).join(' + ');

function feedText(p) {
  if (autoOnly(p)) {
    const r = row(p.device);
    if (r && r.present === false) return `→ ${svcName(targetOf(routesOf(st.cat, p.kind, p.port)[0]))}`;
    return `→ ${svcName(targetOf(routesOf(st.cat, p.kind, p.port)[0]))} \u00b7 ${t(inUse(p.device) ? 'station.view.in_use' : 'station.view.clock_only')}`;
  }
  const h = held(p);
  return h ? `→ ${feeds(p, h)}` : t('station.view.port.free');
}

function drawPort(g, edges, anchor, p, ry, x0) {
  const key = `${p.device}:${p.port}`;
  const h = held(p);
  el('text', { x: DX + DW - 12, y: ry + 18, class: 'st-feed', 'text-anchor': 'end' }, g, feedText(p));
  const ax = DX + DW, ay = ry + RH / 2;
  st.portAt[key] = { x: ax, y: ay };
  if (autoOnly(p)) return;                               // its wire is drawAutomatic's; nothing to click
  clickable(el('rect', { x: x0, y: ry, width: DX + DW - x0, height: RH }, g),
    `${portLabel(p.device, p.port)}: ${h ? feeds(p, h) : t('station.view.port.free')}`, () => clickPort(p));
  const gone = row(p.device) && row(p.device).present === false;
  (h ? wires(st.cat, p.kind, h) : []).forEach((wire) => {
    const svc = svcOf(targetOf(wire), p.device), ids = wire.map((id) => idOf(id, p.device));
    let cls = `st-edge st-${gone ? 'gone' : pathClass(svc)}`;
    if (st.sel && st.sel !== key) cls += ' st-dim';
    if (st.focus && ids.includes(st.focus)) cls += ' st-focus';
    const to = anchor.to(ids);
    el('path', { class: cls, d: curve(ax, ay, to.x, to.y) }, edges);
    if (svc && svc.transmits === true) {
      const mx = ax + (to.x - ax) * 0.42, my = ay + (to.y - ay) * 0.42;
      el('rect', { class: 'st-txbg', x: mx - 14, y: my - 8, width: 28, height: 15, rx: 3 }, edges);
      el('text', { x: mx, y: my + 3, class: 'st-tx', 'text-anchor': 'middle' }, edges, t('station.view.tx'));
    }
  });
  if (st.sel === key && !waits(p.device, p.port)) {
    routesOf(st.cat, p.kind, p.port).forEach((route) => {
      if (route.length > 1 || (h && h.includes(route[0])) || isAuto(route)) return;
      const to = anchor.to(route.map((id) => idOf(id, p.device)));
      el('path', { class: 'st-edge st-can', d: curve(ax, ay, to.x, to.y) }, edges);
    });
  }
}

function drawServices(svg) {
  const at = {};
  let sy = 30;
  const targets = new Set();
  if (st.sel) {
    const [device, port] = st.sel.split(':');
    if (!waits(device, port)) routesOf(st.cat, row(device).kind, port).forEach((r) => r.forEach((s) => targets.add(s)));
  }
  const focusSet = st.focus ? [st.focus, ...st.services.filter((s) => s.into === st.focus).map((s) => s.id)] : [];
  st.services.forEach((s) => {
    const pc = pathClass(s);
    let cls = `st-svc st-${pc}`;
    if (st.sel) cls += targets.has(s.of || s.id) && !s.automatic ? ' st-target' : ' st-dim';
    if (focusSet.includes(s.id)) cls += ' st-focus';
    const g = el('g', { class: cls }, svg);
    el('rect', { class: 'st-box', x: SX, y: sy, width: SW, height: SH, rx: 6 }, g);
    const word = t(STATE_TEXT[s.state], needing(s));
    el('text', { x: SX + 12, y: sy + 20, class: 'st-sname' }, g, fit(svcName(s.id), SW - 36 - word.length * ADV.word, ADV.sname));
    el('text', { x: SX + SW - 12, y: sy + 20, class: 'st-word', 'text-anchor': 'end' }, g, word);
    // Running, its meter's reading (the same words as the masthead card); else what feeds it.
    const flow = st.flows[s.id];
    const reading = flow && flow.reading && ['active', 'silent'].includes(s.state) ? flowText(flow, t) : null;
    el('text', { x: SX + 12, y: sy + 39, class: `st-sfeed${reading && flow.quality && flow.quality !== 'ok' ? ` st-${flow.quality}` : ''}` }, g,
      fit(reading || feedLine(s), SW - 24, ADV.id));
    at[s.id] = { x: SX, y: sy + SH / 2 };
    // What it runs, then where its data shows: its page, or the panel tab (ADS-B: TRAFFIC).
    const runs = [...s.units, ...(s.page ? [t('station.view.page')] : []), ...(s.panel ? [t(`layout.panel.${s.panel}`)] : [])];
    let cx = CX;
    if (runs.length) el('line', { class: `st-link st-${pc}`, x1: SX + SW, y1: sy + SH / 2, x2: cx, y2: sy + SH / 2 }, svg);
    runs.slice(0, 2).forEach((u, i) => {
      const ug = el('g', { class: `st-unit st-${pc}` }, svg);
      el('rect', { class: 'st-box', x: cx, y: sy + 10, width: CW, height: 30, rx: 5 }, ug);
      // A unit's type suffix only costs room (oasis-rmsgw-aci.timer); the tooltip keeps it.
      el('title', {}, ug, u);
      el('text', { x: cx + CW / 2, y: sy + 29, 'text-anchor': 'middle' }, ug, fit(u.replace(/\.(service|timer)$/, ''), CW - 12, ADV.id));
      if (i < Math.min(runs.length, 2) - 1) el('line', { class: `st-link st-${pc}`, x1: cx + CW, y1: sy + SH / 2, x2: cx + CW + 16, y2: sy + SH / 2 }, svg);
      cx += CW + 16;
    });
    clickable(el('rect', { x: SX, y: sy, width: SW, height: SH }, g), `${svcName(s.id)}: ${t(STATE_TEXT[s.state], needing(s))}`, () => clickService(s.of || s.id, s.id));
    sy += SP;
  });
  // A service that flows into another (the SDR feed into GrayWolf).
  st.services.filter((s) => s.into && at[s.into]).forEach((s) => {
    const a = at[s.id], b = at[s.into], x = SX + SW;
    el('path', { class: `st-link st-${s.state === 'active' ? 'active' : 'idle'}`,
      d: `M${x} ${a.y + 8} H${x + 12} V${b.y - 8} H${x}` }, svg);
  });
  return {
    to(route) {
      // Co-tenants (Winlink + its gateway) meet between their two boxes.
      if (route.length > 1 && at[route[0]] && at[route[1]]) {
        const a = at[route[0]], b = at[route[1]];
        el('path', { class: 'st-rule', fill: 'none', d: `M${SX - 6} ${a.y} H${SX - 14} V${b.y} H${SX - 6}` }, svg);
        return { x: SX - 14, y: (a.y + b.y) / 2 };
      }
      return at[route[0]] || { x: SX, y: 30 };
    },
  };
}

function feedLine(s) {
  if (!s.installed) return t('station.view.svc.install');
  if (s.automatic) return t('station.view.svc.auto');
  if (s.via) return t('station.view.svc.via', { service: svcName(s.via) });
  if (s.feeder) return t('station.view.svc.from', { port: portLabel(s.feeder.device, s.feeder.port) });
  // Running with no radio over a link (Winlink over telnet), as the masthead card says it.
  const link = st.links[s.id];
  if (link && s.state === 'active' && (link.data || {}).internet !== false) return t('station.view.svc.internet');
  return t('station.view.svc.none');
}

// -- the strip under the drawing: what a click means, and the confirmations ---
// Three fixed places (2026-10-14, the maintainer: the buttons went left or
// right with the sentence): what is chosen (its kind over its name, amber when
// it is a question), what it means (a line each, the device's settings under
// them), and the buttons, always at the right, the way out (CLOSE, CANCEL,
// KEEP) always last.
function clickPort(p) {
  st.pending = null; st.focus = null; st.error = null;
  const key = `${p.device}:${p.port}`;
  st.sel = st.sel === key ? null : key;
  draw();
}
function clickService(id, focus = id) {
  st.error = null;
  if (st.sel) {
    const [device, port] = st.sel.split(':');
    const h = held({ device, port });
    const route = isAuto([id]) || waits(device, port) ? null : routeFor(st.cat, row(device).kind, port, h, id);
    if (!route || (h && h.join('+') === route.join('+'))) return;
    st.pending = { kind: 'connect', device, port, route, service: id };
  } else {
    st.pending = null;
    st.focus = st.focus === focus ? null : focus;
  }
  draw();
}
const zone = (strip, name) => strip.querySelector(`.st-${name}`);
function btn(strip, key, cls, fn) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = `sbtn ${cls}`;
  b.textContent = t(key);
  b.addEventListener('click', fn);
  zone(strip, 'btns').append(b);
}
function msg(strip, parts) {
  parts.forEach(([text, cls]) => {
    const line = document.createElement('div');
    line.className = `st-msg${cls ? ` ${cls}` : ''}`;
    line.textContent = text;
    zone(strip, 'say').append(line);
  });
}
async function send(url, data) {
  try {
    await sendJson('POST', url, data);
    st.sel = null; st.pending = null;
  } catch (err) {
    st.error = err.message;
  }
  draw();
}

// A device's settings (its kind's "params" in hardware.json), with the port
// selected: saved at once, and the reconciler restarts what it feeds with them.
function settings(strip, deviceId) {
  const r = row(deviceId);
  if (r && BENCH_SET.includes(r.kind)) {                 // one source of truth: BENCH sets them
    const line = document.createElement('div');
    line.className = 'st-params st-hint';
    line.textContent = settingsLine(r.params, t);
    zone(strip, 'say').append(line);
    return;
  }
  const spec = r && st.cat.kinds[r.kind] ? st.cat.kinds[r.kind].params || {} : {};
  // A setting another panel edits (a radio's CAT: RADIO's SETUP) is shown there, not here.
  const editor = Object.values(spec).map((p) => p.editor).find(Boolean);
  if (editor) {
    const line = document.createElement('div');
    line.className = 'st-params st-hint';
    const go = Object.assign(document.createElement('button'), { type: 'button', className: 'sbtn nav', textContent: t(`layout.panel.${editor}`) });
    go.addEventListener('click', () => import('/layout/panels.js').then((m) => m.show(editor)).catch(() => {}));
    line.append(t('station.view.params.editor', { panel: t(`layout.panel.${editor}`) }), ' ', go);
    zone(strip, 'say').append(line);
  }
  const names = Object.keys(spec).filter((n) => !spec[n].editor && (spec[n].choices || spec[n].type === 'int' || spec[n].type === 'number'));
  if (!names.length) return;
  const box = document.createElement('div');
  box.className = 'st-params';
  names.forEach((name) => {
    const p = spec[name];
    const label = document.createElement('label');
    label.className = 'st-param';
    const span = document.createElement('span');
    span.textContent = t(`hardware.${r.kind}.${name}`);
    const value = String((r.params || {})[name] ?? p.default);
    let input;
    if (p.choices) {
      input = document.createElement('select');
      p.choices.forEach((c) => {
        const o = document.createElement('option');
        o.value = c;
        o.textContent = c === 'auto' ? t('station.view.param.auto') : c === 'off' ? t('station.view.param.off')
          : c === 'none' ? t('station.view.param.none') : (p.labels || {})[c] || c;
        input.append(o);
      });
    } else {
      input = document.createElement('input');
      Object.assign(input, { type: 'number', step: p.type === 'number' ? 0.05 : 1, min: p.min ?? '', max: p.max ?? '' });
    }
    input.value = value;
    input.addEventListener('change', () => {
      const v = p.type === 'int' ? Number.parseInt(input.value, 10) : p.type === 'number' ? Number(input.value) : input.value;
      if ((p.type === 'int' || p.type === 'number') && !Number.isFinite(v)) { input.value = value; return; }
      const first = p.guide && v !== p.default;
      saveParams(deviceId, { [name]: v }).then(() => { if (first && !st.error) guide(p.guide); });
    });
    label.append(span, input);
    if (p.guide && value !== String(p.default)) {
      const go = Object.assign(document.createElement('button'), { type: 'button', className: 'sbtn nav', textContent: t('station.view.params.guide') });
      go.addEventListener('click', (e) => { e.preventDefault(); guide(p.guide); });
      label.append(go);
    }
    if (Array.isArray(p.db)) {                           // its dB beside the step (a CM108's RX gain: -12 + n)
      const db = Object.assign(document.createElement('span'), { className: 'st-hint' });
      const show = () => { const v = p.db[0] + Number(input.value) * p.db[1]; db.textContent = `${v > 0 ? '+' : ''}${v} ${t('station.view.param.db')}`; };
      input.addEventListener('input', show);
      show();
      label.append(db);
    }
    box.append(label);
  });
  const note = document.createElement('span');
  note.className = 'st-hint';
  note.textContent = t('station.view.params.note');
  box.append(note);
  zone(strip, 'say').append(box);
}
// A setting's instructions, live, from the plugin that knows the device.
const guide = (module) => import(module).then((m) => m.open()).catch((err) => { st.error = err.message; draw(); });
async function saveParams(device, params) {
  try {
    await sendJson('POST', '/api/hardware/params', { device, params });
    st.error = null;
  } catch (err) {
    st.error = err.message;
  }
  draw();                                                // the port stays selected
}

// INSTALL, offered (never done by itself, decided 2026-10-05): for a device
// whose feature is not installed, and for a service whose plugin is not. The
// same plan as Setup's: what else it brings, a choice between providers.
const missing = (feature) => feature && st.installed && !st.installed.has(feature);

async function offer(feature, choices = {}) {
  st.error = null;
  try {
    const p = await featurePlan.plan(feature, true, choices);
    st.offer = { feature, choices, p };
    if (!featurePlan.needsConfirm(p)) return install();
  } catch (err) {
    st.error = err.message;
    st.offer = null;
  }
  draw();
}

async function install() {
  const { feature, choices } = st.offer;
  try {
    await featurePlan.run(feature, true, choices);
    st.offer = { feature, done: true };
  } catch (err) {
    st.error = err.message;
    st.offer = null;
  }
  draw();
}

function paintOffer(strip) {
  const o = st.offer;
  if (o.done) {
    msg(strip, [[t('station.view.installing', { feature: t(`${o.feature}.title`) })]]);
    btn(strip, 'station.view.btn.close', 'close', () => { st.offer = null; draw(); });
    return;
  }
  const box = document.createElement('div');
  box.className = 'plan';
  zone(strip, 'say').append(box);
  featurePlan.render(box, o.p, {
    onPick: (need, provider) => offer(o.feature, { ...o.choices, [need]: provider }),
    onConfirm: install,
    onCancel: () => { st.offer = null; draw(); },
  });
}

// RENAME's strip (rename.js): its helpers, and the plugin that renames an RTL-SDR here.
const renamePlugin = () => renameUi.renamer(st.cat, 'rtl-sdr', st.installed || new Set());
const renameHelp = {
  msg, zone, btn, draw: () => draw(),
  feeds: (device) => st.services.filter((s) => s.feeder && s.feeder.device === device && !s.via && s.running).map((s) => svcName(s.id)),
  done: (text) => { st.pending = null; st.sel = null; st.note = text; draw(); },
  error: (text) => { st.error = text; draw(); },
  cancel: () => { st.pending = null; draw(); },
};

function paintStrip() {
  const strip = $('st-strip');
  strip.replaceChildren(...['btns', 'say'].map((n) => Object.assign(document.createElement('div'), { className: `st-${n}` })));
  const pd = st.pending;
  if (st.error) msg(strip, [[st.error, 'st-err']]);
  if (st.offer) {
    paintOffer(strip);
    return;
  }
  if (pd && pd.kind === 'connect') {
    const target = pd.route.length > 1 ? pd.service : targetOf(pd.route);
    const svc = svcOf(target, pd.device);
    const parts = [[t('station.view.connect', { port: portWho(pd.device, pd.port), service: svcName(target) }), 'st-ask']];
    parts.push([svc && svc.installed ? t('station.view.connect.runs') : t('station.view.connect.not_installed', { service: svcName(target) })]);
    displaced(st.rows, st.services, pd.device, pd.port, pd.route, st.cat).forEach((d) => parts.push([t(DISPLACED_TEXT[d.what],
      { service: svcName(d.service), port: d.from ? portLabel(d.from.device, d.from.port) : '' }), 'st-warn']));
    if (pd.route.length > 1) {
      parts.push([t('station.view.connect.shares', { service: svcName(target),
        other: pd.route.filter((x) => x !== target).map(svcName).join(', ') })]);
    }
    if (svc && svc.transmits === true) parts.push([t('station.view.connect.tx'), 'st-warn']);
    if (svc && svc.connect_inside) parts.push([t('station.view.connect.inside', { service: svcName(target) }), 'st-warn']);
    if (svc && svc.inside_note) parts.push([t(svc.inside_note), 'st-warn']);          // what to add inside it, once
    msg(strip, parts);
    btn(strip, 'station.view.btn.connect', 'ok', () => send('/api/hardware/connect', { device: pd.device, port: pd.port, service: target }));
    if (svc && !svc.installed && svc.plugin) btn(strip, 'station.view.btn.install', 'ok', () => offer(svc.plugin));
    btn(strip, 'station.view.btn.cancel', 'cancel', () => { st.pending = null; draw(); });
    return;
  }
  if (pd && pd.kind === 'stop') {
    // STOP asks first: a slip must not stop a service, and a stop survives a reboot.
    msg(strip, [[t('station.view.stop', { service: svcName(pd.service) }), 'st-ask']]);
    btn(strip, 'station.view.btn.stop', 'cancel', () => send('/api/hardware/intent', { service: pd.service, running: false }));
    btn(strip, 'station.view.btn.keep_running', 'close', () => { st.pending = null; draw(); });
    return;
  }
  if (pd && pd.kind === 'rename') {
    renameUi.paint(strip, pd, renameHelp);
    return;
  }
  if (pd && pd.kind === 'drop') {
    msg(strip, [[t('station.view.drop', { port: portWho(pd.device, pd.port), service: feeds(pd, pd.held) }), 'st-ask']]);
    btn(strip, 'station.view.btn.drop_yes', 'cancel', () => send('/api/hardware/drop', { device: pd.device, port: pd.port }));
    btn(strip, 'station.view.btn.keep', 'close', () => { st.pending = null; draw(); });
    return;
  }
  if (st.sel) {
    const [device, port] = st.sel.split(':');
    const h = held({ device, port });
    const waiting = !h && waits(device, port);
    msg(strip, [[h ? t('station.view.port.feeds', { port: portWho(device, port), service: feeds({ device, port }, h) })
      : waiting ? t('station.view.port.waits', { port: portWho(device, port), panel: t(`layout.panel.${waiting}`) })
        : t('station.view.port.free_hint', { port: portWho(device, port) })]]);
    const kindFeature = (st.cat.kinds[(row(device) || {}).kind] || {}).plugin;
    if (missing(kindFeature)) {
      msg(strip, [[t('station.view.kind_needs', { device: deviceName(row(device), (row(device) || {}).kind), feature: t(`${kindFeature}.title`) }), 'st-warn']]);
    }
    settings(strip, device);
    if (missing(kindFeature)) btn(strip, 'station.view.btn.install', 'ok', () => offer(kindFeature));
    if (h) btn(strip, 'station.view.btn.drop', 'cancel', () => { st.pending = { kind: 'drop', device, port, held: h }; draw(); });
    const rename = renameUi.offerFor(row(device), renamePlugin());
    if (rename) btn(strip, 'station.view.btn.rename', 'nav', () => { st.pending = { ...rename, name: deviceName(row(device), row(device).kind) }; draw(); });
    btn(strip, 'station.view.btn.close', 'close', () => { st.sel = null; draw(); });
    return;
  }
  if (st.focus) {
    const s = svcOf(st.focus);
    const from = s.feeder ? [portLabel(s.feeder.device, s.feeder.port)] : [];
    const path = [...from, ...(s.via ? [svcName(s.via)] : []), svcName(s.id), ...s.units, ...(s.page ? [t('station.view.page')] : [])].join(' → ');
    const parts = [[path, 'st-hint']];
    if (s.state === 'no_device' && s.feeder) parts.push([t('station.view.gone_kept'), 'st-warn']);
    if (s.automatic) parts.push([t('station.view.svc.auto'), 'st-hint']);
    if (s.state === 'paused') parts.push([t('station.view.paused'), 'st-warn']);
    if (s.state === 'waiting') parts.push([t('station.view.waiting', needing(s)), 'st-warn']);
    if (s.state === 'retrying' && s.phase) {
      parts.push([t('station.view.retrying', { attempt: s.phase.attempts,
        minutes: s.phase.next_s == null ? '?' : Math.max(1, Math.round(s.phase.next_s / 60)) }), 'st-warn']);
    }
    msg(strip, parts);
    if (s.automatic) {                                   // nothing for the operator to start or stop here
      btn(strip, 'station.view.btn.close', 'close', () => { st.focus = null; draw(); });
      return;
    }
    if (!s.installed && s.plugin) btn(strip, 'station.view.btn.install', 'ok', () => offer(s.plugin));
    // PAUSED wants to run and waits for a human: START is that human.
    if (s.installed && (!s.running || s.state === 'paused')) btn(strip, 'station.view.btn.start', 'ok', () => send('/api/hardware/intent', { service: s.id, running: true }));
    if (s.installed && s.running) btn(strip, 'station.view.btn.stop', 'cancel', () => { st.pending = { kind: 'stop', service: s.id }; draw(); });
    btn(strip, 'station.view.btn.close', 'close', () => { st.focus = null; draw(); });
    return;
  }
  if (st.note) msg(strip, [[st.note, 'st-ask']]);          // RENAME done: replug the dongle
  for (const g of renameUi.twinsNotice(renamePlugin())) {
    msg(strip, [[g.text, 'st-warn']]);
    g.pendings.forEach((pd) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'sbtn nav';
      b.textContent = t('station.view.btn.rename_port', { port: pd.port });
      b.addEventListener('click', () => { st.note = null; st.pending = pd; draw(); });
      zone(strip, 'btns').append(b);
    });
  }
  if (!st.error && !st.note) msg(strip, [[t('station.view.hint'), 'st-hint']]);
}

function meta() {
  const running = st.services.filter((s) => s.state === 'active').length;
  $('st-meta').textContent = String(running);
}

export function show() {
  st.access?.();
}

export async function mount(el) {
  st.el = el;
  try {
    st.cat = await getJson('/api/hardware');
  } catch (err) {
    st.error = err.message;
  }
  $('st-svg').setAttribute('aria-label', t('layout.panel.station'));
  $('st-svg').addEventListener('click', () => { if (st.sel || st.focus || st.note) { st.sel = null; st.focus = null; st.pending = null; st.note = null; draw(); } });
  el.addEventListener('keydown', (e) => { if (e.key === 'Escape') { st.sel = null; st.focus = null; st.pending = null; st.note = null; draw(); } });
  const ghosts = $('st-ghosts');
  ghosts.addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-ghosts]');
    if (!b) return;
    st.hide = b.dataset.ghosts === 'hide';
    [...ghosts.children].forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
    draw();
  });
  linkBox($('st-link'), onStatus);
  st.access = accessCell.mount(el.querySelector('.con-bar'), ['approved', 'master']);   // START/STOP; CONNECT, DROP, RENAME
  // A service that runs alone over the internet: its card's "link" topic in layout.json.
  getJson('/api/layout').then((doc) => (doc.service_cards || []).filter((c) => c.link && c.service).forEach((c) => {
    st.links[c.service] = { data: null };
    subscribe(c.link, (env) => { st.links[c.service] = { data: env.data || null }; if (!st.sel && !st.pending && !st.offer) draw(); });
    draw();
  })).catch(() => {});                                // no layout: the plain line
  subscribe('hardware.devices', (env) => { st.rows = env.data || []; draw(); renameUi.refresh(renamePlugin(), draw); });
  subscribe('hardware.services', (env) => {
    st.services = env.data || [];
    st.services.filter((s) => s.flow_topic && !st.topics.has(s.flow_topic)).forEach((s) => {
      st.topics.add(s.flow_topic);
      subscribe(s.flow_topic, (fenv) => {
        st.flows[s.id] = fenv.data && Object.keys(fenv.data).length ? fenv.data : null;
        if (!st.sel && !st.pending && !st.offer) draw();   // never redraw under an open confirm
      });
    });
    meta();
    draw();
  });
  subscribe('state.plugins', (env) => {
    st.installed = new Set((env.data || {}).installed || []);
    draw();
    renameUi.refresh(renamePlugin(), draw);
  });
  subscribe('gps.fix', (env) => {
    const device = env.data ? env.data.device || null : null;
    if (device !== st.gps) { st.gps = device; draw(); }
  });
  draw();
}

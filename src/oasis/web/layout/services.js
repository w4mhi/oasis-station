// The masthead's service cards and the HARDWARE ASSIGNMENT card, from
// oasis-state's hardware.services (retained): the same picture STATION draws,
// so the two can never disagree. A card names its hardware service in
// layout.json ("service"); Web SSH, which has none, stays status.js's.

import { subscribe } from '/js/events.js';
import { paintPower, power } from './power.js';
import { t, serviceName } from '/js/texts.js';
import { feederName } from '/js/devices.js';
import { show } from './panels.js';
import { cardState } from './state.js';
import { followLinks, linkView } from './link.js';
import { paintAssign } from './assign.js';
import { blip, paint as paintLeds, peakHold } from './leds.js';
import { changedServices, levelOf, shortId } from './service-model.js';
import { STATE_TEXT, serviceWarning } from './core-model.js';

const PEAKS = {};
const WORD = {
  active: 'state.active', silent: 'state.silent', paused: 'state.paused', waiting: 'state.waiting', renaming: 'state.renaming', updating: 'state.updating', stopped: 'state.stopped',
  retrying: 'state.retrying', starting: 'state.starting', no_device: 'state.no_device',
  not_installed: 'state.not_installed', unknown: 'state.unknown',
};

const st = { services: [], rows: [], flows: {}, topics: new Set(), cards: [], core: {}, paint: () => {} };
const $ = (id) => document.getElementById(id);
const find = (id) => st.services.find((s) => s.id === id);

// The masthead names a device by what tells it apart, the dongle's serial
// (000000F2), on the service cards and the ASSIGN card alike; a DigiRig by its
// radio and 4 of its serial (shortId); a device with none (the DRAWS HAT) by its
// name. STATION keeps the names (his calls, 2026-10-02: the cards first, then ASSIGN).
function serialOf(feeder) {
  const row = st.rows.find((r) => r.id === feeder.device);
  return row && row.identity ? shortId(row, t(`hardware.${row.kind}`)) : feederName(st.rows, feeder);
}

// The source line: what feeds it (its serial) and what it listens on (the
// flow's tuned_hz): "00000031 · 162.550 MHz". Not its kind: "RTL-SDR" took the
// room (the maintainer, 2026-10-08); STATION and the drawer name it.
function source(svc, flow) {
  const mhz = flow && flow.tuned_hz ? t('layout.service.mhz', { mhz: (flow.tuned_hz / 1e6).toFixed(3) }) : '';
  return [serialOf(svc.feeder), mhz].filter(Boolean).join(' · ');
}

// WAITING FOR CAT: the service a waiting one needs, by its name.
const needing = (svc) => ({ service: svc && svc.needs ? serviceName(svc.needs.service) : '' });

function paintCard(c) {
  const svc = find(c.service);
  const card = $(`card-${c.id}`);
  if (!card) return;
  const v = linkView(c, svc) || {};
  // Running, but its CORE row warns (GrayWolf with its position log off): amber, the row's word.
  const warning = svc && svc.state === 'active' ? serviceWarning(st.core, c.service) : null;
  cardState(card, warning ? 'warn' : v.state || (!svc || !svc.installed ? 'absent' : levelOf(svc)));
  // The state, then what it hears now (the flow's reading: WX1, 424 msg/min).
  const flow = svc && ['active', 'silent'].includes(svc.state) ? st.flows[svc.id] : null;
  const word = t(warning ? STATE_TEXT[warning] : v.word || WORD[svc ? svc.state : 'not_installed'] || 'state.unknown', needing(svc));
  // The reading in its own span: the state is upper case, a unit is not (kHz, msg/min).
  const badge = $(`badge-${c.id}`);
  badge.textContent = word;
  if (flow && flow.reading) {
    const extra = document.createElement('span');
    extra.className = 'tile-extra';
    extra.textContent = ` · ${t(flow.reading.key, flow.reading.vars)}`;
    badge.append(extra);
  }
  // Its port (Web SSH, GrayWolf :8080), the SDR that feeds it, or the link's word (INTERNET).
  $(`sub-${c.id}`).textContent = v.sub ? (v.sub === '—' ? v.sub : t(v.sub)) : c.open_port
    ? (svc && svc.installed ? t('layout.service.port', { port: c.open_port }) : '—') : svc && svc.feeder ? source(svc, flow) : '—';
  const open = $(`open-${c.id}`);
  if (open) open.disabled = c.panel ? !(svc && svc.installed) : !svc || svc.state !== 'active';   // a panel shows any state
  paintPower($(`power-${c.id}`), svc);
}

// The meter: a service's flow (its plugin's provider), while it runs or is
// SILENT: ten LEDs in the tile's colour, the last minute's peak outlined, then
// the lead (20 dB, 9 of 13 aircraft), coloured by the flow's quality. The
// reading is on the state line. No level lights nothing, which is not 0.
function paintMeter(c) {
  const box = $(`meter-${c.id}`);
  if (!box) return;
  const svc = find(c.service);
  const flow = svc ? st.flows[svc.id] : null;
  box.hidden = !svc || !flow || !['active', 'silent'].includes(svc.state);
  if (box.hidden) return;
  const peak = (PEAKS[c.id] ||= peakHold())(flow.level);
  paintLeds($(`leds-${c.id}`), flow.level, { tone: 's', peak });
  const lead = $(`reading-${c.id}`);
  lead.textContent = flow.lead ? t(flow.lead.key, flow.lead.vars) : '';
  ['warn', 'hot'].forEach((q) => lead.classList.toggle(q, flow.quality === q));
}

// Each service's flow topic, subscribed to once it is known.
function follow(services) {
  services.filter((s) => s.flow_topic && !st.topics.has(s.flow_topic)).forEach((s) => {
    st.topics.add(s.flow_topic);
    subscribe(s.flow_topic, (env) => {
      st.flows[s.id] = env.data && Object.keys(env.data).length ? env.data : null;
      st.paint();
      st.cards.filter((c) => c.service === s.id).forEach((c) => blip($(`card-${c.id}`)));   // its icon: data arrived
    });
  });
}

export function start(cards) {
  const mine = cards.filter((c) => c.service);
  mine.forEach((c) => { const b = $(`power-${c.id}`); if (b) b.addEventListener('click', () => power(b, c.service, () => st.paint())); });
  mine.filter((c) => c.panel).forEach((c) => { const o = $(`open-${c.id}`); if (o) o.addEventListener('click', () => show(c.panel)); });
  st.cards = mine;
  const ctx = { find, rows: [], serialOf, services: () => st.services };
  st.paint = () => { ctx.rows = st.rows; mine.forEach((c) => { paintCard(c); paintMeter(c); }); paintAssign(mine, ctx); };
  const paint = () => st.paint();
  // A card blinks on its own news only: its service's row changed, its flow, its link.
  subscribe('hardware.services', (env) => {
    const changed = changedServices(st.services, env.data);
    st.services = env.data || [];
    follow(st.services);
    paint();
    mine.filter((c) => changed.includes(c.service)).forEach((c) => blip($(`card-${c.id}`)));
    if (changed.length) blip($('side-card'));
  });
  subscribe('hardware.devices', (env) => { st.rows = env.data || []; paint(); });
  // CORE's rows (status.js, every sample): a row may name the service it warns for.
  document.addEventListener('oasis:status', (ev) => { st.core = (ev.detail && ev.detail.core) || {}; paint(); });
  followLinks(mine, (c) => { paint(); blip($(`card-${c.id}`)); }, subscribe);
  // The drawer's STATION opens the whole picture.
  const station = $('asg-station');
  if (station) station.addEventListener('click', () => show('station'));
}

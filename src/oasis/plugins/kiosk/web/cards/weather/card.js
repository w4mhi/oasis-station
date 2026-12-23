// Card 3: WEATHER, WINLINK, DATA (spec 6.1, the middle given to DATA; the maintainer
// 2026-10-24: three cards, three lines each, as card 2). Each part says what its
// dashboard tile says, from the same rules (layout/service-model.js, data-model.js);
// what the spec's summaries will carry (4.2) comes for now from what exists:
// nwr.flow and nwr.alerts, Winlink's mailbox and its last session, /api/data.
import { t } from '/js/texts.js';
import { getJson } from '/layout/api.js';
import { cardState, face } from '/layout/data-model.js';
import { age } from '/layout/data.js';
import { ICONS } from '/layout/icons.js';
import { levelOf } from '/layout/service-model.js';
import { two } from '../../core/format.js';
import { open as openArea } from '../../core/area.js';
import { installFace } from '../../core/install-face.js';
import { inbox, msgAge, nextOldest, outbox, urgent } from '../../core/stack-more.js';
import { ends } from '../../views/weather/model.js';

export const id = 'weather';
export const topics = ['hardware.services', 'nwr.flow', 'nwr.alerts', 'winlink.link', 'winlink.session', 'data.changed'];

const WORD = { active: 'state.active', silent: 'state.silent', paused: 'state.paused', updating: 'state.updating', stopped: 'state.stopped',
  retrying: 'state.retrying', starting: 'state.starting', no_device: 'state.no_device' };
const seen = { services: [], listed: false, flow: null, alerts: null, internet: null, mail: null, session: null, data: [],
  shape: { wx: 1, wl: 1, data: 1, w: 1 }, messages: undefined, alertRows: [] };
let el;

export function mount(slot) {
  el = slot;
  el.classList.add('stack');
  el.innerHTML = ['wx', 'wl', 'data'].map((name) => `<div class="card k-mini${name === 'data' ? '' : ' k-tap'} absent" data-part="${name}"></div>`).join('');
  build();
  // WEATHER's channels and alerts in the display area; loaded on the tap.
  el.querySelector('[data-part="wx"]').addEventListener('click', () => import('../../views/weather/view.js').then((v) => openArea(v)).catch(() => {}));
  // WINLINK's mail in the display area; loaded on the tap.
  el.querySelector('[data-part="wl"]').addEventListener('click', () => import('../../views/winlink/view.js').then((v) => openArea(v)).catch(() => {}));
  document.addEventListener('kiosk:mail', mailbox);              // READ in the reader: count again
  mailbox();
  lastSession();
  datasets();
}

// The stack's thirds and width (core/layout.js place()): a part with none is not shown; WINLINK takes
// the rest; a grown part is built again for its shape (spec §4) and reads what it shows only then.
export function shape(stack) {
  if (!el) return;
  seen.shape = { ...stack, w: stack.w || 1 };
  [['wx', stack.wx], ['wl', stack.wl], ['data', stack.data]].forEach(([name, n]) => {
    const p = el.querySelector(`[data-part="${name}"]`);
    p.hidden = !n;
    p.style.flexGrow = String(n || 1);
  });
  build();
  messages();
  alerts();
  paint();
}

const big = (name) => seen.shape.w > 1 || (name === 'wl' && seen.shape.wl > 1);

// Each part's lines for its shape; paint() fills them by class, today's lines in every shape.
function build() {
  const { w, wl } = seen.shape;
  const NOW = {
    wx: '<div class="row"><b class="ch">—</b><span class="hz"></span></div><div class="src al">—</div>',
    wl: '<div class="row"><span class="via">—</span></div><div class="src last">—</div>',
    data: '<div class="row"><span class="mk">—</span></div><div class="src line"></div>',
  };
  const TOP = { wx: [ICONS.weather, 'layout.panel.weather'], wl: [ICONS.net, 'layout.panel.winlink'], data: [ICONS.data, 'layout.data'] };
  ['wx', 'wl', 'data'].forEach((name) => {
    const p = el.querySelector(`[data-part="${name}"]`);
    let body = NOW[name];
    if (w > 1) {
      const left = name === 'wl' && wl === 2 ? '<div class="row"><span class="via">—</span></div><div class="src k-out"></div><div class="src last">—</div>'
        : name === 'wl' && wl === 3 ? `${NOW.wl}<div class="sep"></div><div class="src k-k">${t('kiosk.wl.outbox')}</div><div class="k-outl"></div>` : NOW[name];
      const right = name === 'wl' && wl === 3 ? `<div class="src k-k">${t('kiosk.wl.inbox')}</div><div class="k-in"></div>`
        : name === 'wl' ? '<div class="k-in"></div>' : name === 'wx' ? '<div class="k-alert"></div>' : '<div class="k-dsets"></div>';
      body = `<div class="k-two k-two-${name}"><div>${left}</div><div class="k-fill">${right}</div></div>`;
    } else if (name === 'wl' && wl > 1) {
      body = `<div class="row"><span class="via">—</span></div><div class="sep"></div><div class="k-fill k-in"></div>${wl === 3 ? '<div class="src k-out"></div>' : ''}<div class="src last">—</div>`;
    }
    p.toggleAttribute('data-big', big(name));
    p.innerHTML = `<div class="top">${TOP[name][0]}<span class="n">${t(TOP[name][1])}</span><span class="badge"></span></div>${body}`;
  });
}

export function update(topic, data) {
  if (topic === 'hardware.services') { seen.services = data || []; seen.listed = true; }
  else if (topic === 'nwr.flow') seen.flow = data;
  else if (topic === 'nwr.alerts') { seen.alerts = data; alerts(); }
  else if (topic === 'winlink.link') seen.internet = data && typeof data.internet === 'boolean' ? data.internet : null;
  else if (topic === 'winlink.session') { seen.session = { at: Date.now(), ...data }; mailbox(); }   // mail may have come
  else if (topic === 'data.changed') { datasets(); return; }
  paint();
}

// The inbox's counts (Pat's), read at start and after each session: never polled.
async function mailbox() {
  try { seen.mail = await getJson('/api/winlink/mailbox'); } catch (_) { seen.mail = null; }
  messages();
  paint();
}

// A grown WINLINK's messages (every folder: the inbox and the outbox), read with the counts.
async function messages() {
  if (!big('wl')) return;
  try { seen.messages = (await getJson('/api/winlink/messages')).messages; } catch (_) { seen.messages = null; }
  paint();
}

// A wide WEATHER's alerts, read again when nwr.alerts says something changed (as WEATHER's view).
async function alerts() {
  if (!big('wx') || !el) return;
  try { seen.alertRows = (await (await fetch('/api/traffic?minutes=1440&type=alert', { cache: 'no-store' })).json()).stations || []; } catch (_) { seen.alertRows = []; }
  paint();
}

// The last session before this page opened, from the station's record.
async function lastSession() {
  try {
    const d = await getJson('/api/events?family=winlink&limit=50');
    const e = (d.events || []).find((x) => x.topic === 'winlink.session');
    if (e && !seen.session) seen.session = { at: Date.parse(e.at), ...e.data };
  } catch (_) { /* no record: "no session yet" */ }
  paint();
}

async function datasets() {
  try { seen.data = (await getJson('/api/data')).rows || []; } catch (_) { seen.data = []; }
  paint();
}

const svc = (sid) => seen.services.find((s) => s.id === sid) || null;
const hhmm = (ms) => { const d = new Date(ms); return `${two(d.getHours())}:${two(d.getMinutes())}`; };

// svc: a service with a screen of its own, blue while it runs (the dashboard's .svc-card, css/cards.css).
function part(name, state, svc = false) {
  const p = el.querySelector(`[data-part="${name}"]`);
  p.className = `card k-mini${p.classList.contains('k-tap') ? ' k-tap' : ''}${svc ? ' svc-card' : ''}${state ? ` ${state}` : ''}`;
  return p;
}

// The service's word and colour, as the dashboard's tile: dim while not installed or without its device.
const word = (s) => t(!s || !s.installed ? 'state.not_installed' : WORD[s.state] || 'state.unknown');
const level = (s) => (!s || !s.installed || s.state === 'no_device' ? 'absent' : levelOf(s));

function paint() {
  if (!el) return;
  paintBig();
  // WEATHER: as WINLINK's new mail, the alerts not acknowledged amber, N NEW (the maintainer,
  // 2026-10-25); else the alerts in force; else the service's state. The channel; the alerts.
  const nwr = svc('nwr');
  const inForce = seen.alerts?.in_force || 0;
  const unacked = seen.alerts?.unacked || 0;
  let p = part('wx', (unacked || inForce) && level(nwr) !== 'absent' ? 'warn' : level(nwr), true);
  p.querySelector('.badge').textContent = unacked ? t('kiosk.wx.new', { n: unacked })
    : inForce ? t('kiosk.wx.alerts_badge', { n: inForce }) : word(nwr);
  installFace(p, 'kiosk.install.weather', seen.listed && !nwr?.installed);
  const f = seen.flow;
  p.querySelector('.ch').textContent = f?.reading?.vars?.ch || '—';
  p.querySelector('.hz').textContent = f?.tuned_hz ? t('layout.service.mhz', { mhz: (f.tuned_hz / 1e6).toFixed(3) }) : '';
  p.querySelector('.al').textContent = seen.alerts ? (inForce ? t('kiosk.wx.in_force', { n: inForce }) : t('kiosk.wx.none')) : '—';

  // WINLINK: new mail in the badge, else its state; how it reaches Winlink; the last session.
  const wl = svc('winlink');
  const unread = seen.mail?.unread || 0;
  const radio = Boolean(wl && wl.chain && wl.chain.ax25_port);
  p = part('wl', unread && level(wl) !== 'absent' ? 'warn' : level(wl), true);
  p.querySelector('.badge').textContent = unread ? t('kiosk.wl.new', { n: unread }) : word(wl);
  installFace(p, 'kiosk.install.winlink', seen.listed && !wl?.installed);
  p.querySelector('.via').textContent = !wl || !wl.installed ? '—'
    : radio ? t('kiosk.wl.via_radio') : seen.internet === false ? t('kiosk.wl.via_none') : t('kiosk.wl.via_telnet');
  const s = seen.session;
  p.querySelector('.last').textContent = s ? t('kiosk.wl.last', { time: hhmm(s.at), remote: s.remote || '?' }) : t('kiosk.wl.never');

  // DATA: as the dashboard's tile: the first one old, else how many are up to date; the oldest; the rest.
  const rows = seen.data;
  p = part('data', rows.length ? cardState(rows) : 'absent');
  const k = face(rows);
  p.querySelector('.badge').textContent = k.name || (k.n ? t('layout.data.face_ok', { n: k.n }) : '—');
  const oldest = rows.filter((r) => r.kind === 'auto' && r.age_days != null).sort((a, b) => b.age_days - a.age_days)[0];
  p.querySelector('.mk').textContent = oldest ? t('layout.data.mark', { name: oldest.name, age: age(oldest.age_days) }) : '—';
  const rest = rows.filter((r) => r.kind !== 'auto');
  p.querySelector('.line').textContent = rows.length
    ? t('layout.data.line', { user: rest.filter((r) => r.kind === 'user').length, shipped: rest.filter((r) => r.kind === 'shipped').length }) : '';
}

const escH = (v) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

// What the grown parts add (spec §4 G2-G4): messages, the outbox, the alert, the next datasets.
function paintBig() {
  const { w, wl } = seen.shape;
  const q = (sel) => el.querySelector(sel);
  if (big('wl')) {
    const n = w > 1 ? [0, 1, 3, 5][wl] : [0, 0, 2, 4][wl];
    const box = q('[data-part="wl"] .k-in');
    const now = Date.now();
    if (box) {
      box.innerHTML = seen.messages === null ? `<div class="src">${escH(t('kiosk.wl.down'))}</div>`
        : inbox(seen.messages, n).map((m) => `<div class="k-msg ${m.unread ? 'new' : 'read'}"><div><b>${escH(m.from)}</b>`
          + `<span>${escH(msgAge(m.at, now))}</span></div><div class="s">${escH(m.subject || t('kiosk.wl.no_subject'))}</div></div>`).join('');
    }
    const out = outbox(seen.messages);
    const o = q('[data-part="wl"] .k-out');
    if (o) o.textContent = out.length ? t('kiosk.wl.out_waiting', { n: out.length }) : '';
    const ol = q('[data-part="wl"] .k-outl');
    if (ol) ol.innerHTML = !out.length ? `<div class="src">${escH(t('kiosk.wl.out_none'))}</div>` : out.slice(0, 3).map((m) => `<div class="k-msg out"><div><b>${escH(m.to)}</b></div><div class="s">${escH(m.subject || t('kiosk.wl.no_subject'))}</div></div>`).join('');
  }
  const al = q('[data-part="wx"] .k-alert');
  if (al) {
    const a = urgent(seen.alertRows, Date.now() / 1000);
    const live = a && ends(a) > Date.now() / 1000;
    // No alert in the last day: the left half already says so. An alert over: dimmed, when it ended.
    al.innerHTML = !a ? ''
      : `<div class="row"><b class="k-ev${live && a.acked_at == null ? ' k-new' : ''}${live ? '' : ' k-over'}">${escH(a.event_name || a.event)}</b></div>`
        + `<div class="src">${escH(live ? t('kiosk.wx.until', { time: a.expires ? hhmm(a.expires * 1000) : '—', n: (a.areas || []).length })
          : t('kiosk.wx.ended', { time: hhmm(ends(a) * 1000) }))}${live && a.acked_at == null ? ` · ${escH(t('kiosk.wl.new_head'))}` : ''}</div>`;
  }
  const ds = q('[data-part="data"] .k-dsets');
  if (ds) ds.innerHTML = nextOldest(seen.data).map((r) => `<div class="src${cardState([r]) === 'warn' ? ' k-warn' : ''}">${escH(t('layout.data.mark', { name: r.name, age: age(r.age_days) }))}</div>`).join('');
}

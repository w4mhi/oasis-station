// WINLINK in the display area (the maintainer, 2026-10-25: "the list of e-mails, all, with
// scroll bar, and possibility to read. nothing else"). Every folder in one list: the unread
// first under NEW, then the rest newest first under day headings; a row the folder (IN, SENT, OUT, ARCHIVE), who, the time and the
// subject, the unread bold. Beside it the message chosen (the newest at first): subject,
// from → to, date, attachments by name, the body (asked for when opened: Pat's lists carry
// none). Nothing is marked read by opening it (the newest opens by itself): READ, a tap, marks
// it (the maintainer, 2026-10-25). From oasis-web's /api/winlink/messages (Pat answers there);
// the list read again when a session ends or a message is queued, never polled.
import { subscribe } from '/js/events.js';
import { formatDate, t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { dayOf, listed, shownOf, whoOf } from './model.js';

export const id = 'winlink';

const BOX = { in: 'kiosk.wl.box.in', out: 'kiosk.wl.box.out', sent: 'kiosk.wl.box.sent', archive: 'kiosk.wl.box.archive' };
const NOTE_MS = 5000;
const DAY = { new: 'kiosk.wl.new_head', today: 'kiosk.wl.today', yesterday: 'kiosk.wl.yesterday' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const hhmm = (iso) => formatDate(new Date(iso), { hour: '2-digit', minute: '2-digit', hour12: false });
const stamp = (iso) => formatDate(new Date(iso), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });   // under NEW: no day heading says it
const dayText = (day, iso) => (DAY[day] ? t(DAY[day]) : formatDate(new Date(iso), { weekday: 'short', day: 'numeric', month: 'short' }).toUpperCase());

let box;
let tools;                             // the bar's slot left of CLOSE: READ
let on = false;
const st = { messages: undefined, mid: null, bodies: new Map(), asking: null, note: '' };   // bodies: mid -> {body, files}
const $ = (sel) => box.querySelector(sel);

export function mount(body, head, slot) {
  box = body;
  tools = slot;
  head.innerHTML = `${ICONS.net}<span class="n">${esc(t('layout.panel.winlink'))}</span><span class="panel-meta" id="kw-n"></span>`;
  body.classList.add('k-wv');
  body.innerHTML = '<div class="kw-list" id="kw-list"></div><article class="kw-read" id="kw-read"></article>';
  tools.addEventListener('click', (ev) => { if (ev.target.closest('[data-read]')) markRead(); });
  $('#kw-list').addEventListener('click', (ev) => {
    const r = ev.target.closest('[data-mid]');
    if (!r) return;
    st.mid = r.dataset.mid;
    paint();
  });
  // A session may have brought mail; a queued message is in OUT: read again.
  ['winlink.session', 'winlink.queued'].forEach((topic) => subscribe(topic, () => { if (on) load(); }));
}

export async function show() {
  on = true;
  st.mid = null;
  box.parentElement.classList.add('up');
  paint();
  await load();
}

export function hide() { on = false; }

async function load() {
  try {
    const d = await (await fetch('/api/winlink/messages', { cache: 'no-store' })).json();
    st.messages = d.ok ? d.messages : null;
  } catch (_) {
    st.messages = null;
  }
  paint();
}

function row(m, chosen) {
  return `<div class="kw-row kw-${m.box}${m.unread ? ' unread' : ''}${chosen ? ' chosen' : ''}" role="button" tabindex="0" data-mid="${esc(m.mid)}">`
    + `<span class="kw-box">${esc(t(BOX[m.box] || BOX.in))}</span><span class="kw-who">${esc(whoOf(m))}</span>`
    + `<span class="kw-at">${esc(m.unread && dayOf(m.date) !== 'today' ? stamp(m.date) : hhmm(m.date))}</span>`
    + `<span class="kw-subj">${esc(m.subject || t('kiosk.wl.no_subject'))}</span></div>`;
}

function reader(m) {
  if (!m) return '';
  const got = st.bodies.get(m.mid);
  const files = ((got && got.files) || m.files || []).map((f) => `<span class="k-lbl">${esc(f)}</span>`).join('');
  return `<header><h2>${esc(m.subject || t('kiosk.wl.no_subject'))}</h2>`
    + `<div class="kw-meta"><span class="kw-box">${esc(t(BOX[m.box] || BOX.in))}</span><b>${esc(m.from)}</b>`
    + `<span class="kw-arrow">→</span><span>${esc((m.to || []).join(', '))}</span></div>`
    + `<div class="kw-date">${esc(formatDate(new Date(m.date), { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }))}</div>`
    + `${files ? `<div class="kw-files">${files}</div>` : ''}</header>`
    + `<pre class="kw-body">${got ? esc(got.body) : ''}</pre>`;
}

function paint() {
  if (!on) return;
  const n = box.parentElement.querySelector('#kw-n');
  const list = $('#kw-list');
  tools.innerHTML = '';
  if (st.messages === undefined) { n.textContent = ''; list.innerHTML = ''; $('#kw-read').innerHTML = ''; return; }
  if (st.messages === null) {
    n.textContent = '';
    list.innerHTML = `<div class="k-empty">${esc(t('kiosk.wl.down'))}</div>`;
    $('#kw-read').innerHTML = '';
    return;
  }
  const ms = listed(st.messages);
  n.textContent = st.note || t('kiosk.wl.count', { n: ms.length, u: ms.filter((m) => m.unread).length });
  n.classList.toggle('k-refused', !!st.note);
  const shown = shownOf(ms, st.mid);
  const top = list.scrollTop;
  let last = null;
  list.innerHTML = ms.map((m) => {
    const day = m.unread ? 'new' : dayOf(m.date);
    const head = day !== last ? `<div class="kw-day${day === 'new' ? ' new' : ''}">${esc(dayText(day, m.date))}</div>` : '';
    last = day;
    return head + row(m, shown && m.mid === shown.mid);
  }).join('') || `<div class="k-empty">${esc(t('kiosk.wl.none'))}</div>`;
  list.scrollTop = top;
  const read = $('#kw-read');
  const key = `${shown?.mid || ''}:${st.bodies.has(shown?.mid) ? 1 : 0}:${shown?.unread ? 1 : 0}`;
  if (read.dataset.key !== key) {
    if (read.dataset.key?.split(':')[0] !== (shown?.mid || '')) read.scrollTop = 0;
    read.innerHTML = reader(shown);
    read.dataset.key = key;
  }
  if (shown?.unread) tools.innerHTML = `<button type="button" class="sbtn ok" data-read="1">${esc(t('kiosk.wl.read'))}</button>`;
  if (shown && !st.bodies.has(shown.mid)) body(shown);
}

// A message's body, once, when it is opened.
async function body(m) {
  if (st.asking === m.mid) return;
  st.asking = m.mid;
  try {
    const d = await (await fetch(`/api/winlink/messages/${encodeURIComponent(m.box)}/${encodeURIComponent(m.mid)}`, { cache: 'no-store' })).json();
    if (d.ok) st.bodies.set(m.mid, { body: d.body, files: d.files });
  } catch (_) { /* opened again, asked again */ }
  st.asking = null;
  paint();
}

// READ: the message shown marked read in Pat; the WINLINK tile counts again at once.
async function markRead() {
  const m = shownOf(listed(st.messages), st.mid);
  if (!m || !m.unread) return;
  st.mid = m.mid;                      // it stays open while it leaves NEW
  try {
    const r = await fetch(`/api/winlink/messages/${encodeURIComponent(m.box)}/${encodeURIComponent(m.mid)}/read`,
      { method: 'POST', headers: { 'X-OASIS-Request': '1' } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
    m.unread = false;
    st.note = '';
    document.dispatchEvent(new Event('kiosk:mail'));
  } catch (err) {
    st.note = err.message;
    setTimeout(() => { st.note = ''; paint(); }, NOTE_MS);
  }
  paint();
}

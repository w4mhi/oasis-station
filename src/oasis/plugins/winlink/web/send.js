// Queue a page's message in Pat's outbox (the net log, the ICS forms): the
// `winlink_send` capability's module. fromPage() asks for the recipient in a
// dialog, then POSTs to /api/winlink/outbox; the operator sends it with CONNECT
// in WINLINK. Nothing here dials. Pure helpers are exported for tests.

import { t } from '/js/texts.js';

const ENDPOINT = '/api/winlink/outbox';

// Pat's dates are RFC3339; no milliseconds (older Pat refused them).
export const rfc3339 = (d = new Date()) => d.toISOString().replace(/\.\d{3}Z$/, 'Z');

export const splitAddrs = (s) => String(s || '').split(/[;,\s]+/).map((a) => a.trim()).filter(Boolean);

// The reason a message cannot be queued (a text key), or null.
export function invalid(msg) {
  if (!splitAddrs(msg.to).length) return 'winlink.send.no_to';
  if (!String(msg.subject || '').trim()) return 'winlink.send.no_subject';
  return null;
}

export function formData(msg, now = new Date()) {
  const fd = new FormData();
  fd.set('to', splitAddrs(msg.to).join(';'));
  if (splitAddrs(msg.cc).length) fd.set('cc', splitAddrs(msg.cc).join(';'));
  fd.set('subject', String(msg.subject || ''));
  fd.set('body', String(msg.body || ''));
  fd.set('date', rfc3339(now));
  (msg.attachments || []).forEach((a) => {
    fd.append('files', new Blob([a.content], { type: a.type || 'application/octet-stream' }), a.name);
  });
  return fd;
}

async function post(msg) {
  const r = await fetch(ENDPOINT, { method: 'POST', headers: { 'X-OASIS-Request': '1' }, body: formData(msg) });
  const d = await r.json().catch(() => ({}));       // read on every path
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
}

function stylesheet() {
  if (document.querySelector('link[data-winlink-send]')) return;
  const l = document.createElement('link');
  l.rel = 'stylesheet';
  l.href = '/plugins/winlink/send.css';
  l.dataset.winlinkSend = '1';
  document.head.append(l);
}

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function field(labelKey, value) {
  const label = node('label', 'wl-send-field');
  label.append(node('span', null, t(labelKey)));
  const input = node('input');
  input.type = 'text';
  input.value = value || '';
  label.append(input);
  return [label, input];
}

// msg: {to, cc, subject, body, note, attachments: [{name, type, content}]}; notify(text, 'ok'|'err').
export function fromPage(msg, notify = () => {}) {
  stylesheet();
  const wrap = node('div', 'wl-send');
  const box = node('div', 'wl-send-box');
  box.append(node('h2', 'wl-send-h', t('winlink.send.title')));
  if (msg.note) box.append(node('p', 'wl-send-note', msg.note));
  const [toRow, to] = field('winlink.send.to', msg.to);
  const [ccRow, cc] = field('winlink.send.cc', msg.cc);
  box.append(toRow, ccRow, node('p', 'wl-send-line', t('winlink.send.subject', { subject: msg.subject || '' })));
  const n = (msg.attachments || []).length;
  box.append(node('p', 'wl-send-line', n ? t('winlink.send.attachments', { n }) : t('winlink.send.no_attachments')));
  const say = node('p', 'wl-send-msg');
  const acts = node('div', 'wl-send-acts');
  const cancel = node('button', 'sbtn cancel', t('winlink.send.cancel'));
  const ok = node('button', 'sbtn ok', t('winlink.send.queue'));
  cancel.type = ok.type = 'button';
  acts.append(cancel, ok);
  box.append(say, acts);
  wrap.append(box);
  document.body.append(wrap);
  to.focus();
  cancel.addEventListener('click', () => wrap.remove());
  ok.addEventListener('click', async () => {
    const out = { ...msg, to: to.value, cc: cc.value };
    const bad = invalid(out);
    if (bad) { say.textContent = t(bad); say.className = 'wl-send-msg err'; return; }
    ok.disabled = true;
    try {
      await post(out);
      notify(t('winlink.send.queued'), 'ok');
      wrap.remove();
    } catch (e) {
      say.textContent = e.message;
      say.className = 'wl-send-msg err';
      ok.disabled = false;
    }
  });
}

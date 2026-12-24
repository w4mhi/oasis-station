// The RT-950's checklist: a pop-up STATION opens when the cable is first set as
// this radio, and from its CHECKLIST button (hardware.json, the setting's
// "guide"). Live: lines OASIS can read turn green by themselves.
import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { sendJson } from '/layout/api.js';
import { head, lines } from './radio-guide-model.js';

const MARK = { up: '●', warn: '▲', '': '○' };
let box = null, off = null, doc = null, clock = null;

const el = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls || '', textContent: text || '' });

function draw() {
  if (!box) return;
  const now = Date.now() / 1000, h = head(doc);
  const top = el('p', `rg-head ${h.tone ? `rg-${h.tone}` : ''}`, t(h.key, h.vars));
  const list = el('ul', 'rg-list');
  for (const l of lines(doc, now)) {
    const li = el('li', l.tone ? `rg-${l.tone}` : '');
    const mark = el('span', 'rg-mark', MARK[l.tone]);
    mark.setAttribute('role', 'img');
    mark.setAttribute('aria-label', t(l.tone === 'up' ? 'ax25.guide.mark.up' : l.tone === 'warn' ? 'ax25.guide.mark.warn' : 'ax25.guide.mark.unread'));
    const value = l.id === 'heard'
      ? [l.at ? new Date(l.at * 1000).toLocaleTimeString([], { hour12: false }) : t('ax25.guide.none_yet'), l.value].filter(Boolean).join(' · ')
      : l.value;
    li.append(mark, el('span', 'rg-menu', l.menu), el('span', '', t(l.key)), el('span', 'rg-value', value || ''));
    list.append(li);
  }
  const live = box.querySelector('.rg-live');
  live.replaceChildren(top, list);
  box.querySelector('.rg-retune').hidden = !h.retune;
}

function close() {
  if (off) off();
  clearInterval(clock);
  if (box) box.remove();
  box = off = clock = null;
  document.removeEventListener('keydown', key);
}
function key(e) { if (e.key === 'Escape') close(); }

function css() {
  if (document.getElementById('rg-css')) return;
  document.head.append(Object.assign(document.createElement('link'),
    { id: 'rg-css', rel: 'stylesheet', href: '/plugins/ax25/radio-guide.css' }));
}

export function open() {
  close();
  css();
  box = el('div', 'rg-back');
  const card = el('div', 'rg-card');
  card.setAttribute('role', 'dialog');
  card.setAttribute('aria-label', t('ax25.guide.title'));
  const said = el('p', 'rg-said');
  const retune = Object.assign(el('button', 'sbtn ok rg-retune', t('ax25.guide.retune')), { type: 'button', hidden: true });
  retune.addEventListener('click', () => {
    said.textContent = '';
    sendJson('POST', '/api/ax25/radio/retune', {}).catch((err) => { said.textContent = err.message; });
  });
  const shut = Object.assign(el('button', 'sbtn close', t('ax25.guide.close')), { type: 'button' });
  shut.addEventListener('click', close);
  const foot = el('div', 'rg-foot');
  foot.append(retune, said, shut);
  card.append(el('h2', '', t('ax25.guide.title')), el('div', 'rg-live'), el('p', 'rg-note', t('ax25.guide.note')), foot);
  box.append(card);
  box.addEventListener('click', (e) => { if (e.target === box) close(); });
  document.addEventListener('keydown', key);
  document.body.append(box);
  off = subscribe('ax25.radio', (env) => { doc = env.data; draw(); });
  clock = setInterval(draw, 30000);
  draw();
  shut.focus();
}

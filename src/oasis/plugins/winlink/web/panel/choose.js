// CHOOSE: the catalog over Pat's page, its categories at the left, the items
// with a tick box and their size at the right, a search across both; QUEUE
// puts the ticked IDs in one REQUEST in Pat's outbox. Ticks are per opening.

import { language, t } from '/js/texts.js';
import { catalogDate, categories, kb, minutesOnAir, shown } from './requests-model.js';

const MAX = 40;                                    // the server's MAX_CHOSEN
const st = { el: null, doc: null, cat: null, find: '', ticked: new Set(), deps: null };
const q = (id) => st.el.querySelector(`#wl-cs-${id}`);

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function paintCats() {
  const box = q('cats');
  box.textContent = '';
  categories(st.doc.items).forEach(([cat, n]) => {
    const b = node('button', `wl-cs-cat${cat === st.cat && !st.find ? ' on' : ''}`);
    b.type = 'button';
    b.append(node('span', null, cat), node('span', 'wl-cs-n', String(n)));
    b.addEventListener('click', () => { st.cat = cat; st.find = ''; q('find').value = ''; paint(); });
    box.append(b);
  });
}

function paintItems() {
  const box = q('items');
  box.textContent = '';
  const list = shown(st.doc.items, st.cat, st.find);
  box.append(node('div', 'con-sec wl-cs-sec', st.find ? t('winlink.choose.found', { n: list.length }) : st.cat));
  if (!list.length) box.append(node('p', 'wl-cs-none', t('winlink.choose.none')));
  list.forEach((i) => {
    const row = node('label', `wl-cs-item${st.ticked.has(i.id) ? ' on' : ''}`);
    const cb = node('input');
    cb.type = 'checkbox';
    cb.checked = st.ticked.has(i.id);
    cb.disabled = !cb.checked && st.ticked.size >= MAX;
    cb.addEventListener('change', () => {
      if (cb.checked) st.ticked.add(i.id); else st.ticked.delete(i.id);
      row.classList.toggle('on', cb.checked);
      paintFoot();
    });
    row.append(cb, node('span', 'wl-cs-id', i.id), node('span', 'wl-cs-s', i.subject),
      node('span', 'wl-cs-kb', t('winlink.req.size', { kb: kb(i.size) })));
    box.append(row);
  });
}

function paintFoot() {
  const bytes = st.doc.items.filter((i) => st.ticked.has(i.id)).reduce((a, i) => a + i.size, 0);
  const n = st.ticked.size;
  let text = n ? t('winlink.choose.ticked', { n, kb: kb(bytes) }) : t('winlink.choose.nothing');
  if (n && st.deps.onRadio()) text += ` · ${t('winlink.req.rf', { min: minutesOnAir(bytes) })}`;
  q('total').textContent = text;
  q('clear').disabled = q('queue').disabled = !n;
}

function paint() {
  q('meta').textContent = t('winlink.choose.meta', { n: st.doc.items.length.toLocaleString(language()),
    date: catalogDate(st.doc.modified, language()) });
  paintCats();
  paintItems();
  paintFoot();
}

export async function openChoose() {
  q('msg').textContent = '';
  try {
    const r = await fetch('/api/winlink/catalog', { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!d.catalog || !d.catalog.items.length) return;
    st.doc = d.catalog;
  } catch {
    return;
  }
  if (!st.cat || !st.doc.items.some((i) => i.cat === st.cat)) st.cat = categories(st.doc.items)[0][0];
  st.ticked.clear();
  q('sheet').hidden = false;
  paint();
  q('find').focus();
}

export function closeChoose() {
  if (st.el) q('sheet').hidden = true;
}

async function queue() {
  q('queue').disabled = true;
  try {
    await st.deps.post('/api/winlink/catalog/request', { ids: [...st.ticked] });
    st.ticked.clear();
    closeChoose();
    st.deps.queued();
  } catch (e) {
    q('msg').textContent = e.message;
    paintFoot();
  }
}

export function mountChoose(el, deps) {
  st.el = el;
  st.deps = deps;
  q('find').addEventListener('input', () => { st.find = q('find').value; paintCats(); paintItems(); });
  q('close').addEventListener('click', closeChoose);
  q('clear').addEventListener('click', () => { st.ticked.clear(); paintItems(); paintFoot(); });
  q('queue').addEventListener('click', queue);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeChoose(); });
}

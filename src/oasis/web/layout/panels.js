// Panels mount lazily. Framed pages close on exit to release their resources.

import { mountPanel as mountHelp } from '/js/help.js';
import { ask, onShow } from '/js/panel-ask.js';
import { apply as applyTexts, t } from '/js/texts.js';
import { store } from './api.js';
import { shown } from './full.js';
import * as groups from './groups.js';
import * as rail from './rail.js';

const loaded = new Map();   // id -> module, once mounted
const bases = new Map();    // id -> where its files are
const pages = new Map();    // id -> the page it frames
const titles = new Map();   // id -> its name
const helps = new Map();    // id -> its handbook page (HELP)
const wantsSide = new Set();      // ids whose layout entry says side: true
const fulls = new Set();          // ids that take the whole board (full.js)
let current = null;
let display = null, capabilities = [];

// Only a configured panel can launch a separate display.
export function displayPanel(panels) {
  const id = new URLSearchParams(location.search).get('display');
  return panels.find(p => p.id === id && p.detached && (p.page ? p.views?.[p.detached] : p.detached === true && p.base));
}
let back = null;                  // the panel a full one goes back to
let first = null;

async function mount(id, container) {
  if (pages.has(id)) {
    const frame = document.createElement('iframe');
    frame.className = 'panel-page';
    groups.bindPage(id, frame);
    frame.src = pages.get(id);
    frame.title = titles.get(id) || id;
    container.replaceChildren(frame);         // framed afresh each time it is shown
    return null;
  }
  const base = bases.get(id) || `/panels/${id}/`;
  try {
    const [html, mod] = await Promise.all([
      fetch(base + 'panel.html', { cache: 'no-cache' }).then((r) => {
        if (!r.ok) throw new Error(`panel.html: HTTP ${r.status}`);
        return r.text();
      }),
      import(base + 'panel.js'),
    ]);
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = base + 'panel.css';
    css.addEventListener('error', () => css.remove());   // panel.css is optional
    document.head.append(css);
    // A panel with a side column: its markup at the left, overlay(el) fills the column once.
    let side = null;
    const detached = display?.id === id;
    if (wantsSide.has(id) && !detached) {
      container.classList.add('with-side');
      container.innerHTML = '<div class="panel-main"></div><aside class="panel-side"></aside>';
      container.firstChild.innerHTML = html;
      side = container.lastChild;
    } else {
      container.innerHTML = html;
    }
    applyTexts(container);
    if (typeof mod.mount === 'function') await mod.mount(container, { detached, capabilities });
    if (side && typeof mod.overlay === 'function') mod.overlay(side);
    mountHelp(container, helps.get(id));                 // HELP last in its bar; SETTINGS goes before it
    // SETTINGS at the end of its bar: the station's settings the panel names (js/settings-drawer.js).
    const hdr = container.querySelector('.panel-hdr[data-settings]');
    if (hdr && !detached) import('/js/settings-drawer.js').then((m) => m.mountPanel(hdr)).catch(() => {});
    loaded.set(id, mod);
    return mod;
  } catch (err) {
    container.innerHTML = '';
    const p = document.createElement('p');
    p.className = 'panel-error';
    p.textContent = t('layout.panel.load_failed', { error: err.message });
    container.append(p);
    return null;
  }
}

// keepDrawer: the rail's group button showed it and offers the group's other panels.
export async function show(id, keepDrawer = false) {
  const container = document.getElementById(`${id}-panel`);
  if (!keepDrawer) rail.close();
  if (!container || id === current) return;
  if (current && !fulls.has(current)) back = current;
  if (current) {
    const prev = loaded.get(current);
    if (prev && typeof prev.hide === 'function') prev.hide();
    const prevEl = document.getElementById(`${current}-panel`);
    prevEl.hidden = true;
    if (pages.has(current)) prevEl.replaceChildren();   // a page left is closed: its memory goes with it
  }
  container.hidden = false;
  current = id;
  groups.shown(id, !display);
  if (!display) store('oasis.panel', id);
  const mod = loaded.has(id) ? loaded.get(id) : await mount(id, container);
  if (mod && typeof mod.show === 'function' && current === id) mod.show();
  if (current === id) shown(id, fulls.has(id), container, () => show(back || first));
}

export function render(panels, defaultPanel, groupList = [], firstRun = false, provided = []) {
  capabilities = provided;
  display = displayPanel(panels);
  const wrap = document.getElementById('panel-wrap');
  panels.forEach((p) => {
    if (p.base) bases.set(p.id, p.base);
    if (p.page) pages.set(p.id, p.page);
    if (p.help) helps.set(p.id, p.help);
    if (p.side) wantsSide.add(p.id);
    if (p.full) fulls.add(p.id);
    titles.set(p.id, p.title);
    const box = document.createElement('section');
    box.className = 'panel';
    box.id = `${p.id}-panel`;
    box.setAttribute('role', 'tabpanel');
    box.hidden = true;
    wrap.append(box);
  });
  // On the second display the detached position is a local choice too.
  const tabs = display ? panels.map(p => p === display ? { ...p, detached: null } : p) : panels;
  groups.build(tabs, groupList, show, () => current);
  onShow((id) => show(id));
  const ids = panels.map((p) => p.id);
  first = ids.find((pid) => !fulls.has(pid)) || null;
  if (display) {
    if (display.page) pages.set(display.id, display.page + display.detached);
    show(display.id);
    return;
  }
  // ?panel=<id> (and ?open=<what>, handed to it) wins over the panel last used: /setup/?open=satellites lands here.
  const url = new URLSearchParams(location.search);
  const remembered = store('oasis.panel');
  if (ids.includes(url.get('panel'))) {
    history.replaceState(null, '', location.pathname);
    ask(url.get('panel'), { open: url.get('open') });
    return;
  }
  // A station with nothing installed yet opens on SETUP, whatever this browser used before.
  const start = !firstRun && ids.includes(remembered) ? remembered : defaultPanel;
  if (start) show(start);
}

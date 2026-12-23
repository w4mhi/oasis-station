// A rail group offers its panels or a framed page's views in the drawer.
import { t } from '/js/texts.js';
import { store } from './api.js';
import * as rail from './rail.js';

const st = { groups: [], tabs: new Map(), show: null, current: () => null };
const groupOf = (id) => (st.tabs.get(id) || {}).group || null;

// A group's mark from its panels' tags: red when one says a fault (its data-level
// "down"), amber when one says "warn" or counts what waits for the operator,
// green when one says "up" (a satellite overhead), else blue.
function marks() {
  st.groups.forEach((g) => {
    const said = g.panels.map((id) => st.tabs.get(id)).filter((x) => x && x.tag.textContent);
    const level = (l) => said.some((x) => x.tag.dataset.level === l);
    rail.mark(g.id, !said.length ? null : level('down') ? 'fault' : level('warn') || said.some((x) => x.panel.alert) ? 'alert'
      : level('up') ? 'up' : 'note',
      said.map((x) => `${x.panel.title} ${x.tag.textContent}`).join('\n'));
  });
}

function tab(p, list, hash, label) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'section-hdr-title';
  btn.setAttribute('role', 'tab');
  btn.setAttribute('aria-selected', 'false');
  btn.setAttribute('aria-controls', `${p.id}-panel`);
  btn.dataset.panel = p.id;
  const name = document.createElement('span');
  name.className = 'tab-name';
  name.textContent = label;
  const tag = document.createElement('span');
  tag.className = 'section-hdr-tag';
  if (!hash) tag.id = `${p.id}-tab-tag`;
  const top = document.createElement('span');
  top.className = 'tab-top';
  top.append(name, tag);
  btn.append(top);
  if (!hash && p.meta) btn.append(Object.assign(document.createElement('span'), { className: 'nav-meta', textContent: p.meta }));
  btn.addEventListener('click', () => {
    st.show(p.id);
    if (!hash) return;
    const frame = document.getElementById(`${p.id}-panel`).firstElementChild;
    if (frame.contentWindow.location.href === 'about:blank') frame.src = p.page + hash;
    else frame.contentWindow.location.hash = hash;
  });
  if (p.tag) import(`${p.base || p.page || `/panels/${p.id}/`}tag.js`).then((m) => m.prime(tag)).catch(() => {});
  // A tag is written by its panel whenever it likes: the group's mark follows it.
  if (typeof MutationObserver === 'function') new MutationObserver(marks).observe(tag, { childList: true, characterData: true, subtree: true, attributes: true });
  list.append(btn);
  return { btn, tag, hash };
}

function addPanel(panel, group, list) {
  const choices = [];
  if (!panel.views) choices.push(tab(panel, list, '', panel.label || panel.title));
  for (const [hash, key] of Object.entries(panel.views || {})) {
    if (hash === panel.detached) {
      list.append(link({ href: `/?display=${encodeURIComponent(panel.id)}&listen`, label: t(key) }));
    } else choices.push(tab(panel, list, hash, t(key)));
  }
  st.tabs.set(panel.id, { ...choices[0], panel, group, choices });
}

function select(entry, active, hash) {
  const chosen = entry.choices.find(c => c.hash === hash) || entry.choices[0];
  for (const c of entry.choices) c.btn.setAttribute('aria-selected', String(active && c === chosen));
}

// The page restores its own view and handles browser history.
export function bindPage(id, frame) {
  const entry = st.tabs.get(id);
  if (!entry?.panel.views) return;
  frame.addEventListener('load', () => {
    const page = frame.contentWindow;
    const sync = () => select(entry, st.current() === id, page.location.hash);
    page.addEventListener('hashchange', sync);
    sync();
  });
}

/** A page link in a group's drawer: a new tab, as the page sections' (nav.js). */
function link(k) {
  const a = document.createElement('a');
  a.className = 'tab-link';
  a.href = k.href;
  a.target = '_blank';
  a.rel = 'noopener';
  const name = Object.assign(document.createElement('span'), { className: 'tab-name', textContent: k.label });
  a.append(name);
  if (k.meta) a.append(Object.assign(document.createElement('span'), { className: 'nav-meta', textContent: k.meta }));
  a.addEventListener('click', () => rail.close());
  return a;
}

function press(g) {
  const last = store(`oasis.group.${g.id}`);
  const target = st.tabs.get(g.panels.includes(last) ? last : g.panels[0]);
  const away = groupOf(st.current()) !== g;
  if (g.panels.length === 1 && target.choices.length === 1 && !(target.panel.views && target.panel.detached)) { if (away && !target.btn.disabled) st.show(target.panel.id); return; }
  // A run that holds the board (BENCH) has disabled the other tabs: the drawer still shows, nothing moves.
  if (away && !target.btn.disabled) { rail.open(g.id); st.show(target.panel.id, true); } else rail.toggle(g.id);
}

/** Build the group buttons and their tabs. show(id, keepDrawer): the panels' own; current(): the panel shown. */
export function build(panels, groups, show, current) {
  Object.assign(st, { groups, show, current });
  groups.forEach((g) => {
    const { list } = rail.part(g.id, g.title, 'group', 'panel-tabs', () => press(g));
    g.panels.map((id) => panels.find((p) => p.id === id)).filter(Boolean).forEach((p) => addPanel(p, g, list));
    (g.links || []).forEach((k) => list.append(link(k)));
  });
}

/** A panel is shown: its tab is the selected one, its group's button wears the accent and remembers it. */
export function shown(id, remember = true) {
  st.tabs.forEach((entry, pid) => select(entry, pid === id));
  const g = groupOf(id);
  rail.here(g ? g.id : null);
  if (g && remember) store(`oasis.group.${g.id}`, id);
}

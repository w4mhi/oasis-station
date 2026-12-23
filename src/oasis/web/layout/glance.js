// ALL on the rail: every page link at a glance as a periodic table, a column per
// section. G anywhere (not while typing) opens it; a page's key then opens the page.

import * as rail from './rail.js';

// A page's symbol and key, by its id in layout.json; a page not listed takes its label's first two letters.
const ELEMENTS = {
  ics205: ['205', '5'], ics213: ['213', '3'], ics214: ['214', '4'], ics309: ['309', '9'],
  phonetic: ['Ph', 'p'], prowords: ['Pw', 'w'], qcodes: ['Qc', 'q'], rst: ['Rs', 'r'],
  itu: ['It', 'i'], band_plan: ['Bp', 'b'], fcc: ['Fc', 'f'], repeaterbook: ['Rb', 'k'], radio_cards: ['Rc', 'c'],
  handbook: ['Hb', 'h'], manuals: ['Mn', 'm'], repeater_guide: ['Rg', 'u'],
  antenna: ['An', 'a'], files: ['Fb', 'd'], grayline: ['Gl', 'n'], grid: ['Gr', 'l'], power: ['Po', 'o'], solar: ['So', 's'],
};

const keys = new Map();                                    // key -> href
const el = (tag, cls, text) => Object.assign(document.createElement(tag), cls ? { className: cls } : {}, text != null ? { textContent: text } : {});

function go(href) { rail.close(); window.open(href, '_blank', 'noopener'); }

export function render(sections, label, help) {
  const { btn, list } = rail.part('all', label, 'pages', 'rail-nav', () => rail.toggle('all'));
  btn.before(el('span', 'rail-sep'));
  list.previousElementSibling.append(el('span', 'glance-help', help));
  const table = el('div', 'glance');
  let z = 0;
  sections.forEach((s) => {
    const col = el('div', 'glance-col');
    col.dataset.sec = s.key;
    const h = el('div', 'glance-h');
    h.append(el('span', '', s.label), el('span', 'glance-n', String(s.items.length)));
    col.append(h);
    s.items.forEach((item) => {
      z += 1;
      const [sym, key] = ELEMENTS[item.id] || [item.label.slice(0, 2), ''];
      const a = el('a', 'glance-el');
      a.href = item.href;
      a.target = '_blank';
      a.rel = 'noopener';
      a.title = item.meta ? `${item.label}: ${item.meta}` : item.label;
      const top = el('span', 'glance-z');
      top.append(el('span', '', String(z)));
      if (key) { top.append(el('kbd', '', key.toUpperCase())); keys.set(key, item.href); }
      a.append(top, el('span', `glance-sym${/^\d/.test(sym) ? ' num' : ''}`, sym), el('span', 'glance-nm', item.label));
      a.addEventListener('click', () => rail.close());
      col.append(a);
    });
    table.append(col);
  });
  list.append(table);
}

const typing = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
document.addEventListener('keydown', (ev) => {
  if (ev.ctrlKey || ev.metaKey || ev.altKey || ev.repeat || typing(ev.target)) return;
  const k = ev.key.toLowerCase();
  if (rail.isOpen('all') && keys.has(k)) { ev.preventDefault(); go(keys.get(k)); return; }
  if (k === 'g' && !rail.isOpen('all') && keys.size) { ev.preventDefault(); rail.open('all'); }
});

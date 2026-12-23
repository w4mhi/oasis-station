// The page links on the rail: a button per section, its links in the section's
// drawer; a section of one link opens it at once, no drawer (SYSOP: Setup), as a
// group of one panel. A page opens in a new tab: the dashboard is the operating
// screen and stays put.

import * as rail from './rail.js';
import * as glance from './glance.js';
import { t } from '/js/texts.js';

export function render(sections) {
  sections.forEach((s) => {
    const only = s.items.length === 1 ? s.items[0] : null;
    const press = only ? () => { rail.close(); window.open(only.href, '_blank', 'noopener'); } : () => rail.toggle(s.key);
    const { btn, list } = rail.part(s.key, s.label, 'pages', 'rail-nav', press);
    if (s.break) btn.before(Object.assign(document.createElement('span'), { className: 'rail-sep' }));
    const links = document.createElement('ul');
    links.className = 'nav-links';
    s.items.forEach((item) => {
      const a = document.createElement('a');
      a.href = item.href;
      a.target = '_blank';
      a.rel = 'noopener';
      const label = document.createElement('span');
      label.textContent = item.label;
      a.append(label);
      if (item.meta) {
        const meta = document.createElement('span');
        meta.className = 'nav-meta';
        meta.textContent = item.meta;
        a.append(meta);
      }
      a.addEventListener('click', () => rail.close());
      const li = document.createElement('li');
      li.append(a);
      links.append(li);
    });
    list.append(links);
  });
  if (sections.length) glance.render(sections, t('layout.nav.all'), t('layout.nav.all.help'));
}

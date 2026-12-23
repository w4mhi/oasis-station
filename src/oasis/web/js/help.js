// HELP (the handbook, specs/2026-10-21-handbook-spec.md): a button at the end of a
// panel's bar and in a leaf page's header, opening the screen's handbook page in a
// new tab. Where it goes is layout.json's "help" for that panel or page, given by
// /api/layout only while that page is there.

import { t } from '/js/texts.js';

export function button(url) {
  const a = document.createElement('a');
  a.className = 'sbtn nav ph-help';
  a.href = url;
  a.target = '_blank';
  a.rel = 'noopener';
  a.textContent = t('page.help');
  a.title = t('page.help_tip');
  return a;
}

/** A dashboard panel: HELP in a cell at the very end of its bar (SETTINGS goes before it). */
export function mountPanel(container, url) {
  const hdr = container.querySelector('.panel-hdr');
  if (!hdr || !url) return;
  const cell = document.createElement('div');
  cell.className = 'con-cell help-cell';
  const label = document.createElement('div');
  label.className = 'con-cell-l';
  label.setAttribute('aria-hidden', 'true');
  label.textContent = ' ';
  const value = document.createElement('div');
  value.className = 'con-cell-v con-cell-ctl';
  value.append(button(url));
  cell.append(label, value);
  // A bar beside a toolbar (NET LOGGER, which redraws it): after the toolbar, or HELP wraps under the bar.
  const tools = hdr.querySelector(':scope > .actions');
  if (tools) { tools.after(cell); return; }
  const bars = hdr.querySelectorAll('.con-bar');
  (bars.length ? bars[bars.length - 1] : hdr).append(cell);
}

/** A panel's or a leaf page's help in /api/layout's document, or ''. Pure. */
export function helpFor(doc, matches, page) {
  for (const s of doc.nav || []) {
    for (const it of s.items) {
      if (it.help && (matches(it.href, page) || (it.children || []).some((k) => matches(k, page)))) return it.help;
    }
  }
  const p = (doc.panels || []).find((x) => x.page && x.help && matches(x.page, page));
  return p ? p.help : '';
}

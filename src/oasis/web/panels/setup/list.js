// SETUP's FEATURES: every feature a line in its group, its tick (what the
// station should have; the queue is the difference), its name (with SETTINGS
// when it has some: the middle opens them) and its word at the right. The
// hotspot is Wi-Fi's (OFFLINE ACCESS), never a line here.

import { t } from '/js/texts.js';
import { blockedBy, groupCounts, offlineAccess, ordered, rowState, shortName, tick } from './setup-model.js';

// The amber triangle beside a feature that needs a reboot: 1.15 em, so it follows the row's font.
const REBOOT_ICON = '<svg class="su-reboot-ico" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor"'
  + ' stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 1.8 15 14.2H1z"/><path d="M8 6.2v3.6"/>'
  + '<path d="M8 12.2v.1" stroke-width="1.8"/></svg>';

export const GROUPS = [
  ['country', 'setup.group.country'],
  ['boards', 'setup.group.boards'],
  ['services', 'setup.group.services'],
  ['station', 'setup.group.station'],
  ['power', 'setup.group.power'],
  ['screen', 'setup.group.screen'],
  ['shared', 'setup.group.shared'],
];
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** A line's [state, word] and its tooltip: the word the model gives, conflicts named short. */
export function word(row, st) {
  const f = { ...row, blocked: st.want.get(row.id) ? [] : blockedBy(row, st.rows, st) };
  const [state, key] = rowState(f, st);
  const text = t(key, { names: f.blocked.map(shortName).join(', ') });
  const tip = f.blocked.length && !f.installed ? t('setup.row.not_with', { names: f.blocked.join(', ') })
    : f.pulled && f.installed ? t('setup.row.for', { names: (f.used_by || []).join(', ') || t('setup.row.used_by_none') })
      : f.summary;
  return { state, text, tip, blocked: f.blocked };
}

function line(row, st) {
  const w = word(row, st);
  const k = tick(row, st);
  // Drawn, never the ⚠ character: the face has no glyph for it, and the fallback's was 7 px wide at 12 px text.
  const reboot = row.reboot ? `<span class="su-reboot" title="${esc(t('setup.row.reboot'))}">${REBOOT_ICON}</span>` : '';
  const name = row.parent ? t('setup.row.option', { name: row.title }) : row.title;
  const caution = row.caution ? `<span class="su-caution">${esc(t('setup.row.caution'))}</span>` : '';
  const set = row.setup ? `<span class="su-set">${esc(t('setup.row.settings_btn'))}</span>` : '';
  return `<div class="su-line${row.parent ? ' sub' : ''}${st.view.id === row.id ? ' chosen' : ''}" data-state="${w.state}" title="${esc(w.tip)}">`
    + `<button type="button" class="su-tick" role="checkbox" aria-checked="${k.on}" aria-label="${esc(row.title)}"`
    + `${k.locked ? ' disabled' : ''} data-tick="${esc(row.id)}"></button>`
    + `<span class="su-name" data-pick="${esc(row.id)}">${esc(name)}${reboot}${caution}${set}</span>`
    + `<span class="su-tag">${w.state === 'available' ? '' : esc(w.text)}</span></div>`;
}

export function render(st, el) {
  const hotspot = offlineAccess(st.rows);
  const rows = st.rows.filter((r) => r !== hotspot);
  const top = st.rows.filter((r) => !r.parent && !r.future);          // the hotspot counts: it is a feature
  el.querySelector('#su-f-count').textContent = t('setup.features.count', { n: top.filter((r) => r.installed).length, total: top.length });
  const list = el.querySelector('#su-list');
  const scroll = list.scrollTop;
  list.innerHTML = GROUPS.map(([g, title]) => {
    const own = ordered(rows.filter((r) => r.group === g));
    if (!own.length) return '';
    const c = groupCounts(own, g);
    return `<div class="con-sec su-sec"><span>${esc(t(title))}</span><span>${c.on} / ${c.total}</span></div>${own.map((r) => line(r, st)).join('')}`;
  }).join('')
    + `<div class="su-danger"><button type="button" class="sbtn cancel" data-go="reset">${esc(t('setup.reset.title'))}</button>`
    + `<span class="su-help">${esc(t('setup.reset.short'))}</span></div>`;
  list.scrollTop = scroll;
}

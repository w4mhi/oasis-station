// SETTINGS in a page's header (2026-10-14, the maintainer: "switching from one
// page to another makes me nervous"): the station's settings this page uses,
// Setup's own sections (js/feature-settings.js) side by side in a drawer under
// the header. The page names them on its header: data-settings="satellites
// speech:satellites" (a feature, or a feature and the owner it is shown for).
// Only what is installed and has settings; none, and there is no SETTINGS.
// They are the station's: every screen. Setup keeps every feature's. A
// dashboard panel names them on its .panel-hdr the same way: SETTINGS ends
// its bar (mountPanel).

import { install as askForPin } from '/js/access.js';
import { t } from '/js/texts.js';
import { mountSettings } from '/js/feature-settings.js';

const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

/** 'satellites speech:satellites' -> [{id: 'satellites'}, {id: 'speech', owner: 'satellites'}]. */
export function parse(spec) {
  return String(spec || '').split(/\s+/).filter(Boolean).map((w) => {
    const [id, owner] = w.split(':');
    return owner ? { id, owner } : { id };
  });
}

/** head: the page's .page-head; after: the speaker's rule, SETTINGS after it (none: first). */
export async function mount(head, after) {
  await build(head, (btn) => {
    if (after) after.after(btn, h('span', 'ph-rule'));
    else head.querySelector('.page-head-in').prepend(btn, h('span', 'ph-rule'));
  });
}

/** A dashboard panel's .panel-hdr: SETTINGS in a cell at the end of its bar, under
 *  an empty label, so it sits on the line of the other cells' buttons. */
export async function mountPanel(head) {
  await build(head, (btn) => {
    const cell = h('div', 'con-cell settings-cell');
    const label = h('div', 'con-cell-l');
    label.setAttribute('aria-hidden', 'true');
    label.textContent = '\u00a0';
    const value = h('div', 'con-cell-v con-cell-ctl');
    value.append(btn);
    cell.append(label, value);
    const bars = head.querySelectorAll('.con-bar');
    const bar = bars.length ? bars[bars.length - 1] : head;
    const help = bar.querySelector(':scope > .help-cell');          // HELP stays last
    if (help) help.before(cell); else bar.append(cell);
  });
}

async function build(head, place) {
  askForPin();                      // a leaf page has no layout: settings are the station's (the PIN)
  const want = parse(head.dataset.settings);
  if (!want.length) return;
  let rows = [];
  try { rows = (await (await fetch('/api/setup/features', { cache: 'no-store' })).json()).features || []; } catch (_) { return; }
  const parts = want.map((w) => ({ ...w, f: rows.find((r) => r.id === w.id && r.setup) })).filter((p) => p.f);
  if (!parts.length) return;

  const btn = h('button', 'sbtn nav ph-settings', t('page.settings.button'));
  btn.type = 'button';
  btn.title = t('page.settings.tip');
  btn.setAttribute('aria-pressed', 'false');
  place(btn);

  const drawer = h('div', 'settings-drawer');
  drawer.hidden = true;
  const bar = h('div', 'settings-bar');
  const setup = h('a', 'sbtn nav', t('page.settings.setup'));
  setup.href = '/?panel=setup';
  setup.target = '_blank';
  setup.rel = 'noopener';
  const close = h('button', 'sbtn close', t('page.settings.close'));
  close.type = 'button';
  bar.append(h('b', null, t('page.settings.button')), h('span', 'settings-scope', t('page.settings.scope')), h('span', 'settings-sp'), setup, close);
  const cols = h('div', 'settings-cols');
  drawer.append(bar, cols);
  head.append(drawer);

  let mounted = false;
  const open = (on) => {
    drawer.hidden = !on;
    btn.setAttribute('aria-pressed', String(on));
    if (on && !mounted) {
      mounted = true;
      for (const p of parts) {
        const card = h('section', 'settings-card');
        const body = h('div', 'settings-body');
        const owner = p.owner && ((rows.find((r) => r.id === p.owner) || {}).title || p.owner);
        card.append(h('div', 'settings-card-h', owner ? `${p.f.title} · ${owner}` : p.f.title), body);
        cols.append(card);
        mountSettings(p.f, body, p.owner ? { owner: p.owner } : {});
      }
    }
  };
  btn.addEventListener('click', () => open(drawer.hidden));
  close.addEventListener('click', () => open(false));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !drawer.hidden) open(false); });
}

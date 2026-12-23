// The section menu on every leaf page (a tool, a quick reference, the handbook):
// a <details> jump list of the page's siblings, with the current page marked,
// at the header's right beside HOME (the left is the page itself).
//
// The taxonomy is configuration/core/layout.json, served by /api/layout: the same list
// the dashboard's navigation column draws, so the two cannot disagree. A page
// declares nothing; its section is found from location.pathname.

// Framed in the dashboard's centre (the traffic map, the satellites): the tabs are
// the way around there, so the page drops its section menu, and HOME becomes NEW
// WINDOW: the same page on its own (a second screen).
const framed = typeof window !== 'undefined' && window.top !== window.self;
if (framed) {
  document.documentElement.classList.add('embedded');
  import('/js/texts.js').then(async ({ load, t }) => {
    await load();
    const home = document.querySelector('.ph-home');
    if (!home) return;
    Object.assign(home, { href: location.href, target: '_blank', rel: 'noopener' });
    home.replaceChildren(t('page.new_window'));
  }).catch(() => {});
} else if (typeof document !== 'undefined') {
  // Opened from the kiosk (its PAGES): HOME goes back there, not to the dashboard.
  let home = null;
  try { home = localStorage.getItem('oasis.home'); } catch (_) { /* the dashboard */ }
  if (home && home.startsWith('/')) {
    document.addEventListener('DOMContentLoaded', () => {
      const a = document.querySelector('.ph-home');
      if (a) a.href = home;
    });
    // ...and it has no keyboard either: the on-screen one, as on the kiosk.
    import('/js/texts.js').then(({ load }) => load()).then(() => import('/js/osk.js')).then((m) => m.enable()).catch(() => {});
  }
}

function norm(href) {
  if (!href) return '';
  let s = String(href).split('#')[0].split('?')[0];
  if (s.endsWith('/index.html')) s = s.slice(0, -'index.html'.length);
  return s;
}

// A nav item matches a page when the paths agree and every query parameter the
// item names has the same value on the page. Extra parameters on the page (the
// file browser's &path= as it moves into folders) do not break the match, and
// /files/ and /files/?root=manuals stay two different entries.
function matches(itemHref, pageHref) {
  if (norm(itemHref) !== norm(pageHref)) return false;
  const want = new URLSearchParams(String(itemHref).split('?')[1] || '');
  const have = new URLSearchParams(String(pageHref).split('#')[0].split('?')[1] || '');
  for (const [k, v] of want) if (have.get(k) !== v) return false;
  for (const k of have.keys()) if (k === 'root' && !want.has(k)) return false;
  return true;
}

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

export function find(sections, href) {
  for (const section of sections) {
    for (const item of section.items) {
      if (matches(item.href, href)) return { section, item, isChild: false };
      if ((item.children || []).some((k) => matches(k, href))) return { section, item, isChild: true };
    }
  }
  return null;
}

// Pure, so a test can assert the current item is marked exactly once.
export function menuHtml(sections, href) {
  const hit = find(sections, href);
  if (!hit) return '';
  const rows = hit.section.items.map((it) => `<a href="${it.href}"${it === hit.item ? ' aria-current="page"' : ''}>`
    + `${esc(it.label)}<span class="ph-meta">${esc(it.meta || '')}</span></a>`).join('');
  return '<details class="ph-jump">'
    + `<summary class="sbtn nav"><span class="ph-word">${esc(hit.section.label)}</span></summary>`
    + `<div class="ph-menu"><div class="ph-menu-hd">${esc(hit.section.label)}</div>${rows}</div>`
    + '</details>';
}

// What the header builds waits for the texts, or it shows their keys (page.help, safety.cancel).
const words = () => import('/js/texts.js').then((m) => m.load());

export async function mount(el, href) {
  if (!el) return;
  let sections = [];
  let doc = {};
  try {
    const res = await fetch('/api/layout', { cache: 'no-store' });
    doc = await res.json();
    sections = doc.nav || [];
    const rule = pageItems(doc);
    const head = el.closest('.page-head');
    // The guardian under the header (js/guardian.js), part of the sticky header; the
    // dashboard shows its own when the page is framed there; run-portable has no safety.
    if (head && !framed && !doc.portable) {
      const strip = document.createElement('div');
      head.append(strip);
      Promise.all([import('/js/guardian.js'), words()]).then(([m]) => m.mount(strip)).catch(() => {});
    }
    if (head && head.dataset.settings) Promise.all([import('/js/settings-drawer.js'), words()]).then(([m]) => m.mount(head, rule)).catch(() => {});
  } catch (_) { return; }   // the page still works without its menu
  versionMark(el);
  const page = href || location.pathname + location.search;
  const html = menuHtml(sections, page);
  const home = el.closest('.page-head')?.querySelector('.ph-home');
  if (html && home) home.insertAdjacentHTML('beforebegin', `<span class="ph-rule"></span>${html}`);
  // HELP before what goes somewhere (the section menu, HOME): the page's handbook page.
  if (home) {
    // Its word only once the texts are in (it read "page.help" when it won the race).
    Promise.all([import('/js/help.js'), words()]).then(([{ button, helpFor }]) => {
      const help = helpFor(doc, matches, page);
      if (!help) return;
      const at = home.parentElement.querySelector('.ph-jump')?.previousElementSibling || home;
      at.before(button(help));
    }).catch(() => {});
  }
  // The dim subtitle after the name: the page's own, else its line in the menu.
  const sub = subHtml(sections, page);
  if (sub && !el.querySelector('.ph-sub')) el.querySelector('.ph-title')?.insertAdjacentHTML('afterend', sub);
}

// The speaker first on every page, then a rule (2026-10-14: the maintainer stopping
// the sound in a meeting): what the dashboard's bar takes (the layout's masthead
// items with "slot": "clock", the speech plugin's speaker). A page that speaks
// declares it with an element data-page-items in its header: it announces like the
// dashboard and takes its turn (one voice per browser). Any other page has the
// speaker only to hear and to silence: it never holds the voice. Never while framed
// in the dashboard: the dashboard's own is there. A plugin that fails to load costs
// only its own item.
export function pageItems(doc, row = typeof document === 'undefined' ? null : document.querySelector('.page-head-in')) {
  if (!row || framed) return null;
  const items = (doc.masthead || []).filter((item) => item.slot === 'clock');
  if (!items.length) return null;
  const declared = row.querySelector('[data-page-items]');
  const slot = declared || Object.assign(document.createElement('span'), { className: 'ph-items' });
  const rule = Object.assign(document.createElement('span'), { className: 'ph-rule' });
  row.prepend(slot, rule);
  const page = declared ? doc : { ...doc, listen_only: true };
  items.forEach((item) => {
    if (item.css) {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = item.css;
      document.head.append(css);
    }
    import(item.module).then((m) => m.mount(slot, page)).catch(() => {});
  });
  return rule;
}

// NEW VERSION and RELOAD before the page's own controls (js/version-mark.js), never
// while framed: the dashboard says it there. A page that speaks holds the stream.
async function versionMark(el) {
  const slot = el.closest('.page-head')?.querySelector('.ph-actions');
  if (!slot || framed) return;
  try {
    const mark = document.createElement('span');
    slot.prepend(mark);
    await (await import('/js/texts.js')).load();
    const bus = document.querySelector('[data-page-items]') ? await import('/js/events.js') : null;
    await (await import('/js/version-mark.js')).mount(mark, bus && bus.subscribe);
    await (await import('/js/updates-mark.js')).mount(mark, bus && bus.subscribe);
  } catch (_) { /* no mark */ }
}

// The page's menu line (its meta) as the header's subtitle; none for a page under another.
export function subHtml(sections, href) {
  const hit = find(sections, href);
  return hit && !hit.isChild && hit.item.meta ? `<span class="ph-sub">${esc(hit.item.meta)}</span>` : '';
}

// A page includes <script type="module" src="/js/page-nav.js"></script> and has
// an element with id="ph-crumb"; nothing else. (data-page-items: see pageItems.)
if (typeof document !== 'undefined') mount(document.getElementById('ph-crumb'));

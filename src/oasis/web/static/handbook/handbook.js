// The handbook's one script (core's; every page loads it by absolute path): the
// sidebar and the pager from /api/handbook (every page; a feature's not installed here
// tagged, and so said at the top of its page), the crumb, the landing at #anchor once the sidebar
// has moved the page, and the annotated pictures (a marker and its legend line
// light together; a marker clicked scrolls to its line). CLOSE on every page: the station's
// own screen is a browser with no tabs and no back button (.17, 2026-10-26).

const here = typeof location === 'undefined' ? '' : location.pathname;      // node imports it for the tests

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/** The page's place in the contents: {group, index in the flat list, flat}. Pure. */
export function place(doc, path) {
  const flat = [];
  for (const g of doc.groups || []) for (const p of g.pages) flat.push({ ...p, group: g });
  const i = flat.findIndex((p) => p.url === path);
  return { flat, i, group: i >= 0 ? flat[i].group : null };
}

function sidebar(side, doc) {
  const brand = el('a', 'brand', 'OASIS ');
  brand.href = doc.home;
  brand.append(el('span', null, doc.words.handbook));
  side.replaceChildren(brand);
  for (const g of doc.groups) {
    side.append(el('h4', null, g.title));
    for (const p of g.pages) {
      const a = el('a', p.stub ? null : 'done', p.title);   // written: its screen is closed (blue)
      a.href = p.url;
      if (!p.installed) { a.classList.add('absent'); a.append(' ', el('span', 'tag', doc.words.tag)); }
      if (p.url === here) a.setAttribute('aria-current', 'page');
      side.append(a);
    }
  }
  if (doc.not_installed.length) {
    const box = el('div', 'not-here', doc.words.not_installed);
    for (const f of doc.not_installed) {
      const d = el('div', null, f.title);
      if (f.summary) d.title = f.summary;
      box.append(d);
    }
    side.append(box);
  }
}

// CLOSE: the tab HELP opened, gone; a browser that refuses (the tab moved between pages) goes to
// the station's home instead: the dashboard, or the kiosk when it opened the handbook (page-nav.js).
export function homeUrl(storage = globalThis.localStorage) {
  let home = null;
  try { home = storage.getItem('oasis.home'); } catch (_) { /* the dashboard */ }
  return home && home.startsWith('/') ? home : '/';
}

function closer(main, word) {
  if (main.querySelector('.hb-close')) return;
  const a = el('a', 'hb-close', word);
  a.href = homeUrl();
  a.addEventListener('click', (e) => {
    e.preventDefault();
    window.close();
    setTimeout(() => { location.href = a.href; }, 300);        // still here: closing was refused
  });
  main.prepend(a);
}

function pager(main, flat, i) {
  if (i < 0 || main.querySelector('.pager')) return;
  const bar = el('div', 'pager');
  const prev = flat[i - 1], next = flat[i + 1];
  const link = (p, text) => { const a = el('a', null, text); a.href = p.url; return a; };
  bar.append(prev ? link(prev, `‹ ${prev.title}`) : el('span'), next ? link(next, `${next.title} ›`) : el('span'));
  main.append(bar);
}

async function contents() {
  const side = document.querySelector('nav.side');
  const main = document.querySelector('main');
  if (!side || !main) return;
  try {
    const r = await fetch('/api/handbook', { cache: 'no-store' });
    const doc = await r.json();
    if (!r.ok || !doc.ok) return;
    sidebar(side, doc);
    closer(main, doc.words.close);
    const { flat, i, group } = place(doc, here);
    const crumb = main.querySelector('.crumb');
    if (crumb && !crumb.textContent.trim() && group) crumb.textContent = `${group.title} › ${flat[i].title}`;
    if (i >= 0 && !flat[i].installed && !main.querySelector('.not-installed')) {
      main.querySelector('h1')?.after(el('p', 'note not-installed', doc.words.page_note));
    }
    pager(main, flat, i);
  } catch { /* the page reads without its contents */ }
  if (location.hash) document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
}

function pictures() {
  for (const fig of document.querySelectorAll('figure.shot')) {
    const legend = document.getElementById(fig.dataset.legend);
    if (!legend) continue;
    const pair = (n) => [fig.querySelector(`.mk[data-n="${n}"]`), legend.querySelector(`li[data-n="${n}"]`)];
    const light = (n, on) => pair(n).forEach((x) => x && x.classList.toggle('on', on));
    for (const x of [...fig.querySelectorAll('.mk'), ...legend.querySelectorAll('li')]) {
      x.addEventListener('mouseenter', () => light(x.dataset.n, true));
      x.addEventListener('mouseleave', () => light(x.dataset.n, false));
    }
    for (const mk of fig.querySelectorAll('.mk')) {
      mk.addEventListener('click', (e) => {
        e.preventDefault();
        const [, li] = pair(mk.dataset.n);
        if (li) li.scrollIntoView({ behavior: 'smooth', block: 'center' });
      });
    }
  }
}

if (typeof document !== 'undefined') {
  pictures();
  contents();
}

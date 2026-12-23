// TRAFFIC's list: every source in one list, newest first, under time sections
// (heard now, the last hour, earlier). The TRAFFIC panel and the map's drawer
// are this one list. Its bar: the bus badge (so an empty list is never mistaken
// for an empty sky), how many are heard now, the source pills, the age window, the
// callsign filter, ALL or TRACKED, and the emergency chip. Tracked stations (a
// box on each line, or a pattern; station-wide) are pinned on top whatever the
// window, and stay in their time section too. ALERTS on top: how many are new in
// the window and in all, a tile for what is live or new, one line per hazard type. A station no longer heard
// stays, dimmed.

import { apply, t, whole } from '/js/texts.js';
import { MAX_TILES, NOW_S, alertsOf, callOf, contained, grid4, hazardKeyOf, isCleared, passes, sectionOf, stale, togglePill, trackedBy,
  tracks } from './list-model.js';
import { KIND_TEXT, SOURCES, esc, gridOf, kindOf, km } from './format.js';
import { BAR, BODY, lineHtml, rowHtml, sectionHtml, tileHtml, unheardHtml } from './parts.js';
import { track, untrack } from './track.js';
import { EMERGENCY_S } from './store.js';

const RENDER_MS = 500;             // a busy sky is drawn at most twice a second
const TYPE_TEXT = { aircraft: 'traffic.type.aircraft', station: 'traffic.type.station', object: 'traffic.type.object' };
const BADGE_TEXT = { live: 'stream.live', reconnecting: 'stream.reconnecting', offline: 'stream.offline' };
const BADGE_CLASS = { live: 'up', reconnecting: 'warn', offline: 'down' };
const PILLS_KEY = 'oasis.traffic.srcPills';     // the source pills chosen, this browser's
const WIN_TEXT = { 15: 'traffic.win.15', 60: 'traffic.win.60', 1440: 'traffic.win.1440', 4320: 'traffic.win.4320' };

// head: the header row (its .panel-title first); body: the scrolling .panel-table.
// onRow(key) on a line's or a tile's click; onShown(rows, now, minutes, alone, tracking) after
// every render, with what the list shows; alone: {colour} while a hazard or the chip is listed
// alone; tracking: {rows, unheard, patterns, excluded, announce}, the tracked stations whatever the window. visible: false paints nothing but still reports.
export function createList({ head, body, store, onRow, onShown = () => {}, visible = true, readOnly = false, onView }) {
  const st = { via: new Set(), ageMin: 1440, pending: null, filter: { call: '', kind: '', grid: '' }, popFor: null,
    emerg: false, hazards: [], hazard: null, seen: { kind: [], grid: [] }, visible, allTiles: false, alerts: '', view: 'all' };
  const at = (cls) => head.querySelector(`.${cls}`) || body.querySelector(`.${cls}`);
  try { st.via = new Set(JSON.parse(window.localStorage.getItem(PILLS_KEY) || '[]')); } catch (_) { st.via = new Set(); }
  // A panel's header names its first cell and the bus's state goes in a box (the
  // consoles' first cell); the map's page has its own header, the cell says BUS.
  const title = head.querySelector('.panel-title');
  head.insertAdjacentHTML('afterbegin', BAR);
  const boxed = !!title;
  if (title) {
    head.querySelector('.tr-cell-l').dataset.text = title.dataset.text;
    title.remove();
  }
  head.classList.add('tr-head', 'con-head');
  body.classList.add('tr-body');
  body.insertAdjacentHTML('afterbegin', BODY);
  apply(head);
  apply(body);

  function render() {
    clearTimeout(st.pending);
    st.pending = null;
    const now = Date.now() / 1000;
    const cleared = store.cleared();
    const listed = [...store.rows.values()].filter((r) => TYPE_TEXT[r.type] && !contained(r) && !isCleared(r, cleared))
      .map((r) => ({ r, f: { call: r.call || r.hex, kind: kindOf(r), grid4: grid4(gridOf(r)), hazard: hazardKeyOf(r, st.hazards) } }));
    // ALERTS: every hazard heard, any age (an incident stands until it is over), and what is live.
    const al = alertsOf(listed.map((x) => ({ r: x.r, hazard: x.f.hazard, km: km(x.r.lat, x.r.lon) })), now);
    if (st.hazard && !al.lines.some((l) => l.key === st.hazard)) st.hazard = null;
    paintAlerts(al, now, listed.filter((x) => x.f.hazard && now - x.r.heard_at <= st.ageMin * 60).length);
    // The emergency chip: public safety heard within 48 h. Shown alone, it owns the window and the type.
    const emergency = listed.filter((x) => x.f.kind === 'safety' && now - x.r.heard_at <= EMERGENCY_S);
    if (!emergency.length) st.emerg = false;
    paintEmergency(emergency.length);
    const inWindow = st.hazard ? listed.filter((x) => x.f.hazard === st.hazard)
      : st.emerg ? emergency : listed.filter((x) => now - x.r.heard_at <= st.ageMin * 60);
    const own = st.hazard || st.emerg;          // a hazard or the chip owns the window, the type and the sources
    st.seen = { kind: [...new Set(inWindow.map((x) => x.f.kind))].sort(),
      grid: [...new Set(inWindow.map((x) => x.f.grid4).filter(Boolean))].sort(), nofix: inWindow.some((x) => !x.f.grid4) };
    const all = inWindow.filter((x) => passes(x.f, own ? { ...st.filter, kind: '' } : st.filter)).map((x) => x.r);     // pill counts after the column filters
    const inTime = all.filter((r) => own || !st.via.size || st.via.has(r.via)).sort((a, b) => b.heard_at - a.heard_at);
    // Tracked: every station a tracked callsign or pattern matches, any age, any source.
    const patterns = store.tracked(), excluded = store.excluded();
    const tracking = { patterns, excluded, announce: store.announced(),
      rows: listed.map((x) => x.r).filter((r) => trackedBy(callOf(r), patterns, excluded)).sort((a, b) => b.heard_at - a.heard_at) };
    tracking.unheard = patterns.filter((p) => !tracking.rows.some((r) => tracks(callOf(r), p)));
    const shown = st.view === 'tracked' && !own ? tracking.rows : inTime;
    body.querySelectorAll('.tr-flt').forEach((b) => {
      b.classList.toggle('on', !!st.filter[b.dataset.f]);
      b.disabled = !!own && b.dataset.f === 'kind';
    });
    if (st.visible) paintRows(st.view === 'tracked' && !own ? [] : inTime, now, own ? null : tracking);
    at('tr-now').textContent = whole(shown.filter((r) => now - r.heard_at <= NOW_S).length);
    at('tr-view').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === st.view)));
    at('tr-win').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(!own && Number(b.dataset.min) === st.ageMin)));
    // Additive, empty means everything, no ALL, counts on the pill.
    const counts = {};
    all.forEach((r) => { counts[r.via] = (counts[r.via] || 0) + 1; });
    // While a hazard or the chip is listed alone the pills only count: every source is shown.
    at('tr-pills').innerHTML = Object.keys(counts).sort().map((v) => `<button type="button" class="src-pill${!own && st.via.has(v) ? ' active' : ''}"`
      + ` data-via="${esc(v)}"${own ? ' disabled' : ''} style="--src:${(SOURCES[v] || {}).color || 'var(--text)'}">`
      + `${esc(SOURCES[v] ? t(SOURCES[v].key) : v)} ${counts[v]}</button>`).join('');
    // The window shown, in minutes: a hazard's is every age (0), the emergency chip's its own.
    const hazard = st.hazard && st.hazards.find((h) => h.key === st.hazard);
    onShown(shown, now, st.hazard ? 0 : st.emerg ? EMERGENCY_S / 60 : st.ageMin,
      own ? { colour: hazard ? hazard.color || 'var(--red)' : 'var(--amber)' } : null, tracking);
  }

  // TRACKED first (with what is not heard yet), then the lines, newest first, a head
  // over each time section. tracking: null while a hazard or the chip is listed alone.
  function paintRows(shown, now, tracking) {
    const patterns = tracking ? tracking.patterns : store.tracked(), excluded = store.excluded();
    const said = store.announced();          // the tracked wear the voice's ring while they are announced
    let html = '', last = null;
    if (tracking && patterns.length) {
      html += sectionHtml('tracked', tracking.rows.length)
        + tracking.rows.map((r) => rowHtml(r, now, stale(r, now), trackedBy(callOf(r), patterns, excluded), said)).join('')
        + tracking.unheard.map((p) => unheardHtml(p, said)).join('');
    }
    const n = { now: 0, hour: 0, old: 0 };
    shown.forEach((r) => { n[sectionOf(Math.max(0, now - r.heard_at))] += 1; });
    shown.forEach((r) => {
      const sec = sectionOf(Math.max(0, now - r.heard_at));
      if (sec !== last) { html += sectionHtml(sec, n[sec]); last = sec; }
      html += rowHtml(r, now, stale(r, now), trackedBy(callOf(r), patterns, excluded), said);
    });
    at('tr-rows').innerHTML = html || `<div class="tr-empty">${esc(t(st.view === 'tracked' ? 'traffic.track.none' : 'traffic.empty'))}</div>`;
  }

  // The tiles (MAX_TILES, then the rest behind a button) and a line per hazard type.
  // Its head: the hazards heard in the chosen window, and all of them; an emergency
  // in red while there is one. Drawn again only when it changed, so a focused line
  // keeps its focus.
  function paintAlerts(al, now, fresh) {
    const hz = (key) => st.hazards.find((h) => h.key === key);
    const tiles = st.allTiles ? al.tiles : al.tiles.slice(0, MAX_TILES);
    const extra = al.tiles.length - MAX_TILES;
    let html = '';
    if (tiles.length) {
      html += `<div class="tr-tiles">${tiles.map((x) => tileHtml(x, hz(x.hazard), now)).join('')}`
        + (extra > 0 ? `<button type="button" class="tr-more">${esc(st.allTiles ? t('traffic.alert.fewer') : t('traffic.alert.more', { n: extra }))}</button>` : '')
        + '</div>';
    }
    html += st.hazards.map((h) => [h, al.lines.find((l) => l.key === h.key)]).filter((x) => x[1])
      .map(([h, line]) => lineHtml(line, h, st.hazard === h.key, now)).join('');
    const live = al.tiles.filter((x) => x.live).length, standing = al.lines.reduce((s, l) => s + l.n, 0);
    const count = [live ? `<b class="tr-sec-bad">${esc(t('traffic.sec.emergencies', { n: live }))}</b>` : '',
      standing ? esc(t('traffic.sec.alerts_n', { fresh, window: t(WIN_TEXT[st.ageMin]), total: standing })) : ''].filter(Boolean).join(' · ');
    if (html) html = `<div class="tr-sec con-sec tr-sec-alert"><span>${esc(t('traffic.sec.alerts'))}</span><span>${count}</span></div>${html}`;
    if (!st.visible || html === st.alerts) return;
    st.alerts = html;
    at('tr-alerts').innerHTML = html;
  }

  function paintEmergency(n) {
    const b = at('tr-emerg');
    b.textContent = n ? t('traffic.emerg.count', { n }) : t('traffic.emerg.none');
    b.title = !n ? t('traffic.emerg.tip_none') : st.emerg ? t('traffic.emerg.tip_clear') : t('traffic.emerg.tip_show', { n });
    b.classList.toggle('has', n > 0);
    b.classList.toggle('active', st.emerg);
    b.setAttribute('aria-pressed', String(st.emerg));
    b.disabled = !n;
  }

  function later() {
    if (!st.pending) st.pending = setTimeout(render, RENDER_MS);
  }

  // A column's filter popover, under its ▼: the type and the grid square from what is listed.
  function openFilter(b) {
    const pop = at('tr-flt-pop');
    const f = b.dataset.f;
    if (st.popFor === f) { closeFilter(); return; }
    st.popFor = f;
    const opt = (v, label) => `<option value="${esc(v)}"${st.filter[f] === v ? ' selected' : ''}>${esc(label)}</option>`;
    const items = f === 'kind' ? st.seen.kind.map((k) => opt(k, t(KIND_TEXT[k])))
      : [...st.seen.grid.map((g) => opt(g, g)), ...(st.seen.nofix ? [opt('nofix', t('traffic.filter.nofix'))] : [])];
    pop.innerHTML = `<select class="tr-flt-in">${opt('', t('traffic.filter.all'))}${items.join('')}</select>`;
    const box = pop.parentElement, th = b.closest('.tr-h').getBoundingClientRect(), to = box.getBoundingClientRect();
    pop.style.left = `${th.left - to.left + box.scrollLeft}px`;
    pop.style.top = `${th.bottom - to.top + box.scrollTop}px`;
    pop.hidden = false;
    const input = pop.querySelector('.tr-flt-in');
    input.addEventListener('change', () => { st.filter[f] = input.value; render(); });
    input.focus();
  }

  function closeFilter() {
    st.popFor = null;
    at('tr-flt-pop').hidden = true;
  }

  // A click (or Enter) in the list: more tiles, a hazard listed alone, a station's records.
  function act(ev) {
    if (ev.target.closest('.tr-flt, .tr-flt-pop, .tr-track')) return;
    if (ev.target.closest('.tr-more')) { st.allTiles = !st.allTiles; render(); return; }
    const hz = ev.target.closest('[data-hazard]');
    if (hz) {
      st.hazard = st.hazard === hz.dataset.hazard ? null : hz.dataset.hazard;       // one narrowing at a time
      if (st.hazard) st.emerg = false;
      render();
      return;
    }
    const row = ev.target.closest('[data-key]');
    if (row && onRow) onRow(row.dataset.key);
  }

  store.onStatus((s) => {
    const b = at('tr-badge');
    b.textContent = t(BADGE_TEXT[s]);
    b.className = `tr-badge con-badge ${boxed ? 'con-box' : 'con-dot'} ${BADGE_CLASS[s]}`;
  });
  store.onChange(later);
  store.history(st.ageMin);
  body.addEventListener('click', act);
  // A line's TRACK box: asked of the server; the list follows when the bus says so.
  if (!readOnly) body.addEventListener('change', (ev) => {
    const b = ev.target.closest('.tr-track');
    if (b) (b.checked ? track : untrack)(b.dataset.track);
  });
  function setView(view) {
    st.view = view;
    st.hazard = null;
    st.emerg = false;
    if (onView) onView(view);
    else render();
  }
  at('tr-view').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-view]');
    if (b) setView(b.dataset.view);
  });
  body.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && ev.target.matches('[data-key], [data-hazard]')) act(ev); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeFilter(); });
  body.querySelector('.tr-cols').addEventListener('click', (ev) => {
    const b = ev.target.closest('.tr-flt');
    if (b) { ev.stopPropagation(); openFilter(b); }
  });
  document.addEventListener('click', (ev) => {
    if (st.popFor && !ev.target.closest('.tr-flt-pop') && !ev.target.closest('.tr-flt')) closeFilter();
  });
  at('tr-pills').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-via]');
    if (!b) return;
    const shown = [...at('tr-pills').querySelectorAll('[data-via]')].map((x) => x.dataset.via);
    st.via = togglePill(st.via, b.dataset.via, shown);
    try { if (!readOnly) window.localStorage.setItem(PILLS_KEY, JSON.stringify([...st.via])); } catch (_) { /* this browser's only */ }
    render();
  });
  at('tr-emerg').addEventListener('click', () => { st.emerg = !st.emerg; if (st.emerg) st.hazard = null; render(); });
  at('tr-win').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-min]');
    if (!b) return;
    st.ageMin = Number(b.dataset.min);
    st.hazard = null;
    st.emerg = false;
    store.history(st.ageMin);
    render();
  });
  at('tr-call-in').addEventListener('input', (ev) => { st.filter.call = ev.target.value; render(); });
  fetch('/api/traffic/hazards', { cache: 'no-store' }).then((r) => r.json())
    .then((d) => { st.hazards = d.hazards || []; }, () => { st.hazards = []; }).then(render);
  render();

  return {
    render,
    setView,
    later,
    // Painting the list only while it is seen: the map's drawer is closed most of the time.
    setVisible(v) { st.visible = v; st.alerts = ''; render(); },
    // Another page's choice (the kiosk's map): window, sources, emergency or a hazard alone; not kept.
    set({ via = [], ageMin = 1440, emerg = false, hazard = null } = {}) {
      Object.assign(st, { via: new Set(via), ageMin, emerg, hazard });
      store.history(ageMin);
      render();
    },
  };
}

// RMS GATEWAYS: the gateways as a list in a column of its own, left of the
// map's cards, while WINLINK GATEWAYS is shown: nearest first (by callsign with
// no station position), ALL | VHF | HF and a callsign search; a click flies there
// and opens its popup. The nearest LIMIT are listed.

import { t } from '/js/texts.js';
import { distance, fromHome } from './layer.js';

const LIMIT = 100;
const BANDS = [['all', 'winlink.map.list.all'], ['vhf', 'winlink.map.list.vhf'], ['hf', 'winlink.map.list.hf']];

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function firstChannel(p, band) {
  let chans = [];
  try { chans = JSON.parse(p.channels || '[]'); } catch (_) { /* none */ }
  const c = chans.find((x) => x.mhz && (band === 'all' || (band === 'vhf') === (x.mhz >= 30))) || chans[0];
  return c ? `${c.mhz ? c.mhz.toFixed(3) : ''} ${c.mode}`.trim() : '';
}

// ctx: the map's (host, home, units); open(feature): fly there and show its popup.
export function createGatewayList(ctx, open) {
  const st = { band: 'all', find: '', rows: [] };
  const col = node('aside', 'map-cards wl-gw-col');
  col.hidden = true;
  const card = node('details', 'map-card');
  card.open = true;
  const head = node('summary', 'map-card-head');
  const count = node('span', 'map-n');
  head.append(node('span', 'map-card-title', t('winlink.map.list.title')), count);
  const tools = node('div', 'map-card-body wl-gw-tools');
  const seg = node('div', 'seg con-seg');
  BANDS.forEach(([id, key]) => {
    const b = node('button', null, t(key));
    b.type = 'button';
    b.dataset.band = id;
    seg.append(b);
  });
  const find = node('input', 'wl-gw-find');
  find.type = 'search';
  find.placeholder = t('winlink.map.list.find');
  tools.append(seg, find);
  const list = node('div', 'map-card-body map-rows wl-gw-rows');
  card.append(head, tools, list);
  col.append(card);
  ctx.host.append(col);

  function paint() {
    seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.band === st.band)));
    const q = st.find.trim().toUpperCase();
    const shown = st.rows.filter((r) => (st.band === 'all' || r.f.properties[st.band]) && (!q || r.f.properties.call.includes(q)));
    count.textContent = t('winlink.map.list.n', { shown: Math.min(LIMIT, shown.length), n: shown.length });
    list.textContent = '';
    if (!shown.length) list.append(node('p', 'map-empty', t('winlink.map.list.none')));
    shown.slice(0, LIMIT).forEach((r) => {
      const row = node('div', 'map-row wl-gw-row');
      const top = node('div', 'wl-gw-top');
      top.append(node('span', 'map-row-call', r.f.properties.call),
        node('span', 'map-row-end', r.from ? `${distance(r.from.nm, ctx.units, t)} @ ${r.from.bearing}°` : r.f.properties.grid));
      row.append(top, node('div', 'wl-gw-ch', firstChannel(r.f.properties, st.band)));
      row.addEventListener('click', () => open(r.f));
      list.append(row);
    });
  }

  seg.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b) { st.band = b.dataset.band; paint(); list.scrollTop = 0; }
  });
  find.addEventListener('input', () => { st.find = find.value; paint(); });

  return {
    show(on, doc) {
      col.hidden = !on || !doc;
      if (!on || !doc || st.rows.length) { if (on && doc) paint(); return; }
      st.rows = doc.features.map((f) => ({ f, from: fromHome(ctx.home, f.geometry.coordinates) }));
      st.rows.sort((a, b) => (a.from && b.from ? a.from.nm - b.from.nm : a.f.properties.call.localeCompare(b.f.properties.call)));
      paint();
    },
  };
}

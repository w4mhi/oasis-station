// SHOW ON THE KIOSK (spec §5): a box per optional window, the board as it will look beside it,
// AUTO marked RECOMMENDED, RESET TO AUTO. Setup's section and the kiosk's LAYOUT sheet mount it;
// it reads and writes /api/kiosk/layout and follows state.plugins and kiosk.layout on the page's stream.
import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { getJson, sendJson } from '/layout/api.js';
import { place } from './core/layout.js';
import { ROWS, tick, view } from './layout-model.js';

const NAME = { time: 'kiosk.layout.card.time', gps: 'kiosk.layout.card.gps', network: 'kiosk.layout.card.network',
  cpu: 'kiosk.layout.card.cpu', health: 'kiosk.layout.card.health', monitor: 'kiosk.layout.card.monitor',
  aprs: 'kiosk.layout.card.aprs', adsb: 'kiosk.layout.card.adsb', satellites: 'kiosk.layout.card.satellites',
  weather: 'kiosk.layout.card.weather', winlink: 'kiosk.layout.card.winlink', data: 'kiosk.layout.card.data' };
const ROW_CARD = { aprs: 'aprs', adsb: 'adsb', wx: 'weather', sat: 'satellites', data: 'data' };   // a box -> its card
const CARD = ['monitor', 'aprs', 'adsb', 'satellites'];
// The left column as the kiosk draws it: TIME over GPS, then NETWORK, CPU, SYSTEM HEALTH (a third each).
const LEFT = [['time', 1, 2], ['gps', 3, 1], ['network', 4, 1], ['cpu', 5, 1], ['health', 6, 1]];
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

export async function mount(root) {
  const st = { choice: null, installed: null };
  root.innerHTML = `<div class="kl"><div class="kl-side"><div class="kl-auto"></div><div class="kl-rows"></div>
    <p class="kl-why"></p><p class="kl-hint"></p><button type="button" class="sbtn nav kl-reset"></button></div>
    <div class="kl-board"></div></div>`;
  const $ = (sel) => root.querySelector(sel);
  $('.kl-reset').textContent = t('kiosk.layout.reset');

  async function save(choice) {
    try { st.choice = await sendJson('PUT', '/api/kiosk/layout', choice); } catch (_) { /* refused: the boxes stay as they were */ }
    draw();
  }

  function draw() {
    if (!st.choice || !st.installed) return;
    const v = view(st.choice, st.installed);
    $('.kl-auto').innerHTML = v.auto
      ? `<b>${esc(t('kiosk.layout.auto'))}</b> <span class="kl-tag">${esc(t('kiosk.layout.recommended'))}</span>` : '';
    $('.kl-rows').innerHTML = v.rows.map((r) => `<label class="kl-row${r.disabled ? ' off' : ''}">`
      + `<input type="checkbox" data-key="${r.key}"${r.on ? ' checked' : ''}${r.disabled ? ' disabled' : ''}>`
      + `<span>${esc(t(NAME[ROW_CARD[r.key]]))}</span><span class="kl-inst">${esc(t(r.installed ? 'kiosk.layout.installed' : 'kiosk.layout.not_installed'))}</span></label>`).join('');
    $('.kl-why').textContent = v.rows[1].disabled ? t('kiosk.layout.adsb_needs_aprs') : '';
    $('.kl-hint').textContent = v.auto ? '' : t('kiosk.layout.hint');
    $('.kl-reset').hidden = v.auto;
    const { cols, slots, stack } = place(v.flags);
    const cell = (id, s, key = id) => `<div style="grid-column:${s.col} / span ${s.w};grid-row:${s.row} / span ${s.h}">${esc(t(NAME[key]))}</div>`;
    const w = slots.weather;
    let row = w.row;
    const part = (key, n) => { if (!n) return ''; const s = { ...w, row, h: n }; row += n; return cell(key, s); };
    $('.kl-board').style.setProperty('--cols', cols);
    $('.kl-board').innerHTML = LEFT.map(([key, r, h]) => cell(key, { col: 1, w: 1, row: r, h })).join('')
      + CARD.filter((id) => slots[id]).map((id) => cell(id, slots[id])).join('')
      + part('weather', stack.wx) + part('winlink', stack.wl) + part('data', stack.data);
    root.querySelectorAll('.kl-row input').forEach((box) => box.addEventListener('change', () => save(tick(v, box.dataset.key, box.checked))));
  }

  $('.kl-reset').addEventListener('click', () => save({ auto: true }));
  subscribe('state.plugins', (env) => { st.installed = env.data?.installed || []; draw(); });
  subscribe('kiosk.layout', (env) => { st.choice = env.data; draw(); });
  try { st.choice = await getJson('/api/kiosk/layout'); } catch (_) { st.choice = { auto: true, flags: null }; }
  draw();
}

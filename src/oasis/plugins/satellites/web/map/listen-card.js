// The selected satellite's downlinks, in the right column: each with its
// Doppler shift now (a data mode dimmed), a click selects one, or, while it
// is heard, moves the radio to it. LISTEN is the bench's (target(): this
// satellite on the downlink selected here); the line under the buttons says
// why it cannot start (no radio: in LISTEN's tip only). Built when what it
// shows changes; update() writes the shifts every second.

import { t } from '/js/texts.js';
import * as G from './geo.js';
import * as R from './roster-model.js';
import { h } from './format.js';

const UNAVAILABLE = 'satellites.map.listen.unavailable';

export function createListenCard({ listen, onShow }) {
  const chosenDownlink = new Map();       // norad -> the downlink selected on this page
  let parts = null;

  function selected(row, status) {
    if (status && status.listening && status.norad === row.norad) return status.downlink;
    if (chosenDownlink.has(row.norad)) return chosenDownlink.get(row.norad);
    const i = (row.sat.downlinks || []).findIndex((d) => R.listenMode(d.mode));
    return i < 0 ? 0 : i;
  }

  function btn(cls, key, onClick, { disabled = false, title = null } = {}) {
    const b = h('button', `sbtn ${cls}`, t(key));
    b.type = 'button';
    b.disabled = disabled;
    if (title) b.title = title;
    b.addEventListener('click', onClick);
    return b;
  }

  /** The signature of what is drawn: rebuilt only when it changes (never under the pointer). */
  function sig(row) {
    const s = listen.state.status;
    return [row.norad, selected(row, s), listen.state.available, s && s.listening, s && s.norad, s && s.downlink].join('|');
  }

  /** Why LISTEN cannot start here, as a key, or null. */
  function blocked(row, d, st) {
    if (!st.available) return UNAVAILABLE;
    if (!d) return 'satellites.map.listen.no_downlink';
    const mode = R.listenMode(d.mode);
    if (!mode) return 'satellites.map.listen.data';
    if (mode === 'WFM' && !st.lrpt) return 'satellites.map.listen.no_lrpt';          // SatDump: the satellites.lrpt option
    if (mode === 'WFM' && st.status && st.status.source === 'cat') return 'satellites.map.listen.lrpt_sdr';
    return null;
  }

  /** What the bench's LISTEN would start for this satellite: {norad, downlink, d, why (a key or null)}. */
  function target(row) {
    if (!row) return null;
    const sel = selected(row, listen.state.status);
    const d = (row.sat.downlinks || [])[sel] || null;
    return { norad: row.norad, downlink: sel, d, why: blocked(row, d, listen.state) };
  }

  /** places: {slot (the card, or null with no downlink), note (why LISTEN cannot start)}. */
  function render(places, row) {
    const { slot, note } = places;
    const st = listen.state, s = st.status;
    const sel = selected(row, s);
    const mine = !!(s && s.listening && s.norad === row.norad);
    const elsewhere = !!(s && s.listening && !mine);
    parts = { row, places, sig: sig(row), dls: [] };
    note.replaceChildren();
    if (!mine && !elsewhere) {
      const why = blocked(row, (row.sat.downlinks || [])[sel], st);
      if (why && why !== UNAVAILABLE) note.textContent = t(why);
    }
    note.hidden = !note.textContent;
    if (!slot) return;
    slot.replaceChildren();
    slot.appendChild(h('div', 'sm-ro-l', t('satellites.map.ro.dl')));
    (row.sat.downlinks || []).forEach((d, i) => {
      const mode = R.listenMode(d.mode);
      const line = h('div', `sm-dl${mode ? '' : ' off'}${i === sel ? ' sel' : ''}${mine && i === s.downlink ? ' live' : ''}`);
      const shift = h('span', 'sm-shift');
      const up = d.uplink_mhz ? `  ${t('satellites.map.uplink_f', { f: d.uplink_mhz.toFixed(3) })}` : '';
      line.append(h('span', null, `${d.freq_mhz.toFixed(3)} ${d.mode || ''}${up}`), shift);
      line.title = !mode ? t('satellites.map.listen.data') : mine ? t('satellites.map.listen.move') : t('satellites.map.listen.pick');
      if (mode) {
        line.addEventListener('click', () => {
          if (mine) { if (i !== s.downlink) listen.listen(row.norad, i); return; }
          chosenDownlink.set(row.norad, i);
          render(places, row);
        });
      }
      slot.appendChild(line);
      parts.dls.push({ f: d.freq_mhz, shift });
    });
    if (elsewhere) {
      slot.appendChild(h('p', 'sm-listen-note', t('satellites.map.listen.elsewhere', { name: s.name })));
      const bar = h('div', 'sm-ro-btns');
      bar.append(btn('nav', 'satellites.map.listen.show', () => onShow(s.norad)));
      slot.appendChild(bar);
    }
  }

  /** Every second: each downlink's shift now. */
  function update(places, row, here, rate, level) {
    if (!parts || parts.row.norad !== row.norad || parts.places.note !== places.note || parts.sig !== sig(row)) render(places, row);
    const heard = here && here[4] > 0 && rate != null;
    for (const { f, shift } of parts.dls) {
      const k = heard ? G.doppler(f, rate) : null;
      shift.dataset.level = level || '';
      shift.textContent = k == null ? '' : t('satellites.map.khz', { n: `${k >= 0 ? '+' : ''}${k.toFixed(2)}` });
    }
  }

  return { render, update, target };
}

// The station's callsign and grid, edited in a small form on the page (it was the
// browser's prompt(): a native dialog, two of them, which a touch screen with no
// keyboard cannot answer; the page's form takes the on-screen keyboard).

import { t } from '/js/texts.js';
import { sendJson } from './api.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');

/** Resolves to the station's values: saved, or as they were (CANCEL, Esc). */
export function edit(values) {
  return new Promise((resolve) => {
    const box = document.createElement('div');
    box.className = 'st-edit-back';
    box.innerHTML = `<form class="st-edit" role="dialog" aria-label="${esc(t('layout.callsign_pill.title'))}">`
      + `<label><span>${esc(t('layout.prompt.callsign'))}</span><input name="callsign" autocomplete="off" maxlength="12"`
      + ` value="${esc(values.callsign || '')}"></label>`
      + `<label><span>${esc(t('layout.prompt.grid'))}</span><input name="grid" autocomplete="off" maxlength="8"`
      + ` value="${esc(values.grid || '')}"></label>`
      + '<div class="st-edit-msg" aria-live="polite"></div>'
      + `<div class="st-edit-row"><button type="submit" class="sbtn ok">${esc(t('layout.edit.save'))}</button>`
      + `<button type="button" class="sbtn cancel" data-cancel>${esc(t('layout.edit.cancel'))}</button></div></form>`;
    document.body.append(box);
    const form = box.firstChild;
    const done = (v) => { box.remove(); resolve(v); };
    form.querySelector('[data-cancel]').addEventListener('click', () => done(values));
    box.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') done(values); });
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try {
        const body = await sendJson('PUT', '/api/station', {
          callsign: form.callsign.value.trim().toUpperCase(),
          grid: form.grid.value.trim().toUpperCase(),
        });
        done(body.values);
      } catch (err) {
        form.querySelector('.st-edit-msg').textContent = t('layout.error.station_not_changed', { error: err.message });
      }
    });
    form.callsign.focus();
  });
}

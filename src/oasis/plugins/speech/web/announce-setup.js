// ANNOUNCEMENTS in Speech's section of Setup: every installed speaker's
// announcements the station says (/api/announcements; one shipped off is not
// listed), each to time and word. No switch: a feature's own ANNOUNCE and SOUND
// say whether one is heard. A change is the station's (data/<owner>/announcements.json);
// RESET goes back to what ships. TEST says the message as it is written in the
// box, with the announcement's example values.

import { has, t } from '/js/texts.js';
import { parse, fill } from './message.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const TIME_TEXT = { lead_s: 'speech.setup.time.lead_s', every_s: 'speech.setup.time.every_s',
  after_s: 'speech.setup.time.after_s', fresh_s: 'speech.setup.time.fresh_s' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** A row's times: [[key, seconds]], in the order written. Pure. */
export const timesOf = (row) => Object.keys(row).filter((k) => k.endsWith('_s')).map((k) => [k, row[k]]);

/** What SAVE sends: the times, and the text only where it is not the language key's own. Pure. */
export function changeOf(row, form, shippedText) {
  const out = {};
  timesOf(row).forEach(([k]) => { out[k] = Number(form.times[k]); });
  const text = String(form.text).trim();
  if (text && text !== shippedText) out.text = text;
  return out;
}

const titleOf = (row) => { const key = `${row.owner}.announce.${row.id.slice(row.owner.length + 1)}`; return has(key) ? t(key) : row.id; };

function rowHtml(row, shippedText) {
  const times = timesOf(row).map(([k, v]) => `<label class="sp-ann-time"><span>${esc(t(TIME_TEXT[k] || k))}</span>`
    + `<input type="number" min="0" max="86400" step="1" data-time="${esc(k)}" value="${esc(v)}"></label>`).join('');
  const fields = (row.fields || []).map((f) => `{${f}}`).join(' ');
  return `<div class="sp-ann-row" data-id="${esc(row.id)}">`
    + `<div class="sp-ann-top"><b>${esc(titleOf(row))}</b><span class="sp-ann-id">${esc(row.id)}</span>`
    + `<span class="sp-ann-ch"${row.changed.length ? '' : ' hidden'}>${esc(t('speech.setup.changed'))}</span></div>`
    + (times ? `<div class="sp-ann-times">${times}</div>` : '')
    + `<label class="sp-ann-text"><span>${esc(t('speech.setup.message'))}</span>`
    + `<input type="text" maxlength="300" spellcheck="false" data-text-in value="${esc(row.text || shippedText)}"></label>`
    + `<div class="sp-ann-foot"><span class="sp-ann-fields">${esc(t('speech.setup.fields'))} ${esc(fields || t('speech.setup.no_fields'))}</span>`
    + `<button type="button" class="sbtn ok" data-act="test" title="${esc(t('speech.setup.row_test_tip'))}">${esc(t('speech.setup.test'))}</button>`
    + `<button type="button" class="sbtn ok" data-act="save">${esc(t('speech.setup.save'))}</button>`
    + `<button type="button" class="sbtn cancel" data-act="reset" title="${esc(t('speech.setup.reset_tip'))}"${row.changed.length ? '' : ' disabled'}>${esc(t('speech.setup.reset'))}</button>`
    + '<span class="sp-set-msg" aria-live="polite"></span></div></div>';
}

/** say: the voice's language (a key's text, its fields left as written); play(parts): null with no voice. */
export async function mount(el, { say, play, owner = null }) {
  let rows = [];
  try { rows = ((await (await fetch('/api/announcements', { cache: 'no-store' })).json()).rows || []).filter((r) => r.on); } catch (_) { /* none shown */ }
  if (owner) rows = rows.filter((r) => r.owner === owner);         // a page's drawer: its own announcements
  const byId = new Map(rows.map((r) => [r.id, r]));
  const shippedText = (row) => say(row.say);
  const draw = (row) => rowHtml(row, shippedText(row));
  const owners = [...new Set(rows.map((r) => r.owner))];
  el.innerHTML = owners.map((o) => `<div class="sp-ann-owner">${esc(has(`${o}.title`) ? t(`${o}.title`) : o)}</div>`
    + rows.filter((r) => r.owner === o).map(draw).join('')).join('');

  el.addEventListener('click', async (ev) => {
    const b = ev.target.closest('[data-act]');
    const box = b && b.closest('[data-id]');
    if (!box) return;
    const row = byId.get(box.dataset.id);
    const note = (text, cls = '') => { const m = box.querySelector('.sp-set-msg'); m.textContent = text; m.className = `sp-set-msg ${cls}`; };
    const form = () => ({ text: box.querySelector('[data-text-in]').value,
      times: Object.fromEntries([...box.querySelectorAll('[data-time]')].map((i) => [i.dataset.time, i.value])) });
    if (b.dataset.act === 'test') {
      if (play) { note(t('speech.setup.testing')); await play(parse(fill(form().text, row.sample || {}))); note(''); }
      return;
    }
    const url = `/api/announcements/${encodeURIComponent(row.owner)}/${encodeURIComponent(row.id.slice(row.owner.length + 1))}`;
    try {
      const reset = b.dataset.act === 'reset';
      const r = await fetch(url, reset ? { method: 'DELETE', headers: HEADERS }
        : { method: 'PUT', headers: HEADERS, body: JSON.stringify(changeOf(row, form(), shippedText(row))) });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error);
      byId.set(d.row.id, d.row);
      box.outerHTML = draw(d.row);
      const again = el.querySelector(`[data-id="${CSS.escape(d.row.id)}"] .sp-set-msg`);
      again.textContent = t(reset ? 'speech.setup.row_reset' : 'speech.setup.row_saved');
      again.className = 'sp-set-msg ok';
    } catch (e) { note(e.message, 'err'); }
  });
}

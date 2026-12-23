// The receiver's section in Setup: how long SCRIBE keeps its transcripts (30 days
// unless the station's rule says otherwise; Romania asks for a year), and its glossary.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };

export async function mount(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  const note = (text, cls = '') => { $('rx-keep-msg').textContent = text; $('rx-keep-msg').className = `rx-set-msg ${cls}`; };
  const r = await fetch('/api/receiver/scribe/settings', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { note(d.error || `HTTP ${r.status}`, 'err'); return; }
  $('rx-keep').value = d.keep_days;
  $('rx-keep').min = d.min;
  $('rx-keep').max = d.max;
  $('rx-keep-days').textContent = d.days.length ? t('receiver.setup.days_kept', { n: d.days.length, first: d.days[d.days.length - 1] })
    : t('receiver.setup.no_days');
  $('rx-keep-save').addEventListener('click', async () => {
    $('rx-keep-save').disabled = true;
    try {
      const s = await fetch('/api/receiver/scribe/settings', { method: 'PUT', headers: HEADERS,
                                                               body: JSON.stringify({ keep_days: Number($('rx-keep').value) }) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      note(t('receiver.setup.saved', { n: out.keep_days }), 'ok');
    } catch (e) { note(e.message, 'err'); }
    $('rx-keep-save').disabled = false;
  });
  glossary($);
}

// The glossary, one word or phrase a line (scribe_glossary.py; decided 2026-10-23).
async function glossary($) {
  const msg = (text, cls = '') => { $('rx-gloss-msg').textContent = text; $('rx-gloss-msg').className = `rx-set-msg ${cls}`; };
  const r = await fetch('/api/receiver/scribe/glossary', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { msg(d.error || `HTTP ${r.status}`, 'err'); return; }
  $('rx-gloss').value = d.terms.join('\n');
  $('rx-gloss-save').addEventListener('click', async () => {
    $('rx-gloss-save').disabled = true;
    try {
      const terms = $('rx-gloss').value.split('\n').map((x) => x.trim()).filter(Boolean);
      const s = await fetch('/api/receiver/scribe/glossary', { method: 'PUT', headers: HEADERS, body: JSON.stringify({ terms }) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      $('rx-gloss').value = out.terms.join('\n');
      msg(t('receiver.setup.glossary_saved', { n: out.terms.length }), 'ok');
    } catch (e) { msg(e.message, 'err'); }
    $('rx-gloss-save').disabled = false;
  });
}

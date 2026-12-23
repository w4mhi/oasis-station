// Winlink's section of the Setup page: the Winlink password. Saving it is
// enough: the reconciler restarts Pat, whose start step writes its config.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };

async function send(method, body) {
  const r = await fetch('/api/winlink/settings', method === 'GET' ? { cache: 'no-store' }
    : { method, headers: HEADERS, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

export async function mount(root) {
  const $ = (id) => root.querySelector(`#wl-set-${id}`);
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `wl-set-msg ${cls}`; };
  const show = (d) => {
    $('call').textContent = d.callsign || t('winlink.setup.no_callsign');
    $('grid').textContent = d.grid || '—';
    note(t(d.has_password ? 'winlink.setup.password_set' : 'winlink.setup.password_none'));
  };
  try { show(await send('GET')); } catch (e) { note(e.message, 'err'); }
  $('save').addEventListener('click', async () => {
    const pw = $('pw').value;
    if (!pw) { note(t('winlink.setup.password_empty'), 'err'); return; }
    $('save').disabled = true;
    try {
      await send('PUT', { password: pw });
      $('pw').value = '';
      note(t('winlink.setup.saved'), 'ok');
      root.dispatchEvent(new CustomEvent('setup:changed', { bubbles: true }));   // Setup reads NEEDS SETUP again
    } catch (e) { note(e.message, 'err'); }
    $('save').disabled = false;
  });
}

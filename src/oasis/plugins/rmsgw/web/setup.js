// The RMS gateway's section of the Setup page. SAVE sends what changed; the
// reconciler then restarts the gateway, whose start writes its files.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
// Winlink's own service codes: names, never translated.
const SERVICE_CODES = ['PUBLIC', 'EMCOMM'];

async function send(method, body) {
  const r = await fetch('/api/rmsgw/settings', method === 'GET' ? { cache: 'no-store' }
    : { method, headers: HEADERS, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

/** A field's value as the server takes it: numbers as numbers, an empty frequency as none. */
export function valueOf(input) {
  const raw = input.value.trim();
  if (input.dataset.kind === 'int') return raw === '' ? NaN : Number(raw);
  if (input.dataset.kind === 'decimal') return raw === '' ? null : Number(raw.replace(',', '.'));
  return raw;
}

export async function mount(root) {
  const $ = (id) => root.querySelector(`#gw-set-${id}`);
  const fields = [...root.querySelectorAll('[data-field]')];
  for (const code of SERVICE_CODES) $('service_code').append(new Option(code, code));
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `gw-set-msg ${cls}`; };
  let saved = {};
  const show = (d) => {
    saved = d.settings;
    $('station').textContent = d.station.callsign || t('rmsgw.setup.no_station');
    for (const f of fields) f.value = d.settings[f.dataset.field] ?? '';
    $('password').value = '';
    $('password').placeholder = t(d.password_set ? 'rmsgw.setup.password_set' : 'rmsgw.setup.password_none');
  };
  try { show(await send('GET')); } catch (e) { note(e.message, 'err'); }
  $('save').addEventListener('click', async () => {
    const changes = {};
    for (const f of fields) {
      const v = valueOf(f);
      if (v !== saved[f.dataset.field]) changes[f.dataset.field] = Number.isNaN(v) ? f.value : v;
    }
    if ($('password').value) changes.password = $('password').value;
    if (!Object.keys(changes).length) { note(t('rmsgw.setup.unchanged')); return; }
    $('save').disabled = true;
    try {
      show(await send('PUT', changes));
      note(t('rmsgw.setup.saved'), 'ok');
      root.dispatchEvent(new CustomEvent('setup:changed', { bubbles: true }));   // Setup reads NEEDS SETUP again
    } catch (e) { note(e.message, 'err'); }
    $('save').disabled = false;
  });
}

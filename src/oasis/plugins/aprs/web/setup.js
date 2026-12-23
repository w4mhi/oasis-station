// APRS's section of the Setup page: GrayWolf's login, for broadcasting an
// alert placed on the traffic map. SAVE stores it, TEST asks GrayWolf whether
// it is accepted (a wrong password looks like a right one until then).

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const STATUS_TEXT = { ok: 'aprs.status.ok', rejected: 'aprs.status.rejected', unreachable: 'aprs.status.unreachable',
  unconfigured: 'aprs.status.unconfigured' };
const STATUS_CLASS = { ok: 'ok', rejected: 'err', unreachable: 'err', unconfigured: '' };

async function call(method, url, body) {
  const r = await fetch(url, method === 'GET' ? { cache: 'no-store' }
    : { method, headers: HEADERS, body: body ? JSON.stringify(body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

export async function mount(root) {
  const $ = (id) => root.querySelector(`#ap-set-${id}`);
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `ap-set-msg ${cls}`; };
  const test = async () => {
    try {
      const d = await call('POST', '/api/aprs/graywolf/test');
      note(t(STATUS_TEXT[d.status] || STATUS_TEXT.unreachable), STATUS_CLASS[d.status] ?? 'err');
    } catch (e) { note(e.message, 'err'); }
  };
  try {
    const d = await call('GET', '/api/aprs/graywolf');
    $('user').value = d.username || '';
    if (d.password_set) $('pw').placeholder = t('aprs.setup.password_kept');
    note(t(d.password_set ? 'aprs.setup.stored' : STATUS_TEXT.unconfigured));
  } catch (e) { note(e.message, 'err'); }
  $('save').addEventListener('click', async () => {
    if (!$('user').value.trim()) { note(t('aprs.setup.username_empty'), 'err'); return; }
    $('save').disabled = true;
    try {
      await call('PUT', '/api/aprs/graywolf', { username: $('user').value.trim(), password: $('pw').value });
      $('pw').value = '';
      await test();
    } catch (e) { note(e.message, 'err'); }
    $('save').disabled = false;
  });
  $('test').addEventListener('click', test);
}

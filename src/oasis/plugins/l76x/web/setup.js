// The L76X's section in Setup: PPS wired to GPIO 4, and the port gpsd reads.
// Saving a change queues the plugin's refresh; a reboot takes it into effect.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };

export async function mount(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  const note = (text, cls = '') => { $('l76x-msg').textContent = text; $('l76x-msg').className = `l76x-msg ${cls}`; };
  const r = await fetch('/api/l76x/settings', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { note(d.error || `HTTP ${r.status}`, 'err'); return; }
  $('l76x-pps').checked = d.settings.pps;
  $('l76x-tty').textContent = d.tty || t('l76x.setup.no_port');
  $('l76x-save').addEventListener('click', async () => {
    $('l76x-save').disabled = true;
    try {
      const s = await fetch('/api/l76x/settings', { method: 'PUT', headers: HEADERS,
                                                    body: JSON.stringify({ pps: $('l76x-pps').checked }) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      if (out.job) root.dispatchEvent(new CustomEvent('oasis:setup-job', { bubbles: true, detail: { job: out.job, feature: 'l76x' } }));
      note(out.job ? t('l76x.setup.saved_reboot') : t('l76x.setup.unchanged'), 'ok');
      root.dispatchEvent(new CustomEvent('setup:changed', { bubbles: true }));
    } catch (e) { note(e.message, 'err'); }
    $('l76x-save').disabled = false;
  });
}

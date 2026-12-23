// The EP-0152's section in Setup: the fan's preset (the kernel's: taken in at
// the next reboot) and the LEDs' mode (at once).

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const MODES = { thermal: 'ep0152.setup.leds.thermal', fan: 'ep0152.setup.leds.fan', off: 'ep0152.setup.leds.off' };
const PRESETS = { quiet: 'ep0152.preset.quiet', cool: 'ep0152.preset.cool', max: 'ep0152.preset.max' };

export async function mount(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  const note = (text, cls = '') => { $('ep-msg').textContent = text; $('ep-msg').className = `ep-msg ${cls}`; };
  const r = await fetch('/api/ep0152/settings', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { note(d.error || `HTTP ${r.status}`, 'err'); return; }
  $('ep-preset').innerHTML = Object.keys(d.presets).map((k) => `<option value="${k}">${t(PRESETS[k])}</option>`).join('');
  $('ep-preset').value = d.settings.preset;
  $('ep-leds').innerHTML = d.leds.map((m) => `<option value="${m}">${t(MODES[m])}</option>`).join('');
  $('ep-leds').value = d.settings.leds;
  const steps = () => {
    $('ep-steps').textContent = d.presets[$('ep-preset').value]
      .map(([mc, speed]) => t('ep0152.setup.step', { c: mc / 1000, pct: Math.round(speed * 100 / 255) })).join(' · ');
  };
  $('ep-preset').addEventListener('change', steps);
  steps();
  $('ep-save').addEventListener('click', async () => {
    $('ep-save').disabled = true;
    try {
      const body = { preset: $('ep-preset').value, leds: $('ep-leds').value };
      const s = await fetch('/api/ep0152/settings', { method: 'PUT', headers: HEADERS, body: JSON.stringify(body) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      if (out.job) root.dispatchEvent(new CustomEvent('oasis:setup-job', { bubbles: true, detail: { job: out.job, feature: 'ep0152' } }));
      note(t(out.job ? 'ep0152.setup.saved_reboot' : 'ep0152.setup.saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
    $('ep-save').disabled = false;
  });
}

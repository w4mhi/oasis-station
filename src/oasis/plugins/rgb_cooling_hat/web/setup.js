// The RGB Cooling HAT's section in Setup: the fan's on and off temperatures and
// the LEDs' mode. The daemon picks a change up by itself.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const MODES = { thermal: 'rgb_cooling_hat.setup.leds.thermal', fan: 'rgb_cooling_hat.setup.leds.fan',
                off: 'rgb_cooling_hat.setup.leds.off' };

export async function mount(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  const note = (text, cls = '') => { $('rgbh-msg').textContent = text; $('rgbh-msg').className = `rgbh-msg ${cls}`; };
  const r = await fetch('/api/rgb_cooling_hat/settings', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { note(d.error || `HTTP ${r.status}`, 'err'); return; }
  for (const id of ['rgbh-on', 'rgbh-off']) { $(id).min = d.limits[0]; $(id).max = d.limits[1]; }
  $('rgbh-on').value = d.settings.fan_on;
  $('rgbh-off').value = d.settings.fan_off;
  $('rgbh-leds').innerHTML = d.leds.map((m) => `<option value="${m}">${t(MODES[m])}</option>`).join('');
  $('rgbh-leds').value = d.settings.leds;
  $('rgbh-save').addEventListener('click', async () => {
    $('rgbh-save').disabled = true;
    try {
      const body = { fan_on: Number($('rgbh-on').value), fan_off: Number($('rgbh-off').value), leds: $('rgbh-leds').value };
      const s = await fetch('/api/rgb_cooling_hat/settings', { method: 'PUT', headers: HEADERS, body: JSON.stringify(body) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      note(t('rgb_cooling_hat.setup.saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
    $('rgbh-save').disabled = false;
  });
}

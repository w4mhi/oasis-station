// PWM Cooling's section in Setup: where the fan is (the Pi 5's connector or a
// GPIO pin, a pin another feature holds disabled) and its preset. Taken in at
// the next reboot.

import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const PRESETS = { quiet: 'pwm_fan.preset.quiet', cool: 'pwm_fan.preset.cool', max: 'pwm_fan.preset.max' };

export async function mount(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  const note = (text, cls = '') => { $('pwmf-msg').textContent = text; $('pwmf-msg').className = `pwmf-msg ${cls}`; };
  const r = await fetch('/api/pwm_fan/settings', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { note(d.error || `HTTP ${r.status}`, 'err'); return; }
  const where = [`<option value="">${t('pwm_fan.setup.where.none')}</option>`];
  if (d.pi5) where.push(`<option value="pi5">${t('pwm_fan.setup.where.pi5')}</option>`);
  for (const p of d.pins) {
    const key = p.held_by.length ? 'pwm_fan.setup.where.held' : p.hardware ? 'pwm_fan.setup.where.hardware' : 'pwm_fan.setup.where.gpio';
    where.push(`<option value="${p.pin}"${p.held_by.length ? ' disabled' : ''}>${t(key, { pin: p.pin, by: p.held_by.join(', ') })}</option>`);
  }
  $('pwmf-where').innerHTML = where.join('');
  $('pwmf-where').value = d.settings.where == null ? '' : String(d.settings.where);
  $('pwmf-preset').innerHTML = Object.keys(d.presets).map((k) => `<option value="${k}">${t(PRESETS[k])}</option>`).join('');
  $('pwmf-preset').value = d.settings.preset;
  const steps = () => {
    $('pwmf-steps').textContent = d.presets[$('pwmf-preset').value]
      .map(([mc, speed]) => t('pwm_fan.setup.step', { c: mc / 1000, pct: Math.round(speed * 100 / 255) })).join(' · ');
  };
  $('pwmf-preset').addEventListener('change', steps);
  steps();
  $('pwmf-save').addEventListener('click', async () => {
    $('pwmf-save').disabled = true;
    try {
      const w = $('pwmf-where').value;
      const body = { where: w === '' ? null : w === 'pi5' ? 'pi5' : Number(w), preset: $('pwmf-preset').value };
      const s = await fetch('/api/pwm_fan/settings', { method: 'PUT', headers: HEADERS, body: JSON.stringify(body) });
      const out = await s.json().catch(() => ({}));
      if (!s.ok || !out.ok) throw new Error(out.error || `HTTP ${s.status}`);
      if (out.job) root.dispatchEvent(new CustomEvent('oasis:setup-job', { bubbles: true, detail: { job: out.job, feature: 'pwm_fan' } }));
      note(t(out.job ? 'pwm_fan.setup.saved_reboot' : 'pwm_fan.setup.saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
    $('pwmf-save').disabled = false;
  });
}

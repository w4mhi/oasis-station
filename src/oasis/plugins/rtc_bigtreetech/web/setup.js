// The panel clock's section in Setup: one line, its state as the kernel shows it (routes.py,
// sysfs), read when the section opens and again when the installed plugins change: never polled.
import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';

const two = (n) => String(n).padStart(2, '0');
const utc = (s) => { const d = new Date(s * 1000); return `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}:${two(d.getUTCSeconds())}`; };

export async function mount(root) {
  const el = root.querySelector('#rtcb-state');
  async function show() {
    let d;
    try { d = await (await fetch('/api/rtc_bigtreetech/status', { cache: 'no-store' })).json(); } catch (_) { return; }
    el.className = `rtcb-state${d.present && !d.valid ? ' warn' : ''}`;
    el.textContent = !d.present ? t('rtc_bigtreetech.setup.absent')
      : !d.valid ? t('rtc_bigtreetech.setup.invalid', { name: d.name })
        : t('rtc_bigtreetech.setup.ok', { name: d.name, time: utc(d.rtc), offset: d.offset_s });
  }
  subscribe('state.plugins', () => show());
  await show();
}
